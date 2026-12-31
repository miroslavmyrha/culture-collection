"""The destruction record (#160): what it asks per restriction kind and for a strain without one,
the two-person rule for a regulated strain, the vials it takes and leaves destroyed, being
entered in error, its events and its API. The triggers that hold the same are in
test_destruction_guards.py."""

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from django.utils import timezone

from cultures.audit.context import MissingAuditContext, audit_context
from cultures.audit.models import ActorKind, AuditEvent, Channel
from cultures.biosafety.models import AuthorisationKind, DestructionMethod, RestrictionKind
from cultures.biosafety.policy import PERMIT_TIME_ZONE, permit_today
from cultures.core.exceptions import DomainError, Forbidden, RuleViolation
from cultures.core.testing import QueryBaseline, Write, assert_problem, logged_in
from cultures.core.testing.contract import ViewsetContract
from cultures.deposits import services as deposits
from cultures.deposits.models import Condition
from cultures.deposits.services import NewDeposit
from cultures.deposits.tests.support import MakeDepositor, as_actor, facts, terms
from cultures.labs import services as labs
from cultures.labs.access import access_for
from cultures.labs.models import Lab, Membership, VratAccess, Workplace
from cultures.labs.permissions import Role
from cultures.labs.selectors import has_vrat_access
from cultures.labs.tests.conftest import (
    WORKPLACE,
    give_vrat_access,
    member_of,
    membership,
    train,
)
from cultures.lineage import services
from cultures.lineage.api.views import DestructionViewSet
from cultures.lineage.models import (
    DestructionRecord,
    DestructionStatus,
    Passage,
    RegisterLine,
    RegisterLineKind,
    Vial,
    VialPlacement,
    VialStatus,
)
from cultures.storage import services as storage
from cultures.storage.models import UnitKind
from cultures.storage.tests.conftest import MakeUnit, Tree
from cultures.strains import services as strains
from cultures.strains.models import DeaccessionCause, Strain
from cultures.strains.services import RestrictionInput
from cultures.strains.tests.conftest import (
    DUAL_USE,
    GMO,
    QUARANTINE,
    VRAT,
    make_permit,
)
from cultures.taxonomy.models import Taxon
from cultures.users import services as user_services
from cultures.users.models import User
from cultures.users.names import NameMissing

from .support import (
    DESTRUCTIONS_URL,
    VERIFIED,
    MakeBatch,
    destroy,
    mark_to_destroy,
    new_destruction,
    snapshot,
    vials_of,
)
from .test_contract import Readers

pytestmark = pytest.mark.django_db

RAT = RestrictionInput(RestrictionKind.CZ_RAT, "annex-2 I.II 1")
RESTRICTIONS: dict[RestrictionKind, RestrictionInput] = {
    RestrictionKind.CZ_VRAT: VRAT,
    RestrictionKind.CZ_RAT: RAT,
    RestrictionKind.DUAL_USE: DUAL_USE,
    RestrictionKind.QUARANTINE_PEST: QUARANTINE,
    RestrictionKind.GMO: GMO,
}
# Every kind and none: "none" is a strain without an active restriction.
KINDS = ["none", *RestrictionKind.values]


def restrict(strain: Strain, curator: User, kind: str) -> None:
    """The lab's permits for VRAT and quarantine pests (the quarantine one declares autoclaving),
    then the strain's restriction of the kind, through the service."""
    make_permit(strain.lab, AuthorisationKind.CZ_VRAT)
    make_permit(strain.lab, AuthorisationKind.QUARANTINE_PEST)
    if kind == "none":
        return
    with audit_context(channel=Channel.API, actor=curator, request_id="req-restrict"):
        strains.strain_restriction_add(
            access=access_for(curator),
            strain=strain,
            restriction=RESTRICTIONS[RestrictionKind(kind)],
            reason="listed",
        )


def marked(
    make_batch: MakeBatch, passage: Passage, technician: User, count: int = 2, **batch: Any
) -> list[Vial]:
    """A new batch of the passage's strain, every vial marked to destroy by the technician."""
    return mark_to_destroy(technician, vials_of(make_batch(passage, vial_count=count, **batch)))


# What the form shows beside the field, word for word: a field error is read by a person, so its
# text is behaviour too (#308). A refusal on a field with two texts names its own (`detail`).
DETAILS: dict[tuple[str, str | None], str] = {
    ("invalid", "method"): "Choose how the material was destroyed.",
    ("required", "method_detail"): "Describe the method.",
    ("max_length", "method_detail"): "At most 200 characters.",
    ("max_length", "verification"): "At most 500 characters.",
    ("max_length", "contractor"): "At most 200 characters.",
    ("max_length", "handover_document"): "At most 100 characters.",
    ("max_length", "run"): "At most 100 characters.",
    ("required", "handover_document"): (
        "Give the number of the document the firm signed for the material."
    ),
    ("required", "contractor"): "Name the firm the material was handed to.",
    ("invalid", "inactivated_in_lab"): (
        "Without an outside firm the lab destroyed the material itself."
    ),
    ("required", "vials"): "Choose at least one vial.",
    ("duplicate", "vials.1"): "This vial is in the list twice.",
    ("does_not_exist", "vials.0"): "Invalid vial.",
    ("required", "verification"): "Say how the inactivation was verified: the strain is regulated.",
    ("required", "witness"): (
        "Name the member who witnessed the destruction: the strain is a highly risky agent (VRAT)."
    ),
    ("witness_is_recorder", "witness"): "The witness is a member other than you.",
    ("does_not_exist", "witness"): "Invalid member.",
    ("witness_without_vrat_access", "witness"): (
        "This member was not on the VRAT access list of the vials' workplace with a security"
        " training from the last year on the day of the destruction: a highly risky agent"
        " (VRAT) is witnessed by a person with access to it (act 281/2002 Sb., § 14a(4) to"
        " (6))."
    ),
    ("inactivate_before_handover", "inactivated_in_lab"): (
        "A highly risky or risky agent (VRAT, RAT) is inactivated in the lab before a firm takes"
        " it: the act gives VRAT only to a permit holder (act 281/2002 Sb., § 13 h)), and RAT only"
        " to persons who notified RAT handling (§ 17a)."
    ),
    ("lab_authorisation_required", "destroyed_on"): (
        "The lab held no ÚKZÚZ permit for quarantine pests on that day."
    ),
}
FUTURE_DAY = "This date is in the future."
BEFORE_MARKED = "The destruction is not dated before the vial was marked to destroy."


def refused(
    error: type[DomainError],
    code: str,
    call: Any,
    attr: str | None = None,
    *,
    detail: str | None = None,
) -> DomainError:
    """Refused with the code on the field, and nothing written: no row, no event. A field error
    of a destruction says its text of DETAILS, or `detail`; the declared method's names the
    permit, and its test reads it."""
    before = snapshot()
    with pytest.raises(error) as raised:
        call()
    assert (raised.value.code, raised.value.attr) == (code, attr)
    if error is services.InvalidDestruction and code != "method_not_authorised":
        assert raised.value.detail == (detail or DETAILS[(code, attr)])
    assert snapshot() == before
    return raised.value


def record_as(actor: User, vials: list[Vial], **changes: Any) -> DestructionRecord:
    return destroy(actor, vials, **changes)


def confirm_as(actor: User, record: DestructionRecord) -> DestructionRecord:
    with audit_context(channel=Channel.API, actor=actor, request_id="req-confirm"):
        return services.destruction_confirm(access=access_for(actor), record=record)


def in_error_as(actor: User, record: DestructionRecord, reason: str = "Wrong vials.") -> Any:
    with audit_context(channel=Channel.API, actor=actor, request_id="req-error"):
        return services.destruction_enter_in_error(
            access=access_for(actor), record=record, reason=reason
        )


def _prague_noon(day: date) -> datetime:
    """Midday in Prague: inside the Czech day whatever the offset, for a grant or an end on it."""
    return datetime.combine(day, time(12), tzinfo=PERMIT_TIME_ZONE)


def statuses(vials: list[Vial]) -> set[str]:
    return set(Vial.objects.filter(pk__in=[v.pk for v in vials]).values_list("status", flat=True))


@pytest.fixture
def witness(lab: Lab, manager: User) -> User:
    """A technician of the lab on its VRAT access list, as a VRAT's witness must be (#167)."""
    person = member_of(lab, Role.TECHNICIAN, "present-member", vrat_access=False)
    with_vrat_access(person, lab, manager)
    return person


def with_vrat_access(person: User, lab: Lab, manager: User) -> VratAccess:
    """The manager puts the person on the lab's VRAT access list, through the service (#167)."""
    train(lab, person)
    with audit_context(channel=Channel.API, actor=manager, request_id="req-access"):
        return labs.vrat_access_grant(
            access=access_for(manager),
            lab=lab,
            user=person,
            reason="witnesses destructions",
            workplace=Workplace.objects.get(lab=lab, name=WORKPLACE),
        )


def end_vrat_access(entry: VratAccess, manager: User) -> VratAccess:
    with audit_context(channel=Channel.API, actor=manager, request_id="req-access-end"):
        return labs.vrat_access_end(access=access_for(manager), entry=entry, reason="moved on")


@pytest.fixture
def second_manager(lab: Lab) -> User:
    return member_of(lab, Role.MANAGER, "second-manager")


# A strain without restrictions: one person, destroyed at once.


@pytest.mark.rule("R-END-03", "R-END-05")
def test_a_strain_without_restrictions_is_destroyed_at_once_and_leaves_its_places(
    *, passage0: Passage, make_batch: MakeBatch, technician: User, tree: Tree
) -> None:
    vials = marked(make_batch, passage0, technician, box=tree.box)
    start = AuditEvent.objects.order_by("-pk").values_list("pk", flat=True).first() or 0
    made = record_as(technician, vials, run="Cycle 2026-118", method_detail="121 °C, 20 min")
    made.refresh_from_db()
    assert made.completed_at == made.recorded_at
    assert (made.confirmed_by, made.status, made.label) == (
        None,
        DestructionStatus.VALID,
        f"{permit_today().year}/1",
    )
    assert statuses(vials) == {VialStatus.DESTROYED}
    assert {v.status_changed_at for v in Vial.objects.filter(pk__in=[v.pk for v in vials])} == {
        made.completed_at
    }
    # The placements closed in the same transaction, with destroyed as the reason.
    placements = VialPlacement.objects.filter(vial__in=vials)
    assert {(p.removed_at, p.removal_reason, p.removed_by_id) for p in placements} == {
        (made.completed_at, "destroyed", technician.pk)
    }
    strain = passage0.strain
    events = list(AuditEvent.objects.filter(pk__gt=start).order_by("pk"))
    assert [e.event_type for e in events] == [
        "destruction_recorded",
        "vial_status_changed",
        "vial_status_changed",
        "vials_destroyed",
    ]
    assert {(e.strain_id, e.lab_id, e.reason) for e in events} == {
        (strain.public_id, strain.lab_id, "Contaminated on every plate.")
    }
    assert events[0].changes == {
        "destruction": [
            None,
            {
                "public_id": str(made.public_id),
                "number": made.label,
                "destroyed_on": permit_today().isoformat(),
                "method": "autoclave",
                "method_detail": "121 °C, 20 min",
                "verification": VERIFIED,
                "outside_firm": False,
                "handover_document": "",
                "inactivated_in_lab": True,
                "run": "Cycle 2026-118",
                "witness": None,
                "authorisation": None,
                "vials": [str(v.public_id) for v in vials],
            },
        ],
        "awaits_confirmation": [None, False],
    }
    first = vials[0]
    placed = VialPlacement.objects.get(vial=first)
    assert events[1].changes == {
        "status": ["to_destroy", "destroyed"],
        "location": [{"box": str(tree.box.public_id), "row": placed.row, "col": placed.col}, None],
        "destruction": [None, str(made.public_id)],
    }
    assert events[-1].changes == {"count": [None, 2]}
    # Numbered per lab and year.
    assert record_as(technician, marked(make_batch, passage0, technician)).number == 2


# The rules per kind, spelled out (decisions Q2, Q4, Q5, Q6 and Q9 of the destruction study), so a
# change of services.destructions.Required fails here too.
NEEDS_CONFIRMATION = {"cz_vrat", "cz_rat", "dual_use", "quarantine_pest", "gmo"}
NEEDS_VERIFICATION = NEEDS_CONFIRMATION
NEEDS_WITNESS = {"cz_vrat"}
WITNESS_WITH_VRAT_ACCESS = {"cz_vrat"}
INACTIVATED_BEFORE_HANDOVER = {"cz_vrat", "cz_rat"}
DECLARED_METHOD = {"quarantine_pest"}


@pytest.mark.rule("R-END-06", "R-END-07", "R-END-08", "R-END-09", "R-END-10")
@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_asks_exactly_its_rules(
    *,
    kind: str,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    lab: Lab,
    curator: User,
    technician: User,
    witness: User,
) -> None:
    restrict(strain, curator, kind)
    full = {"witness": witness}
    access = access_for(technician)

    def outcome(**changes: Any) -> str | None:
        """The refusal's code for fresh vials, or None when it was recorded."""
        vials = marked(make_batch, passage0, technician, count=1)
        before = snapshot()
        try:
            with audit_context(channel=Channel.API, actor=technician, request_id="req-try"):
                services.destruction_record(
                    access=access, strain=strain, data=new_destruction(vials, **{**full, **changes})
                )
        except DomainError as error:
            assert snapshot() == before
            return error.code
        return None

    # A method on every record (Q5): input without one is refused for every kind.
    assert outcome(method="") == "invalid"
    assert outcome(verification="") == ("required" if kind in NEEDS_VERIFICATION else None)
    assert outcome(witness=None) == ("required" if kind in NEEDS_WITNESS else None)
    # A member on no VRAT access list: only a VRAT asks for one (#167).
    assert outcome(
        witness=member_of(lab, Role.TECHNICIAN, f"no-access-{kind}", vrat_access=False)
    ) == ("witness_without_vrat_access" if kind in WITNESS_WITH_VRAT_ACCESS else None)
    alive = {"contractor": "Firm s.r.o., IČO 12345678", "handover_document": "PP-7"}
    assert outcome(**alive, inactivated_in_lab=False) == (
        "inactivate_before_handover" if kind in INACTIVATED_BEFORE_HANDOVER else None
    )
    assert outcome(method=DestructionMethod.CHEMICAL) == (
        "method_not_authorised" if kind in DECLARED_METHOD else None
    )
    # Destroyed at once, or waiting for a second person (Q2).
    vials = marked(make_batch, passage0, technician, count=1)
    with audit_context(channel=Channel.API, actor=technician, request_id="req-last"):
        made = services.destruction_record(
            access=access, strain=strain, data=new_destruction(vials, **full)
        )
    waits = kind in NEEDS_CONFIRMATION
    assert (made.completed_at is None) == waits
    assert statuses(vials) == {VialStatus.TO_DESTROY if waits else VialStatus.DESTROYED}
    assert services.required_for(strain).confirmation == waits


@pytest.mark.rule("R-END-05")
def test_input_is_checked_before_anything(
    passage0: Passage, make_batch: MakeBatch, technician: User, as_technician: Any
) -> None:
    vials = marked(make_batch, passage0, technician, count=1)
    access = access_for(technician)
    strain = passage0.strain

    def call(**changes: Any) -> Any:
        data = new_destruction(changes.pop("vials", vials), **changes)
        return lambda: services.destruction_record(access=access, strain=strain, data=data)

    tomorrow = permit_today() + timedelta(days=1)
    refused(
        services.InvalidDestruction,
        "invalid",
        call(destroyed_on=tomorrow),
        "destroyed_on",
        detail=FUTURE_DAY,
    )
    refused(RuleViolation, "reason_required", call(reason="  "), "reason")
    other = DestructionMethod.OTHER
    refused(services.InvalidDestruction, "required", call(method=other), "method_detail")
    refused(
        services.InvalidDestruction,
        "required",
        call(contractor="Firm s.r.o."),
        "handover_document",
    )
    refused(services.InvalidDestruction, "required", call(handover_document="PP-1"), "contractor")
    refused(
        services.InvalidDestruction, "invalid", call(inactivated_in_lab=False), "inactivated_in_lab"
    )
    refused(services.InvalidDestruction, "required", call(vials=[]), "vials")
    refused(services.InvalidDestruction, "duplicate", call(vials=vials * 2), "vials.1")
    refused(services.InvalidDestruction, "max_length", call(run="x" * 101), "run")
    refused(services.InvalidDestruction, "invalid", call(method=""), "method")
    refused(
        services.InvalidDestruction,
        "max_length",
        call(method=other, method_detail="x" * 201),
        "method_detail",
    )
    refused(services.InvalidDestruction, "max_length", call(verification="x" * 501), "verification")
    refused(
        services.InvalidDestruction,
        "max_length",
        call(contractor="x" * 201, handover_document="PP-1"),
        "contractor",
    )
    refused(
        services.InvalidDestruction,
        "max_length",
        call(contractor="Firm s.r.o.", handover_document="x" * 101),
        "handover_document",
    )


@pytest.mark.rule("R-END-05")
def test_the_vials_are_of_the_strain_to_destroy_and_in_no_waiting_record(
    *,
    passage0: Passage,
    regulated: Strain,
    make_batch: MakeBatch,
    technician: User,
    as_technician: Any,
) -> None:
    access = access_for(technician)
    strain = passage0.strain
    held = vials_of(make_batch(passage0, vial_count=1))
    other = marked(make_batch, Passage.objects.get(strain=regulated, number=0), technician, 1)

    def call(vials: list[Vial], on_strain: Strain = strain, **changes: Any) -> Any:
        return lambda: services.destruction_record(
            access=access, strain=on_strain, data=new_destruction(vials, **changes)
        )

    refused(services.VialNotToDestroy, "vial_not_to_destroy", call(held), "vials.0")
    refused(services.InvalidDestruction, "does_not_exist", call(other), "vials.0")
    yesterday = permit_today() - timedelta(days=1)
    mine = marked(make_batch, passage0, technician, count=1)
    refused(
        services.InvalidDestruction,
        "invalid",
        call(mine, destroyed_on=yesterday),
        "destroyed_on",
        detail=BEFORE_MARKED,
    )
    # The regulated strain's vial waits in a record: no second record takes it.
    services.destruction_record(access=access, strain=regulated, data=new_destruction(other))
    refused(services.VialInDestruction, "vial_in_destruction", call(other, regulated), "vials.0")


def test_a_viewer_records_nothing_and_a_member_demoted_meanwhile_neither(
    *,
    passage0: Passage,
    make_batch: MakeBatch,
    technician: User,
    viewer: User,
    lab: Lab,
) -> None:
    vials = marked(make_batch, passage0, technician, count=1)
    strain = passage0.strain

    def attempt(actor: User, access: Any) -> Any:
        with audit_context(channel=Channel.API, actor=actor, request_id="req-r"):
            return services.destruction_record(
                access=access, strain=strain, data=new_destruction(vials)
            )

    refused(Forbidden, "permission_denied", lambda: attempt(viewer, access_for(viewer)))
    access = access_for(technician)  # built before the demotion
    Membership.objects.filter(user=technician, lab=lab).update(role=Role.VIEWER)
    refused(Forbidden, "permission_denied", lambda: attempt(technician, access))


def test_every_service_needs_an_audit_context(
    passage0: Passage, make_batch: MakeBatch, technician: User
) -> None:
    vials = marked(make_batch, passage0, technician, count=1)
    with pytest.raises(MissingAuditContext):
        services.destruction_record(
            access=access_for(technician), strain=passage0.strain, data=new_destruction(vials)
        )
    assert statuses(vials) == {VialStatus.TO_DESTROY}


# The two-person rule (ADR 0009, decision Q2).


@pytest.fixture
def waiting_record(
    strain: Strain, passage0: Passage, make_batch: MakeBatch, curator: User, technician: User
) -> DestructionRecord:
    """A RAT's two vials, recorded by the technician: waiting for a manager."""
    restrict(strain, curator, "cz_rat")
    return record_as(technician, marked(make_batch, passage0, technician))


@pytest.mark.rule("R-END-06")
def test_a_manager_other_than_the_recorder_confirms_and_the_vials_go_then(
    waiting_record: DestructionRecord, manager: User, technician: User
) -> None:
    vials = [v.vial for v in waiting_record.vials.all()]
    assert statuses(vials) == {VialStatus.TO_DESTROY}
    start = AuditEvent.objects.order_by("-pk").values_list("pk", flat=True).first() or 0
    done = confirm_as(manager, waiting_record)
    done.refresh_from_db()
    assert (done.confirmed_by, done.completed_at) == (manager, done.confirmed_at)
    assert statuses(vials) == {VialStatus.DESTROYED}
    events = list(AuditEvent.objects.filter(pk__gt=start).order_by("pk"))
    assert [e.event_type for e in events] == [
        "destruction_confirmed",
        "vial_status_changed",
        "vial_status_changed",
        "vials_destroyed",
        "register_line_written",  # #171: the issue on the agent's sheet
    ]
    assert events[0].changes == {
        "destruction": [None, str(done.public_id)],
        "recorded_by": [None, str(technician.public_id)],
        "recorded_at": [None, done.recorded_at.isoformat()],
        "confirmed_by": [None, str(manager.public_id)],
        "confirmed_at": [None, done.confirmed_at.isoformat()],  # type: ignore[union-attr]
    }
    assert {e.actor for e in events} == {manager}
    refused(
        services.DestructionNotAwaiting,
        "destruction_not_awaiting",
        lambda: confirm_as(manager, done),
    )


@pytest.mark.rule("R-END-06")
def test_the_recorder_does_not_confirm_even_as_a_manager(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    manager: User,
) -> None:
    restrict(strain, curator, "dual_use")
    made = record_as(manager, marked(make_batch, passage0, technician, count=1))
    refused(
        services.ConfirmOwnDestruction, "confirm_own_destruction", lambda: confirm_as(manager, made)
    )


@pytest.mark.rule("R-END-06")
@pytest.mark.parametrize("role", [Role.VIEWER, Role.TECHNICIAN, Role.CURATOR])
def test_only_a_manager_confirms(
    waiting_record: DestructionRecord, team: dict[Role, User], role: Role
) -> None:
    refused(Forbidden, "permission_denied", lambda: confirm_as(team[role], waiting_record))


@pytest.mark.rule("R-END-06")
def test_a_manager_demoted_since_the_request_began_is_refused(
    waiting_record: DestructionRecord, manager: User, lab: Lab
) -> None:
    access = access_for(manager)  # built while the manager was one
    Membership.objects.filter(user=manager, lab=lab).update(role=Role.CURATOR)
    with audit_context(channel=Channel.API, actor=manager, request_id="req-demoted"):
        refused(
            Forbidden,
            "permission_denied",
            lambda: services.destruction_confirm(access=access, record=waiting_record),
        )


def test_a_record_whose_strain_became_a_vrat_is_outdated(
    waiting_record: DestructionRecord, curator: User, manager: User
) -> None:
    """The RAT became a VRAT after the record: no witness, so it is recorded again."""
    with audit_context(channel=Channel.API, actor=curator, request_id="req-vrat"):
        strains.strain_restriction_add(
            access=access_for(curator), strain=waiting_record.strain, restriction=VRAT, reason="r"
        )
    refused(
        services.DestructionOutdated,
        "destruction_outdated",
        lambda: confirm_as(manager, waiting_record),
    )


# VRAT: the witness and the inactivation before an outside firm (decisions Q2 and Q9).


@pytest.fixture
def vrat_vials(
    strain: Strain, passage0: Passage, make_batch: MakeBatch, curator: User, technician: User
) -> list[Vial]:
    restrict(strain, curator, "cz_vrat")
    return marked(make_batch, passage0, technician, count=1)


@pytest.mark.rule("R-END-07")
def test_a_vrat_names_a_witness_other_than_the_recorder(
    *,
    vrat_vials: list[Vial],
    technician: User,
    viewer: User,
    outsider: User,
    witness: User,
    manager: User,
) -> None:
    def call(**changes: Any) -> Callable[[], DestructionRecord]:
        return lambda: record_as(technician, vrat_vials, **changes)

    refused(services.InvalidDestruction, "required", call(verification=""), "verification")
    refused(services.InvalidDestruction, "required", call(witness=None), "witness")
    refused(services.InvalidDestruction, "witness_is_recorder", call(witness=technician), "witness")
    # Only a member who handles vials: a viewer and an outsider are unknown alike.
    refused(services.InvalidDestruction, "does_not_exist", call(witness=viewer), "witness")
    refused(services.InvalidDestruction, "does_not_exist", call(witness=outsider), "witness")
    made = record_as(technician, vrat_vials, witness=witness)
    assert made.witness == witness
    event = AuditEvent.objects.get(event_type="destruction_recorded")
    assert event.changes["destruction"][1]["witness"] == str(witness.public_id)
    confirm_as(manager, made)
    assert statuses(vrat_vials) == {VialStatus.DESTROYED}


@pytest.mark.rule("R-END-07")
def test_a_vrat_witness_was_on_the_vrat_access_list_on_the_day(
    *,
    vrat_vials: list[Vial],
    passage0: Passage,
    make_batch: MakeBatch,
    lab: Lab,
    technician: User,
    manager: User,
) -> None:
    """The owner's decision of 2026-11-03: the witness is a person with access to the agent (act
    281/2002 Sb., § 14a(4), the list of #167). The service asks labs.selectors.has_vrat_access at
    the end of the Czech day of the destruction."""
    person = member_of(lab, Role.TECHNICIAN, "no-access", vrat_access=False)
    error = refused(
        services.InvalidDestruction,
        "witness_without_vrat_access",
        lambda: record_as(technician, vrat_vials, witness=person),
        "witness",
    )
    assert "§ 14a(4)" in error.detail
    entry = with_vrat_access(person, lab, manager)
    made = record_as(technician, vrat_vials, witness=person)
    assert made.witness == person
    confirm_as(manager, made)
    assert statuses(vrat_vials) == {VialStatus.DESTROYED}
    # Taken off the list, the person witnesses no destruction recorded for today any more.
    end_vrat_access(entry, manager)
    again = marked(make_batch, passage0, technician, count=1)
    refused(
        services.InvalidDestruction,
        "witness_without_vrat_access",
        lambda: record_as(technician, again, witness=person),
        "witness",
    )


@pytest.mark.rule("R-END-07")
@pytest.mark.parametrize("had_access_then", [True, False])
def test_a_record_of_a_past_day_asks_the_access_list_of_that_day_not_of_today(
    *,
    had_access_then: bool,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    lab: Lab,
    curator: User,
    technician: User,
    manager: User,
) -> None:
    """A destruction is recorded after the fact: only a future day is refused (_checked_input),
    so the day of the destruction and the day of the record differ. The access list is then read
    as it was at the end of the day of the destruction, never as it is now:

    - `had_access_then`: the witness was on the list on that day and was taken off after it, so
      they hold no access today, and the record is accepted;
    - otherwise the witness was put on the list after that day, so they hold access today, and
      the record is refused."""
    restrict(strain, curator, "cz_vrat")
    person = member_of(lab, Role.TECHNICIAN, "then-or-now", vrat_access=False)
    day = permit_today() - timedelta(days=5)
    if had_access_then:
        with time_machine.travel(_prague_noon(day - timedelta(days=1)), tick=False):
            entry = with_vrat_access(person, lab, manager)
        with time_machine.travel(_prague_noon(day + timedelta(days=1)), tick=False):
            end_vrat_access(entry, manager)
    else:
        with time_machine.travel(_prague_noon(day + timedelta(days=1)), tick=False):
            with_vrat_access(person, lab, manager)
    assert has_vrat_access(user=person, lab=lab, at=timezone.now()) is not had_access_then
    # The vials were marked to destroy on that day: a record is not dated before that.
    with time_machine.travel(_prague_noon(day), tick=False):
        vials = marked(make_batch, passage0, technician, count=1)

    def call() -> DestructionRecord:
        return record_as(technician, vials, witness=person, destroyed_on=day)

    if not had_access_then:
        refused(services.InvalidDestruction, "witness_without_vrat_access", call, "witness")
        return
    made = call()
    assert (made.witness, made.destroyed_on) == (person, day)
    assert made.recorded_at.date() != day  # recorded today, for a destruction of that day


@pytest.mark.rule("R-END-07")
@pytest.mark.parametrize(
    ("granted", "ended", "allowed"),
    [
        (-10, None, True),  # on the list since before, still on it
        (-10, -1, False),  # taken off the day before the destruction
        (-10, 1, True),  # taken off the day after
        (0, None, True),  # put on the list on the day of the destruction
        (1, None, False),  # put on the list the day after
    ],
)
def test_the_witness_access_is_read_at_the_end_of_the_day_of_the_destruction(
    *,
    granted: int,
    ended: int | None,
    allowed: bool,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    lab: Lab,
    curator: User,
    technician: User,
    manager: User,
) -> None:
    """The access list is history: a record of a past day asks the list as it was then. The days
    are counted from the day of the destruction, which is today here (`destroyed_on`)."""
    restrict(strain, curator, "cz_vrat")
    person = member_of(lab, Role.TECHNICIAN, "in-and-out", vrat_access=False)
    day = permit_today()
    with time_machine.travel(_prague_noon(day + timedelta(days=granted)), tick=False):
        entry = with_vrat_access(person, lab, manager)
    if ended is not None:
        with time_machine.travel(_prague_noon(day + timedelta(days=ended)), tick=False):
            end_vrat_access(entry, manager)
    vials = marked(make_batch, passage0, technician, count=1)

    def call() -> DestructionRecord:
        return record_as(technician, vials, witness=person)

    if not allowed:
        refused(services.InvalidDestruction, "witness_without_vrat_access", call, "witness")
        return
    assert call().witness == person


@pytest.mark.rule("R-END-08")
def test_a_vrat_goes_to_a_firm_only_inactivated(
    vrat_vials: list[Vial], technician: User, witness: User
) -> None:
    firm = {"contractor": "Spalovna s.r.o., IČO 12345678", "handover_document": "PP-2026-7"}
    error = refused(
        services.InvalidDestruction,
        "inactivate_before_handover",
        lambda: record_as(
            technician, vrat_vials, witness=witness, inactivated_in_lab=False, **firm
        ),
        "inactivated_in_lab",
    )
    assert "§ 13 h)" in error.detail
    made = record_as(technician, vrat_vials, witness=witness, **firm)
    assert (made.contractor, made.handover_document, made.inactivated_in_lab) == (
        firm["contractor"],
        "PP-2026-7",
        True,
    )
    # The firm's name may be a sole trader's: the event says only that there was one.
    event = AuditEvent.objects.get(event_type="destruction_recorded")
    assert event.changes["destruction"][1]["outside_firm"] is True
    assert "Spalovna" not in str(event.changes)


@pytest.mark.rule("R-END-08")
def test_a_rat_goes_to_a_firm_only_inactivated(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    manager: User,
) -> None:
    """The owner's decision of 2026-11-03: SÚJB gives RAT only to persons who notified RAT
    handling (§ 17a), which a waste firm usually has not. No witness is asked of a RAT."""
    restrict(strain, curator, "cz_rat")
    vials = marked(make_batch, passage0, technician, count=1)
    firm = {"contractor": "Spalovna s.r.o., IČO 12345678", "handover_document": "PP-2026-8"}
    error = refused(
        services.InvalidDestruction,
        "inactivate_before_handover",
        lambda: record_as(technician, vials, inactivated_in_lab=False, **firm),
        "inactivated_in_lab",
    )
    assert "§ 17a" in error.detail
    made = record_as(technician, vials, **firm)
    assert (made.witness, made.inactivated_in_lab) == (None, True)
    confirm_as(manager, made)
    assert statuses(vials) == {VialStatus.DESTROYED}


# Quarantine pests: the method the permit declares (decision Q6).


@pytest.mark.rule("R-END-09")
def test_a_quarantine_pest_is_destroyed_by_the_method_its_permit_declares(
    *,
    quarantine_pest: Strain,
    make_batch: MakeBatch,
    technician: User,
    manager: User,
    lab: Lab,
) -> None:
    vials = marked(make_batch, Passage.objects.get(strain=quarantine_pest, number=0), technician)
    permit = lab.authorisations.get(kind=AuthorisationKind.QUARANTINE_PEST)
    error = refused(
        services.InvalidDestruction,
        "method_not_authorised",
        lambda: record_as(technician, vials, method=DestructionMethod.INCINERATION),
        "method",
    )
    assert error.detail == (
        f"The lab's ÚKZÚZ permit {permit.permit_reference} declares autoclaving: a quarantine pest"
        " is destroyed by that method. A change of method is notified to ÚKZÚZ first."
    )
    made = record_as(technician, vials)
    assert made.authorisation == permit
    confirm_as(manager, made)
    assert statuses(vials) == {VialStatus.DESTROYED}


@pytest.mark.rule("R-END-09")
def test_a_permit_without_a_declared_method_refuses_and_a_lab_without_one_too(
    quarantine_pest: Strain, make_batch: MakeBatch, technician: User, lab: Lab
) -> None:
    vials = marked(make_batch, Passage.objects.get(strain=quarantine_pest, number=0), technician)
    permit = lab.authorisations.get(kind=AuthorisationKind.QUARANTINE_PEST)
    # Recorded before #160: no method (the service never writes one so; the column allows it).
    type(permit).objects.filter(pk=permit.pk).update(destruction_method="")
    refused(
        services.AuthorisationMethodMissing,
        "authorisation_method_missing",
        lambda: record_as(technician, vials),
    )
    type(permit).objects.filter(pk=permit.pk).update(valid_from=permit_today() + timedelta(days=1))
    refused(
        services.InvalidDestruction,
        "lab_authorisation_required",
        lambda: record_as(technician, vials),
        "destroyed_on",
    )


# Entered in error (decree 474/2002 Sb., § 5(4)).


@pytest.mark.rule("R-END-05")
def test_a_waiting_record_entered_in_error_frees_its_vials_for_a_new_one(
    waiting_record: DestructionRecord, technician: User, manager: User
) -> None:
    vials = [v.vial for v in waiting_record.vials.all()]
    refused(
        RuleViolation,
        "reason_required",
        lambda: in_error_as(technician, waiting_record, " "),
        "reason",
    )
    gone = in_error_as(technician, waiting_record)
    assert (gone.status, gone.error_reason, gone.entered_in_error_by) == (
        DestructionStatus.ENTERED_IN_ERROR,
        "Wrong vials.",
        technician,
    )
    assert statuses(vials) == {VialStatus.TO_DESTROY}
    event = AuditEvent.objects.get(event_type="destruction_entered_in_error")
    assert (event.reason, event.changes) == (
        "Wrong vials.",
        {"destruction": [str(gone.public_id), None], "vials_destroyed": [None, False]},
    )
    refused(
        services.DestructionEnteredInError,
        "destruction_entered_in_error",
        lambda: in_error_as(technician, gone),
    )
    refused(
        services.DestructionNotAwaiting,
        "destruction_not_awaiting",
        lambda: confirm_as(manager, gone),
    )
    again = record_as(technician, vials)
    assert again.number == gone.number + 1


@pytest.mark.rule("R-END-05")
def test_a_confirmed_record_is_entered_in_error_by_a_manager_and_its_vials_stay_destroyed(
    waiting_record: DestructionRecord, technician: User, manager: User, second_manager: User
) -> None:
    done = confirm_as(manager, waiting_record)
    vials = [v.vial for v in done.vials.all()]
    refused(Forbidden, "permission_denied", lambda: in_error_as(technician, done))
    gone = in_error_as(second_manager, done)
    assert gone.status == DestructionStatus.ENTERED_IN_ERROR
    assert statuses(vials) == {VialStatus.DESTROYED}  # the material is gone


def test_a_record_of_a_strain_without_restrictions_is_entered_in_error_by_the_bench(
    passage0: Passage, make_batch: MakeBatch, technician: User
) -> None:
    made = record_as(technician, marked(make_batch, passage0, technician, count=1))
    assert in_error_as(technician, made).status == DestructionStatus.ENTERED_IN_ERROR


# A found vial of a strain whose material was destroyed (#150, decision Q11): the same record.


def test_a_found_vial_of_a_destroyed_regulated_strain_takes_the_same_two_people(
    *,
    regulated: Strain,
    make_batch: MakeBatch,
    technician: User,
    curator: User,
    manager: User,
) -> None:
    passage = Passage.objects.get(strain=regulated, number=0)
    lost, held = vials_of(make_batch(passage, vial_count=2))
    with audit_context(channel=Channel.API, actor=technician, request_id="req-lose"):
        services.vial_transition(
            access=access_for(technician), vial=lost, status=VialStatus.LOST, reason="gone"
        )
    data = strains.Deaccession(DeaccessionCause.CONTAMINATED, "Mixed culture.")
    with audit_context(channel=Channel.API, actor=curator, request_id="req-propose"):
        proposal = strains.strain_deaccession_propose(
            access=access_for(curator), strain=regulated, data=data
        )
    with audit_context(channel=Channel.API, actor=manager, request_id="req-deaccession"):
        strains.strain_deaccession_confirm(
            access=access_for(manager), strain=regulated, proposal=proposal.public_id
        )
    found = mark_to_destroy(technician, [lost])  # lost > to_destroy (EDGES_MATERIAL_DESTROYED)
    made = record_as(technician, [*found, Vial.objects.get(pk=held.pk)])
    assert made.completed_at is None  # a regulated strain waits for its second person
    confirm_as(manager, made)
    assert statuses([lost, held]) == {VialStatus.DESTROYED}


# No personal value in an event (ADR 0005).


def test_no_event_holds_a_name_or_an_address(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    witness: User,
    manager: User,
    second_manager: User,
) -> None:
    restrict(strain, curator, "cz_vrat")
    people = (technician, witness, manager, second_manager)
    for person in people:
        type(person).objects.filter(pk=person.pk).update(
            first_name=f"First{person.pk}", last_name=f"Last{person.pk}"
        )
    made = record_as(technician, marked(make_batch, passage0, technician), witness=witness)
    confirm_as(manager, made)
    in_error_as(second_manager, made)
    personal = {
        value
        for person in User.objects.filter(pk__in=[p.pk for p in people])
        for value in (person.username, person.email, person.first_name, person.last_name)
        if value
    }
    events = AuditEvent.objects.filter(
        event_type__in=[
            "destruction_recorded",
            "destruction_confirmed",
            "destruction_entered_in_error",
            "vials_destroyed",
            "vial_status_changed",
        ]
    )
    # Two marked to destroy, the record, the confirmation with its two vials and summary, the
    # entry in error.
    assert events.count() == 8
    for event in events:
        text = f"{event.changes} {event.reason} {event.actor_label}"
        assert not {value for value in personal if value in text}, event.event_type
        assert event.actor_label.startswith("user:")


# The API.


def post(user: User, body: dict[str, Any], path: str = "") -> Any:
    return logged_in(user).post(f"{DESTRUCTIONS_URL}{path}", body, content_type="application/json")


def body_for(strain: Strain, vials: list[Vial], **changes: Any) -> dict[str, Any]:
    return {
        "strain": str(strain.public_id),
        "vials": [str(v.public_id) for v in vials],
        "destroyed_on": permit_today().isoformat(),
        "method": "autoclave",
        "verification": VERIFIED,
        "reason": "Contaminated.",
        **changes,
    }


def test_record_and_confirm_through_the_api(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    witness: User,
    manager: User,
    lab: Lab,
    other_lab: Lab,
    outsider: User,
) -> None:
    restrict(strain, curator, "cz_vrat")
    vials = marked(make_batch, passage0, technician)
    member = str(membership(witness, lab).public_id)
    elsewhere = Membership.objects.filter(lab=other_lab).first()
    assert elsewhere is not None
    # A member of another lab is unknown, like a missing one.
    assert_problem(
        post(technician, body_for(strain, vials, witness=str(elsewhere.public_id))),
        400,
        "invalid",
        "witness",
    )
    unknown = {**body_for(strain, vials), "vials": [str(vials[0].public_id), "nope"]}
    assert_problem(post(technician, unknown), 400, "invalid", "vials.1")
    assert_problem(post(technician, body_for(strain, vials)), 400, "required", "witness")
    created = post(technician, body_for(strain, vials, witness=member))
    assert created.status_code == 201, created.json()
    row = created.json()
    assert (row["awaits_confirmation"], row["witness"], row["recorded_by"], row["status"]) == (
        True,
        "present-member",
        "technician",
        "valid",
    )
    assert [v["label"] for v in row["vials"]] == [
        f"{strain.accession_number} / 1 / 1",
        f"{strain.accession_number} / 1 / 2",
    ]
    assert "location" not in str(row)
    confirm = f"{row['public_id']}/confirm/"
    assert_problem(post(curator, {}, confirm), 403, "permission_denied")
    done = post(manager, {}, confirm)
    assert (done.status_code, done.json()["confirmed_by"], done.json()["awaits_confirmation"]) == (
        200,
        "manager",
        False,
    )
    assert_problem(post(manager, {}, confirm), 409, "destruction_not_awaiting")


@pytest.mark.parametrize("records", [1, 5])
def test_the_list_query_count_is_exact_and_flat(
    *,
    records: int,
    passage0: Passage,
    make_batch: MakeBatch,
    technician: User,
    viewer: User,
    query_baseline: QueryBaseline,
) -> None:
    for _ in range(records):
        record_as(technician, marked(make_batch, passage0, technician))
    client = logged_in(viewer)
    strain = str(passage0.strain.public_id)
    # Session, user, memberships, the lab, the count, the page with its strain and people, and
    # the vials of the page's records with their batches.
    with query_baseline("destruction_list"):
        response = client.get(DESTRUCTIONS_URL, {"strain": strain})
    assert response.json()["count"] == records


class TestDestructionContract(Readers, ViewsetContract):
    """Entering a record in error is bench work: a viewer reads it and is refused (403)."""

    viewset = DestructionViewSet
    url = DESTRUCTIONS_URL
    audit_model = AuditEvent
    writes = (
        Write(
            "enter-in-error/", {"reason": "the wrong vials"}, changes=DestructionRecord, status=200
        ),
    )

    @pytest.fixture
    def obj(self, passage0: Passage, make_batch: MakeBatch, technician: User) -> DestructionRecord:
        return record_as(technician, marked(make_batch, passage0, technician, count=1))


class TestDestructionConfirmContract(Readers, ViewsetContract):
    """Confirming is a manager's: a curator reads the record and is refused (403)."""

    viewset = DestructionViewSet
    url = DESTRUCTIONS_URL
    audit_model = AuditEvent
    writes = (Write("confirm/", {}, changes=DestructionRecord, status=200),)

    def audit_rows(self) -> int:
        """The confirmation's own event: its vials record theirs beside it."""
        return AuditEvent.objects.filter(event_type="destruction_confirmed").count()

    @pytest.fixture
    def obj(self, waiting_record: DestructionRecord) -> DestructionRecord:
        return waiting_record

    @pytest.fixture
    def reader(self, curator: User) -> User:
        return curator

    @pytest.fixture
    def writer(self, manager: User) -> User:
        return manager


# What the mutation testing of services.destructions found unpinned (#308).


@pytest.mark.rule("R-END-05")
def test_the_texts_are_stored_trimmed_and_up_to_their_limit(
    passage0: Passage, make_batch: MakeBatch, technician: User
) -> None:
    """Each text is stored as normalised, a text of exactly its limit passes, and a firm that
    took the material alive is stored so, also for a strain the rule does not hold to it."""
    vials = marked(make_batch, passage0, technician, count=1)
    made = record_as(
        technician,
        vials,
        reason="  Contaminated.  ",
        method=DestructionMethod.OTHER,
        method_detail=" Burnt  on site ",
        verification="  Strip   negative ",
        contractor=" Firm  s.r.o. ",
        handover_document=" PP-1 ",
        inactivated_in_lab=False,
        run="x" * 100,
    )
    made.refresh_from_db()
    assert (
        made.reason,
        made.method_detail,
        made.verification,
        made.contractor,
        made.handover_document,
        made.inactivated_in_lab,
        made.run,
    ) == (
        "Contaminated.",
        "Burnt on site",
        "Strip negative",
        "Firm s.r.o.",
        "PP-1",
        False,
        "x" * 100,
    )
    recorded = AuditEvent.objects.get(event_type="destruction_recorded").changes["destruction"][1]
    assert (recorded["outside_firm"], recorded["inactivated_in_lab"]) == (True, False)


@pytest.mark.rule("R-END-07")
def test_a_deactivated_member_witnesses_nothing(
    vrat_vials: list[Vial], technician: User, lab: Lab
) -> None:
    """Unknown as any other: refused before the access list is asked (an inactive account holds
    no open entry on it)."""
    person = member_of(lab, Role.TECHNICIAN, "deactivated", is_active=False)
    refused(
        services.InvalidDestruction,
        "does_not_exist",
        lambda: record_as(technician, vrat_vials, witness=person),
        "witness",
    )


@pytest.mark.rule("R-END-07")
def test_the_day_of_the_destruction_ends_at_midnight_in_prague(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    lab: Lab,
    curator: User,
    technician: User,
    manager: User,
) -> None:
    """Taken off the list half an hour after Prague's midnight: on the list for the whole Czech
    day, though the UTC day had not ended yet."""
    restrict(strain, curator, "cz_vrat")
    person = member_of(lab, Role.TECHNICIAN, "past-midnight", vrat_access=False)
    day = permit_today() - timedelta(days=5)
    with time_machine.travel(_prague_noon(day - timedelta(days=1)), tick=False):
        entry = with_vrat_access(person, lab, manager)
    after_midnight = datetime.combine(day + timedelta(days=1), time(0, 30), tzinfo=PERMIT_TIME_ZONE)
    with time_machine.travel(after_midnight, tick=False):
        end_vrat_access(entry, manager)
    with time_machine.travel(_prague_noon(day), tick=False):
        vials = marked(make_batch, passage0, technician, count=1)
    assert record_as(technician, vials, witness=person, destroyed_on=day).witness == person


@pytest.mark.rule("R-END-09")
def test_after_its_permit_a_quarantine_pest_takes_the_method_of_the_last_one_that_started(
    quarantine_pest: Strain, make_batch: MakeBatch, technician: User, lab: Lab
) -> None:
    """Material is destroyed when the activity ends, after the permit too: the permit that
    started last declares the method, though an older one was entered after it."""
    vials = marked(make_batch, Passage.objects.get(strain=quarantine_pest, number=0), technician)
    last = lab.authorisations.get(kind=AuthorisationKind.QUARANTINE_PEST)
    type(last).objects.filter(pk=last.pk).update(expires_on=permit_today() - timedelta(days=30))
    make_permit(
        lab,
        AuthorisationKind.QUARANTINE_PEST,
        permit_reference="older-permit",
        valid_from=date(2019, 1, 1),
        expires_on=date(2019, 12, 31),
        destruction_method=DestructionMethod.CHEMICAL,
    )
    refused(
        services.InvalidDestruction,
        "method_not_authorised",
        lambda: record_as(technician, vials, method=DestructionMethod.CHEMICAL),
        "method",
    )
    made = record_as(technician, vials)
    assert made.authorisation == last
    recorded = AuditEvent.objects.get(event_type="destruction_recorded").changes["destruction"][1]
    assert recorded["authorisation"] == str(last.public_id)


@pytest.mark.rule("R-END-09")
def test_of_two_permits_that_started_the_same_day_the_later_entered_declares_the_method(
    quarantine_pest: Strain, make_batch: MakeBatch, technician: User, lab: Lab
) -> None:
    vials = marked(make_batch, Passage.objects.get(strain=quarantine_pest, number=0), technician)
    first = lab.authorisations.get(kind=AuthorisationKind.QUARANTINE_PEST)
    ended = permit_today() - timedelta(days=30)
    type(first).objects.filter(pk=first.pk).update(expires_on=ended)
    later = make_permit(
        lab,
        AuthorisationKind.QUARANTINE_PEST,
        permit_reference="re-entered",
        valid_from=first.valid_from,
        expires_on=ended,
        destruction_method=DestructionMethod.CHEMICAL,
    )
    assert later.pk > first.pk
    made = record_as(technician, vials, method=DestructionMethod.CHEMICAL)
    assert made.authorisation == later


@pytest.mark.rule("R-END-09")
def test_only_the_labs_own_quarantine_permit_declares_the_method(
    *,
    quarantine_pest: Strain,
    make_batch: MakeBatch,
    technician: User,
    lab: Lab,
    other_lab: Lab,
) -> None:
    """Another lab's permit and the lab's VRAT permit, both in force, declare nothing here."""
    vials = marked(make_batch, Passage.objects.get(strain=quarantine_pest, number=0), technician)
    own = lab.authorisations.get(kind=AuthorisationKind.QUARANTINE_PEST)
    type(own).objects.filter(pk=own.pk).update(valid_from=permit_today() + timedelta(days=1))
    make_permit(lab, AuthorisationKind.CZ_VRAT)
    make_permit(other_lab, AuthorisationKind.QUARANTINE_PEST)
    refused(
        services.InvalidDestruction,
        "lab_authorisation_required",
        lambda: record_as(technician, vials),
        "destroyed_on",
    )


@pytest.mark.rule("R-END-03")
def test_records_are_numbered_per_lab_and_from_one_each_year(
    *,
    passage0: Passage,
    make_batch: MakeBatch,
    technician: User,
    other_lab: Lab,
    outsider: User,
    make_depositor: MakeDepositor,
    exempli: Taxon,
) -> None:
    access = access_for(outsider)
    with as_actor(outsider):
        deposit = deposits.deposit_receive(
            access=access,
            lab=other_lab,
            data=NewDeposit(
                depositor=make_depositor(lab=other_lab, actor=outsider),
                received_on=date(2026, 10, 1),
                condition=Condition.INTACT,
                name_as_received="Testella exempli B1",
                sent_from="CZ",
                stated_restrictions=(),
                terms=terms(),
            ),
        )
        deposit = deposits.deposit_start_check(access=access, deposit=deposit)
        deposit = deposits.deposit_accept(access=access, deposit=deposit, facts=facts(exempli))
    elsewhere = Passage.objects.get(strain=deposit.strain, number=0)
    record_as(outsider, marked(make_batch, elsewhere, outsider, actor=outsider))
    assert record_as(technician, marked(make_batch, passage0, technician)).number == 1
    next_year = datetime.combine(
        date(permit_today().year + 1, 1, 15), time(12), tzinfo=PERMIT_TIME_ZONE
    )
    with time_machine.travel(next_year, tick=False):
        made = record_as(technician, marked(make_batch, passage0, technician))
    assert (made.year, made.number) == (permit_today().year + 1, 1)


@pytest.mark.rule("R-END-06", "R-END-08")
def test_a_firm_that_took_it_alive_outdates_a_record_whose_strain_became_a_rat(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    manager: User,
) -> None:
    """A dual-use strain may go to a firm alive; a RAT may not: the confirmation asks the rules
    of the record as recorded, its firm and the inactivation too."""
    restrict(strain, curator, "dual_use")
    made = record_as(
        technician,
        marked(make_batch, passage0, technician, count=1),
        contractor="Spalovna s.r.o., IČO 12345678",
        handover_document="PP-2026-9",
        inactivated_in_lab=False,
    )
    with audit_context(channel=Channel.API, actor=curator, request_id="req-rat"):
        strains.strain_restriction_add(
            access=access_for(curator), strain=strain, restriction=RAT, reason="r"
        )
    refused(services.DestructionOutdated, "destruction_outdated", lambda: confirm_as(manager, made))


@pytest.mark.rule("R-END-05", "R-END-06")
def test_a_confirmation_takes_the_vials_out_of_their_places_by_the_manager(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    manager: User,
    tree: Tree,
) -> None:
    restrict(strain, curator, "cz_rat")
    vials = marked(make_batch, passage0, technician, box=tree.box)
    made = record_as(technician, vials)
    done = confirm_as(manager, made)
    placements = VialPlacement.objects.filter(vial__in=vials)
    assert {(p.removed_at, p.removal_reason, p.removed_by_id) for p in placements} == {
        (done.completed_at, "destroyed", manager.pk)
    }
    event = AuditEvent.objects.get(event_type="destruction_confirmed")
    assert (event.strain_id, event.lab_id) == (strain.public_id, strain.lab_id)


@pytest.mark.rule("R-END-05")
def test_entered_in_error_is_an_event_of_the_strain_and_its_lab(
    waiting_record: DestructionRecord, technician: User
) -> None:
    in_error_as(technician, waiting_record)
    event = AuditEvent.objects.get(event_type="destruction_entered_in_error")
    strain = waiting_record.strain
    assert (event.strain_id, event.lab_id) == (strain.public_id, strain.lab_id)


@pytest.mark.rule("R-END-03")
def test_the_day_a_vial_was_marked_to_destroy_is_the_czech_day(
    passage0: Passage, make_batch: MakeBatch, technician: User, as_technician: Any
) -> None:
    """Marked half an hour after Prague's midnight, still the previous day in UTC: a destruction
    dated that UTC day is before the marking, one dated the Czech day is not (#317)."""
    day = permit_today() - timedelta(days=5)
    after_midnight = datetime.combine(day, time(0, 30), tzinfo=PERMIT_TIME_ZONE)
    assert after_midnight.astimezone(UTC).date() == day - timedelta(days=1)
    with time_machine.travel(after_midnight, tick=False):
        vials = marked(make_batch, passage0, technician, count=1)
    access = access_for(technician)
    refused(
        services.InvalidDestruction,
        "invalid",
        lambda: services.destruction_record(
            access=access,
            strain=passage0.strain,
            data=new_destruction(vials, destroyed_on=day - timedelta(days=1)),
        ),
        "destroyed_on",
        detail=BEFORE_MARKED,
    )
    assert record_as(technician, vials, destroyed_on=day).destroyed_on == day


@pytest.mark.rule("R-REG-01")
def test_a_confirmed_destruction_writes_an_issue_line_with_its_record(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    manager: User,
    tree: Tree,
) -> None:
    """Annex 3 of decree 474/2002 Sb.: Výdej and Druh a číslo dokladu. The destroyed vials leave
    the agent's sheet as an issue, the destruction record is the document."""
    restrict(strain, curator, "cz_rat")
    vials = marked(make_batch, passage0, technician, box=tree.box)
    done = confirm_as(manager, record_as(technician, vials))
    line = RegisterLine.objects.filter(lab_id=strain.lab_id).order_by("pk").last()
    assert line is not None
    assert (line.kind, line.received, line.issued, line.vials) == (
        RegisterLineKind.ISSUE,
        None,
        Decimal(2),
        2,
    )
    assert line.document == f"Destruction record {done.label}"
    assert line.note == "Destroyed"


# Names kept on the record (#351, Mirek's decision of 2026-12-05).


@pytest.mark.rule("R-END-05")
def test_a_regulated_record_keeps_its_peoples_names_through_an_erasure(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    manager: User,
    lab: Lab,
    tree: Tree,
) -> None:
    """The recorder's and the confirmer's first and last name stay on a regulated record and in
    the API after an erasure clears the users' names (#351)."""
    restrict(strain, curator, "cz_rat")
    vials = marked(make_batch, passage0, technician, box=tree.box)
    done = confirm_as(manager, record_as(technician, vials))
    names = (done.recorded_by_name, done.confirmed_by_name)
    assert names == (
        f"{technician.first_name} {technician.last_name}",
        f"{manager.first_name} {manager.last_name}",
    )
    with audit_context(
        channel=Channel.COMMAND, actor_kind=ActorKind.SYSTEM, actor_label="command:test"
    ):
        user_services.user_erase(user=technician, reason="Left the institute.")
    done.refresh_from_db()
    assert User.objects.get(pk=technician.pk).first_name == ""
    assert (done.recorded_by_name, done.confirmed_by_name) == names
    row = logged_in(manager).get(f"/api/v1/labs/{lab.public_id}/destructions/{done.public_id}/")
    assert (row.json()["recorded_by_name"], row.json()["confirmed_by_name"]) == names


@pytest.mark.rule("R-END-05")
def test_a_regulated_record_is_refused_to_a_recorder_without_a_name(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    lab: Lab,
    tree: Tree,
) -> None:
    restrict(strain, curator, "cz_rat")
    nameless = member_of(lab, Role.TECHNICIAN, "nameless-recorder", first_name="", last_name="")
    vials = marked(make_batch, passage0, nameless, box=tree.box)
    with pytest.raises(NameMissing) as refused:
        record_as(nameless, vials)
    assert refused.value.code == "name_missing"
    assert not DestructionRecord.objects.filter(strain=strain).exists()


def stored_witness_name(record: DestructionRecord) -> str:
    return DestructionRecord.objects.values_list("witness_name", flat=True).get(pk=record.pk)


@pytest.mark.rule("R-END-05")
@pytest.mark.parametrize("kind", ["none", "cz_rat"])
def test_a_record_keeps_its_witnesss_name_and_none_without_a_witness(
    *,
    kind: str,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    lab: Lab,
) -> None:
    """Any record may name a witness, and keeps their first and last name as they are then
    (#351): a regulated one because the law keeps it, any other as the user holds them now."""
    restrict(strain, curator, kind)
    person = member_of(
        lab, Role.TECHNICIAN, "named-witness", first_name="Wanda", last_name="Svědková"
    )
    witnessed = record_as(technician, marked(make_batch, passage0, technician), witness=person)
    alone = record_as(technician, marked(make_batch, passage0, technician))
    assert (stored_witness_name(witnessed), stored_witness_name(alone)) == ("Wanda Svědková", "")


@pytest.mark.rule("R-END-05")
def test_a_regulated_record_is_refused_to_a_witness_without_a_name(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    lab: Lab,
) -> None:
    """The refusal names the witness's field, not the recorder's own name."""
    nameless = member_of(lab, Role.TECHNICIAN, "nameless-witness", first_name="", last_name="")
    restrict(strain, curator, "cz_rat")
    vials = marked(make_batch, passage0, technician)
    with pytest.raises(NameMissing) as refused:
        record_as(technician, vials, witness=nameless)
    assert (refused.value.code, refused.value.attr, refused.value.detail) == (
        "name_missing",
        "witness",
        "This member's first and last name are not recorded: an administrator records them first.",
    )
    assert not DestructionRecord.objects.filter(strain=strain).exists()


@pytest.mark.rule("R-END-07")
def test_a_vrat_witness_is_on_the_list_of_the_workplace_the_vials_are_in(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    make_unit: MakeUnit,
    lab: Lab,
    curator: User,
    technician: User,
    manager: User,
) -> None:
    """#420: a witness on the list of another workplace of the lab does not count for vials in a
    box of the second workplace; on that workplace's list they do."""
    with as_actor(curator):
        second = labs.workplace_create(lab=lab, name="Suite B", location="Building B")
    freezer = make_unit(UnitKind.FREEZER, "Freezer B")
    with as_actor(curator):
        storage.unit_set_workplace(access=access_for(curator), unit=freezer, workplace=second)
    rack = make_unit(UnitKind.RACK, "Rack B", freezer, slot=1)
    box = make_unit(UnitKind.BOX, "Box B", rack, slot=1)
    vials = marked(make_batch, passage0, technician, count=1, box=box)
    restrict(strain, curator, "cz_vrat")
    give_vrat_access(lab, technician, second)  # the recorder's own hands there (R-END-10)
    person = member_of(lab, Role.TECHNICIAN, "main-list-only", vrat_access=False)
    with_vrat_access(person, lab, manager)  # the lab's first workplace only
    refused(
        services.InvalidDestruction,
        "witness_without_vrat_access",
        lambda: record_as(technician, vials, witness=person),
        "witness",
    )
    give_vrat_access(lab, person, second)
    assert record_as(technician, vials, witness=person).witness == person
