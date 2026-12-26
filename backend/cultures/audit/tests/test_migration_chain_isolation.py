"""audit 0062 (#443) adds the isolation check to both chain triggers, and its reverse gives back
0061's bodies exactly.

The check must come before the chain lock, so a refused write never waits for it. Rows written
on either side of the migration chain on one another.
"""

import re
from collections.abc import Iterator
from importlib import import_module

import pytest

from cultures.audit import chain
from cultures.users.models import User

from .test_migration_chain_order import FUNCTIONS, bodies, walked, write
from .test_migration_secret_marker import migrate

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("audit", "0061_chain_order_follows_the_lock")]
AT = [("audit", "0062_chain_refuses_snapshot_isolation")]  # later migrations change the bodies
ORDER = import_module("cultures.audit.migrations.0061_chain_order_follows_the_lock")
ISOLATION = import_module("cultures.audit.migrations.0062_chain_refuses_snapshot_isolation")


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()  # later tests need the current schema, whatever happened here


def written(sql: str) -> dict[str, str]:
    """The body of each chain function as the migration's SQL states it."""
    found = re.findall(r"FUNCTION (audit_chain_\w+)\(\).*?AS \$\$(.*?)\$\$", sql, re.DOTALL)
    return {str(name): str(body) for name, body in found}


@pytest.mark.usefixtures("back_to_the_leaf")
@pytest.mark.rule("R-AUDIT-02")
def test_the_isolation_check_comes_before_the_lock_and_goes_back_exactly() -> None:
    migrate(AT)
    new = bodies()
    assert sorted(new) == FUNCTIONS
    assert new == written(ISOLATION.FORWARD)
    for source in new.values():
        assert source.index("transaction_isolation") < source.index(chain.LOCK)
    user = User.objects.create_user("isolation")
    write(user, "after")
    after = walked()

    migrate(BEFORE)
    old = bodies()
    assert old == written(ORDER.FORWARD)
    assert not any("transaction_isolation" in source for source in old.values())
    assert walked() == after
    write(user, "before")
    before = walked()
    assert before == {name: count + 1 for name, count in after.items()}

    migrate(AT)
    assert bodies() == new
    write(user, "again")
    assert walked() == {name: count + 1 for name, count in before.items()}
