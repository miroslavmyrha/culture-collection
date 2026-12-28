"""The confirmation of a destruction record is decided twice (ADR 0010, #509):
destruction_confirm runs the kinds' rules again on the record as it was recorded, with the
strain's restrictions as they are now, and lineage 0031 asks the same of the record's guard at
the UPDATE that confirms it. Each record a dual-use strain may take, against every change of its
restrictions after the recording, a VRAT record whose vials moved since, and a quarantine pest's
record when another permit started since. Both sides confirm, or both refuse."""

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from django.db import IntegrityError, InternalError, transaction
from django.utils import timezone

from cultures.audit.context import audit_context
from cultures.audit.models import Channel
from cultures.biosafety.models import AuthorisationKind, DestructionMethod, RestrictionKind
from cultures.labs.access import access_for
from cultures.labs.models import Lab, VratAccess, Workplace
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import give_vrat_access, member_of
from cultures.lineage import services
from cultures.lineage.models import DestructionRecord, Passage, Vial
from cultures.storage.models import StorageUnit, UnitKind
from cultures.storage.tests.conftest import MakeUnit, Tree
from cultures.strains import services as strains
from cultures.strains.models import Strain, StrainRestriction
from cultures.strains.tests.conftest import end_restriction, make_permit
from cultures.users.models import User
from cultures.users.names import signing_name

from .support import MakeBatch, destroy, mark_to_destroy, vials_of
from .test_destruction_guard_parity import _boxes
from .test_destructions import RESTRICTIONS, restrict, with_vrat_access

pytestmark = pytest.mark.django_db
DB_ERRORS = (IntegrityError, InternalError)

# What the recorder wrote for a dual-use strain: what its kind asks, and more than it asks.
RECORDS: dict[str, dict[str, Any]] = {
    "what a dual-use strain asks": {},
    "taken alive by a firm": {
        "contractor": "Firm s.r.o.",
        "handover_document": "PP-1",
        "inactivated_in_lab": False,
    },
    "by another method than the permit's": {"method": DestructionMethod.CHEMICAL},
    "witnessed by a member on no VRAT list": {"witness": "no list"},
    "witnessed by a member on the VRAT list": {"witness": "listed"},
}
CHANGES = [
    "nothing",
    "the dual-use restriction ended",
    "cz_vrat added",
    "cz_rat added",
    "quarantine_pest added",
    "gmo added",
]


def _witness(lab: Lab, manager: User, which: str) -> User:
    name = "witness-" + which.replace(" ", "-")
    person = member_of(lab, Role.TECHNICIAN, name, vrat_access=False)
    if which == "listed":
        with_vrat_access(person, lab, manager)
    return person


def _add(strain: Strain, curator: User, kind: str) -> None:
    with audit_context(channel=Channel.API, actor=curator, request_id="req-add"):
        strains.strain_restriction_add(
            access=access_for(curator),
            strain=strain,
            restriction=RESTRICTIONS[RestrictionKind(kind)],
            reason="listed since",
        )


def _confirmed_by_the_service(record: DestructionRecord, manager: User) -> bool:
    """Whether destruction_confirm confirms the record; rolled back either way."""
    try:
        with (
            transaction.atomic(),
            audit_context(channel=Channel.API, actor=manager, request_id="req-confirm"),
        ):
            services.destruction_confirm(access=access_for(manager), record=record)
            transaction.set_rollback(True)
    except services.DestructionOutdated:
        return False
    return True


def _confirmed_by_the_table(record: DestructionRecord, manager: User) -> bool:
    """Whether the table takes the UPDATE the service writes at a confirmation, past every
    service; rolled back either way."""
    now = timezone.now()
    try:
        with transaction.atomic():
            DestructionRecord.objects.filter(pk=record.pk).update(
                confirmed_by=manager,
                confirmed_at=now,
                completed_at=now,
                confirmed_by_name=signing_name(manager),
            )
            transaction.set_rollback(True)
    except DB_ERRORS:
        return False
    return True


def _agree(record: DestructionRecord, manager: User) -> bool:
    """Both sides answer alike; returns the answer."""
    service = _confirmed_by_the_service(record, manager)
    table = _confirmed_by_the_table(record, manager)
    assert table == service, ("service", service, "table", table)
    return service


@pytest.mark.rule("R-END-05", "R-END-06")
@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("recorded", sorted(RECORDS))
def test_the_table_confirms_a_record_exactly_when_the_service_does(
    *,
    recorded: str,
    change: str,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    lab: Lab,
    curator: User,
    manager: User,
    technician: User,
) -> None:
    restrict(strain, curator, "dual_use")
    fields = dict(RECORDS[recorded])
    if "witness" in fields:
        fields["witness"] = _witness(lab, manager, fields["witness"])
    vials = mark_to_destroy(technician, vials_of(make_batch(passage0, vial_count=1)))
    made = destroy(technician, vials, **fields)
    assert made.completed_at is None
    if change == "the dual-use restriction ended":
        end_restriction(
            StrainRestriction.objects.get(strain=strain), proposer=curator, confirmer=manager
        )
    elif change != "nothing":
        _add(strain, curator, change.split(maxsplit=1)[0])
    _agree(made, manager)


def _moved(vials: list[Vial], technician: User, box: StorageUnit) -> None:
    with audit_context(channel=Channel.API, actor=technician, request_id="req-move"):
        for row, vial in enumerate(vials, start=1):
            services.vial_place(access=access_for(technician), vial=vial, box=box, row=row, col=1)


@pytest.mark.rule("R-END-05", "R-END-07")
@pytest.mark.parametrize("to", ["the same workplace", "the workplace off the witness's list"])
def test_the_table_reads_the_workplace_of_each_vial_at_the_confirmation(
    *,
    to: str,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    make_unit: MakeUnit,
    tree: Tree,
    lab: Lab,
    curator: User,
    manager: User,
    technician: User,
) -> None:
    """A VRAT record whose witness is on the main workplace's list; its vials move before the
    confirmation, within that workplace or to the second one."""
    boxes = _boxes(lab, curator, make_unit, tree)
    vials = mark_to_destroy(
        technician, vials_of(make_batch(passage0, vial_count=1, box=boxes["main"]))
    )
    restrict(strain, curator, "cz_vrat")  # every handler is on both lists now
    witness = member_of(lab, Role.TECHNICIAN, "main-list-witness", vrat_access=False)
    give_vrat_access(lab, witness)
    made = destroy(technician, vials, witness=witness)
    if to == "the same workplace":
        target = make_unit(UnitKind.BOX, "Box main 2", boxes["main"].parent, slot=2)
    else:
        target = boxes["second"]
    _moved(vials, technician, target)
    assert _agree(made, manager) is (to == "the same workplace")


@pytest.mark.rule("R-END-05", "R-END-07")
@pytest.mark.parametrize("confirmed", [False, True])
def test_the_table_counts_an_own_entry_of_the_new_workplace_as_the_service_does(
    *,
    confirmed: bool,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    make_unit: MakeUnit,
    tree: Tree,
    lab: Lab,
    curator: User,
    manager: User,
    technician: User,
) -> None:
    """#518: the witness, a manager, is on the main workplace's list by another person's entry
    and on the second's by their own, confirmed by a second manager or not; the vials move from
    the main workplace to the second before the confirmation."""
    boxes = _boxes(lab, curator, make_unit, tree)
    vials = mark_to_destroy(
        technician, vials_of(make_batch(passage0, vial_count=1, box=boxes["main"]))
    )
    restrict(strain, curator, "cz_vrat")
    witness = member_of(lab, Role.MANAGER, "own-second-list", vrat_access=False)
    give_vrat_access(lab, witness)
    second = Workplace.objects.get(lab=lab, name="Second workplace")
    own = give_vrat_access(lab, witness, second, granted_by=witness, trained=False)
    if confirmed:
        VratAccess.objects.filter(pk=own.pk).update(
            confirmed_by=manager, confirmed_at=timezone.now()
        )
    made = destroy(technician, vials, witness=witness)
    _moved(vials, technician, boxes["second"])
    assert _agree(made, manager) is confirmed


PERMITS: dict[str, Callable[[Lab], object]] = {
    "none": lambda lab: None,
    "a later one of the record's method": lambda lab: make_permit(
        lab,
        AuthorisationKind.QUARANTINE_PEST,
        permit_reference="later",
        valid_from=date(2021, 1, 1),
    ),
    "a later one of another method": lambda lab: make_permit(
        lab,
        AuthorisationKind.QUARANTINE_PEST,
        permit_reference="later, another method",
        valid_from=date(2021, 1, 1),
        destruction_method=DestructionMethod.CHEMICAL,
    ),
}


@pytest.mark.rule("R-END-05", "R-END-09")
@pytest.mark.parametrize("started", sorted(PERMITS))
def test_the_table_asks_the_permit_the_service_declares_at_the_confirmation(
    *,
    started: str,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    lab: Lab,
    curator: User,
    manager: User,
    technician: User,
) -> None:
    """A quarantine pest's record names the lab's permit of the day; another permit starts
    before the confirmation, on an earlier day than the destruction."""
    restrict(strain, curator, "quarantine_pest")
    vials = mark_to_destroy(technician, vials_of(make_batch(passage0, vial_count=1)))
    made = destroy(technician, vials)
    assert made.authorisation is not None
    PERMITS[started](lab)
    assert _agree(made, manager) is (started != "a later one of the record's method")
