"""deposits 0007 and 0008 (#455): a deposit received before them keeps its row, goes on through
its check, and the query of the addendum to ADR 0009 lists it while it is undecided. Going back
drops the guard, and forward again restores it."""

import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from cultures.deposits import services
from cultures.deposits.models import Deposit, Depositor
from cultures.labs.access import access_for
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .support import MakeDeposit, as_actor, facts

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("deposits", "0006_deposit_sent_from")]
ADDENDUM = (
    Path(settings.BASE_DIR).parent
    / "docs/decisions/0009/2026-12-31-455-the-permit-is-asked-at-the-receipt.md"
)
FUNCTIONS = ("deposits_deposit_statement", "deposits_permit_covers")


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


def listed() -> list[Any]:
    """The public ids of the query as the addendum prints it."""
    (query,) = re.findall(r"```sql\n(.*?)```", ADDENDUM.read_text(encoding="utf-8"), re.DOTALL)
    with connection.cursor() as cursor:
        cursor.execute(query)
        return [row[0] for row in cursor.fetchall()]


def functions() -> list[tuple[str, str]]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT proname, prosrc FROM pg_proc WHERE proname = ANY(%s) ORDER BY proname",
            [list(FUNCTIONS)],
        )
        return list(cursor.fetchall())


def raw_receipt(depositor: Depositor) -> None:
    """A receipt as the release before #455 writes it: it names no statement."""
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO deposits_deposit (public_id, created_at, updated_at, lab_id,"
            " depositor_id, status, received_on, condition, condition_note, name_as_received,"
            " rejection_reason, sent_from) VALUES (gen_random_uuid(), now(), now(), %s, %s,"
            " 'received', %s, 'intact', '', 'Testella exempli D0', '', 'CZ')",
            [depositor.lab_id, depositor.pk, date(2026, 10, 1)],
        )


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()  # later tests need the current schema, whatever happened here


@pytest.mark.rule("R-PERMIT-08")
@pytest.mark.usefixtures("back_to_the_leaf")
def test_an_older_deposit_is_listed_until_its_decision_and_never_rewritten(
    depositor: Depositor, curator: User, make_deposit: MakeDeposit, exempli: Taxon
) -> None:
    now = functions()
    assert [name for name, _ in now] == list(FUNCTIONS)
    migrate(BEFORE)
    assert functions() == []
    raw_receipt(depositor)
    migrate()
    assert functions() == now

    old = Deposit.objects.get()
    assert (old.restrictions_stated, old.stated_vrat, old.stated_quarantine_pest) == (
        False,
        None,
        None,
    )
    make_deposit(name_as_received="Testella exempli D1")
    assert listed() == [old.public_id]
    with (
        pytest.raises(IntegrityError, match="records whether the depositor states"),
        transaction.atomic(),
    ):
        raw_receipt(depositor)
    access = access_for(curator)
    with as_actor(curator):
        old = services.deposit_start_check(access=access, deposit=old)
        assert listed() == [old.public_id]
        services.deposit_accept(access=access, deposit=old, facts=facts(exempli))
    assert listed() == []

    migrate(BEFORE)
    assert functions() == []
    migrate()
    assert functions() == now
