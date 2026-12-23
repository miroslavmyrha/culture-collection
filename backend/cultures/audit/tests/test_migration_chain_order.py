"""audit 0061 (#436) goes back and forth over chains written before it, and they stay intact.

0061 changes only where the chain triggers take a row's id. Rows written before it are not
rewritten, so a chain built under 0034's triggers must walk clean under 0061's, rows written
after it must chain onto them, and the reverse must give back 0034's bodies exactly.
"""

from collections.abc import Iterator

import pytest

from cultures.audit import chain
from cultures.users.models import User

from .test_migration_hash_chain import INSERT_EVENT
from .test_migration_secret_marker import migrate, query

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("audit", "0060_validate_reason_required_quarantine_end")]
FUNCTIONS = ["audit_chain_event", "audit_chain_rowchange"]


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()  # later tests need the current schema, whatever happened here


def bodies() -> dict[str, str]:
    found = query("SELECT proname, prosrc FROM pg_proc WHERE proname = ANY(%s)", [FUNCTIONS])
    return {str(name): str(source) for name, source in found}


def write(user: User, label: str) -> None:
    """One event and one row change, both outside the app."""
    query(INSERT_EVENT, [f"migration:{label}"])
    query("UPDATE users_user SET last_name = %s WHERE id = %s", [label, user.pk])


def walked() -> dict[str, int]:
    """The row count of each chain, after asserting that it walks clean."""
    counts = {}
    for table in (chain.EVENT, chain.ROW_CHANGE):
        found = chain.walk(table)
        assert found.first_break is None, (table.name, found.first_break)
        counts[table.name] = found.rows
    return counts


@pytest.mark.usefixtures("back_to_the_leaf")
@pytest.mark.rule("R-AUDIT-02")
def test_chains_written_before_the_order_migration_walk_clean_both_ways() -> None:
    migrate(BEFORE)
    old = bodies()
    assert sorted(old) == FUNCTIONS
    assert not any("nextval" in source for source in old.values())
    user = User.objects.create_user("ordering")
    write(user, "before")
    before = walked()
    assert min(before.values()) >= 1

    migrate()
    new = bodies()
    assert all("nextval" in source for source in new.values())
    assert walked() == before  # nothing rewritten, nothing lost
    write(user, "after")
    after = walked()
    assert after == {name: count + 1 for name, count in before.items()}

    migrate(BEFORE)
    assert bodies() == old
    assert walked() == after

    migrate()
    assert bodies() == new
    write(user, "again")
    assert walked() == {name: count + 1 for name, count in after.items()}
