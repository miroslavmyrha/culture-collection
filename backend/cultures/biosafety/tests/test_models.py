"""The database refuses a permit row that cannot be true, also when the services are skipped."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, InternalError, connection, transaction

from cultures.biosafety.models import (
    COUNTED_UNITS,
    AuthorisationKind,
    Issuer,
    LabAuthorisation,
    PermitAgent,
    QuantityUnit,
)
from cultures.labs.models import Lab

from .support import entry, make_permit

pytestmark = pytest.mark.django_db


def refused(constraint: str) -> Any:
    return pytest.raises(IntegrityError, match=constraint)


@pytest.mark.parametrize(
    ("kind", "issuer"),
    [
        (AuthorisationKind.CZ_VRAT, Issuer.UKZUZ),
        (AuthorisationKind.QUARANTINE_PEST, Issuer.SUJB),
        ("cz_rat", Issuer.SUJB),  # a RAT needs a notice, not a permit: no row for it
        ("gmo", Issuer.SUJB),
    ],
)
@pytest.mark.rule("R-PERMIT-04")
def test_each_kind_has_its_issuer_and_no_other_kind_is_a_permit(
    lab: Lab, kind: str, issuer: str
) -> None:
    with refused("biosafety_labauthorisation_kind_issuer"), transaction.atomic():
        make_permit(
            lab, AuthorisationKind.CZ_VRAT, issuer=issuer, permit_reference=f"{kind}-1"
        ).__class__.objects.filter(permit_reference=f"{kind}-1").update(kind=kind)


@pytest.mark.parametrize("reference", ["", " SÚJB/1", "SÚJB/1 "])
def test_the_reference_is_trimmed_and_not_blank(lab: Lab, reference: str) -> None:
    with refused("biosafety_labauthorisation_reference_trimmed"), transaction.atomic():
        make_permit(lab, permit_reference=reference)


@pytest.mark.rule("R-PERMIT-06")
def test_the_expiry_is_not_before_the_start(lab: Lab) -> None:
    with refused("biosafety_labauthorisation_expires_after_start"), transaction.atomic():
        make_permit(lab, expires_on=date(2025, 12, 31))
    make_permit(lab, permit_reference="one day", expires_on=date(2026, 1, 1))


@pytest.mark.rule("R-PERMIT-11")
def test_the_database_refuses_a_quarantine_permit_without_its_last_day(lab: Lab) -> None:
    """Migration 0017 (#394): on insert, and an update that clears the day or turns a permit
    into a quarantine one without it. A VRAT permit may state none."""
    quarantine = AuthorisationKind.QUARANTINE_PEST
    with refused("quarantine pest permit states its last day"), transaction.atomic():
        make_permit(lab, quarantine, permit_reference="Q/1", expires_on=None)
    permit = make_permit(lab, quarantine, permit_reference="Q/2", destruction_method="autoclave")
    with refused("quarantine pest permit states its last day"), transaction.atomic():
        LabAuthorisation.objects.filter(pk=permit.pk).update(expires_on=None)
    vrat = make_permit(lab, permit_reference="V/1", expires_on=None)
    with refused("quarantine pest permit states its last day"), transaction.atomic():
        LabAuthorisation.objects.filter(pk=vrat.pk).update(kind=quarantine, issuer=Issuer.UKZUZ)
    LabAuthorisation.objects.filter(pk=permit.pk).update(ended_on=date(2026, 6, 1), end_reason="x")


def test_the_end_is_not_before_the_start(lab: Lab) -> None:
    with refused("biosafety_labauthorisation_ends_after_start"), transaction.atomic():
        make_permit(lab, ended_on=date(2025, 6, 1), end_reason="entered in error")


@pytest.mark.parametrize(
    ("ended_on", "reason"), [(date(2026, 6, 1), ""), (date(2026, 6, 1), "  "), (None, "revoked")]
)
@pytest.mark.rule("R-PERMIT-06")
def test_an_end_date_comes_with_a_reason_and_only_then(
    lab: Lab, ended_on: date | None, reason: str
) -> None:
    with refused("biosafety_labauthorisation_end_has_reason"), transaction.atomic():
        make_permit(lab, ended_on=ended_on, end_reason=reason)


def test_a_permit_is_recorded_once_per_lab_and_kind(lab: Lab, other_lab: Lab) -> None:
    make_permit(lab)
    with refused("biosafety_labauthorisation_lab_kind_reference_uniq"), transaction.atomic():
        make_permit(lab)
    make_permit(other_lab)
    make_permit(lab, AuthorisationKind.QUARANTINE_PEST)
    assert LabAuthorisation.objects.count() == 3


@pytest.mark.rule("R-END-09")
@pytest.mark.parametrize(
    ("kind", "method", "allowed"),
    [
        (AuthorisationKind.QUARANTINE_PEST, "autoclave", True),
        (AuthorisationKind.QUARANTINE_PEST, "", True),  # recorded before #160
        (AuthorisationKind.QUARANTINE_PEST, "boiling", False),
        (AuthorisationKind.CZ_VRAT, "autoclave", False),
    ],
)
def test_only_a_quarantine_permit_declares_a_destruction_method(
    lab: Lab, kind: AuthorisationKind, method: str, allowed: bool
) -> None:
    """Regulation (EU) 2019/829, Annex I (i): a quarantine pest's application declares it (#160)."""
    if allowed:
        assert make_permit(lab, kind, destruction_method=method).destruction_method == method
        return
    with refused("biosafety_labauthorisation_destruction_method_of_kind"), transaction.atomic():
        make_permit(lab, kind, destruction_method=method)


# #170: a permit's agents.


def agent_row(permit: LabAuthorisation, code: str, quantity: str, unit: str) -> PermitAgent:
    return PermitAgent.objects.create(
        authorisation=permit, list_entry=entry(code), quantity=Decimal(quantity), unit=unit
    )


@pytest.mark.rule("R-PERMIT-08")
def test_a_permit_covers_only_entries_of_the_list_of_its_kind_in_the_database(lab: Lab) -> None:
    """The trigger of biosafety 0008 asks what the service asks, against every writer."""
    vrat = make_permit(lab)
    quarantine = make_permit(lab, AuthorisationKind.QUARANTINE_PEST, permit_reference="Q")
    for permit, code in ((vrat, "B.2.2"), (vrat, "annex-2 I.II 3"), (quarantine, "annex-1 I.II 2")):
        with pytest.raises(IntegrityError, match="a permit covers entries"), transaction.atomic():
            agent_row(permit, code, "1", "ampoule")
    assert agent_row(vrat, "annex-1 I.II 2", "1", "ampoule").pk
    assert agent_row(quarantine, "B.2.2", "1", "ampoule").pk


@pytest.mark.rule("R-PERMIT-08")
def test_an_agent_never_changes_and_is_never_deleted(lab: Lab) -> None:
    agent = agent_row(make_permit(lab), "annex-1 I.II 2", "10", "ampoule")
    for statement in (
        "UPDATE biosafety_permitagent SET quantity = 20 WHERE id = %s",
        "DELETE FROM biosafety_permitagent WHERE id = %s",
    ):
        with (
            pytest.raises((IntegrityError, InternalError), match="never changes"),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(statement, [agent.pk])
    agent.refresh_from_db()
    assert agent.quantity == Decimal(10)


@pytest.mark.parametrize(
    ("quantity", "unit", "constraint"),
    [
        ("0", "mg", "biosafety_permitagent_quantity_positive"),
        ("-1", "mg", "biosafety_permitagent_quantity_positive"),
        ("1", "kg", "biosafety_permitagent_unit_valid"),
        ("1.5", "ampoule", "biosafety_permitagent_counted_whole"),
        ("1.5", "petri_dish", "biosafety_permitagent_counted_whole"),
    ],
)
def test_the_database_refuses_a_quantity_that_cannot_be(
    lab: Lab, quantity: str, unit: str, constraint: str
) -> None:
    with refused(constraint), transaction.atomic():
        agent_row(make_permit(lab), "annex-1 I.II 2", quantity, unit)


def test_an_entry_is_covered_once_by_one_permit(lab: Lab) -> None:
    permit = make_permit(lab)
    agent_row(permit, "annex-1 I.II 2", "1", "mg")
    with refused("biosafety_permitagent_authorisation_entry_uniq"), transaction.atomic():
        agent_row(permit, "annex-1 I.II 2", "2", "ml")
    assert agent_row(permit, "annex-1 I.II 20", "1.5", "ml").pk


def test_every_unit_of_the_sujb_form_and_which_count_pieces() -> None:
    """SÚJB's application for a VRAT permit (BATOX, "Měrná jednotka"), in its order and words."""
    assert [label for _, label in QuantityUnit.choices] == [
        "ng",
        "μg",
        "mg",
        "g",
        "ml",
        "l",
        "ampule",
        "CFU",
        "diagnostická sada",
        "inokulační klička",
        "izolát ze záchytu",
        "Petriho miska",
        "slámka",
        "želatinový disk",
    ]
    assert sorted(COUNTED_UNITS) == [
        "ampoule",
        "diagnostic_kit",
        "gelatin_disc",
        "inoculation_loop",
        "isolate",
        "petri_dish",
        "straw",
    ]
