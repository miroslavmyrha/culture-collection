"""Staff record and end permits through the services: under the lab lock, one event each,
and a refusal that changes nothing and records nothing."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cultures.audit.context import AuditContext, MissingAuditContext
from cultures.audit.models import AuditEvent, RowChange
from cultures.biosafety import services
from cultures.biosafety.models import (
    AuthorisationKind,
    DestructionMethod,
    Issuer,
    LabAuthorisation,
    PermitAgent,
    QuantityUnit,
)
from cultures.core.exceptions import DomainError, RuleViolation
from cultures.labs.models import Lab
from cultures.users.models import User

from .support import make_permit

pytestmark = pytest.mark.django_db


def snapshot() -> tuple[list[Any], int, int]:
    return (
        list(LabAuthorisation.objects.order_by("pk").values()),
        AuditEvent.objects.count(),
        RowChange.objects.count(),
    )


def refused(error: type[DomainError], code: str, call: Any) -> DomainError:
    before = snapshot()
    with pytest.raises(error) as raised:
        call()
    assert raised.value.code == code
    assert snapshot() == before
    return raised.value


def create(lab: Lab, **changes: Any) -> LabAuthorisation:
    values: dict[str, Any] = {
        "lab": lab,
        "kind": AuthorisationKind.QUARANTINE_PEST,
        "permit_reference": " ÚKZÚZ  2026/7 ",
        "valid_from": date(2026, 1, 1),
        "expires_on": date(2027, 12, 31),
        **changes,
    }
    if values["kind"] == AuthorisationKind.QUARANTINE_PEST:
        values.setdefault("destruction_method", DestructionMethod.AUTOCLAVE)
    return services.authorisation_create(**values)


def test_staff_record_a_permit_with_its_issuer(
    as_staff: AuditContext, staff: User, lab: Lab
) -> None:
    permit = create(lab)
    assert (permit.issuer, permit.permit_reference, permit.ended_on) == (
        Issuer.UKZUZ,
        "ÚKZÚZ 2026/7",
        None,
    )
    event = AuditEvent.objects.get()
    assert (event.event_type, event.actor, event.lab, event.strain_id, event.subject_id) == (
        "lab_authorisation_added",
        staff,
        lab,
        None,
        permit.public_id,
    )
    assert event.changes == {
        "kind": [None, "quarantine_pest"],
        "issuer": [None, "ukzuz"],
        "permit_reference": [None, "ÚKZÚZ 2026/7"],
        "valid_from": [None, "2026-01-01"],
        "expires_on": [None, "2027-12-31"],
        "destruction_method": [None, "autoclave"],
    }
    assert permit.destruction_method == DestructionMethod.AUTOCLAVE


@pytest.mark.rule("R-END-09")
def test_a_quarantine_permit_declares_its_destruction_method_and_only_it(
    as_staff: AuditContext, lab: Lab
) -> None:
    """Regulation (EU) 2019/829, Annex I (i): the method is declared with the application, and
    destruction records of the lab's quarantine pests use it (#160)."""
    missing = refused(
        services.InvalidAuthorisation,
        "invalid_authorisation",
        lambda: create(lab, destruction_method=None),
    )
    assert missing.attr == "destruction_method"
    vrat = refused(
        services.InvalidAuthorisation,
        "invalid_authorisation",
        lambda: create(
            lab,
            kind=AuthorisationKind.CZ_VRAT,
            permit_reference="SÚJB/1",
            destruction_method=DestructionMethod.AUTOCLAVE,
        ),
    )
    assert vrat.attr == "destruction_method"
    assert (
        create(lab, kind=AuthorisationKind.CZ_VRAT, permit_reference="SÚJB/2").destruction_method
        == ""
    )


@pytest.mark.rule("R-PERMIT-11")
def test_a_quarantine_permit_without_its_last_day_is_refused(
    as_staff: AuditContext, lab: Lab
) -> None:
    """Regulation (EU) 2016/2031, Art. 8(3); Delegated Regulation (EU) 2019/829, Art. 5: ÚKZÚZ
    grants it for a limited period (#394). A VRAT permit may state none."""
    error = refused(
        services.InvalidAuthorisation,
        "invalid_authorisation",
        lambda: create(lab, expires_on=None),
    )
    assert (error.attr, error.detail) == (
        "expires_on",
        "A permit to hold quarantine pests is granted for a limited period: enter its last day"
        " of validity.",
    )
    vrat = create(lab, kind=AuthorisationKind.CZ_VRAT, permit_reference="SÚJB/1", expires_on=None)
    assert vrat.expires_on is None


def test_a_bad_permit_is_a_field_error(as_staff: AuditContext, lab: Lab) -> None:
    error = refused(
        services.InvalidAuthorisation,
        "invalid_authorisation",
        lambda: create(lab, expires_on=date(2025, 1, 1)),
    )
    assert error.attr == "expires_on"
    error = refused(
        services.InvalidAuthorisation,
        "invalid_authorisation",
        lambda: create(lab, permit_reference="  "),
    )
    assert error.attr == "permit_reference"
    create(lab)
    error = refused(services.InvalidAuthorisation, "unique", lambda: create(lab))
    assert error.attr == "permit_reference"


def test_staff_end_a_permit_with_a_reason(as_staff: AuditContext, lab: Lab) -> None:
    permit = make_permit(lab)
    ended = services.authorisation_end(
        authorisation=permit, ended_on=date(2026, 5, 1), reason=" revoked by decision 2026-114 "
    )
    assert (ended.ended_on, ended.end_reason) == (date(2026, 5, 1), "revoked by decision 2026-114")
    event = AuditEvent.objects.get()
    assert (event.event_type, event.lab, event.reason, event.changes) == (
        "lab_authorisation_ended",
        lab,
        " revoked by decision 2026-114 ",
        {"ended_on": [None, "2026-05-01"]},
    )


def test_ending_needs_a_reason(as_staff: AuditContext, lab: Lab) -> None:
    permit = make_permit(lab)
    refused(
        RuleViolation,
        "reason_required",
        lambda: services.authorisation_end(
            authorisation=permit, ended_on=date(2026, 5, 1), reason=" "
        ),
    )


def test_a_permit_ends_once_and_not_before_it_starts(as_staff: AuditContext, lab: Lab) -> None:
    permit = make_permit(lab)
    error = refused(
        services.InvalidAuthorisation,
        "invalid_authorisation",
        lambda: services.authorisation_end(
            authorisation=permit, ended_on=date(2025, 5, 1), reason="error"
        ),
    )
    assert error.attr == "ended_on"
    services.authorisation_end(authorisation=permit, ended_on=date(2026, 5, 1), reason="revoked")
    refused(
        services.AlreadyEnded,
        "already_ended",
        lambda: services.authorisation_end(
            authorisation=permit, ended_on=date(2026, 6, 1), reason="again"
        ),
    )


@pytest.mark.parametrize("service", ["create", "end"])
def test_both_services_take_the_lab_lock_before_they_write(
    as_staff: AuditContext, lab: Lab, service: str
) -> None:
    permit = make_permit(lab, AuthorisationKind.CZ_VRAT, permit_reference="other")
    with CaptureQueriesContext(connection) as captured:
        if service == "create":
            create(lab)
        else:
            services.authorisation_end(
                authorisation=permit, ended_on=date(2026, 5, 1), reason="revoked"
            )
    statements = [q["sql"] for q in captured.captured_queries]
    lock = next(
        i for i, sql in enumerate(statements) if 'FROM "labs_lab"' in sql and "FOR UPDATE" in sql
    )
    write = next(
        i
        for i, sql in enumerate(statements)
        if sql.startswith(('INSERT INTO "biosafety', 'UPDATE "biosafety'))
    )
    assert lock < write


def test_the_services_need_an_audit_context(lab: Lab) -> None:
    with pytest.raises(MissingAuditContext):
        create(lab)
    assert not LabAuthorisation.objects.exists()


# #170: the agents a permit covers and the quantity of each.

VRAT_ENTRY, OTHER_VRAT_ENTRY, PEST_ENTRY = "annex-1 I.II 2", "annex-1 I.II 20", "B.2.2"


def agent(code: str, quantity: str = "10", unit: str = "ampoule") -> services.NewAgent:
    return services.NewAgent(code, Decimal(quantity), QuantityUnit(unit))


@pytest.mark.rule("R-PERMIT-08")
def test_a_permit_records_its_agents_and_their_quantities_with_one_event(
    as_staff: AuditContext, staff: User, lab: Lab
) -> None:
    permit = create(
        lab,
        kind=AuthorisationKind.CZ_VRAT,
        permit_reference="SÚJB/3",
        agents=[agent(f" {VRAT_ENTRY} ", "40"), agent(OTHER_VRAT_ENTRY, "0.5", "mg")],
    )
    rows = list(
        PermitAgent.objects.filter(authorisation=permit)
        .order_by("pk")
        .values_list("list_entry__code", "quantity", "unit")
    )
    assert rows == [
        (VRAT_ENTRY, Decimal("40.000"), "ampoule"),
        (OTHER_VRAT_ENTRY, Decimal("0.500"), "mg"),
    ]
    added, recorded = AuditEvent.objects.order_by("pk")
    assert added.event_type == "lab_authorisation_added"
    assert (recorded.event_type, recorded.actor, recorded.lab, recorded.subject_id) == (
        "lab_authorisation_agents_recorded",
        staff,
        lab,
        permit.public_id,
    )
    assert recorded.changes == {
        "agents": [
            None,
            [
                {"entry": VRAT_ENTRY, "quantity": "40", "unit": "ampoule"},
                {"entry": OTHER_VRAT_ENTRY, "quantity": "0.5", "unit": "mg"},
            ],
        ]
    }


@pytest.mark.rule("R-PERMIT-08")
def test_the_agents_of_a_permit_recorded_before_them_are_recorded_once(
    as_staff: AuditContext, lab: Lab
) -> None:
    """A permit recorded before #170 covers none until staff record its agents, once: a permit
    with another scope is a new permit, and an ended one takes none."""
    permit = create(lab, kind=AuthorisationKind.CZ_VRAT, permit_reference="SÚJB/4")
    services.authorisation_agents_record(authorisation=permit, agents=[agent(VRAT_ENTRY)])
    assert permit.agents.count() == 1
    again = refused(
        services.AgentsRecorded,
        "agents_recorded",
        lambda: services.authorisation_agents_record(
            authorisation=permit, agents=[agent(OTHER_VRAT_ENTRY)]
        ),
    )
    assert (
        again.detail
        == "The agents of this permit are recorded already: a new scope is a new permit."
    )
    ended = create(lab, kind=AuthorisationKind.CZ_VRAT, permit_reference="SÚJB/5")
    services.authorisation_end(
        authorisation=ended, ended_on=date(2026, 2, 1), reason="Surrendered."
    )
    refused(
        services.AlreadyEnded,
        "already_ended",
        lambda: services.authorisation_agents_record(
            authorisation=ended, agents=[agent(VRAT_ENTRY)]
        ),
    )
    none = refused(
        services.InvalidAuthorisation,
        "invalid_authorisation",
        lambda: services.authorisation_agents_record(authorisation=ended, agents=[]),
    )
    assert (none.attr, none.detail) == ("agents", "Enter the agents the permit covers.")


@pytest.mark.rule("R-PERMIT-08")
@pytest.mark.parametrize(
    ("kind", "code"),
    [
        (AuthorisationKind.CZ_VRAT, PEST_ENTRY),  # the other list
        (AuthorisationKind.CZ_VRAT, "annex-2 I.II 3"),  # a RAT of the same decree
        (AuthorisationKind.QUARANTINE_PEST, VRAT_ENTRY),
        (AuthorisationKind.CZ_VRAT, "annex-1 I.II 999"),
        (AuthorisationKind.CZ_VRAT, ""),
    ],
)
def test_a_permit_covers_only_entries_of_the_list_of_its_kind(
    as_staff: AuditContext, lab: Lab, kind: AuthorisationKind, code: str
) -> None:
    error = refused(
        services.InvalidAuthorisation,
        "invalid_authorisation",
        lambda: create(lab, kind=kind, permit_reference="P/1", agents=[agent(code)]),
    )
    assert error.attr == "agents.0.entry_code"
    assert error.detail == f"{code or 'An empty code'} is no entry of the list this permit is of."


@pytest.mark.parametrize(
    ("quantity", "unit", "detail"),
    [
        ("0", "mg", "Enter a quantity above 0 and below a billion."),
        ("-1", "mg", "Enter a quantity above 0 and below a billion."),
        ("1000000000", "mg", "Enter a quantity above 0 and below a billion."),
        ("NaN", "mg", "Enter a quantity above 0 and below a billion."),
        ("0.0001", "mg", "Enter the quantity with at most three decimals."),
        ("2.5", "ampoule", "This unit counts pieces: enter a whole number."),
        ("2.5", "straw", "This unit counts pieces: enter a whole number."),
    ],
)
def test_a_quantity_is_above_nothing_with_three_decimals_and_whole_in_pieces(
    as_staff: AuditContext, lab: Lab, quantity: str, unit: str, detail: str
) -> None:
    error = refused(
        services.InvalidAuthorisation,
        "invalid_authorisation",
        lambda: create(
            lab,
            kind=AuthorisationKind.CZ_VRAT,
            permit_reference="P/2",
            agents=[agent(VRAT_ENTRY), agent(OTHER_VRAT_ENTRY, quantity, unit)],
        ),
    )
    assert (error.attr, error.detail) == ("agents.1.quantity", detail)


def test_the_limits_of_a_quantity_pass(as_staff: AuditContext, lab: Lab) -> None:
    permit = create(
        lab,
        kind=AuthorisationKind.CZ_VRAT,
        permit_reference="P/3",
        agents=[agent(VRAT_ENTRY, "999999999.999", "ml"), agent(OTHER_VRAT_ENTRY, "0.001", "g")],
    )
    assert sorted(permit.agents.values_list("quantity", flat=True)) == [
        Decimal("0.001"),
        Decimal("999999999.999"),
    ]


def test_one_entry_is_listed_once(as_staff: AuditContext, lab: Lab) -> None:
    error = refused(
        services.InvalidAuthorisation,
        "unique",
        lambda: create(
            lab,
            kind=AuthorisationKind.CZ_VRAT,
            permit_reference="P/4",
            agents=[agent(VRAT_ENTRY), agent(VRAT_ENTRY, "5")],
        ),
    )
    assert (error.attr, error.detail) == ("agents.1.entry_code", "This entry is listed twice.")
