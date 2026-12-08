"""lineage 0022 (#351) fills the names of existing register lines and destruction records. On a
database with rows the fill must migrate and leave no row change audit_reconcile cannot explain
(#365)."""

from collections.abc import Iterator

import pytest
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor

from cultures.audit.models import AuditEvent
from cultures.audit.reconcile import reconcile
from cultures.audit.tests.test_reconcile import db_now
from cultures.lineage.models import DestructionRecord, Passage, RegisterLine
from cultures.storage.tests.conftest import Tree
from cultures.strains.models import Strain
from cultures.users.models import User

from .support import MakeBatch
from .test_destructions import confirm_as, marked, record_as, restrict

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE_FILL = [("lineage", "0021_names_on_records")]


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()


@pytest.mark.usefixtures("back_to_the_leaf")
def test_the_name_fill_of_lines_and_records_leaves_no_unexplained_row_change(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    manager: User,
    tree: Tree,
) -> None:
    restrict(strain, curator, "cz_rat")
    done = confirm_as(
        manager, record_as(technician, marked(make_batch, passage0, technician, box=tree.box))
    )
    lines = RegisterLine.objects.filter(written_by__isnull=False).count()
    assert lines > 0
    migrate(BEFORE_FILL)
    # As #351 found them: no name on any record. Written past the triggers.
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL session_replication_role = replica")
        cursor.execute("UPDATE lineage_registerline SET written_by_name = '', signed_by_name = ''")
        cursor.execute(
            "UPDATE lineage_destructionrecord SET recorded_by_name = '', confirmed_by_name = ''"
        )
    since = db_now()
    migrate()

    record = DestructionRecord.objects.get(pk=done.pk)
    assert record.recorded_by_name == f"{technician.first_name} {technician.last_name}"
    assert record.confirmed_by_name == f"{manager.first_name} {manager.last_name}"
    assert all(
        line.written_by_name for line in RegisterLine.objects.filter(written_by__isnull=False)
    )
    kept = AuditEvent.objects.filter(event_type="record_names_kept", occurred_at__gte=since)
    assert kept.filter(subject_type="destruction_record").count() == 1
    assert kept.filter(subject_type="register_line").count() == lines
    books = kept.model.objects.filter(event_type="register_book_opened", occurred_at__gte=since)
    assert books.exists()
    assert [f for f in reconcile(since) if f.alarm] == []
