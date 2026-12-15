"""biosafety 0017 (#394): the migration passes over a quarantine pest permit recorded without its
last day, which keeps its row and still takes its end; the database check biosafety.W001 lists
it until the end is recorded, and a new one is refused."""

from collections.abc import Iterator
from datetime import date

import pytest
from django.core.checks import Tags, run_checks
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from cultures.audit.context import audit_context
from cultures.audit.models import Channel
from cultures.biosafety import services
from cultures.biosafety.checks import OPEN_ENDED_QUARANTINE_PERMIT
from cultures.biosafety.models import AuthorisationKind, LabAuthorisation
from cultures.labs.models import Lab
from cultures.users.models import User

from .support import make_permit

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("biosafety", "0016_gmo_final_report_audit_and_guard")]


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()  # later tests need the current schema, whatever happened here


def listed() -> list[str]:
    return [
        str(m.obj)
        for m in run_checks(tags=[Tags.database], databases=["default"])
        if m.id == OPEN_ENDED_QUARANTINE_PERMIT
    ]


@pytest.mark.rule("R-PERMIT-11")
@pytest.mark.usefixtures("back_to_the_leaf")
def test_an_older_permit_without_its_last_day_is_listed_until_its_end_is_recorded(
    lab: Lab, staff: User
) -> None:
    quarantine = AuthorisationKind.QUARANTINE_PEST
    migrate(BEFORE)
    old = make_permit(lab, quarantine, permit_reference="ÚKZÚZ/OLD/1", expires_on=None)
    make_permit(lab, quarantine, permit_reference="ÚKZÚZ/OLD/2")  # states its day
    migrate()

    assert LabAuthorisation.objects.get(pk=old.pk).expires_on is None
    assert listed() == [f"default: {lab.code} ÚKZÚZ/OLD/1"]
    with pytest.raises(IntegrityError, match="states its last day"), transaction.atomic():
        make_permit(lab, quarantine, permit_reference="ÚKZÚZ/NEW/1", expires_on=None)
    # The way out the check names: the end, the day after the last day the paper states.
    with audit_context(channel=Channel.COMMAND, actor=staff, request_id="cmd-394"):
        services.authorisation_end(
            authorisation=old,
            ended_on=date(2027, 1, 1),
            reason="Last day of validity stated by the permit, recorded after #394.",
        )
    assert listed() == []
