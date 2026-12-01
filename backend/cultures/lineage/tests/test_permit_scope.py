"""#170: what is grown and preserved of a regulated strain stays within the lab's permits.

A quarantine pest (Mockia vulgaris, invented, as Fusarium circinatum's entry B.2.2) in a lab whose
ÚKZÚZ permit covers its entry with a quantity: a batch adds vials, counted against a quantity in
pieces (one vial one piece, decision of 2026-11-30) or confirmed against one the app does not
measure. After the permit ends, nothing new is grown or preserved: the vials only go out to
another holder or are destroyed (act 281/2002 Sb., § 13 k)).
"""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest

from cultures.audit.context import AuditContext
from cultures.audit.models import AuditEvent
from cultures.biosafety import services as biosafety
from cultures.biosafety.models import AuthorisationKind, LabAuthorisation, QuantityUnit
from cultures.biosafety.policy import (
    AgentNotCovered,
    AuthorisationRequired,
    OverPermitQuantity,
    WithinPermitUnconfirmed,
    permit_today,
)
from cultures.core.exceptions import DomainError
from cultures.deposits import services as deposits
from cultures.deposits.models import Deposit
from cultures.deposits.tests.support import QUARANTINE, MakeDeposit, as_actor, facts
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.lineage import services
from cultures.lineage.models import Batch, Passage, Vial, VialStatus
from cultures.lineage.services._shared import held_of_agent, permit_entries
from cultures.strains.models import Strain
from cultures.strains.tests.conftest import cover, make_permit
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .support import new_batch

pytestmark = pytest.mark.django_db
PEST = QUARANTINE.reference  # B.2.2


@pytest.fixture
def permit(lab: Lab) -> LabAuthorisation:
    """The lab's ÚKZÚZ permit, with no agent yet: each test records the one it needs."""
    return make_permit(lab, AuthorisationKind.QUARANTINE_PEST, covers=[])


def pest(make_deposit: MakeDeposit, mockia: Taxon, curator: User, name: str) -> Strain:
    deposit: Deposit = make_deposit("checking", name_as_received=name)
    with as_actor(curator):
        accepted = deposits.deposit_accept(
            access=access_for(curator),
            deposit=deposit,
            facts=facts(mockia, restrictions=[QUARANTINE]),
        )
    assert accepted.strain is not None
    return accepted.strain


def passage0(strain: Strain) -> Passage:
    return Passage.objects.get(strain=strain, number=0)


def snapshot() -> tuple[int, int, int]:
    return Batch.objects.count(), Vial.objects.count(), AuditEvent.objects.count()


def refused(error: type[DomainError], code: str, call: Any, attr: str | None = None) -> DomainError:
    before = snapshot()
    with pytest.raises(error) as raised:
        call()
    assert (raised.value.code, raised.value.attr) == (code, attr)
    assert snapshot() == before
    return raised.value


def preserve(actor: User, passage: Passage, **changes: Any) -> Batch:
    return services.batch_preserve(
        access=access_for(actor), passage=passage, data=new_batch(**changes)
    )


@pytest.mark.rule("R-PERMIT-09")
def test_the_vials_held_of_an_agent_stay_within_its_quantity_of_pieces(
    *,
    permit: LabAuthorisation,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    cover(permit, [PEST], Decimal(5), QuantityUnit.AMPOULE)
    first = pest(make_deposit, mockia, curator, "Mockia vulgaris Q1")
    second = pest(make_deposit, mockia, curator, "Mockia vulgaris Q2")
    batch = preserve(technician, passage0(first), vial_count=3)
    error = refused(
        OverPermitQuantity,
        "over_permit_quantity",
        lambda: preserve(technician, passage0(second), vial_count=3),
        attr="vial_count",
    )
    assert error.detail == (
        "The permit allows at most 5 ampule of B.2.2 held at one time, counted as vials; the lab"
        " holds 3 and the batch adds 3."
    )
    # A vial grown out is held no more; one marked to destroy is held until it is destroyed.
    vials = list(Vial.objects.filter(batch=batch).order_by("seq"))
    services.vial_revive(access=access_for(technician), vial=vials[0])
    services.vial_transition(
        access=access_for(technician), vial=vials[1], status=VialStatus.TO_DESTROY, reason="old"
    )
    assert held_of_agent(first.lab_id, permit_entries(first)[0][1]) == 2  # type: ignore[arg-type]
    assert preserve(technician, passage0(second), vial_count=3).vial_count_created == 3
    refused(
        OverPermitQuantity,
        "over_permit_quantity",
        lambda: preserve(technician, passage0(second), vial_count=1),
        attr="vial_count",
    )


@pytest.mark.rule("R-PERMIT-09")
def test_a_quantity_the_app_does_not_measure_is_confirmed_in_the_batch_event(
    *,
    permit: LabAuthorisation,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    cover(permit, [PEST], Decimal("0.5"), QuantityUnit.G)
    strain = pest(make_deposit, mockia, curator, "Mockia vulgaris Q3")
    error = refused(
        WithinPermitUnconfirmed,
        "within_permit_unconfirmed",
        lambda: preserve(technician, passage0(strain)),
        attr="within_permit",
    )
    assert error.detail == (
        "The permit allows at most 0.5 g of B.2.2 held at one time, a quantity the app does not"
        " measure. Confirm the lab stays within it."
    )
    batch = preserve(technician, passage0(strain), within_permit=True)
    event = AuditEvent.objects.get(event_type="batch_created", subject_id=batch.public_id)
    assert event.changes["within_permit"] == [
        None,
        [{"entry": "B.2.2", "quantity": "0.5", "unit": "g"}],
    ]
    unmeasured = AuditEvent.objects.filter(event_type="batch_created").exclude(pk=event.pk)
    assert all("within_permit" not in e.changes for e in unmeasured)


@pytest.mark.rule("R-PERMIT-10")
def test_after_its_permit_ends_nothing_new_is_grown_or_preserved_of_an_agent(
    *,
    permit: LabAuthorisation,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    cover(permit, [PEST])
    strain = pest(make_deposit, mockia, curator, "Mockia vulgaris Q4")
    batch = preserve(technician, passage0(strain), vial_count=2)
    vial = Vial.objects.filter(batch=batch).order_by("seq").first()
    assert vial is not None
    biosafety.authorisation_end(
        authorisation=permit, ended_on=permit_today(), reason="Surrendered."
    )
    access = access_for(technician)
    for call in (
        lambda: services.passage_subculture(access=access, parent=passage0(strain)),
        lambda: services.vial_revive(access=access, vial=vial),
        lambda: preserve(technician, passage0(strain)),
    ):
        refused(AuthorisationRequired, "lab_authorisation_required", call)
    # A valid permit for another pest keeps the kind and still does not cover this one.
    other = make_permit(
        lab, AuthorisationKind.QUARANTINE_PEST, covers=["B.2.3"], permit_reference="N"
    )
    error = refused(
        AgentNotCovered,
        "agent_not_covered",
        lambda: services.passage_subculture(access=access, parent=passage0(strain)),
    )
    assert error.detail == "No valid ÚKZÚZ permit for quarantine pests of the lab covers B.2.2."
    # What is left to do: hand the vials over or destroy them.
    services.vial_transition(
        access=access, vial=vial, status=VialStatus.TO_DESTROY, reason="permit ended"
    )
    assert other.pk


@pytest.mark.rule("R-PERMIT-10")
def test_a_permit_that_ends_tomorrow_still_covers_today(
    *,
    permit: LabAuthorisation,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    cover(permit, [PEST])
    strain = pest(make_deposit, mockia, curator, "Mockia vulgaris Q5")
    biosafety.authorisation_end(
        authorisation=permit, ended_on=permit_today() + timedelta(days=1), reason="Surrendered."
    )
    assert services.passage_subculture(access=access_for(technician), parent=passage0(strain)).pk
