"""labs 0016 (#329): the open VRAT access entries of a lab with one workplace move to it, each
with its event, so audit_reconcile reads the change as the migration's; an entry of a lab with
several workplaces keeps none and counts nowhere."""

from collections.abc import Iterator

import pytest
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor

from cultures.audit.models import AuditEvent, Channel
from cultures.audit.reconcile import reconcile
from cultures.audit.tests.test_reconcile import db_now
from cultures.labs.models import VratAccess, Workplace
from cultures.labs.permissions import Role

from .conftest import give_vrat_access, make_lab, member_of

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [
    ("lineage", "0022_names_on_records_fill_and_guards"),
    ("labs", "0015_vrat_access_per_workplace_indexes"),
]


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()  # later tests need the current schema, whatever happened here


@pytest.mark.rule("R-ACCESS-06")
@pytest.mark.usefixtures("back_to_the_leaf")
def test_an_entry_moves_to_the_one_workplace_of_its_lab_with_its_event() -> None:
    one = make_lab(name="One place", code="ONE")
    two = make_lab(name="Two places", code="TWO")
    Workplace.objects.create(lab=two, name="Second", location="Building B")
    single = give_vrat_access(one, member_of(one, Role.TECHNICIAN, "single", vrat_access=False))
    several = give_vrat_access(two, member_of(two, Role.TECHNICIAN, "several", vrat_access=False))
    migrate(BEFORE)
    # As #329 found them: no entry had a workplace. Written past the triggers.
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL session_replication_role = replica")
        cursor.execute("UPDATE labs_vrataccess SET workplace_id = NULL")
    since = db_now()
    migrate()

    moved = VratAccess.objects.get(pk=single.pk)
    assert moved.workplace == Workplace.objects.get(lab=one)
    assert VratAccess.objects.get(pk=several.pk).workplace is None
    events = AuditEvent.objects.filter(event_type="vrat_access_placed")
    assert [(e.subject_id, e.lab_id, e.channel, e.actor_label) for e in events] == [
        (moved.public_id, one.pk, Channel.MIGRATION, "migration:labs_0016_vrat_access_workplace")
    ]
    assert events.get().changes["workplace"] == [None, str(moved.workplace.public_id)]
    assert [(f.kind, f.alarm, f.table_label) for f in reconcile(since)] == [
        ("known", False, "labs.vrataccess")
    ]
