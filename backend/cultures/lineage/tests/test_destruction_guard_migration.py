"""lineage 0030 (#420): records the old guards took, a VRAT witness off the list of the vial's
workplace and a quarantine pest under an earlier permit than the one of the day, keep their rows,
the queries of ADR 0010 list them, and the same writes are refused from then on. Going back
restores the guards of lineage 0014 and 0023 (with the hook of 0026)."""

import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.db import IntegrityError, InternalError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from cultures.audit.context import audit_context
from cultures.audit.models import Channel
from cultures.biosafety.models import AuthorisationKind, DestructionMethod, LabAuthorisation
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import give_vrat_access, member_of
from cultures.lineage.models import DestructionRecord, DestructionVial, Passage, Vial
from cultures.storage.tests.conftest import MakeUnit, Tree
from cultures.strains import services as strains
from cultures.strains.models import Strain
from cultures.strains.tests.conftest import VRAT, make_permit
from cultures.users.models import User

from .support import MakeBatch, mark_to_destroy, vials_of
from .test_destruction_guard_parity import _boxes
from .test_destruction_guards import raw_record

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("lineage", "0029_rat_escape_guard")]
ADR = Path(settings.BASE_DIR).parent / "docs/decisions/0010-rules-written-twice.md"
GUARDS = ("lineage_destructionrecord_guard", "lineage_destructionvial_guard")
HELPERS = ("lineage_vial_workplace", "lineage_permit_of_the_day")
DAY = date(2019, 6, 1)
DB_ERRORS = (IntegrityError, InternalError)


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


def found(helper: str) -> list[tuple[Any, ...]]:
    """The rows of the ADR's query that calls `helper`, as the ADR prints it."""
    blocks = re.findall(r"```sql\n(.*?)```", ADR.read_text(encoding="utf-8"), re.DOTALL)
    (query,) = [block for block in blocks if helper in block]
    with connection.cursor() as cursor:
        cursor.execute(query)
        return list(cursor.fetchall())


def bodies() -> dict[str, str]:
    """The source of the two guards and of the helpers that exist."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT proname, prosrc FROM pg_proc WHERE proname = ANY (%s)",
            [[*GUARDS, *HELPERS]],
        )
        return {name: str(body) for name, body in cursor.fetchall()}


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()  # later tests need the current schema, whatever happened here


def _vrat_off_the_list(
    lab: Lab, strain: Strain, vial: Vial, technician: User, witness: User
) -> DestructionRecord:
    """A VRAT record whose witness is on the main workplace's list only, of a vial in the
    second workplace, written past the service and committed."""
    with transaction.atomic():
        made = raw_record(strain, technician, witness=witness, completed_at=None)
        DestructionVial.objects.create(lab_id=lab.pk, record=made, vial=vial)
    return made


def _pest_under_an_earlier_permit(
    lab: Lab, strain: Strain, vial: Vial, technician: User, permit: LabAuthorisation
) -> DestructionRecord:
    with transaction.atomic():
        made = raw_record(
            strain,
            technician,
            destroyed_on=DAY,
            method=DestructionMethod.AUTOCLAVE,
            authorisation=permit,
            completed_at=None,
        )
        DestructionVial.objects.create(lab_id=lab.pk, record=made, vial=vial)
    return made


@pytest.mark.rule("R-END-07", "R-END-09")
@pytest.mark.usefixtures("back_to_the_leaf")
def test_older_records_stay_listed_and_the_same_writes_are_refused(
    *,
    lab: Lab,
    strain: Strain,
    quarantine_pest: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    make_unit: MakeUnit,
    tree: Tree,
    curator: User,
    technician: User,
) -> None:
    boxes = _boxes(lab, curator, make_unit, tree)
    in_second = mark_to_destroy(
        technician, vials_of(make_batch(passage0, vial_count=2, box=boxes["second"]))
    )
    make_permit(lab, AuthorisationKind.CZ_VRAT)
    with audit_context(channel=Channel.API, actor=curator, request_id="req-restrict"):
        strains.strain_restriction_add(
            access=access_for(curator), strain=strain, restriction=VRAT, reason="listed"
        )
    witness = member_of(lab, Role.TECHNICIAN, "main-only", vrat_access=False)
    give_vrat_access(lab, witness)
    pest_vials = mark_to_destroy(
        technician,
        vials_of(make_batch(Passage.objects.get(strain=quarantine_pest, number=0), vial_count=2)),
    )
    earlier = make_permit(
        lab,
        AuthorisationKind.QUARANTINE_PEST,
        permit_reference="earlier",
        valid_from=date(2018, 1, 1),
        expires_on=date(2019, 1, 1),
    )
    make_permit(
        lab,
        AuthorisationKind.QUARANTINE_PEST,
        permit_reference="of the day",
        valid_from=date(2019, 1, 2),
        expires_on=date(2019, 12, 31),
        destruction_method=DestructionMethod.CHEMICAL,
    )

    now = bodies()
    assert set(now) == {*GUARDS, *HELPERS}
    migrate(BEFORE)
    before = bodies()
    assert set(before) == set(GUARDS)
    assert all(before[guard] != now[guard] for guard in GUARDS)
    vrat = _vrat_off_the_list(lab, strain, in_second[0], technician, witness)
    pest = _pest_under_an_earlier_permit(lab, quarantine_pest, pest_vials[0], technician, earlier)
    migrate()
    assert bodies() == now

    assert found("lineage_vial_workplace") == [(vrat.public_id, vrat.destroyed_on)]
    assert found("lineage_permit_of_the_day") == [(pest.public_id, DAY, "earlier")]
    with pytest.raises(DB_ERRORS, match="list of the vial's workplace"):
        _vrat_off_the_list(lab, strain, in_second[1], technician, witness)
    with pytest.raises(DB_ERRORS, match="permit in force that day"):
        _pest_under_an_earlier_permit(lab, quarantine_pest, pest_vials[1], technician, earlier)

    migrate(BEFORE)
    assert bodies() == before
    migrate()
    assert bodies() == now
