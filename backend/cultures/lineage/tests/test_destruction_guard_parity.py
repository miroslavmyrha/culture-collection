"""The witness of a VRAT destruction and the permit of a quarantine pest's are decided twice (ADR
0010, #420): by lineage.services.destructions and by the guards of lineage 0030. Every case each
side tells apart is asked of both: the vials' places against the lists the witness is on, for
every restriction kind and none, and every method against every permit a record could name in
each set of permits. A change to one side alone fails here."""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import pytest
from django.db import IntegrityError, InternalError

from cultures.biosafety.models import AuthorisationKind, DestructionMethod, LabAuthorisation
from cultures.core.exceptions import DomainError
from cultures.deposits.tests.support import as_actor
from cultures.labs.access import access_for
from cultures.labs.models import Lab, Membership, Workplace
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import WORKPLACE, give_vrat_access, member_of
from cultures.lineage import services
from cultures.lineage.models import DestructionVial, Passage, Vial
from cultures.lineage.services.destructions import (
    _check_rules,
    _declaring_authorisation,
    _permits_of_the_day,
)
from cultures.storage import services as storage
from cultures.storage.models import StorageUnit, UnitKind
from cultures.storage.tests.conftest import MakeUnit, Tree
from cultures.strains.models import Strain
from cultures.strains.tests.conftest import make_permit
from cultures.users.models import User

from .support import MakeBatch, mark_to_destroy, new_destruction, vials_of
from .test_destruction_guards import CASES, raw_record, restrict_case, rolled_back

pytestmark = pytest.mark.django_db
DB_ERRORS = (IntegrityError, InternalError)

# The witness: where the vials of the record are, and whose lists the witness is on.
# "unplaced" is a box under no workplace in a lab of two: the vial counts nowhere.
VIALS: dict[str, tuple[str, ...]] = {
    "in the second workplace": ("second",),
    "in a unit of no workplace": ("unplaced",),
    "in both workplaces": ("main", "second"),
}
LISTS: dict[str, tuple[str, ...]] = {
    "on no list": (),
    "on the main workplace's list": ("main",),
    "on the second workplace's list": ("second",),
    "on both lists": ("main", "second"),
    "on a list of another lab": ("other lab",),
}


def _boxes(lab: Lab, curator: User, make_unit: MakeUnit, tree: Tree) -> dict[str, StorageUnit]:
    """A second workplace beside the lab's own, a box under each, and the tree's box under none."""
    places = {
        "main": Workplace.objects.get(lab=lab, name=WORKPLACE),
        "second": Workplace.objects.create(lab=lab, name="Second workplace", location="Room 2"),
    }
    boxes = {"unplaced": tree.box}
    for key, place in places.items():
        freezer = make_unit(UnitKind.FREEZER, f"Freezer {key}")
        with as_actor(curator):
            storage.unit_set_workplace(access=access_for(curator), unit=freezer, workplace=place)
        rack = make_unit(UnitKind.RACK, f"Rack {key}", freezer, slot=1)
        boxes[key] = make_unit(UnitKind.BOX, f"Box {key}", rack, slot=1)
    return boxes


def _witness(lab: Lab, other_lab: Lab, lists: tuple[str, ...]) -> User:
    """A technician of the lab on exactly these lists, trained in each lab whose list it is."""
    person = member_of(lab, Role.TECHNICIAN, "witness", vrat_access=False)
    for key in lists:
        if key == "other lab":
            Membership.objects.create(lab=other_lab, user=person, role=Role.TECHNICIAN)
            give_vrat_access(other_lab, person)
        else:
            name = WORKPLACE if key == "main" else "Second workplace"
            give_vrat_access(lab, person, Workplace.objects.get(lab=lab, name=name))
    return person


def _record_fields(
    required: services.Required, authorisation: Any, witness: User
) -> dict[str, Any]:
    fields: dict[str, Any] = {"witness": witness, "authorisation": authorisation}
    if required.confirmation:
        fields["completed_at"] = None
    return fields


@pytest.mark.rule("R-END-07")
@pytest.mark.parametrize("lists", sorted(LISTS))
@pytest.mark.parametrize("vials", sorted(VIALS))
@pytest.mark.parametrize("case", CASES)
def test_the_tables_take_a_witness_exactly_when_the_service_does(
    *,
    case: str,
    vials: str,
    lists: str,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    make_unit: MakeUnit,
    tree: Tree,
    lab: Lab,
    other_lab: Lab,
    curator: User,
    manager: User,
    technician: User,
) -> None:
    """The vials are placed before the strain is restricted, so a box of any workplace takes
    them; the record and its vials are then written past the service, as the service would
    write them, and the record's guard and the vial's guard together answer as
    `_check_rules`."""
    boxes = _boxes(lab, curator, make_unit, tree)
    placed: list[Vial] = []
    for key in VIALS[vials]:
        placed += vials_of(make_batch(passage0, vial_count=1, box=boxes[key]))
    placed = mark_to_destroy(technician, placed)
    restrict_case(strain, curator, manager, case)
    witness = _witness(lab, other_lab, LISTS[lists])
    required = services.required_for(strain)
    data = new_destruction(placed, witness=witness)
    try:
        authorisation = _check_rules(required, data, technician, lab)
        python_refused = False
    except DomainError:
        authorisation = None
        python_refused = True
    if authorisation is None and required.authorised_method:
        authorisation = LabAuthorisation.objects.get(
            lab=lab, kind=AuthorisationKind.QUARANTINE_PEST
        )
    fields = _record_fields(required, authorisation, witness)

    def write() -> None:
        made = raw_record(strain, technician, **fields)
        for vial in placed:
            DestructionVial.objects.create(lab_id=lab.pk, record=made, vial=vial)

    try:
        rolled_back(write)
        tables_refused = False
    except DB_ERRORS:
        tables_refused = True
    assert tables_refused == python_refused, (case, vials, lists)


# The permit: a day before the test labs' own permit (2020 to 2099), so that one is always a later
# permit, and every set of permits around it. A permit is (first day, last day, ended on, method),
# the days counted from the day of the destruction; "" is a permit recorded before #160 without
# a method, which refuses every destruction, as it did before #420.
DAY = date(2019, 6, 1)
X, Y = DestructionMethod.AUTOCLAVE, DestructionMethod.CHEMICAL


@dataclass(frozen=True)
class Permit:
    starts: int
    expires: int
    ended: int | None = None
    method: str = X


PERMITS: dict[str, tuple[Permit, ...]] = {
    "none started by the day": (Permit(1, 100),),
    "one in force": (Permit(-100, 100),),
    "one in force through its last day": (Permit(-100, 0),),
    "one expired, the last started": (Permit(-200, -1),),
    "one ended on the day, the last started": (Permit(-200, 100, ended=0),),
    "one ended the day after": (Permit(-200, 100, ended=1),),
    "an earlier one of the method, one in force of another": (
        Permit(-300, -101),
        Permit(-100, 100, method=Y),
    ),
    "one of the method ended on the day, one in force of another": (
        Permit(-200, 100, ended=0),
        Permit(-100, 100, method=Y),
    ),
    "two expired, the later of another method": (Permit(-300, -201), Permit(-200, -1, method=Y)),
    "two in force of two methods": (Permit(-100, 100), Permit(-50, 100, method=Y)),
    "two started the same day, the later entered of another method": (
        Permit(-200, -1),
        Permit(-200, -1, method=Y),
    ),
    "one in force without a method (before #160)": (Permit(-100, 100, method=""),),
    "an earlier one of the method, one in force without a method": (
        Permit(-300, -101),
        Permit(-100, 100, method=""),
    ),
}


def _permit(lab: Lab, n: int, permit: Permit) -> LabAuthorisation:
    ended = None if permit.ended is None else DAY + timedelta(days=permit.ended)
    return make_permit(
        lab,
        AuthorisationKind.QUARANTINE_PEST,
        permit_reference=f"case-permit-{n}",
        valid_from=DAY + timedelta(days=permit.starts),
        expires_on=DAY + timedelta(days=permit.expires),
        ended_on=ended,
        end_reason="" if ended is None else "surrendered",
        destruction_method=permit.method,
    )


def _named(lab: Lab, other_lab: Lab, case: str) -> list[LabAuthorisation | None]:
    """Every permit a record could name: the case's, the lab's own later one, its VRAT permit,
    a permit of another lab in force on the day, and none."""
    made = [_permit(lab, n, permit) for n, permit in enumerate(PERMITS[case])]
    foreign = _permit(other_lab, 0, Permit(-100, 100))
    own = list(LabAuthorisation.objects.filter(lab=lab).exclude(pk__in=[p.pk for p in made]))
    return [*own, *made, foreign, None]


def _taken(strain: Strain, by: User, method: str, permit: LabAuthorisation | None) -> bool:
    """Whether the table takes a waiting record of the day by `method` that names `permit`."""
    detail = "described" if method == DestructionMethod.OTHER else ""

    def write() -> None:
        raw_record(
            strain,
            by,
            destroyed_on=DAY,
            method=method,
            method_detail=detail,
            authorisation=permit,
            completed_at=None,
        )

    try:
        rolled_back(write)
    except DB_ERRORS:
        return False
    return True


@pytest.mark.rule("R-END-09")
@pytest.mark.parametrize("case", sorted(PERMITS))
def test_the_table_takes_a_permit_exactly_when_the_service_does(
    *,
    case: str,
    strain: Strain,
    lab: Lab,
    other_lab: Lab,
    curator: User,
    manager: User,
    technician: User,
) -> None:
    """A record of each method naming each permit: the table takes it exactly when the permit is
    one of _permits_of_the_day with the record's method, and the service declares a permit for
    the method exactly when one such exists."""
    restrict_case(strain, curator, manager, "active quarantine_pest")
    named = _named(lab, other_lab, case)
    of_the_day = _permits_of_the_day(lab.pk, DAY)
    for method in DestructionMethod.values:
        allowed = [p for p in of_the_day if p.destruction_method == method]
        try:
            declared = _declaring_authorisation(lab.pk, DAY, method)
        except DomainError:
            declared = None
        assert declared == (allowed[0] if allowed else None), (case, method)
        for permit in named:
            taken = _taken(strain, technician, method, permit)
            assert taken == (permit in allowed), (case, method, permit)
