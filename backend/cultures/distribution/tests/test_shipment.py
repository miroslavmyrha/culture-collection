"""The shipment of an approved request (#88): every reserved vial leaves at once, the gates run
again on the ship day, a regulated request waits for a second person (#89), a distribution batch
left with nothing to give is exhausted, and the database holds the shipment frozen and complete
against any writer. Regulated examples are the invented Mockia vulgaris."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import partial
from typing import Any

import pytest
import time_machine
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from cultures.audit.context import AuditContext
from cultures.audit.events import Change, record_event
from cultures.audit.models import AuditEvent
from cultures.audit.registry import REQUEST_SHIPPED
from cultures.biosafety.models import RestrictionKind
from cultures.biosafety.policy import permit_today
from cultures.core.testing import logged_in
from cultures.core.testing.queries import QueryBaseline
from cultures.deposits.models import AbsScope, Contact, Use
from cultures.deposits.tests.support import DUAL_USE, GMO, QUARANTINE
from cultures.distribution import services
from cultures.distribution.models import (
    ClassificationBasis,
    Coolant,
    DistributionRequest,
    PackingInstruction,
    PermitKind,
    Requester,
    RequestStatus,
    ReservationEnd,
    Shipment,
    ShipmentDocument,
    ShipmentPreparation,
    ShipmentVial,
    TransportClass,
    VialReservation,
)
from cultures.distribution.policy import evaluate, recorded_transport_class, undecided
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.lineage import services as lineage
from cultures.lineage.models import (
    Batch,
    BatchStatus,
    Passage,
    Purpose,
    RegisterLine,
    RegisterLineKind,
    RemovalReason,
    Vial,
    VialPlacement,
    VialStatus,
)
from cultures.lineage.tests.support import preserve
from cultures.storage.tests.conftest import Tree
from cultures.strains import services as strain_services
from cultures.strains.models import Pathogenicity, Strain
from cultures.strains.services import RestrictionInput
from cultures.taxonomy.models import Taxon
from cultures.users import services as users
from cultures.users.models import User
from cultures.users.tests.test_erasure_leaves_nothing import MARK, REASON, marker_hits, system

from .support import (
    REQUESTS_URL,
    Supply,
    accept_mtas,
    add_permit,
    approve,
    as_actor,
    confirm,
    next_permit_day,
    open_preparation,
    prepare,
    reserved,
    ship,
    shipment_input,
    submit,
)
from .test_services import events_since, last_pk, refused

pytestmark = pytest.mark.django_db
RAT = RestrictionInput(RestrictionKind.CZ_RAT, "annex-2 I.II 4")


@pytest.fixture
def approved(as_curator: AuditContext, curator: User, lab: Lab, requester: Requester) -> Any:
    """An approved request for `quantity` vials of the strain, by the curator or `by`."""

    def make(
        strain: Strain, quantity: int = 1, *, by: User | None = None, reason: str = ""
    ) -> DistributionRequest:
        request = submit(curator, lab, requester, [(strain, quantity)])
        accept_mtas(curator, request)
        return approve(by or curator, request, reason)

    return make


def free(strain: Strain) -> list[Vial]:
    """The vials of the strain's distribution batches still available, in pick order."""
    return list(
        Vial.objects.filter(
            batch__strain=strain,
            batch__purpose=Purpose.DISTRIBUTION,
            status=VialStatus.AVAILABLE,
        ).order_by("pk")
    )


def batch_of(strain: Strain) -> Batch:
    return Batch.objects.get(strain=strain, purpose=Purpose.DISTRIBUTION)


# The shipment.


def test_a_curator_ships_every_reserved_vial_at_once_and_each_leaves_its_box(
    *, curator: User, supply: Supply, approved: Any, tree: Tree
) -> None:
    strain = supply(vials=6)
    first = free(strain)[0]  # approval picks in pk order: this one is reserved
    with as_actor(curator):
        lineage.vial_place(access=access_for(curator), vial=first, box=tree.box, row=1, col=1)
    request = approved(strain, 2)
    vials = reserved(request)
    start = last_pk()
    ship(curator, request, tracking_number="EX 1")

    request.refresh_from_db()
    assert request.status == RequestStatus.SHIPPED
    assert request.decided_by == curator  # the approval stays as given
    shipment = Shipment.objects.get(request=request)
    assert (
        shipment.transport_class,
        shipment.classification_basis,
        shipment.packing_instruction,
        shipment.carrier,
        shipment.tracking_number,
        shipment.classified_by,
        shipment.shipped_by,
    ) == (
        TransportClass.NOT_SUBJECT,
        ClassificationBasis.EXEMPT_NON_PATHOGENIC,
        PackingInstruction.TRIPLE,
        "Example Courier (invented example)",
        "EX 1",
        curator,
        curator,
    )
    assert (shipment.responsible.name, shipment.responsible.phone) == (
        "Jan Odpovědný",
        "+420 555 000 111",
    )
    assert sorted(
        ShipmentVial.objects.filter(shipment=shipment).values_list("vial_id", flat=True)
    ) == [v.pk for v in vials]
    assert {v.status for v in Vial.objects.filter(pk__in=[v.pk for v in vials])} == {
        VialStatus.DISTRIBUTED
    }
    assert set(
        VialReservation.objects.filter(line__request=request).values_list("end_reason", "ended_by")
    ) == {(ReservationEnd.SHIPPED, curator.pk)}
    placement = VialPlacement.objects.get(vial=first)
    assert placement.removed_at is not None
    assert placement.removal_reason == RemovalReason.DISTRIBUTED
    assert batch_of(strain).status == BatchStatus.RELEASED  # vials are left

    recorded = events_since(start)
    assert [e.event_type for e in recorded] == [
        "vial_status_changed",
        "vial_status_changed",
        "request_line_shipped",
        "request_shipped",
        "shipment_document_generated",
    ]
    assert {e.strain_id for e in recorded[:3]} == {strain.public_id}
    assert recorded[0].changes["location"] == [
        {"box": str(tree.box.public_id), "row": 1, "col": 1},
        None,
    ]
    assert recorded[2].changes["vials"] == [None, [str(v.public_id) for v in vials]]
    event = recorded[3]
    assert event.strain_id is None  # a request spans strains
    assert event.changes["status"] == ["approved", "shipped"]
    assert event.changes["shipped_on"] == [None, permit_today().isoformat()]
    assert event.changes["responsible"] == "changed"
    text = str([e.changes for e in recorded])
    assert "Odpovědný" not in text and "555 000 111" not in text


def test_a_request_ships_once_and_only_once_approved(
    *, curator: User, lab: Lab, requester: Requester, supply: Supply, approved: Any
) -> None:
    strain = supply(vials=6)
    waiting = submit(curator, lab, requester, [(strain, 1)])
    refused(services.WrongState, "request_state", lambda: ship(curator, waiting))
    request = approved(strain)
    ship(curator, request)
    refused(services.WrongState, "request_state", lambda: ship(curator, request))
    refused(
        services.WrongState,
        "request_state",
        lambda: services.request_cancel(
            access=access_for(curator), request=request, reason="too late"
        ),
    )


def test_a_regulated_request_waits_for_a_second_person(
    *, manager: User, curator: User, supply: Supply, mockia: Taxon, approved: Any
) -> None:
    strain = supply(mockia, restrictions=[DUAL_USE])
    request = approved(strain, by=manager, reason="Dual-use inside the EU needs no licence.")
    for actor in (curator, manager):
        error = refused(
            services.SecondPersonRequired,
            "second_person_required",
            lambda actor=actor: ship(actor, request),  # type: ignore[misc]
        )
        assert "second person" in error.detail


# The gates again, on the ship day.


@pytest.mark.rule("R-DIST-14")
def test_a_permit_that_expired_since_the_approval_blocks_the_shipment(
    *,
    manager: User,
    curator: User,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
    approved: Any,
) -> None:
    """The ship day is today, never a day the shipper names. On the approval day the notice
    holds and the gates pass (the request then waits for the second person); a day later it
    has expired and the gates block, before any second person is asked."""
    strain = supply(mockia, restrictions=[RAT])
    today = permit_today()
    add_permit(curator, requester, PermitKind.SUJB_RAT_NOTICE, expires_on=today)
    request = approved(strain, by=manager, reason="A notified requester.")
    refused(services.SecondPersonRequired, "second_person_required", lambda: ship(curator, request))
    with time_machine.travel(next_permit_day(), tick=False):
        assert permit_today() == today + timedelta(days=1)
        error = refused(
            services.ShipmentBlocked, "shipment_blocked", lambda: ship(curator, request)
        )
    assert "notice to SÚJB" in error.detail


def test_a_batch_held_since_the_approval_blocks_until_it_is_released(
    *, curator: User, supply: Supply, approved: Any
) -> None:
    strain = supply(vials=6)
    request = approved(strain)
    batch = batch_of(strain)
    with as_actor(curator):
        lineage.batch_hold(access=access_for(curator), batch=batch, reason="Contamination seen.")
    error = refused(services.ShipmentBlocked, "shipment_blocked", lambda: ship(curator, request))
    assert "0 of its 1 reserved vials may still go out" in error.detail
    with as_actor(curator):
        lineage.batch_release(access=access_for(curator), batch=batch, reason="Checked again.")
    ship(curator, request)
    request.refresh_from_db()
    assert request.status == RequestStatus.SHIPPED


@pytest.mark.rule("R-SHIP-03")
def test_a_manager_finding_is_not_asked_again_at_shipment(
    *, manager: User, curator: User, supply: Supply, approved: Any
) -> None:
    """Risk group 2 without a work permit needs a manager at approval; the shipment of the
    approved request goes ahead with a curator, as UN 3373 (a pathogen is not exempt)."""
    strain = supply(risk_group=2, vials=6)
    request = approved(strain, by=manager, reason="The destination needs no work permit.")
    refused(
        services.InvalidDistribution,
        "not_exempt",
        lambda: ship(curator, request),
        attr="classification_basis",
    )
    ship(
        curator,
        request,
        transport_class=TransportClass.UN3373,
        classification_basis=ClassificationBasis.PROFESSIONAL_JUDGEMENT,
        basis_note="A risk group 2 culture, not on the indicative list: Category B.",
        packing_instruction=PackingInstruction.P650,
        coolant=Coolant.DRY_ICE,
        coolant_kg=Decimal("2.5"),
    )
    shipment = Shipment.objects.get(request=request)
    assert (shipment.transport_class, shipment.coolant, shipment.coolant_kg) == (
        TransportClass.UN3373,
        Coolant.DRY_ICE,
        Decimal("2.50"),
    )


@pytest.mark.parametrize(
    ("strain_facts", "said"),
    [
        (
            {"animal_pathogenicity": Pathogenicity.PATHOGENIC},
            "it is recorded as pathogenic to animals",
        ),
        (
            {"plant_pathogenicity": Pathogenicity.PATHOGENIC},
            "it is recorded as pathogenic to plants",
        ),
    ],
)
@pytest.mark.rule("R-SHIP-03")
def test_a_pathogen_of_risk_group_1_is_not_shipped_as_exempt(
    *,
    strain_facts: dict[str, Any],
    said: str,
    curator: User,
    supply: Supply,
    approved: Any,
) -> None:
    """The risk group rates humans only, so group 1 holds an animal or plant pathogen (#173)."""
    strain = supply(vials=6, **strain_facts)
    request = approved(strain)
    error = refused(
        services.InvalidDistribution,
        "not_exempt",
        lambda: ship(curator, request),
        attr="classification_basis",
    )
    assert f"{strain.accession_number}: {said}" in error.detail
    assert "The culture is not exempt as non-pathogenic." in error.detail
    # The same culture goes out as UN 3373, which the shipper may classify it as.
    ship(
        curator,
        request,
        transport_class=TransportClass.UN3373,
        classification_basis=ClassificationBasis.PROFESSIONAL_JUDGEMENT,
        basis_note="Not on the indicative list of Category A.",
        packing_instruction=PackingInstruction.P650,
    )
    assert Shipment.objects.get(request=request).transport_class == TransportClass.UN3373


@pytest.mark.rule("R-SHIP-03")
def test_a_strain_with_no_pathogenicity_known_ships_as_exempt(
    *, curator: User, supply: Supply, approved: Any
) -> None:
    """Unknown is what most deposits state, and "none known" is a statement of the literature:
    neither refuses the exemption, the shipper states the basis (R-RISK-05)."""
    for pathogenicity in (Pathogenicity.UNKNOWN, Pathogenicity.NONE_KNOWN):
        strain = supply(
            vials=6, animal_pathogenicity=pathogenicity, plant_pathogenicity=pathogenicity
        )
        request = ship(curator, approved(strain))
        shipment = Shipment.objects.get(request=request)
        assert shipment.classification_basis == ClassificationBasis.EXEMPT_NON_PATHOGENIC


@pytest.mark.rule("R-SHIP-02")
def test_a_gmo_line_is_not_shipped_as_exempt_and_goes_as_un_3245(
    *,
    as_curator: AuditContext,
    curator: User,
    manager: User,
    approver: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    """A GMO travels under a number: UN 3245 while it is no infectious substance (#173)."""
    strain = supply(mockia, restrictions=[GMO], vials=6)
    add_permit(curator, requester, PermitKind.GMO_CONTAINED_USE)
    request = submit(curator, lab, requester, [(strain, 1)])
    accept_mtas(curator, request)
    approve(approver, request, "The recipient holds a contained-use authorisation.")
    error = refused(
        services.InvalidDistribution,
        "gmo_not_exempt",
        lambda: prepare(curator, request),
        attr="transport_class",
    )
    assert f"{strain.accession_number}: a genetically modified organism is not exempt" in (
        error.detail
    )
    prepare(
        curator,
        request,
        transport_class=TransportClass.UN3245,
        classification_basis=ClassificationBasis.GMO_NOT_INFECTIOUS,
        packing_instruction=PackingInstruction.P904,
    )
    confirm(manager, request)
    shipment = Shipment.objects.get(request=request)
    assert (shipment.transport_class, shipment.classification_basis) == (
        TransportClass.UN3245,
        ClassificationBasis.GMO_NOT_INFECTIOUS,
    )


@pytest.mark.rule("R-SHIP-02")
def test_un_3245_is_refused_for_a_request_with_no_gmo_line(
    *, curator: User, supply: Supply, approved: Any
) -> None:
    request = approved(supply(vials=6))
    error = refused(
        services.InvalidDistribution,
        "un3245_without_a_gmo",
        lambda: ship(
            curator,
            request,
            transport_class=TransportClass.UN3245,
            classification_basis=ClassificationBasis.GMO_NOT_INFECTIOUS,
            packing_instruction=PackingInstruction.P904,
        ),
        attr="transport_class",
    )
    assert error.detail == (
        "UN 3245 is for a genetically modified micro-organism, and no strain of this request"
        " is one."
    )


UN3245_PACKAGE_FIELDS: dict[str, Any] = {
    "transport_class": TransportClass.UN3245,
    "classification_basis": ClassificationBasis.GMO_NOT_INFECTIOUS,
}


@pytest.mark.rule("R-SHIP-04")
def test_un_3245_is_packed_to_p904_and_to_nothing_else(
    *, curator: User, manager: User, gmo_approved: Any
) -> None:
    """ADR 2025 4.1.4.1 P904: "Tento pokyn se použije pro UN číslo 3245." (#401)."""
    request = gmo_approved()
    for packing in (PackingInstruction.TRIPLE, PackingInstruction.P650):
        error = refused(
            services.InvalidDistribution,
            "un3245_not_in_p904",
            partial(
                prepare,
                curator,
                request,
                transport_class=TransportClass.UN3245,
                classification_basis=ClassificationBasis.GMO_NOT_INFECTIOUS,
                packing_instruction=packing,
            ),
            attr="packing_instruction",
        )
        assert error.detail == "UN 3245 is packed to P904."
    prepare(curator, request, **UN3245_PACKAGE)
    confirm(manager, request)
    assert Shipment.objects.get(request=request).packing_instruction == PackingInstruction.P904


@pytest.mark.parametrize(
    "package",
    [
        {
            "transport_class": TransportClass.UN3373,
            "classification_basis": ClassificationBasis.INDICATIVE_LIST,
        },
        {
            "transport_class": TransportClass.NOT_SUBJECT,
            "classification_basis": ClassificationBasis.EXEMPT_NON_PATHOGENIC,
        },
    ],
    ids=["un3373", "exempt"],
)
@pytest.mark.rule("R-SHIP-04")
def test_p904_is_refused_for_any_class_but_un_3245(
    *, package: dict[str, Any], curator: User, supply: Supply, approved: Any
) -> None:
    request = approved(supply(vials=6))
    error = refused(
        services.InvalidDistribution,
        "invalid"
        if package["transport_class"] == TransportClass.UN3373
        else "p904_not_for_this_class",
        lambda: ship(curator, request, **package, packing_instruction=PackingInstruction.P904),
        attr="packing_instruction",
    )
    assert error.detail == (
        "UN 3373 is packed to P650."
        if package["transport_class"] == TransportClass.UN3373
        else "P904 is the packing of UN 3245 only."
    )


@pytest.mark.parametrize(
    "packing", [PackingInstruction.TRIPLE, PackingInstruction.P650], ids=["triple", "p650"]
)
@pytest.mark.rule("R-SHIP-04")
def test_the_table_refuses_un_3245_off_p904(
    *, packing: PackingInstruction, manager: User, gmo_approved: Any
) -> None:
    """Past the service: the check holds the pair in the table. A GMO request is regulated, so
    its package is a preparation first (#89), and the check refuses the preparation."""
    request = gmo_approved()
    contact = Contact.objects.create(lab=request.lab, name="Jan Odpovědný", phone="+420 555 000")
    with (
        pytest.raises(IntegrityError, match="distribution_shipmentpreparation_un3245_in_p904"),
        transaction.atomic(),
    ):
        ShipmentPreparation.objects.create(
            lab=request.lab,
            request=request,
            **UN3245_PACKAGE_FIELDS,
            packing_instruction=packing,
            responsible=contact,
            carrier="Example Courier",
            prepared_by=manager,
            prepared_at=timezone.now(),
        )


@pytest.mark.rule("R-SHIP-04")
def test_the_table_refuses_p904_off_un_3245(*, supply: Supply, approved: Any) -> None:
    """Past the service: an exempt shipment in P904 is refused by the same check."""
    request = approved(supply(vials=6))
    with (
        pytest.raises(IntegrityError, match="distribution_shipment_un3245_in_p904"),
        transaction.atomic(),
    ):
        shipment_row(request, packing_instruction=PackingInstruction.P904)


# The number a GMO travels under, which the records force where they say anything (#197).


@pytest.fixture
def gmo_approved(
    *,
    as_curator: AuditContext,
    curator: User,
    approver: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
) -> Any:
    """An approved request for one vial of a GMO strain whose records are `facts`, ready for a
    curator to prepare and a manager to confirm. The recipient's contained-use authorisation is
    recorded, so no gate blocks the line."""
    add_permit(curator, requester, PermitKind.GMO_CONTAINED_USE)

    def make(**facts: Any) -> DistributionRequest:
        strain = supply(mockia, restrictions=[GMO], vials=6, **facts)
        request = submit(curator, lab, requester, [(strain, 1)])
        accept_mtas(curator, request)
        return approve(approver, request, "The recipient holds a contained-use authorisation.")

    return make


UN3373_PACKAGE: dict[str, Any] = {
    "transport_class": TransportClass.UN3373,
    "classification_basis": ClassificationBasis.PROFESSIONAL_JUDGEMENT,
    "basis_note": "Not on the indicative list of Category A.",
    "packing_instruction": PackingInstruction.P650,
}
UN3245_PACKAGE: dict[str, Any] = {
    "transport_class": TransportClass.UN3245,
    "classification_basis": ClassificationBasis.GMO_NOT_INFECTIOUS,
    "packing_instruction": PackingInstruction.P904,
}


@pytest.mark.parametrize(
    ("facts", "said"),
    [
        (
            {"animal_pathogenicity": Pathogenicity.PATHOGENIC},
            "it is recorded as pathogenic to animals",
        ),
        ({"risk_group": 2}, "risk group 2 or higher is pathogenic to humans"),
    ],
)
@pytest.mark.rule("R-SHIP-10")
def test_a_gmo_recorded_as_a_pathogen_travels_as_un_3373_and_never_as_un_3245(
    *,
    facts: dict[str, Any],
    said: str,
    curator: User,
    manager: User,
    gmo_approved: Any,
) -> None:
    """Case one of three: the record says the culture is pathogenic to humans or to animals, so
    the package is an infectious substance and UN 3245 is refused."""
    request = gmo_approved(**facts)
    strain = request.lines.select_related("strain").get().strain
    error = refused(
        services.InvalidDistribution,
        "un3245_for_a_pathogen",
        lambda: prepare(curator, request, **UN3245_PACKAGE),
        attr="transport_class",
    )
    assert f"{strain.accession_number}: {said}" in error.detail
    assert "travels as UN 3373, Category B." in error.detail
    prepare(curator, request, **UN3373_PACKAGE)
    confirm(manager, request)
    assert Shipment.objects.get(request=request).transport_class == TransportClass.UN3373


@pytest.mark.rule("R-SHIP-10")
def test_a_gmo_recorded_as_pathogenic_to_neither_travels_as_un_3245_and_never_as_un_3373(
    *, curator: User, manager: User, gmo_approved: Any
) -> None:
    """Case two of three: risk group 1 and no pathogenicity known for animals, so the package is
    no infectious substance and UN 3373 is refused."""
    request = gmo_approved(animal_pathogenicity=Pathogenicity.NONE_KNOWN)
    error = refused(
        services.InvalidDistribution,
        "un3373_for_a_non_pathogen",
        lambda: prepare(curator, request, **UN3373_PACKAGE),
        attr="transport_class",
    )
    assert "travels as UN 3245." in error.detail
    prepare(curator, request, **UN3245_PACKAGE)
    confirm(manager, request)
    assert Shipment.objects.get(request=request).transport_class == TransportClass.UN3245


@pytest.mark.parametrize("package", [UN3245_PACKAGE, UN3373_PACKAGE], ids=["un3245", "un3373"])
@pytest.mark.rule("R-SHIP-10")
def test_a_gmo_of_unknown_pathogenicity_is_classified_by_the_shipper(
    *, package: dict[str, Any], curator: User, manager: User, gmo_approved: Any
) -> None:
    """Case three of three, and the common one: unknown is what most deposits record
    (R-RISK-05), so it is no statement that the culture is not infectious. The app forces
    neither number and refuses neither, and the shipper states the class with its basis. The
    exemption stays refused for a GMO line (R-SHIP-02)."""
    request = gmo_approved()
    refused(
        services.InvalidDistribution,
        "gmo_not_exempt",
        lambda: prepare(curator, request),
        attr="transport_class",
    )
    prepare(curator, request, **package)
    confirm(manager, request)
    shipment = Shipment.objects.get(request=request)
    assert shipment.transport_class == package["transport_class"]
    # The basis the shipper stated travels with the package, on the delivery note.
    note = ShipmentDocument.objects.get(shipment=shipment, kind="delivery_note")
    assert (
        f"Classification basis: {ClassificationBasis(shipment.classification_basis).label}"
        in note.text.splitlines()
    )


@pytest.mark.rule("R-SHIP-10")
def test_the_service_and_the_trigger_read_the_same_class_from_the_records(
    *,
    gmo_approved: Any,
    curator: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    """The one rule, both ways: `policy.recorded_transport_class` in Python and the SQL function
    the two shipment guards call. Remove either and the cases below disagree."""
    facts: list[dict[str, Any]] = [
        {},  # unknown on both sides: the shipper states the class
        {"animal_pathogenicity": Pathogenicity.NONE_KNOWN},
        {"animal_pathogenicity": Pathogenicity.PATHOGENIC},
        {"risk_group": 2},
        {"risk_group": 2, "animal_pathogenicity": Pathogenicity.NONE_KNOWN},
        # A plant pathogen is read by neither: the transport question asks about humans and
        # animals, and the wider plant half is the exemption's (R-SHIP-03).
        {
            "animal_pathogenicity": Pathogenicity.NONE_KNOWN,
            "plant_pathogenicity": Pathogenicity.PATHOGENIC,
        },
    ]
    requests = [gmo_approved(**one) for one in facts]
    # Two lines: one record that says nothing leaves the whole package to the shipper.
    pair = submit(
        curator,
        lab,
        requester,
        [
            (supply(mockia, restrictions=[GMO], vials=6, **facts[1]), 1),
            (supply(mockia, restrictions=[GMO], vials=6), 1),
        ],
    )
    for request in [*requests, pair]:
        strains = [line.strain for line in request.lines.select_related("strain").order_by("pk")]
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT distribution_recorded_transport_class(%s, %s)", ["public", request.pk]
            )
            (in_sql,) = cursor.fetchone()
        assert in_sql == recorded_transport_class(strains), request.label


# The form's rules, before anything is locked.


@pytest.mark.parametrize(
    ("changes", "attr", "code", "text"),
    [
        (
            {"classification_basis": ClassificationBasis.INDICATIVE_LIST},
            "classification_basis",
            "invalid",
            "Not on the indicative list of Category A is not a basis for"
            " Not subject to the dangerous goods rules (exempt).",
        ),
        (
            {
                "transport_class": TransportClass.UN3373,
                "packing_instruction": PackingInstruction.P650,
            },
            "classification_basis",
            "invalid",
            "Exempt: not pathogenic to humans or animals is not a basis for"
            " UN 3373, Biological substance, Category B.",
        ),
        (
            {
                "transport_class": TransportClass.UN3373,
                "classification_basis": ClassificationBasis.PROFESSIONAL_JUDGEMENT,
                "basis_note": "  ",
                "packing_instruction": PackingInstruction.P650,
            },
            "basis_note",
            "required",
            "Say what the judgement rests on.",
        ),
        (
            {
                "transport_class": TransportClass.UN3373,
                "classification_basis": ClassificationBasis.INDICATIVE_LIST,
            },
            "packing_instruction",
            "invalid",
            "UN 3373 is packed to P650.",
        ),
        (
            {"coolant": Coolant.DRY_ICE},
            "coolant_kg",
            "required",
            "Give the quantity of dry ice: it is marked on the package.",
        ),
        ({"coolant_kg": Decimal(1)}, "coolant", "invalid", "Choose the coolant of this quantity."),
        (
            {"coolant": Coolant.COLD_PACKS, "coolant_kg": Decimal(0)},
            "coolant_kg",
            "invalid",
            "Give more than 0 and at most 9999.99 kg.",
        ),
        (
            {"coolant": Coolant.COLD_PACKS, "coolant_kg": Decimal("10000")},
            "coolant_kg",
            "invalid",
            "Give more than 0 and at most 9999.99 kg.",
        ),
        (
            {"responsible": services.ContactInput("Jan Odpovědný", phone="call the lab")},
            "responsible_phone",
            "invalid",
            "Enter a phone number: digits, spaces, + ( ) and -.",
        ),
        (
            {"responsible": services.ContactInput(" ", phone="+420 555 000 111")},
            "responsible_name",
            "invalid",
            "Enter the responsible person.",
        ),
        ({"carrier": "  "}, "carrier", "invalid", "Enter the carrier."),
    ],
)
@pytest.mark.rule("R-SHIP-04")
def test_shipment_errors_name_their_field_and_change_nothing(
    *,
    changes: dict[str, Any],
    attr: str,
    code: str,
    text: str,
    curator: User,
    supply: Supply,
    approved: Any,
) -> None:
    """Each refusal with the exact text the form shows under its field."""
    request = approved(supply(vials=6))
    error = refused(
        services.InvalidDistribution, code, lambda: ship(curator, request, **changes), attr
    )
    assert error.detail == text


@pytest.mark.parametrize(
    ("coolant", "kg", "stored"),
    [
        (Coolant.DRY_ICE, Decimal("0.01"), Decimal("0.01")),
        (Coolant.DRY_ICE, Decimal("0.5"), Decimal("0.50")),
        (Coolant.COLD_PACKS, Decimal("9999.99"), Decimal("9999.99")),
    ],
)
@pytest.mark.rule("R-SHIP-04")
def test_a_coolant_quantity_above_0_and_up_to_the_limit_is_accepted(
    *, coolant: str, kg: Decimal, stored: Decimal, curator: User, supply: Supply, approved: Any
) -> None:
    """The bounds themselves: the least the form takes (two places) and the limit."""
    request = approved(supply(vials=6))
    ship(curator, request, coolant=coolant, coolant_kg=kg)
    assert Shipment.objects.get(request=request).coolant_kg == stored


# Exhausted: a distribution batch with no vial left available or reserved.


def test_shipping_the_last_vials_exhausts_the_batch_with_a_reason(
    *, curator: User, supply: Supply, approved: Any
) -> None:
    strain = supply(vials=6)
    request = approved(strain, len(free(strain)))
    start = last_pk()
    ship(curator, request)
    batch = batch_of(strain)
    assert batch.status == BatchStatus.EXHAUSTED
    assert batch.status_reason == (
        f"No vial is left to distribute after request {request.label} was shipped."
    )
    [event] = [e for e in events_since(start) if e.event_type == "batch_status_changed"]
    assert (event.changes["status"], event.strain_id, event.reason) == (
        ["released", "exhausted"],
        strain.public_id,
        batch.status_reason,
    )


def test_a_batch_with_a_vial_left_available_stays_released(
    *, curator: User, supply: Supply, approved: Any
) -> None:
    strain = supply(vials=6)
    request = approved(strain, len(free(strain)) - 1)
    start = last_pk()
    ship(curator, request)
    assert batch_of(strain).status == BatchStatus.RELEASED
    assert "batch_status_changed" not in [e.event_type for e in events_since(start)]


def test_a_vial_reserved_for_another_request_keeps_the_batch_open(
    *, curator: User, supply: Supply, approved: Any
) -> None:
    strain = supply(vials=6)
    left = len(free(strain))
    first, second = approved(strain, left - 1), approved(strain, 1)
    ship(curator, first)
    assert batch_of(strain).status == BatchStatus.RELEASED
    ship(curator, second)
    assert batch_of(strain).status == BatchStatus.EXHAUSTED


def test_a_quarantined_or_lost_vial_does_not_keep_the_batch_open(
    *, curator: User, supply: Supply, approved: Any
) -> None:
    strain = supply(vials=6)
    quarantined, lost = free(strain)[-2:]
    with as_actor(curator):
        for vial, status in ((quarantined, VialStatus.QUARANTINED), (lost, VialStatus.LOST)):
            lineage.vial_transition(
                access=access_for(curator), vial=vial, status=status, reason="Seen on the bench."
            )
    ship(curator, approved(strain, len(free(strain))))
    assert batch_of(strain).status == BatchStatus.EXHAUSTED


def test_a_seed_batch_is_never_exhausted_by_a_shipment(*, curator: User, supply: Supply) -> None:
    """The seed stock never leaves (D15), so a shipment never empties it: the rule refuses a
    seed batch even with no vial left, whoever calls it."""
    strain = supply(vials=6)
    with as_actor(curator):
        seed = preserve(
            curator,
            Passage.objects.get(strain=strain, number=0),
            vial_count=1,
            purpose=Purpose.SEED,
        )
        for vial in Vial.objects.filter(batch=seed):
            lineage.vial_transition(
                access=access_for(curator), vial=vial, status=VialStatus.CONSUMED, reason="Revived."
            )
        locked = Batch.objects.select_related("strain").get(pk=seed.pk)
        assert lineage.batch_exhaust_if_emptied_locked(batch=locked, reason="r") is False
    assert Batch.objects.get(pk=seed.pk).status == BatchStatus.PENDING_CHECK


# The database: a shipment frozen and complete, whoever writes.


def shipment_row(request: DistributionRequest, **changes: Any) -> Shipment:
    contact = Contact.objects.create(lab=request.lab, name="Jan Odpovědný", phone="+420 555 000")
    values: dict[str, Any] = {
        "lab": request.lab,
        "request": request,
        "transport_class": TransportClass.NOT_SUBJECT,
        "classification_basis": ClassificationBasis.EXEMPT_NON_PATHOGENIC,
        "classified_by": request.submitted_by,
        "classified_at": timezone.now(),
        "packing_instruction": PackingInstruction.TRIPLE,
        "responsible": contact,
        "carrier": "Example Courier",
        "shipped_by": request.submitted_by,
        "shipped_at": timezone.now(),
        **changes,
    }
    return Shipment.objects.create(**values)


def sql(statement: str, params: list[Any]) -> None:
    with connection.cursor() as cursor:
        cursor.execute(statement, params)


def at_commit() -> None:
    """Runs the deferred checks now: a test's transaction never commits."""
    sql("SET CONSTRAINTS ALL IMMEDIATE", [])


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        (
            {"classification_basis": ClassificationBasis.INDICATIVE_LIST},
            "distribution_shipment_class_and_basis",
        ),
        (
            {
                "transport_class": TransportClass.UN3373,
                "classification_basis": ClassificationBasis.EXEMPT_INACTIVATED,
                "packing_instruction": PackingInstruction.P650,
            },
            "distribution_shipment_class_and_basis",
        ),
        ({"transport_class": "un2814"}, "distribution_shipment_class_and_basis"),
        (
            {"classification_basis": ClassificationBasis.GMO_NOT_INFECTIOUS},
            "distribution_shipment_class_and_basis",
        ),
        (
            {
                "transport_class": TransportClass.UN3373,
                "classification_basis": ClassificationBasis.PROFESSIONAL_JUDGEMENT,
                "packing_instruction": PackingInstruction.P650,
            },
            "distribution_shipment_judgement_has_note",
        ),
        (
            {
                "transport_class": TransportClass.UN3373,
                "classification_basis": ClassificationBasis.INDICATIVE_LIST,
            },
            "distribution_shipment_un3373_in_p650",
        ),
        ({"packing_instruction": "pi620"}, "distribution_shipment_un3373_in_p650"),
        ({"coolant": Coolant.DRY_ICE}, "distribution_shipment_coolant_quantity"),
        ({"coolant_kg": Decimal(1)}, "distribution_shipment_coolant_quantity"),
        (
            {"coolant": Coolant.COLD_PACKS, "coolant_kg": Decimal(0)},
            "distribution_shipment_coolant_quantity",
        ),
        ({"coolant": "helium"}, "distribution_shipment_coolant_quantity"),
        ({"carrier": " Courier"}, "distribution_shipment_carrier_trimmed"),
        ({"tracking_number": "EX1 "}, "distribution_shipment_tracking_trimmed"),
    ],
)
@pytest.mark.rule("R-SHIP-02", "R-SHIP-04")
def test_the_table_refuses_a_shipment_the_rules_refuse(
    *, changes: dict[str, Any], constraint: str, supply: Supply, approved: Any
) -> None:
    request = approved(supply(vials=6))
    with pytest.raises(IntegrityError, match=constraint), transaction.atomic():
        shipment_row(request, **changes)


@pytest.mark.rule("R-SHIP-02")
def test_the_table_refuses_un_3245_with_no_gmo_line_and_on_a_basis_not_its_own(
    *, manager: User, supply: Supply, approved: Any, gmo_approved: Any
) -> None:
    """Past the service: the guards refuse UN 3245 for a request with no GMO line (#125), and for
    a GMO line the check holds UN 3245 to its own basis."""
    plain = approved(supply(vials=6))
    with (
        pytest.raises(IntegrityError, match="UN 3245 is for a genetically modified micro-organism"),
        transaction.atomic(),
    ):
        shipment_row(plain, **UN3245_PACKAGE)
    request = gmo_approved()
    contact = Contact.objects.create(lab=request.lab, name="Jan Odpovědný", phone="+420 555 000")
    with (
        pytest.raises(IntegrityError, match="distribution_shipmentpreparation_class_and_basis"),
        transaction.atomic(),
    ):
        ShipmentPreparation.objects.create(
            lab=request.lab,
            request=request,
            **(
                UN3245_PACKAGE | {"classification_basis": ClassificationBasis.EXEMPT_NON_PATHOGENIC}
            ),
            responsible=contact,
            carrier="Example Courier",
            prepared_by=manager,
            prepared_at=timezone.now(),
        )


@pytest.mark.rule("R-SHIP-02", "R-SHIP-10")
def test_the_table_refuses_a_gmo_package_the_records_do_not_allow(
    *, curator: User, manager: User, gmo_approved: Any
) -> None:
    """Past the service, with QuerySet, raw SQL or psql: the shipment guard and the preparation
    guard ask the same rule of the same SQL function."""
    request = gmo_approved(animal_pathogenicity=Pathogenicity.PATHOGENIC)
    forced = "travels under the number the records of its request force"
    with pytest.raises(IntegrityError, match=forced), transaction.atomic():
        shipment_row(request, **UN3245_PACKAGE)
    with (
        pytest.raises(IntegrityError, match="not exempt from the transport rules"),
        transaction.atomic(),
    ):
        shipment_row(request)
    contact = Contact.objects.create(lab=request.lab, name="Jan Odpovědný", phone="+420 555 000")
    with pytest.raises(IntegrityError, match=forced), transaction.atomic():
        ShipmentPreparation.objects.create(
            lab=request.lab,
            request=request,
            **UN3245_PACKAGE,
            responsible=contact,
            carrier="Example Courier",
            prepared_by=manager,
            prepared_at=timezone.now(),
        )
    # What the records allow goes through the same guards.
    prepare(curator, request, **UN3373_PACKAGE)
    assert open_preparation(request).transport_class == TransportClass.UN3373


@pytest.mark.rule("R-DIST-16")
def test_the_table_refuses_a_quarantine_pest_package_without_its_isolation_facility(
    *,
    curator: User,
    manager: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    """Past the service, with QuerySet, raw SQL or psql: the shipment guard and the preparation
    guard ask the same rule of the same SQL function, on the Czech day of the row's own time.

    The request is approved while the authorisation holds, and the authorisation ends the same
    day, which is what the gates read again on the ship day (R-DIST-14)."""
    strain = supply(mockia, restrictions=[QUARANTINE], vials=6)
    add_permit(curator, requester, PermitKind.PLANT_HEALTH_LOA)
    facility = add_permit(curator, requester, PermitKind.PLANT_HEALTH_ISOLATION)
    request = submit(curator, lab, requester, [(strain, 1)])
    accept_mtas(curator, request)
    approve(manager, request, "The letter of authority is in hand.")
    with as_actor(curator):
        services.permit_end(
            access=access_for(curator),
            permit=facility,
            ended_on=permit_today(),
            reason="revoked",
        )
    missing = "authorisation of an isolation facility is recorded"
    with pytest.raises(IntegrityError, match=missing), transaction.atomic():
        shipment_row(request)
    contact = Contact.objects.create(lab=request.lab, name="Jan Odpovědný", phone="+420 555 000")
    with pytest.raises(IntegrityError, match=missing), transaction.atomic():
        ShipmentPreparation.objects.create(
            lab=request.lab,
            request=request,
            transport_class=TransportClass.NOT_SUBJECT,
            classification_basis=ClassificationBasis.EXEMPT_NON_PATHOGENIC,
            packing_instruction=PackingInstruction.TRIPLE,
            responsible=contact,
            carrier="Example Courier",
            prepared_by=manager,
            prepared_at=timezone.now(),
        )
    # Recorded again, and the same guards let the package through.
    add_permit(
        curator,
        requester,
        PermitKind.PLANT_HEALTH_ISOLATION,
        reference="ÚKZÚZ/DEV/IZ/2 (invented example)",
    )
    prepare(curator, request)
    assert open_preparation(request).request_id == request.pk


def test_a_shipment_and_its_vials_never_change_or_go(
    *, curator: User, supply: Supply, approved: Any
) -> None:
    request = approved(supply(vials=6))
    ship(curator, request)
    shipment = Shipment.objects.get(request=request)
    for statement in (
        "UPDATE distribution_shipment SET carrier = 'Other' WHERE id = %s",
        "DELETE FROM distribution_shipment WHERE id = %s",
    ):
        with pytest.raises(IntegrityError, match="a shipment never changes"), transaction.atomic():
            sql(statement, [shipment.pk])
    for statement in (
        "UPDATE distribution_shipmentvial SET line_id = line_id WHERE shipment_id = %s",
        "DELETE FROM distribution_shipmentvial WHERE shipment_id = %s",
    ):
        with pytest.raises(IntegrityError, match="never change"), transaction.atomic():
            sql(statement, [shipment.pk])


def test_a_shipment_sends_only_vials_its_request_reserved(*, supply: Supply, approved: Any) -> None:
    strain = supply(vials=6)
    request, other = approved(strain), approved(strain)
    # Rolled back at the end: the shipment is left incomplete, which the check at commit refuses.
    with transaction.atomic():
        shipment = shipment_row(request)
        line = request.lines.get()
        [mine], [theirs], spare = reserved(request), reserved(other), free(strain)[0]
        for vial in (theirs, spare):
            with (
                pytest.raises(IntegrityError, match="sends a vial its request reserved"),
                transaction.atomic(),
            ):
                ShipmentVial.objects.create(shipment=shipment, line=line, vial=vial)
        ShipmentVial.objects.create(shipment=shipment, line=line, vial=mine)
        with pytest.raises(IntegrityError, match="duplicate key"), transaction.atomic():
            ShipmentVial.objects.create(shipment=shipment, line=line, vial=mine)
        transaction.set_rollback(True)


def test_a_reservation_ends_as_shipped_only_with_its_vial_in_a_shipment(
    *, supply: Supply, approved: Any
) -> None:
    request = approved(supply(vials=6))
    reservation = VialReservation.objects.get(line__request=request)
    with (
        pytest.raises(IntegrityError, match="ends as shipped with its vial in a shipment"),
        transaction.atomic(),
    ):
        sql(
            "UPDATE distribution_vialreservation SET ended_at = reserved_at,"
            " ended_by_id = reserved_by_id, end_reason = 'shipped' WHERE id = %s",
            [reservation.pk],
        )


def test_at_commit_a_vial_is_distributed_only_in_a_shipment(
    *, supply: Supply, approved: Any
) -> None:
    request = approved(supply(vials=6))
    [vial] = reserved(request)
    sql(
        "UPDATE distribution_vialreservation SET ended_at = reserved_at,"
        " ended_by_id = reserved_by_id, end_reason = 'cancelled' WHERE vial_id = %s",
        [vial.pk],
    )
    sql(
        "UPDATE lineage_vial SET status = 'distributed', status_changed_at = now() WHERE id = %s",
        [vial.pk],
    )
    with pytest.raises(IntegrityError, match="distributed only in a shipment"):
        at_commit()


def test_at_commit_a_shipment_holds_every_vial_its_request_reserved(
    *, supply: Supply, approved: Any
) -> None:
    """Two reserved vials, one shipped and one let go: the request cannot be shipped so."""
    request = approved(supply(vials=6), 2)
    shipment = shipment_row(request)
    line = request.lines.get()
    sent, kept = reserved(request)
    ShipmentVial.objects.create(shipment=shipment, line=line, vial=sent)
    for vial, end in ((sent, "shipped"), (kept, "cancelled")):
        sql(
            "UPDATE distribution_vialreservation SET ended_at = reserved_at,"
            " ended_by_id = reserved_by_id, end_reason = %s WHERE vial_id = %s",
            [end, vial.pk],
        )
    sql(
        "UPDATE lineage_vial SET status = 'distributed', status_changed_at = now() WHERE id = %s",
        [sent.pk],
    )
    sql("UPDATE lineage_vial SET status = 'available' WHERE id = %s", [kept.pk])
    sql(
        "UPDATE distribution_distributionrequest SET status = 'shipped' WHERE id = %s", [request.pk]
    )
    with pytest.raises(IntegrityError, match="sends every vial its request reserved"):
        at_commit()


def test_at_commit_a_shipment_is_of_a_shipped_request(*, supply: Supply, approved: Any) -> None:
    """Every vial sent and distributed, every reservation ended as shipped: the request must
    still say shipped."""
    request = approved(supply(vials=6))
    shipment = shipment_row(request)
    [vial] = reserved(request)
    ShipmentVial.objects.create(shipment=shipment, line=request.lines.get(), vial=vial)
    sql(
        "UPDATE distribution_vialreservation SET ended_at = reserved_at,"
        " ended_by_id = reserved_by_id, end_reason = 'shipped' WHERE vial_id = %s",
        [vial.pk],
    )
    sql(
        "UPDATE lineage_vial SET status = 'distributed', status_changed_at = now() WHERE id = %s",
        [vial.pk],
    )
    with pytest.raises(IntegrityError, match="sends every vial its request reserved"):
        at_commit()


def test_at_commit_the_reservation_of_a_shipped_vial_ended_as_shipped(
    *, supply: Supply, approved: Any
) -> None:
    """The vial sent and distributed, the request shipped, but its reservation ended as if the
    request had been cancelled."""
    request = approved(supply(vials=6))
    shipment = shipment_row(request)
    [vial] = reserved(request)
    ShipmentVial.objects.create(shipment=shipment, line=request.lines.get(), vial=vial)
    sql(
        "UPDATE distribution_vialreservation SET ended_at = reserved_at,"
        " ended_by_id = reserved_by_id, end_reason = 'cancelled' WHERE vial_id = %s",
        [vial.pk],
    )
    sql(
        "UPDATE lineage_vial SET status = 'distributed', status_changed_at = now() WHERE id = %s",
        [vial.pk],
    )
    sql(
        "UPDATE distribution_distributionrequest SET status = 'shipped' WHERE id = %s", [request.pk]
    )
    with pytest.raises(IntegrityError, match="sends every vial its request reserved"):
        at_commit()


def test_the_request_event_never_holds_the_responsible_person(
    *, as_curator: AuditContext, supply: Supply, approved: Any
) -> None:
    """Whatever a service passes: the registry masks the field (PERSONAL_FIELDS)."""
    request = approved(supply(vials=6))
    record_event(
        REQUEST_SHIPPED,
        Change(
            "distribution_request",
            request.public_id,
            {"responsible": "Jan Odpovědný"},
            lab_id=request.lab_id,
        ),
    )
    assert AuditEvent.objects.order_by("-pk").first().changes == {"responsible": "changed"}  # type: ignore[union-attr]


def test_a_shipped_request_still_counts_against_its_letter_of_authority(
    *,
    manager: User,
    curator: User,
    approver: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
    approved: Any,
) -> None:
    """A letter that allows one sending: while the first request's shipment waits for the
    second person, and once it is confirmed, a second request is blocked."""
    strain = supply(mockia, restrictions=[QUARANTINE], vials=6)
    add_permit(curator, requester, PermitKind.PLANT_HEALTH_ISOLATION)
    add_permit(curator, requester, PermitKind.PLANT_HEALTH_LOA, sendings_allowed=1)
    first = approved(strain, by=manager, reason="The letter allows it.")
    second = submit(curator, lab, requester, [(strain, 1)])
    accept_mtas(curator, second)
    prepare(curator, first)
    assert {f.code for f in evaluate(second, permit_today()).blockers} == {"loa_exhausted"}
    confirm(approver, first)
    first.refresh_from_db()
    assert first.status == RequestStatus.SHIPPED
    assert {f.code for f in evaluate(second, permit_today()).blockers} == {"loa_exhausted"}


def test_a_shipment_through_the_service_passes_the_checks_at_commit(
    *, curator: User, supply: Supply, approved: Any
) -> None:
    request = approved(supply(vials=6), 2)
    ship(curator, request)
    at_commit()  # raises if a deferred check fails
    assert AuditEvent.objects.filter(event_type="request_shipped").count() == 1


@pytest.mark.rule("R-DIST-14")
def test_the_ship_day_is_a_czech_day(*, curator: User, supply: Supply, approved: Any) -> None:
    """23:30 UTC on 31 December is already 1 January in Prague."""
    request = approved(supply(vials=6))
    year = timezone.now().year + 1  # the vials are reserved now, so the shipment comes later
    with time_machine.travel(datetime(year, 12, 31, 23, 30, tzinfo=UTC), tick=False):
        start = last_pk()
        ship(curator, request)
    [event] = [e for e in events_since(start) if e.event_type == "request_shipped"]
    assert event.changes["shipped_on"] == [None, date(year + 1, 1, 1).isoformat()]


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_an_erased_responsible_person_stays_only_in_the_documents_sent(
    *, curator: User, viewer: User, supply: Supply, approved: Any
) -> None:
    """The responsible person of a shipment is a contact (D11): shipped through the API with a
    marker in the name and a phone number of its own, then erased with erase_contact. The
    shipment row holds only the contact's id, and the events say "changed". The delivery note
    printed both and is kept as sent (#90, ADR 0009): the erasure does not rewrite it."""
    phone = "+420 731 908 246"
    request = approved(supply(vials=6))
    response = logged_in(curator).post(
        f"{REQUESTS_URL}{request.public_id}/ship/",
        {
            "transport_class": "not_subject",
            "classification_basis": "exempt_non_pathogenic",
            "packing_instruction": "triple_packaging",
            "responsible_name": f"{MARK} Jan",
            "responsible_phone": phone,
            "carrier": "Example Courier (invented example)",
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    sent = "public.distribution_shipmentdocument.text"
    assert marker_hits() == ["public.deposits_contact.name", sent]
    assert marker_hits(phone) == ["public.deposits_contact.phone", sent]
    note = ShipmentDocument.objects.get(shipment__request=request).text
    with system():
        staff = users.superuser_create(username="root", password=None, reason="first admin")
    contact = Shipment.objects.get(request=request).responsible
    call_command(
        "erase_contact", str(contact.public_id), "--by", staff.username, "--reason", REASON
    )
    assert marker_hits() == marker_hits(phone) == [sent]
    assert ShipmentDocument.objects.get(shipment__request=request).text == note
    shown = logged_in(curator).get(f"{REQUESTS_URL}{request.public_id}/").json()["shipment"]
    assert (shown["responsible_name"], shown["responsible_phone"]) == ("", "")


# What a shipment says and records, word for word (#308).

GMO_REASON = "The recipient holds a contained-use authorisation."
IN_SCOPE: dict[str, Any] = {
    "abs_scope": AbsScope.IN_SCOPE,
    "country_of_origin": "CZ",
    "collection_date": "2024-05",
    "pic_reference": "PIC/DEV/8 (invented example)",
    "mat_reference": "MAT/DEV/8 (invented example)",
    "ircc": "ABSCH-IRCC-XX-8 (invented example)",
    "mat_uses": [Use.RESEARCH_NONCOMMERCIAL],
}


def approved_lines(
    curator: User,
    lab: Lab,
    requester: Requester,
    strains: list[Strain],
    *,
    by: User | None = None,
    reason: str = "",
    **changes: Any,
) -> DistributionRequest:
    """An approved request for one vial of each strain, in the order given."""
    request = submit(curator, lab, requester, [(s, 1) for s in strains], **changes)
    accept_mtas(curator, request)
    return approve(by or curator, request, reason)


@pytest.mark.rule("R-SHIP-03")
def test_the_exempt_refusal_names_each_pathogen_in_one_sentence(
    *,
    as_curator: AuditContext,
    curator: User,
    manager: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
) -> None:
    human = supply(vials=6, risk_group=2)
    animal = supply(vials=6, animal_pathogenicity=Pathogenicity.PATHOGENIC)
    request = approved_lines(
        curator, lab, requester, [human, animal], by=manager, reason="No work permit is needed."
    )
    error = refused(
        services.InvalidDistribution,
        "not_exempt",
        lambda: ship(curator, request),
        attr="classification_basis",
    )
    assert error.detail == (
        f"{human.accession_number}: risk group 2 or higher is pathogenic to humans;"
        f" {animal.accession_number}: it is recorded as pathogenic to animals."
        " The culture is not exempt as non-pathogenic."
    )


@pytest.mark.rule("R-SHIP-02")
def test_the_gmo_exemption_refusal_names_every_gmo_strain(
    *,
    as_curator: AuditContext,
    curator: User,
    approver: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    add_permit(curator, requester, PermitKind.GMO_CONTAINED_USE)
    first, second = (supply(mockia, restrictions=[GMO], vials=6) for _ in range(2))
    request = approved_lines(
        curator, lab, requester, [first, second], by=approver, reason=GMO_REASON
    )
    error = refused(
        services.InvalidDistribution,
        "gmo_not_exempt",
        lambda: prepare(curator, request),
        attr="transport_class",
    )
    assert error.detail == (
        f"{first.accession_number}, {second.accession_number}: a genetically modified organism"
        " is not exempt from the transport rules. It travels as UN 3245 when it is not an"
        " infectious substance, else as UN 3373."
    )


@pytest.mark.rule("R-SHIP-10")
def test_the_un_3245_refusal_names_each_pathogen_in_one_sentence(
    *,
    as_curator: AuditContext,
    curator: User,
    approver: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    add_permit(curator, requester, PermitKind.GMO_CONTAINED_USE)
    human = supply(mockia, restrictions=[GMO], vials=6, risk_group=2)
    animal = supply(
        mockia, restrictions=[GMO], vials=6, animal_pathogenicity=Pathogenicity.PATHOGENIC
    )
    request = approved_lines(
        curator, lab, requester, [human, animal], by=approver, reason=GMO_REASON
    )
    error = refused(
        services.InvalidDistribution,
        "un3245_for_a_pathogen",
        lambda: prepare(curator, request, **UN3245_PACKAGE),
        attr="transport_class",
    )
    assert error.detail == (
        f"{human.accession_number}: risk group 2 or higher is pathogenic to humans;"
        f" {animal.accession_number}: it is recorded as pathogenic to animals."
        " The package is an infectious substance, so a genetically modified organism in it"
        " travels as UN 3373, Category B."
    )


@pytest.mark.rule("R-SHIP-10")
def test_the_un_3373_refusal_for_a_non_pathogen_says_why_word_for_word(
    *, curator: User, gmo_approved: Any
) -> None:
    request = gmo_approved(animal_pathogenicity=Pathogenicity.NONE_KNOWN)
    error = refused(
        services.InvalidDistribution,
        "un3373_for_a_non_pathogen",
        lambda: prepare(curator, request, **UN3373_PACKAGE),
        attr="transport_class",
    )
    assert error.detail == (
        "Every strain of this request is recorded as pathogenic to neither humans nor animals,"
        " so the package is no infectious substance: a genetically modified organism in it"
        " travels as UN 3245."
    )


def test_every_blocker_on_the_ship_day_is_said_in_one_refusal(
    *, as_curator: AuditContext, curator: User, lab: Lab, requester: Requester, supply: Supply
) -> None:
    strains = [supply(vials=6), supply(vials=6)]
    request = approved_lines(curator, lab, requester, strains)
    with as_actor(curator):
        for strain in strains:
            lineage.batch_hold(
                access=access_for(curator), batch=batch_of(strain), reason="Contamination seen."
            )
    blockers = evaluate(request, permit_today()).blockers
    assert len(blockers) == 2
    error = refused(services.ShipmentBlocked, "shipment_blocked", lambda: ship(curator, request))
    assert error.detail == " ".join(f.sentence for f in blockers)


@pytest.mark.rule("R-DIST-03")
def test_approving_again_is_asked_with_every_new_finding_in_one_refusal(
    *,
    as_curator: AuditContext,
    curator: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    exempli: Taxon,
) -> None:
    add_permit(curator, requester, PermitKind.PATHOGEN_WORK_PERMIT, risk_group=3)
    strains = [supply(exempli, vials=6, risk_group=2) for _ in range(2)]
    request = approved_lines(curator, lab, requester, strains, containment_level=3)
    with as_actor(curator):
        for strain in strains:
            strain_services.strain_set_risk_group(
                access=access_for(curator),
                strain=strain,
                risk_group=3,
                basis="A new identification (invented example).",
                reason="Identified again.",
            )
    new = undecided(evaluate(request, permit_today()), request)
    assert len(new) == 2
    error = refused(services.ApproveAgain, "approve_again", lambda: ship(curator, request))
    assert error.detail == (
        "Since the approval: "
        + " ".join(f.sentence for f in new)
        + " A manager approves the request again."
    )


def test_a_session_that_checks_at_once_still_ships(
    *, curator: User, supply: Supply, approved: Any
) -> None:
    """The shipment is written before its vials and documents: the service defers those checks
    to the commit, also in a session that set every check immediate."""
    request = approved(supply(vials=6))
    at_commit()
    ship(curator, request)
    at_commit()
    assert Shipment.objects.filter(request=request).count() == 1


def test_the_shipment_events_record_the_package_its_lines_and_its_documents(
    *, as_curator: AuditContext, curator: User, lab: Lab, requester: Requester, supply: Supply
) -> None:
    """The request event holds every fact of the package, each line event its vials, each
    document event its kind and SHA-256; each under the lab, a line's under its strain."""
    plain, in_scope = supply(vials=6), supply(vials=6, **IN_SCOPE)
    request = approved_lines(curator, lab, requester, [plain, in_scope])
    vials = {
        strain.pk: [
            str(r.vial.public_id)
            for r in VialReservation.objects.filter(line__request=request, line__strain=strain)
            .select_related("vial")
            .order_by("vial_id")
        ]
        for strain in (plain, in_scope)
    }
    start = last_pk()
    ship(curator, request, coolant=Coolant.DRY_ICE, coolant_kg=Decimal("2.5"))
    shipment = Shipment.objects.get(request=request)
    sent = str(shipment.public_id)
    recorded = events_since(start)
    assert {e.lab_id for e in recorded} == {lab.pk}

    lines = [e for e in recorded if e.event_type == "request_line_shipped"]
    assert [(e.strain_id, e.changes) for e in lines] == [
        (strain.public_id, {"shipment": [None, sent], "vials": [None, vials[strain.pk]]})
        for strain in (plain, in_scope)
    ]
    (event,) = (e for e in recorded if e.event_type == "request_shipped")
    assert event.changes == {
        "status": ["approved", "shipped"],
        "shipment": [None, sent],
        "shipped_on": [None, permit_today().isoformat()],
        "transport_class": [None, "not_subject"],
        "classification_basis": [None, "exempt_non_pathogenic"],
        "basis_note": [None, ""],
        "packing_instruction": [None, "triple_packaging"],
        "coolant": [None, "dry_ice"],
        "coolant_kg": [None, "2.50"],
        "responsible": "changed",
        "carrier": [None, "Example Courier (invented example)"],
        "tracking_number": [None, "EX123456789CZ"],
    }
    documents = {(d.kind, d.line_id): d for d in ShipmentDocument.objects.filter(shipment=shipment)}
    in_scope_line = request.lines.get(strain=in_scope)
    assert sorted(documents, key=str) == sorted(
        [("delivery_note", None), ("abs_sheet", in_scope_line.pk)], key=str
    )
    assert [
        (e.strain_id, e.changes) for e in recorded if e.event_type == "shipment_document_generated"
    ] == [
        (
            None if line is None else in_scope.public_id,
            {
                "kind": [None, kind],
                "shipment": [None, sent],
                "text_sha256": [None, documents[kind, line].text_sha256],
            },
        )
        for kind, line in [("delivery_note", None), ("abs_sheet", in_scope_line.pk)]
    ]


def test_a_shipment_with_no_coolant_records_no_quantity(
    *, curator: User, supply: Supply, approved: Any
) -> None:
    request = approved(supply(vials=6))
    start = last_pk()
    ship(curator, request)
    (event,) = (e for e in events_since(start) if e.event_type == "request_shipped")
    assert (event.changes["coolant"], event.changes["coolant_kg"]) == ([None, ""], [None, None])


def test_shipping_reads_its_lines_and_vials_in_a_fixed_number_of_queries(
    *,
    as_curator: AuditContext,
    curator: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    query_baseline: QueryBaseline,
) -> None:
    """Two lines of one vial each: a strain read per line or per vial shows in the count."""
    request = approved_lines(curator, lab, requester, [supply(vials=6), supply(vials=6)])
    fresh = DistributionRequest.objects.get(pk=request.pk)
    with as_actor(curator), query_baseline("request_ship"):
        services.request_ship(access=access_for(curator), request=fresh, data=shipment_input())


# The register line of a shipment (#171).


@pytest.mark.rule("R-REG-01")
def test_a_shipment_writes_an_issue_line_naming_the_recipient_and_the_delivery_note(
    *,
    manager: User,
    curator: User,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
    approved: Any,
) -> None:
    """Annex 3 of decree 474/2002 Sb.: Výdej, Dodavatel - Příjemce (název, sídlo, IČO), Druh a
    číslo dokladu. The RAT strain's sheet gets one issue line for the vials that left."""
    strain = supply(mockia, restrictions=[RAT])
    add_permit(curator, requester, PermitKind.SUJB_RAT_NOTICE)
    request = approved(strain, 2, by=manager, reason="A notified requester.")
    prepare(manager, request)  # the approver may prepare, another person confirms (#89)
    confirm(curator, request)
    request.refresh_from_db()
    line = RegisterLine.objects.filter(lab_id=strain.lab_id).order_by("pk").last()
    assert line is not None
    assert (line.kind, line.received, line.issued, line.vials) == (
        RegisterLineKind.ISSUE,
        None,
        Decimal(2),
        2,
    )
    assert line.counterparty == (
        "Example Institute of Microbiology, Vzorová 12, 602 00 Brno, IČO 00000001"
    )
    assert line.document == f"Delivery note of request {request.label}"
    assert line.note == f"Shipped with request {request.label}."
    assert line.sheet.agent_key == "cz-474-2002:annex-2 I.II 4"
