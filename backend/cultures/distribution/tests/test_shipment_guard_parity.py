"""The shipment guards restate Python rules by hand (ADR 0010, #125): which strain is regulated
(regulating_restrictions()), which package facts a confirmation repeats from its preparation
(PACKAGE_FIELDS), who may not confirm (request_confirm_shipment, #417) and which transport class
a GMO line may travel under (_check_gmo). These tests are built from the Python side and ask the
service and the table the same question, so a change on one side that the other does not follow
fails here, in either direction."""

from collections.abc import Callable
from decimal import Decimal
from itertools import combinations
from typing import Any
from unittest import mock

import pytest
from django.db import IntegrityError, models, transaction
from django.utils import timezone

from cultures.biosafety.models import RestrictionKind
from cultures.biosafety.policy import permit_today
from cultures.biosafety.selectors import list_entry
from cultures.core.exceptions import DomainError
from cultures.deposits.models import Contact
from cultures.distribution import services
from cultures.distribution.models import (
    BASES,
    PACKAGE_FIELDS,
    ClassificationBasis,
    Coolant,
    DistributionRequest,
    Package,
    PackingInstruction,
    PermitKind,
    Shipment,
    ShipmentPreparation,
    TransportClass,
)
from cultures.distribution.services.shipment import _check_gmo
from cultures.labs.access import access_for
from cultures.strains import services as strains
from cultures.strains.models import Pathogenicity, Strain, StrainRestriction
from cultures.strains.selectors import regulating_restrictions
from cultures.strains.tests.conftest import DUAL_USE, end_restriction
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .support import (
    Regulated,
    Supply,
    accept_mtas,
    add_permit,
    approve,
    as_actor,
    confirm,
    open_preparation,
    prepare,
    shipment_input,
    submit,
    withdraw,
)
from .test_approve_again import approve_again
from .test_two_person import confirmation_row

pytestmark = pytest.mark.django_db

ONE_STEP_REFUSED = "a regulated strain leaves only with a confirmed preparation"
NOT_AS_PREPARED = "a confirmed shipment is what was prepared"


class Kept(Exception):
    """Rolls back a savepoint whose insert the table accepted."""


def refused_by_the_table(message: str | tuple[str, ...], insert: Callable[[], Any]) -> bool:
    """True when the insert fails with the trigger's message (one of them), False when the table
    takes it (then the row is rolled back). Any other refusal is a broken test, not an answer."""
    messages = (message,) if isinstance(message, str) else message
    try:
        with transaction.atomic():
            insert()
            raise Kept
    except Kept:
        return False
    except IntegrityError as error:
        assert any(one in str(error) for one in messages), error
        return True


def refused_by_the_service(error: type[Exception], call: Callable[[], Any]) -> bool:
    """True when the service raises `error`, False when it raises nothing or refuses for another
    rule (that is not this rule's answer). Whatever it wrote is rolled back."""
    try:
        with transaction.atomic():
            call()
            raise Kept
    except error:
        return True
    except (Kept, DomainError):
        return False


# Regulated: every case regulating_restrictions() tells apart, plus cases it might be widened to.

REFERENCES = {
    RestrictionKind.CZ_VRAT: ("annex-1 I.II 2", "", None),
    RestrictionKind.CZ_RAT: ("annex-2 I.II 4", "", None),
    RestrictionKind.DUAL_USE: ("1C351.c", "(EU) 2025/2003", None),
    RestrictionKind.QUARANTINE_PEST: ("B.2.2", "", None),
    RestrictionKind.GMO: ("E. coli K-12 pUC19 (test GMO)", "", 1),
}
CASES = [
    ("no restriction", 1, None, False),
    ("no restriction, risk group 2", 2, None, False),
    *[(f"active {kind.value}", 1, kind, False) for kind in RestrictionKind],
    ("an ended cz_rat", 1, RestrictionKind.CZ_RAT, True),
]


def test_the_cases_cover_every_restriction_kind() -> None:
    assert set(REFERENCES) == set(RestrictionKind)
    assert {kind for _, _, kind, ended in CASES if kind and not ended} == set(RestrictionKind)


def restrict(strain: Strain, kind: RestrictionKind) -> StrainRestriction:
    """A restriction row as the table holds it. The service's own gates (a lab permit for some
    kinds) are Python rules of another kind and not what the shipment trigger reads."""
    reference, act, gmo_category = REFERENCES[kind]
    return StrainRestriction.objects.create(
        lab=strain.lab,
        strain=strain,
        kind=kind,
        reference=reference,
        act=act,
        gmo_category=gmo_category,
        # The entry the service would resolve (R-KIND-10): the guard asks one of every kind but GMO.
        list_entry=list_entry(kind, reference),
    )


def set_records(strain: Strain, **records: Any) -> None:
    """The strain's records as the table holds them; a risk group change states its basis and
    time (R-RISK-07), as the service writes it."""
    if records.get("risk_group", 1) != 1:
        records |= {
            "risk_group_basis": "Stated for the parity test.",
            "risk_group_set_at": timezone.now(),
        }
    if records.get("risk_group") == 1:
        del records["risk_group"]
    if records:
        Strain.objects.filter(pk=strain.pk).update(**records)


# One package for every case: UN 3373 is forced or refused by no record these cases hold, so the
# class check (the next section) answers for none of them.
UN3373: dict[str, Any] = {
    "transport_class": TransportClass.UN3373,
    "classification_basis": ClassificationBasis.INDICATIVE_LIST,
    "packing_instruction": PackingInstruction.P650,
}


def one_step_shipment(request: DistributionRequest, shipper: User) -> Shipment:
    contact = Contact.objects.create(lab=request.lab, name="Jan Odpovědný", phone="+420 555 000")
    return Shipment.objects.create(
        lab=request.lab,
        request=request,
        **UN3373,
        classified_by=shipper,
        classified_at=timezone.now(),
        responsible=contact,
        carrier="Example Courier",
        shipped_by=shipper,
        shipped_at=timezone.now(),
    )


@pytest.mark.rule("R-SHIP-01")
@pytest.mark.parametrize(
    ("case", "risk_group", "kind", "ended"), CASES, ids=[case for case, *_ in CASES]
)
def test_the_table_refuses_a_one_step_shipment_exactly_when_python_calls_the_strain_regulated(
    *,
    case: str,
    risk_group: int,
    kind: RestrictionKind | None,
    ended: bool,
    curator: User,
    manager: User,
    lab: Any,
    requester: Any,
    supply: Supply,
    exempli: Taxon,
) -> None:
    # Approved while unrestricted, so no gate of the approval stands in the way; the trigger
    # reads the restrictions at the moment the shipment row is written.
    strain = supply(exempli)
    request = submit(curator, lab, requester, [(strain, 1)])
    accept_mtas(curator, request)
    request = approve(manager, request, "Approved for the parity test.")
    # The recipient's isolation facility, so the quarantine pest gate (R-DIST-16) passes.
    add_permit(curator, requester, PermitKind.PLANT_HEALTH_ISOLATION)
    set_records(strain, risk_group=risk_group)
    if kind is not None:
        restriction = restrict(strain, kind)
        if ended:
            end_restriction(restriction, proposer=curator, confirmer=manager)
    regulated = regulating_restrictions().filter(strain=strain).exists()
    table = refused_by_the_table(ONE_STEP_REFUSED, lambda: one_step_shipment(request, manager))
    # The gates run first and answer for permits, another rule: held open here, so the answer
    # is the regulated check alone.
    with (
        as_actor(manager),
        mock.patch(
            "cultures.distribution.services.shipment._gates_today", return_value=permit_today()
        ),
    ):
        service = refused_by_the_service(
            services.SecondPersonRequired,
            lambda: services.request_ship(
                access=access_for(manager), request=request, data=shipment_input(**UN3373)
            ),
        )
    assert table == service == regulated, (
        f"{case}: Python regulated={regulated}, service refused={service}, table refused={table}"
    )


# Package facts: every field of PACKAGE_FIELDS, changed alone, makes a confirmation refused.


def different(field: str, prepared: ShipmentPreparation) -> Any:
    """A value of `field` other than the preparation's, of the right type."""
    current = getattr(prepared, field)
    choices = {
        "transport_class": TransportClass.values,
        "classification_basis": ClassificationBasis.values,
        "packing_instruction": PackingInstruction.values,
        "coolant": Coolant.values,
    }
    if field in choices:
        return next(value for value in choices[field] if value != current)
    if field == "coolant_kg":
        return (current or Decimal(0)) + Decimal("1.5")
    if field == "responsible":
        return Contact.objects.create(lab=prepared.lab, name="Eva Jiná", phone="+420 555 111")
    return f"{current} changed"


# Columns a preparation does not hold, or that the confirmation sets itself: its row's identity,
# its lab and its times. Everything else of a Package is a package fact.
NOT_PACKAGE_FACTS = frozenset({"id", "public_id", "lab", "created_at", "updated_at"})


def test_package_fields_are_every_column_of_a_package() -> None:
    """A column added to Package that PACKAGE_FIELDS leaves out is copied by no confirmation
    and compared by no trigger. This keeps the list whole, the test below keeps the trigger."""
    columns = {
        field.name
        for field in Package._meta.get_fields()
        if isinstance(field, models.Field) and field.concrete
    }
    assert columns - NOT_PACKAGE_FACTS == set(PACKAGE_FIELDS)


def test_different_knows_every_package_field(*, curator: User, regulated: Regulated) -> None:
    prepared = open_preparation(regulated(prepared_by=curator))
    for field in PACKAGE_FIELDS:
        assert different(field, prepared) != getattr(prepared, field), field


@pytest.mark.rule("R-SHIP-01")
@pytest.mark.parametrize("field", PACKAGE_FIELDS)
def test_the_table_refuses_a_confirmation_that_changes_any_package_field(
    *, field: str, curator: User, manager: User, regulated: Regulated
) -> None:
    request = regulated(prepared_by=curator)
    preparation = open_preparation(request)
    changed = {field: different(field, preparation)}
    assert refused_by_the_table(
        NOT_AS_PREPARED,
        lambda: confirmation_row(request, preparation, shipped_by=manager, **changed),
    ), f"the shipment trigger does not compare {field}"


def test_an_unchanged_confirmation_is_taken(
    *, curator: User, manager: User, regulated: Regulated
) -> None:
    """The control: the same row without a change passes the trigger, so a refusal above is
    the changed field, not the row."""
    request = regulated(prepared_by=curator)
    preparation = open_preparation(request)
    assert not refused_by_the_table(
        NOT_AS_PREPARED, lambda: confirmation_row(request, preparation, shipped_by=manager)
    )


# Who confirms: every set of the roles that shut a person out, held by the confirmer (#417).

ROLES = ("approver", "first re-approver", "last re-approver", "preparer")
HELD = [held for n in range(len(ROLES) + 1) for held in combinations(ROLES, n)]
CONFIRMER_REFUSED = (
    "nobody confirms their own preparation",
    "nobody confirms the shipment of their own approval",
)
MakePrepared = Callable[[dict[str, User]], DistributionRequest]


@pytest.fixture
def prepared_by_roles(
    *, curator: User, lab: Any, requester: Any, supply: Supply, mockia: Taxon
) -> MakePrepared:
    """A request awaiting confirmation, each step made by the person of its role, through the
    services. Both lines are restricted only after the approval, one after the other, so each
    brings a finding of its own and the approver decided none: the approval and the two
    decisions are told apart."""

    def make(people: dict[str, User]) -> DistributionRequest:
        lines = [supply(mockia), supply(mockia)]
        request = submit(curator, lab, requester, [(strain, 1) for strain in lines])
        accept_mtas(curator, request)
        approve(people["approver"], request)
        for strain, role in zip(lines, ("first re-approver", "last re-approver"), strict=True):
            with as_actor(curator):
                strains.strain_restriction_add(
                    access=access_for(curator),
                    strain=strain,
                    restriction=DUAL_USE,
                    reason="Read in Annex I (invented example).",
                )
            approve_again(people[role], request)
        return prepare(people["preparer"], request)

    return make


def refused_as_the_confirmer(confirmer: User, request: DistributionRequest) -> tuple[bool, bool]:
    """(service, table): whether each refuses this person for who they are. Any other refusal
    is a broken test and raises. Whatever was written is rolled back."""
    preparation = open_preparation(request)
    table = refused_by_the_table(
        CONFIRMER_REFUSED, lambda: confirmation_row(request, preparation, shipped_by=confirmer)
    )
    try:
        with transaction.atomic():
            confirm(confirmer, request)
            raise Kept
    except (services.ConfirmOwnApproval, services.ConfirmOwnPreparation):
        return True, table
    except Kept:
        return False, table
    except IntegrityError as error:
        # The service let the person through and the table stopped its write.
        assert any(one in str(error) for one in CONFIRMER_REFUSED), error
        return False, table


@pytest.mark.rule("R-SHIP-01")
@pytest.mark.parametrize("held", HELD, ids=[" and ".join(held) or "no role" for held in HELD])
def test_the_table_refuses_a_confirmer_exactly_when_the_service_does(
    *, held: tuple[str, ...], manager: User, approver: User, prepared_by_roles: MakePrepared
) -> None:
    # The manager confirms and holds the roles of the case; another manager holds the rest.
    request = prepared_by_roles({role: manager if role in held else approver for role in ROLES})
    service, table = refused_as_the_confirmer(manager, request)
    assert service == table == bool(held), f"service refused={service}, table refused={table}"


@pytest.mark.rule("R-SHIP-01")
def test_a_role_on_another_request_or_a_withdrawn_preparation_shuts_nobody_out(
    *, manager: User, approver: User, prepared_by_roles: MakePrepared
) -> None:
    """Both sides read the decisions of this request and its open preparation only."""
    prepared_by_roles(dict.fromkeys(ROLES, manager))
    request = prepared_by_roles(dict.fromkeys(ROLES, approver) | {"preparer": manager})
    assert refused_as_the_confirmer(manager, request) == (True, True)
    withdraw(manager, request)
    prepare(approver, request)
    assert refused_as_the_confirmer(manager, request) == (False, False)


# The class a GMO line travels under (R-SHIP-02, R-SHIP-10): _check_gmo in the service and
# distribution_check_gmo_class in both shipment guards, every class against every record shape.

GMO_REFUSED = (
    "a genetically modified organism is not exempt from the transport rules",
    "a genetically modified organism travels under the number the records of its request force",
    "UN 3245 is for a genetically modified micro-organism, and no line of the request is one",
)
RECORDS: dict[str, dict[str, Any]] = {
    "unknown": {},
    "none known for animals": {"animal_pathogenicity": Pathogenicity.NONE_KNOWN},
    "pathogenic to animals": {"animal_pathogenicity": Pathogenicity.PATHOGENIC},
    "risk group 2": {"risk_group": 2},
    "risk group 2, none known for animals": {
        "risk_group": 2,
        "animal_pathogenicity": Pathogenicity.NONE_KNOWN,
    },
    "pathogenic to plants only": {
        "animal_pathogenicity": Pathogenicity.NONE_KNOWN,
        "plant_pathogenicity": Pathogenicity.PATHOGENIC,
    },
}
# UN 3245 with no GMO line was the drift this test found: the service refused it, the guards
# took it. Closed by distribution 0023 (ADR 0010, decision of 2026-12-14).
GMO_CASES = [
    pytest.param(
        gmo,
        records,
        transport_class,
        id=f"{'gmo' if gmo else 'no gmo'}, {records}, {transport_class.value}",
    )
    for gmo in (True, False)
    for records in RECORDS
    for transport_class in TransportClass
]


def package(transport_class: TransportClass) -> dict[str, Any]:
    """A package of this class that every single-row constraint takes: a basis of the class
    (BASES), with a note where the basis needs one, in the packing of the class (R-SHIP-04)."""
    basis = sorted(BASES[transport_class])[0]
    return {
        "transport_class": transport_class,
        "classification_basis": basis,
        "basis_note": "Stated for the parity test.",
        "packing_instruction": {
            TransportClass.NOT_SUBJECT: PackingInstruction.TRIPLE,
            TransportClass.UN3373: PackingInstruction.P650,
            TransportClass.UN3245: PackingInstruction.P904,
        }[transport_class],
    }


def preparation_row(request: DistributionRequest, preparer: User, **values: Any) -> Any:
    contact = Contact.objects.create(lab=request.lab, name="Jan Odpovědný", phone="+420 555 000")
    return ShipmentPreparation.objects.create(
        lab=request.lab,
        request=request,
        responsible=contact,
        carrier="Example Courier",
        prepared_by=preparer,
        prepared_at=timezone.now(),
        **values,
    )


@pytest.mark.rule("R-SHIP-02", "R-SHIP-10")
@pytest.mark.parametrize(("gmo", "records", "transport_class"), GMO_CASES)
def test_the_table_refuses_a_gmo_class_exactly_when_the_service_does(
    *,
    gmo: bool,
    records: str,
    transport_class: TransportClass,
    curator: User,
    manager: User,
    lab: Any,
    requester: Any,
    supply: Supply,
    exempli: Taxon,
) -> None:
    # Approved while unrestricted and of no record, so no gate of the approval stands in the
    # way; both sides read the records and the restrictions as they are when the package is
    # written.
    strain = supply(exempli)
    request = submit(curator, lab, requester, [(strain, 1)])
    accept_mtas(curator, request)
    request = approve(manager, request, "Approved for the parity test.")
    set_records(strain, **RECORDS[records])
    if gmo:
        restrict(strain, RestrictionKind.GMO)
    values = package(transport_class)
    table = refused_by_the_table(GMO_REFUSED, lambda: preparation_row(request, curator, **values))
    service = refused_by_the_service(
        services.InvalidDistribution,
        lambda: _check_gmo(transport_class, [Strain.objects.get(pk=strain.pk)]),
    )
    assert table == service, f"service refused={service}, table refused={table}"


def test_the_gmo_cases_cover_every_class_and_both_answers() -> None:
    """The cases are not all one answer: each class is tried with and without a GMO line, and
    the records include each reading recorded_transport_class tells apart."""
    assert {(gmo, c) for gmo, _, c in (p.values for p in GMO_CASES)} == {
        (gmo, c) for gmo in (True, False) for c in TransportClass
    }
