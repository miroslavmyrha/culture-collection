"""audit 0063 (#461) makes both chain triggers set the transaction id and the time of every row,
and its reverse gives back 0062's bodies exactly.

The values are set after the chain lock and before the hash that covers them. Rows written on
either side of the migration chain on one another.
"""

from collections.abc import Iterator
from importlib import import_module

import pytest
from django.db import transaction

from cultures.audit import chain
from cultures.audit.models import AuditEvent
from cultures.users.models import User

from .test_migration_chain_isolation import written
from .test_migration_chain_order import FUNCTIONS, bodies, walked, write
from .test_migration_secret_marker import migrate, query

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("audit", "0062_chain_refuses_snapshot_isolation")]
ISOLATION = import_module("cultures.audit.migrations.0062_chain_refuses_snapshot_isolation")
VALUES = import_module("cultures.audit.migrations.0063_audit_values_set_by_the_database")
PASSED_TXID = 1  # what INSERT_EVENT of test_migration_hash_chain passes


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()  # later tests need the current schema, whatever happened here


def written_together(user: User, label: str) -> None:
    """write() in one transaction: its event and its row change share the transaction id."""
    with transaction.atomic():
        write(user, label)


def last_event_is_of_its_transaction() -> bool:
    """The newest event carries the id of the transaction that wrote it, as the row change of
    that transaction does, not the txid its INSERT passed."""
    event = AuditEvent.objects.order_by("-pk")[0]
    (row,) = query("SELECT txid FROM audit_rowchange ORDER BY id DESC LIMIT 1")
    return bool(event.txid == row[0] and event.txid != PASSED_TXID)


@pytest.mark.usefixtures("back_to_the_leaf")
@pytest.mark.rule("R-AUDIT-02")
def test_the_values_are_set_after_the_lock_and_go_back_exactly() -> None:
    migrate(BEFORE)
    old = bodies()
    assert sorted(old) == FUNCTIONS
    assert old == written(ISOLATION.FORWARD)
    assert not any("NEW.txid :=" in source for source in old.values())
    user = User.objects.create_user("values")
    write(user, "before")
    before = walked()

    migrate()
    new = bodies()
    assert new == written(VALUES.FORWARD)
    for source in new.values():
        lock = source.index(chain.LOCK)
        assert lock < source.index("NEW.id :=") < source.index("NEW.txid :=")
        assert source.index("NEW.occurred_at := transaction_timestamp()") < source.index(
            "NEW.chain_hash :="
        )
    assert "NEW.stmt_at := statement_timestamp()" in new["audit_chain_rowchange"]
    assert "stmt_at" not in new["audit_chain_event"]
    assert walked() == before  # nothing rewritten, nothing lost
    written_together(user, "after")
    after = walked()
    assert after == {name: count + 1 for name, count in before.items()}
    assert last_event_is_of_its_transaction()

    migrate(BEFORE)
    assert bodies() == old
    assert walked() == after

    migrate()
    assert bodies() == new
    written_together(user, "again")
    assert walked() == {name: count + 1 for name, count in after.items()}
    assert last_event_is_of_its_transaction()
