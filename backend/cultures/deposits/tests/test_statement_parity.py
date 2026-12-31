"""What the depositor states at the receipt is decided twice (ADR 0010, #455): by
deposits.services.deposit_receive and by the guard of deposits 0008. Every case each side tells
apart is asked of both, as the runtime role: whether anybody was asked, every kind against an
entry of every list, and every standing of a permit against what it names and whose it is. A
change to one side alone fails here."""

from datetime import timedelta
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.db.backends.utils import CursorWrapper

from cultures.audit.context import AuditContext
from cultures.audit.tests.conftest import TEST_ROLES
from cultures.biosafety.models import (
    AuthorisationKind,
    LabAuthorisation,
    ListCode,
    RegulatoryListEntry,
    RestrictionKind,
)
from cultures.biosafety.policy import permit_today
from cultures.core.exceptions import DomainError
from cultures.deposits.models import Condition, Deposit, Depositor, DepositStatus
from cultures.labs.access import Access
from cultures.labs.models import Lab
from cultures.strains.services import RestrictionInput
from cultures.strains.tests.test_list_entry_parity import (
    SAMPLES,
    replace_reading,
    sample_entry,
    sample_entry_coded,
)

from .support import make_permit
from .test_services import receive

pytestmark = pytest.mark.django_db

GUARD = (
    "records whether the depositor states",
    "states an entry of the current reading of its own list",
    "covers what the depositor states",
)
COLUMN = {
    AuthorisationKind.CZ_VRAT: "stated_vrat",
    AuthorisationKind.QUARANTINE_PEST: "stated_quarantine_pest",
}
# The agent a deposit states, and another of the same list.
AGENT = {AuthorisationKind.CZ_VRAT: "annex-1 I.II 2", AuthorisationKind.QUARANTINE_PEST: "B.2.2"}
ANOTHER = {
    AuthorisationKind.CZ_VRAT: "annex-1 I.II 20",
    AuthorisationKind.QUARANTINE_PEST: "A.1.1",
}
LIST = {
    AuthorisationKind.CZ_VRAT: ListCode.CZ_474_2002,
    AuthorisationKind.QUARANTINE_PEST: ListCode.EU_2019_2072_ANNEX_II,
}
REFUSED = "refused"


class Kept(Exception):
    """Rolls back a savepoint whose write was accepted."""


def by_the_guard(error: IntegrityError) -> bool:
    """Any other refusal of the table is a broken test, not an answer."""
    assert any(one in str(error) for one in GUARD), error
    return True


def table_refuses(depositor: Depositor, **fields: Any) -> bool:
    values: dict[str, Any] = {"restrictions_stated": True, "sent_from": "CZ", **fields}
    try:
        with transaction.atomic():
            Deposit.objects.create(
                lab_id=depositor.lab_id,
                depositor=depositor,
                status=DepositStatus.RECEIVED,
                received_on=permit_today(),
                condition=Condition.INTACT,
                name_as_received="Testella exempli D1",
                **values,
            )
            raise Kept
    except Kept:
        return False
    except IntegrityError as error:
        return by_the_guard(error)


def service_writes(access: Access, lab: Lab, depositor: Depositor, **changes: Any) -> object:
    """The entry the service gives the receipt, None for none, or REFUSED. A row the service hands
    to the table and the guard refuses is one the service takes."""
    try:
        with transaction.atomic():
            made = receive(access, lab, depositor, **changes)
            answer = made.stated_vrat_id or made.stated_quarantine_pest_id
            raise Kept
    except Kept:
        return answer
    except DomainError:
        return REFUSED
    except IntegrityError as error:
        by_the_guard(error)
        return "taken"


def both_refuse(
    access: Access, depositor: Depositor, kind: AuthorisationKind, entry: RegulatoryListEntry
) -> tuple[bool, bool]:
    """Whether the service and whether the table refuse a deposit that states this entry."""
    stated = RestrictionInput(RestrictionKind(kind), entry.code)
    wrote = service_writes(access, depositor.lab, depositor, stated_restrictions=[stated])
    return wrote not in (entry.pk, "taken"), table_refuses(depositor, **{COLUMN[kind]: entry})


@pytest.mark.rule("R-PERMIT-08")
@pytest.mark.parametrize("catalogue", [False, True], ids=["a parcel", "a catalogue row"])
@pytest.mark.parametrize("asked", [True, False], ids=["asked", "not asked"])
def test_the_table_wants_a_statement_exactly_when_the_service_does(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    depositor: Depositor,
    runtime_role: CursorWrapper,
    asked: bool,
    catalogue: bool,
) -> None:
    """A row of the former catalogue names no country, and that is how the table knows it."""
    country = "" if catalogue else "CZ"
    wrote = service_writes(
        curator_access,
        depositor.lab,
        depositor,
        sent_from=country,
        from_former_catalogue=catalogue,
        stated_restrictions=() if asked else None,
    )
    table = table_refuses(depositor, restrictions_stated=asked, sent_from=country)
    assert (wrote == REFUSED) is table is (not asked and not catalogue)


@pytest.mark.rule("R-PERMIT-08")
@pytest.mark.parametrize("kind", AuthorisationKind)
def test_the_table_takes_an_entry_of_every_list_exactly_when_the_service_does(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    depositor: Depositor,
    every_permit: None,
    runtime_role: CursorWrapper,
    kind: AuthorisationKind,
) -> None:
    answers = {
        sample: both_refuse(curator_access, depositor, kind, sample_entry(sample))
        for sample in SAMPLES
    }
    assert {sample for sample, (service, _) in answers.items() if not service} == {
        sample for sample in SAMPLES if sample[1] == kind
    }
    assert {s: table for s, (_, table) in answers.items()} == {
        s: service for s, (service, _) in answers.items()
    }


@pytest.fixture
def every_permit(as_curator: AuditContext, lab: Lab) -> None:
    """Permits of the lab that cover every entry of both lists."""
    for kind in AuthorisationKind:
        make_permit(lab, kind)


# Every standing a permit can have today: the days from today of its start, its last day and its
# end, and whether it is valid.
STANDINGS: dict[str, tuple[int, int, int | None, bool]] = {
    "in force": (-30, 30, None, True),
    "from today": (0, 30, None, True),
    "from tomorrow": (1, 30, None, False),
    "to today": (-30, 0, None, True),
    "to yesterday": (-30, -1, None, False),
    "ends tomorrow": (-30, 30, 1, True),
    "ended today": (-30, 30, 0, False),
    "ended yesterday": (-30, 30, -1, False),
}


def standing_permit(
    lab: Lab, kind: AuthorisationKind, standing: str, covers: list[str]
) -> LabAuthorisation:
    start, last, end, _ = STANDINGS[standing]
    today = permit_today()
    ended = {} if end is None else {"ended_on": today + timedelta(days=end), "end_reason": "Over."}
    return make_permit(
        lab,
        kind,
        covers=covers,
        permit_reference=f"{standing} {covers}",
        valid_from=today + timedelta(days=start),
        expires_on=today + timedelta(days=last),
        **ended,
    )


def with_permit(
    access: Access,
    depositor: Depositor,
    kind: AuthorisationKind,
    standing: str,
    *,
    holder: Lab,
    covers: list[str],
) -> tuple[bool, bool]:
    """What both sides answer while only this permit exists."""
    entry = sample_entry_coded(AGENT[kind], LIST[kind])
    try:
        with transaction.atomic():
            standing_permit(holder, kind, standing, covers)
            answer = both_refuse(access, depositor, kind, entry)
            raise Kept
    except Kept:
        return answer


@pytest.mark.rule("R-PERMIT-01", "R-PERMIT-02", "R-PERMIT-05", "R-PERMIT-08")
@pytest.mark.parametrize("standing", STANDINGS)
@pytest.mark.parametrize("kind", AuthorisationKind)
def test_the_table_reads_a_permit_exactly_as_the_service_does(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    other_lab: Lab,
    depositor: Depositor,
    runtime_role: CursorWrapper,
    kind: AuthorisationKind,
    standing: str,
) -> None:
    """The permit names the agent, another or none, and is the lab's or another lab's."""
    named: dict[str, list[str]] = {
        "the agent": [AGENT[kind]],
        "another": [ANOTHER[kind]],
        "none": [],
    }
    answers = {
        (whose, what): with_permit(
            curator_access, depositor, kind, standing, holder=holder, covers=covers
        )
        for whose, holder in (("own", lab), ("another lab's", other_lab))
        for what, covers in named.items()
    }
    taken = {case for case, refused in answers.items() if refused == (False, False)}
    assert taken == ({("own", "the agent")} if STANDINGS[standing][3] else set())
    assert {case for case, (service, table) in answers.items() if service != table} == set()


@pytest.mark.rule("R-PERMIT-08")
@pytest.mark.parametrize("kind", AuthorisationKind)
def test_a_valid_permit_of_another_agent_does_not_carry_an_ended_one_that_names_it(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    depositor: Depositor,
    runtime_role: CursorWrapper,
    kind: AuthorisationKind,
) -> None:
    entry = sample_entry_coded(AGENT[kind], LIST[kind])
    standing_permit(lab, kind, "ended today", [AGENT[kind]])
    standing_permit(lab, kind, "in force", [ANOTHER[kind]])
    assert both_refuse(curator_access, depositor, kind, entry) == (True, True)
    standing_permit(lab, kind, "from today", [AGENT[kind]])
    assert both_refuse(curator_access, depositor, kind, entry) == (False, False)


@pytest.fixture
def replaced(as_curator: AuditContext, lab: Lab, kind: AuthorisationKind) -> RegulatoryListEntry:
    """The entry a permit was recorded with, in a reading of the list a newer one has replaced."""
    old = sample_entry_coded(AGENT[kind], LIST[kind])
    make_permit(lab, kind, covers=[AGENT[kind]])
    replace_reading(old)
    return old


@pytest.mark.rule("R-PERMIT-08")
@pytest.mark.parametrize("kind", AuthorisationKind)
def test_a_permit_of_an_older_reading_covers_the_entry_of_the_current_one_on_both_sides(
    *,
    curator_access: Access,
    depositor: Depositor,
    replaced: RegulatoryListEntry,
    runtime_role: CursorWrapper,
    kind: AuthorisationKind,
) -> None:
    new = sample_entry_coded(AGENT[kind], LIST[kind])
    assert new.pk != replaced.pk
    assert both_refuse(curator_access, depositor, kind, new) == (False, False)
    assert both_refuse(curator_access, depositor, kind, replaced) == (True, True)


@pytest.mark.rule("R-PERMIT-08")
def test_the_runtime_role_asks_the_guard_and_never_changes_a_statement(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    depositor: Depositor,
    every_permit: None,
    runtime_role: CursorWrapper,
) -> None:
    runtime_role.execute("SELECT current_user")
    assert runtime_role.fetchone() == (TEST_ROLES.runtime,)
    vrat = RestrictionInput(RestrictionKind.CZ_VRAT, AGENT[AuthorisationKind.CZ_VRAT])
    made = receive(curator_access, lab, depositor, stated_restrictions=[vrat])
    with (
        pytest.raises(IntegrityError, match="the receipt of a deposit never changes"),
        transaction.atomic(),
    ):
        Deposit.objects.filter(pk=made.pk).update(stated_vrat=None)
