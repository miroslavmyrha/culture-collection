"""biosafety 0018 and 0019 (#401) go back with the ADR list loaded, and forward again."""

from collections.abc import Iterator

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from cultures.biosafety import lists
from cultures.biosafety.models import CATEGORY_A_LIST, CategoryAEntry, RegulatoryList

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("biosafety", "0017_quarantine_permit_expiry_guard")]
GUARDS = "SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'biosafety_regulatorylist%%_guard'"


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


def count(statement: str, *params: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute(statement, params)
        row = cursor.fetchone()
    assert row is not None
    return int(row[0])


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()  # later tests need the current schema, whatever happened here


@pytest.mark.usefixtures("back_to_the_leaf")
def test_the_migration_goes_back_with_the_list_loaded_and_loads_it_again() -> None:
    lists.load(record=False)  # an earlier transactional test may have flushed the rows
    others = RegulatoryList.objects.exclude(code=CATEGORY_A_LIST).count()
    assert CategoryAEntry.objects.count() == 61

    migrate(BEFORE)
    rows = "SELECT count(*) FROM biosafety_regulatorylist WHERE code "
    assert count(rows + "= %s", CATEGORY_A_LIST) == 0
    assert count(rows + "<> %s", CATEGORY_A_LIST) == others
    assert count(GUARDS + " AND tgenabled = %s", "O") == 2  # the guards are back on

    migrate()
    assert CategoryAEntry.objects.count() == 61
