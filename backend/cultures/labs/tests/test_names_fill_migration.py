"""labs 0013 (#351) fills the names of existing VRAT access entries. On a database with rows the
fill must migrate and leave no row change audit_reconcile cannot explain (#365)."""

from collections.abc import Iterator

import pytest
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor

from cultures.audit.reconcile import reconcile
from cultures.audit.tests.test_reconcile import db_now
from cultures.labs.models import VratAccess
from cultures.labs.permissions import Role

from .conftest import give_vrat_access, make_lab, member_of

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE_FILL = [("labs", "0012_vrataccess_names")]


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()


@pytest.mark.usefixtures("back_to_the_leaf")
def test_the_name_fill_of_vrat_access_leaves_no_unexplained_row_change() -> None:
    lab = make_lab(name="Fill", code="FIL")
    person = member_of(lab, Role.TECHNICIAN, "filled", vrat_access=False)
    person.first_name, person.last_name = "Jana", "Plná"
    person.save(update_fields=["first_name", "last_name"])
    entry = give_vrat_access(lab, person)
    migrate(BEFORE_FILL)
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL session_replication_role = replica")
        cursor.execute("UPDATE labs_vrataccess SET person_name = '', granted_by_name = ''")
    since = db_now()
    migrate()

    assert VratAccess.objects.get(pk=entry.pk).person_name == "Jana Plná"
    assert [f for f in reconcile(since) if f.alarm] == []
