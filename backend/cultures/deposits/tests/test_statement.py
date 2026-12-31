"""What the depositor states at the receipt (#455): a VRAT or a quarantine pest by its entry, one
of each or neither, and the lab's permit covers it before the deposit is received. The twin in
the database is asked in test_statement_parity.py."""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import pytest

from cultures.audit.context import AuditContext
from cultures.audit.models import AuditEvent
from cultures.biosafety.models import AuthorisationKind, RestrictionKind
from cultures.biosafety.policy import (
    AgentEntryRequired,
    AgentNotCovered,
    AuthorisationRequired,
    permit_today,
)
from cultures.core.exceptions import DomainError
from cultures.core.testing import assert_problem, logged_in
from cultures.deposits import services
from cultures.deposits.models import Deposit, Depositor
from cultures.labs.access import Access
from cultures.labs.models import Lab
from cultures.strains.models import Strain
from cultures.strains.services import EntryOfAnotherKind, InvalidStrain, RestrictionInput
from cultures.strains.tests.test_api import field_code
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .support import DEPOSITS_URL, QUARANTINE, VRAT, MakeDeposit, as_actor, facts, make_permit
from .test_api import post, receipt
from .test_catalogue import apply, csv_of, row
from .test_services import receive, refused

pytestmark = pytest.mark.django_db

KINDS = [(AuthorisationKind.CZ_VRAT, VRAT), (AuthorisationKind.QUARANTINE_PEST, QUARANTINE)]
OTHER_ENTRY = {
    AuthorisationKind.CZ_VRAT: "annex-1 I.II 20",
    AuthorisationKind.QUARANTINE_PEST: "A.1.1",
}


def stated(deposit: Deposit) -> tuple[bool, str | None, str | None]:
    """Whether the receipt records a statement, and the code of each stated entry."""
    deposit.refresh_from_db()
    vrat, pest = deposit.stated_vrat, deposit.stated_quarantine_pest
    return (
        deposit.restrictions_stated,
        None if vrat is None else vrat.code,
        None if pest is None else pest.code,
    )


def as_body(*restrictions: RestrictionInput) -> list[dict[str, str]]:
    return [{"kind": r.kind, "reference": r.reference} for r in restrictions]


# The service.


@pytest.mark.rule("R-PERMIT-08")
@pytest.mark.parametrize(
    ("restrictions", "expected"),
    [
        ((VRAT,), (True, "annex-1 I.II 2", None)),
        ((QUARANTINE,), (True, None, "B.2.2")),
        ((QUARANTINE, VRAT), (True, "annex-1 I.II 2", "B.2.2")),
        ((), (True, None, None)),
    ],
    ids=["a VRAT", "a quarantine pest", "both", "neither"],
)
def test_a_receipt_keeps_what_the_depositor_states_and_its_event_says_it(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    depositor: Depositor,
    restrictions: Sequence[RestrictionInput],
    expected: tuple[bool, str | None, str | None],
) -> None:
    make_permit(lab, AuthorisationKind.CZ_VRAT, covers=["annex-1 I.II 2"])
    make_permit(lab, AuthorisationKind.QUARANTINE_PEST, covers=["B.2.2"])
    deposit = receive(curator_access, lab, depositor, stated_restrictions=restrictions)
    assert stated(deposit) == expected
    event = AuditEvent.objects.get(event_type="deposit_received")
    assert event.changes["stated_restrictions"] == [None, as_body(*restrictions)]


@pytest.mark.rule("R-PERMIT-01", "R-PERMIT-02")
@pytest.mark.parametrize(("kind", "restriction"), KINDS, ids=[k.value for k, _ in KINDS])
def test_a_receipt_is_refused_while_the_lab_holds_no_permit_of_the_kind(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    other_lab: Lab,
    depositor: Depositor,
    kind: AuthorisationKind,
    restriction: RestrictionInput,
) -> None:
    make_permit(other_lab, kind)
    (neighbour,) = [k for k, _ in KINDS if k != kind]
    make_permit(lab, neighbour)
    refused(
        AuthorisationRequired,
        "lab_authorisation_required",
        lambda: receive(curator_access, lab, depositor, stated_restrictions=[restriction]),
        "stated_restrictions.0.kind",
    )


@pytest.mark.rule("R-PERMIT-08")
@pytest.mark.parametrize(("kind", "restriction"), KINDS, ids=[k.value for k, _ in KINDS])
def test_a_receipt_is_refused_for_an_agent_the_labs_permit_does_not_cover(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    depositor: Depositor,
    kind: AuthorisationKind,
    restriction: RestrictionInput,
) -> None:
    make_permit(lab, kind, covers=[OTHER_ENTRY[kind]])
    covered = RestrictionInput(RestrictionKind(kind), OTHER_ENTRY[kind])
    receive(curator_access, lab, depositor, stated_restrictions=[covered])
    refused(
        AgentNotCovered,
        "agent_not_covered",
        lambda: receive(curator_access, lab, depositor, stated_restrictions=[restriction]),
        "stated_restrictions.0.reference",
    )


@pytest.mark.rule("R-PERMIT-08")
@pytest.mark.parametrize(
    ("restrictions", "error", "code", "attr"),
    [
        (None, services.InvalidDeposit, "invalid", "stated_restrictions"),
        (
            [RestrictionInput(RestrictionKind.CZ_VRAT, " ")],
            InvalidStrain,
            "invalid",
            "stated_restrictions.0.reference",
        ),
        (
            [RestrictionInput(RestrictionKind.CZ_VRAT, "Annex 1, item 3")],
            AgentEntryRequired,
            "agent_entry_required",
            "stated_restrictions.0.reference",
        ),
        (
            [QUARANTINE, RestrictionInput(RestrictionKind.CZ_VRAT, "annex-2 I.II 3")],
            EntryOfAnotherKind,
            "entry_of_another_kind",
            "stated_restrictions.1.reference",
        ),
        (
            [VRAT, RestrictionInput(RestrictionKind.CZ_VRAT, "annex-1 I.II 20")],
            services.InvalidDeposit,
            "invalid",
            "stated_restrictions.1.kind",
        ),
        (
            [RestrictionInput(RestrictionKind.CZ_RAT, "annex-2 I.II 3")],
            services.InvalidDeposit,
            "invalid",
            "stated_restrictions.0.kind",
        ),
    ],
    ids=["not asked", "no entry", "words", "a RAT's entry", "two of a kind", "a RAT"],
)
def test_a_statement_that_names_no_entry_of_its_own_list_is_refused_on_its_field(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    depositor: Depositor,
    restrictions: Sequence[RestrictionInput] | None,
    error: type[DomainError],
    code: str,
    attr: str,
) -> None:
    for kind in AuthorisationKind:
        make_permit(lab, kind)
    refused(
        error,
        code,
        lambda: receive(curator_access, lab, depositor, stated_restrictions=restrictions),
        attr,
    )


def ended_today(lab: Lab) -> None:
    lab.authorisations.update(ended_on=permit_today(), end_reason="Given up.")


@pytest.mark.rule("R-PERMIT-08")
def test_a_permit_that_ended_after_the_receipt_stops_the_acceptance(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    make_deposit: MakeDeposit,
    exempli: Taxon,
) -> None:
    make_permit(lab, AuthorisationKind.CZ_VRAT)
    deposit = make_deposit("checking", stated_restrictions=[VRAT])
    ended_today(lab)
    refused(
        AuthorisationRequired,
        "lab_authorisation_required",
        lambda: services.deposit_accept(
            access=curator_access, deposit=deposit, facts=facts(exempli, restrictions=[VRAT])
        ),
        "restrictions.0.kind",
    )
    deposit.refresh_from_db()
    assert deposit.status == "checking"


@pytest.mark.rule("R-PERMIT-08")
@pytest.mark.parametrize(
    ("said", "found"),
    [((VRAT,), ()), ((), (VRAT,)), ((VRAT,), (QUARANTINE,))],
    ids=["a VRAT that is none", "a VRAT nobody stated", "another list"],
)
def test_the_strain_takes_what_the_check_found_and_the_receipt_keeps_what_was_stated(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    make_deposit: MakeDeposit,
    exempli: Taxon,
    said: Sequence[RestrictionInput],
    found: Sequence[RestrictionInput],
) -> None:
    for kind in AuthorisationKind:
        make_permit(lab, kind)
    deposit = make_deposit("checking", stated_restrictions=said)
    before = stated(deposit)
    services.deposit_accept(
        access=curator_access, deposit=deposit, facts=facts(exempli, restrictions=found)
    )
    assert stated(deposit) == before == (True, "annex-1 I.II 2" if said else None, None)
    strain = Strain.objects.get(deposit=deposit)
    assert list(strain.restrictions.values_list("kind", "reference")) == [
        (r.kind, r.reference) for r in found
    ]


# The API.


@pytest.mark.rule("R-PERMIT-08")
def test_the_api_receives_a_stated_agent_and_answers_with_its_name(
    curator: User, lab: Lab, depositor: Depositor
) -> None:
    make_permit(lab, AuthorisationKind.QUARANTINE_PEST, covers=["B.2.2"])
    created = post(
        curator, DEPOSITS_URL, receipt(depositor, stated_restrictions=as_body(QUARANTINE))
    )
    assert created.status_code == 201, created.content
    entry = Deposit.objects.get().stated_quarantine_pest
    assert entry is not None
    assert created.json()["stated_restrictions"] == [
        {"kind": "quarantine_pest", "reference": "B.2.2", "name": entry.name}
    ]


@pytest.mark.rule("R-PERMIT-08")
@pytest.mark.parametrize(
    ("permit_for", "statement", "status", "code", "attr"),
    [
        ([], as_body(VRAT), 422, "lab_authorisation_required", "stated_restrictions.0.kind"),
        (
            ["annex-1 I.II 20"],
            as_body(VRAT),
            422,
            "agent_not_covered",
            "stated_restrictions.0.reference",
        ),
        (
            ["annex-1 I.II 2"],
            [{"kind": "cz_vrat", "reference": "words"}],
            422,
            "agent_entry_required",
            "stated_restrictions.0.reference",
        ),
        (
            ["annex-1 I.II 2"],
            [{"kind": "cz_rat", "reference": "annex-2 I.II 3"}],
            400,
            "invalid_choice",
            "stated_restrictions.0.kind",
        ),
        (
            ["annex-1 I.II 2"],
            [{"kind": "cz_vrat", "reference": ""}],
            400,
            "blank",
            "stated_restrictions.0.reference",
        ),
        (["annex-1 I.II 2"], None, 400, "null", "stated_restrictions"),
    ],
    ids=["no permit", "not covered", "words", "a RAT", "no entry", "null"],
)
def test_the_api_refuses_a_statement_with_the_code_on_its_field(
    *,
    curator: User,
    lab: Lab,
    depositor: Depositor,
    permit_for: list[str],
    statement: list[dict[str, str]] | None,
    status: int,
    code: str,
    attr: str,
) -> None:
    if permit_for:
        make_permit(lab, AuthorisationKind.CZ_VRAT, covers=permit_for)
    response = post(curator, DEPOSITS_URL, receipt(depositor, stated_restrictions=statement))
    top = code if status == 422 else "invalid"
    body = assert_problem(response, status, top, attr=attr)
    assert field_code(body, attr) == code
    assert not Deposit.objects.exists()


def test_the_api_asks_for_the_statement_when_it_is_missing(
    curator: User, depositor: Depositor
) -> None:
    body = receipt(depositor)
    del body["stated_restrictions"]
    problem = assert_problem(
        post(curator, DEPOSITS_URL, body), 400, "invalid", attr="stated_restrictions"
    )
    assert field_code(problem, "stated_restrictions") == "required"
    assert not Deposit.objects.exists()


def test_a_row_of_the_former_catalogue_reads_as_not_asked(
    manager: User, lab: Lab, depositor: Depositor, exempli: Taxon
) -> None:
    """Also for a VRAT: the acceptance asks its permit, and nobody says the depositor stated it."""
    make_permit(lab, AuthorisationKind.CZ_VRAT, covers=["annex-1 I.II 2"])
    with as_actor(manager):
        apply(manager, lab, csv_of(row(restrictions="cz_vrat|annex-1 I.II 2")))
    imported = Deposit.objects.get()
    assert stated(imported) == (False, None, None)
    answer: Any = logged_in(manager).get(f"{DEPOSITS_URL}{imported.public_id}/").json()
    assert (answer["status"], answer["stated_restrictions"]) == ("accepted", None)


@pytest.mark.rule("R-PERMIT-08")
def test_a_receipt_dated_earlier_asks_the_permit_of_today(
    as_curator: AuditContext, curator_access: Access, lab: Lab, depositor: Depositor
) -> None:
    """As the accession: the day the receipt is recorded counts, not received_on."""
    today = permit_today()
    make_permit(
        lab,
        AuthorisationKind.CZ_VRAT,
        valid_from=today - timedelta(days=30),
        ended_on=today,
        end_reason="Given up.",
    )
    refused(
        AuthorisationRequired,
        "lab_authorisation_required",
        lambda: receive(
            curator_access,
            lab,
            depositor,
            received_on=today - timedelta(days=5),
            stated_restrictions=[VRAT],
        ),
        "stated_restrictions.0.kind",
    )
