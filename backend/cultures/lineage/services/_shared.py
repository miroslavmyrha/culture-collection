"""Shared by the lineage services: entity names, input checks, locks, the vial's edge."""

import unicodedata
from collections.abc import Callable, Iterable, Iterator, Sequence
from datetime import datetime
from typing import Any

from django.db.models import Model
from django.utils import timezone

from cultures.audit.events import Change, record_event
from cultures.audit.registry import (
    VIAL_STATUS_CHANGED,
)
from cultures.biosafety.models import RegulatoryListEntry, RestrictionKind
from cultures.biosafety.policy import (
    NEEDS_PERMIT,
    GmoAgent,
    RatAgent,
    Within,
    permit_today,
    require_agents,
    require_contained,
    require_health_notice,
    require_notified,
    require_within,
)
from cultures.core.constraints import arbitrated
from cultures.core.exceptions import DomainError, NotFound, RuleViolation
from cultures.labs.access import Access
from cultures.labs.models import Lab, TrainingKind, Workplace
from cultures.labs.selectors import has_vrat_access, is_trained
from cultures.storage.models import StorageUnit
from cultures.storage.policy import may_store
from cultures.strains.models import Strain, StrainRestriction, StrainStatus
from cultures.strains.selectors import diagnostic_start

from ..models import (
    EDGES,
    HELD,
    NOT_IN_A_BOX,
    RemovalReason,
    Vial,
    VialPlacement,
    VialStatus,
    vial_edges,
)
from .errors import (
    DestructionNeedsRecord,
    EdgeNotAllowed,
    InvalidVial,
    MaterialDestroyed,
    StrainNotActive,
)
from .register import Movement, WorkplaceUnknown, moves_stock, register_movement_locked

PASSAGE = "passage"
BATCH = "batch"
VIAL = "vial"
CHECK = "check"
# The states a person sets through the vial form. Reserved and distributed belong to
# distribution (#18, D19), destroyed to the destruction record (#160).
MANUAL_TARGETS: frozenset[VialStatus] = frozenset(VialStatus) - {
    VialStatus.RESERVED,
    VialStatus.DISTRIBUTED,
    VialStatus.DESTROYED,
}
# A strain in these states may be grown and preserved.
LIVING = (StrainStatus.ACTIVE, StrainStatus.RESTRICTED)


def normalised(text: str) -> str:
    """One space between words, NFC."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def _check_reason(reason: str) -> str:
    text = reason.strip()
    if not text:
        raise RuleViolation("A reason is required.", code="reason_required", attr="reason")
    return text


# Under the lab lock.


def _living_strain(strain_id: int) -> Strain:
    """The strain's row, locked: its batch numbers are taken under it."""
    strain = Strain.objects.select_for_update().filter(pk=strain_id).first()
    if strain is None:
        raise NotFound
    if strain.status not in LIVING:
        raise StrainNotActive
    return strain


def _locked_vial(vial: Vial) -> Vial:
    locked = (
        Vial.objects.select_for_update(of=("self",))
        .select_related("batch__strain")
        .filter(pk=vial.pk)
        .first()
    )
    if locked is None:
        raise NotFound
    return locked


def _locked_box(box: StorageUnit, lab_id: int, attr: str = "box") -> StorageUnit:
    """The box as committed now, locked: its positions are counted and taken under it."""
    locked = StorageUnit.objects.select_for_update().filter(pk=box.pk, lab_id=lab_id).first()
    if locked is None:
        raise InvalidVial("Invalid storage unit.", code="does_not_exist", attr=attr)
    return locked


def _check_may_store(box: StorageUnit, strain: Strain, attr: str = "box") -> None:
    """ADR 0009: a box, active along its path, with a cap at or above the strain's group."""
    decision = may_store(unit=box, risk_group=strain.risk_group)
    if not decision.allowed:
        raise InvalidVial(decision.detail, code=decision.code, attr=attr)


def _open_placement(vial: Vial) -> VialPlacement | None:
    return (
        VialPlacement.objects.select_for_update(of=("self",))
        .select_related("box")
        .filter(vial=vial, removed_at__isnull=True)
        .first()
    )


def _save_all(rows: Sequence[VialPlacement], errors: dict[str, DomainError]) -> None:
    """_save for several placements in one insert (vials_place, #77)."""
    with arbitrated(errors):
        VialPlacement.objects.bulk_create(rows)


def _ref(obj: Model | None) -> str | None:
    return None if obj is None else str(obj.public_id)  # type: ignore[attr-defined]


def _where(placement: VialPlacement | None) -> dict[str, Any] | None:
    if placement is None:
        return None
    return {"box": _ref(placement.box), "row": placement.row, "col": placement.col}


def _fill_order(box: StorageUnit) -> Iterator[tuple[int, int]]:
    """Every position of the box, row by row: A1, A2, ..., B1."""
    assert box.rows is not None and box.cols is not None  # noqa: S101 (a box has a size)
    for row in range(1, box.rows + 1):
        for col in range(1, box.cols + 1):
            yield row, col


def _free_positions(box: StorageUnit) -> list[tuple[int, int]]:
    taken = set(
        VialPlacement.objects.filter(box=box, removed_at__isnull=True).values_list("row", "col")
    )
    return [position for position in _fill_order(box) if position not in taken]


def _close(placement: VialPlacement, access: Access, reason: RemovalReason, now: datetime) -> None:
    placement.removed_at = now
    placement.removed_by = access.user
    placement.removal_reason = reason
    placement.save(update_fields=["removed_at", "removed_by", "removal_reason", "updated_at"])


def _transition(
    locked: Vial, status: VialStatus, reason: str, access: Access, *, register: bool = True
) -> None:
    """Caller holds the lab lock and the vial's row. Checks the edge (the strain's as read with the
    vial, under the lab lock its deaccession takes too), closes the placement of a vial that
    leaves its box, and records one event with both. Never to destroyed: that is the
    destruction record's (services.destructions)."""
    old = VialStatus(locked.status)
    strain = locked.batch.strain
    if status == VialStatus.DESTROYED:
        raise DestructionNeedsRecord
    if status not in vial_edges(strain)[old]:
        if status in EDGES[old]:
            raise MaterialDestroyed
        raise EdgeNotAllowed(
            f"A vial cannot go from {old.label.lower()} to {status.label.lower()}."
        )
    if status == VialStatus.ENTERED_IN_ERROR and locked.status_changed_at is not None:
        raise EdgeNotAllowed(
            "Only a vial whose state never changed can be entered in error.",
            code="vial_has_history",
        )
    now = timezone.now()
    changes: dict[str, Any] = {"status": [old, status]}
    if status in NOT_IN_A_BOX:
        current = _open_placement(locked)
        if current is not None:
            _close(current, access, RemovalReason(status), now)
            changes["location"] = [_where(current), None]
    locked.status, locked.status_changed_at = status, now
    locked.save(update_fields=["status", "status_changed_at", "updated_at"])
    record_event(
        VIAL_STATUS_CHANGED,
        Change(
            VIAL,
            locked.public_id,
            changes,
            lab_id=locked.lab_id,
            strain_id=locked.batch.strain.public_id,
        ),
        reason=reason,
    )
    if register:
        _register_line(access, locked, old, status, reason)


def _register_line(
    access: Access, locked: Vial, old: VialStatus, status: VialStatus, reason: str
) -> None:
    """#171: a vial that leaves the lab's stock or comes back writes its register line. A
    shipment writes one line per request line itself (register=False)."""
    received = moves_stock(old, status)
    if received is not None:
        register_movement_locked(
            access=access,
            strain=locked.batch.strain,
            vials=[locked],
            received=received,
            movement=Movement(note=f"{status.label}: {reason}"),
            attr="status",
        )


# The vials a lab holds of an agent, against the quantity of its permit (#170): in a box, out
# of one, reserved, quarantined, or marked to destroy and not destroyed yet.
HELD_FOR_PERMIT: frozenset[VialStatus] = HELD | {VialStatus.TO_DESTROY}


def _gated_restrictions(strain: Strain) -> list[StrainRestriction]:
    """The strain's active restrictions a permit (#170), a RAT notice (#181) or a GMO
    authorisation (#182) gates, each with its list entry: one query for all. Caller holds the
    strain."""
    return list(
        StrainRestriction.objects.filter(
            strain=strain,
            ended_at__isnull=True,
            kind__in=sorted({*NEEDS_PERMIT, RestrictionKind.CZ_RAT, RestrictionKind.GMO}),
        )
        .select_related("list_entry__list")
        .order_by("pk")
    )


def permit_entries(strain: Strain) -> list[tuple[str, RegulatoryListEntry | None]]:
    """The strain's active restrictions of a kind a permit covers, each with its list entry.
    Caller holds the strain."""
    return [(r.kind, r.list_entry) for r in _gated_restrictions(strain) if r.kind in NEEDS_PERMIT]


def held_of_agent(lab_id: int, entry: RegulatoryListEntry) -> int:
    """How many vials of the agent the lab holds: of strains with an active restriction naming an
    entry with the same list and code."""
    return (
        Vial.objects.filter(
            lab_id=lab_id,
            status__in=sorted(HELD_FOR_PERMIT),
            batch__strain__restrictions__ended_at__isnull=True,
            batch__strain__restrictions__list_entry__list__code=entry.list.code,
            batch__strain__restrictions__list_entry__code=entry.code,
        )
        .distinct()
        .count()
    )


def _rat_agent(r: StrainRestriction) -> RatAgent:
    """A RAT restriction as policy.require_notified asks it (#181): a culture from a diagnostic
    sample counts its 30 days from the day the lab received the sample."""
    return RatAgent(r.list_entry, None, diagnostic_start(r) if r.diagnostic_culture else None)


def _require_rat_notices(
    lab_id: int,
    gated: list[StrainRestriction],
    workplace: Callable[[], int | None] | None,
) -> None:
    """The RAT among `gated` need the lab's notice (#181); the workplace is asked only then."""
    rats = [_rat_agent(r) for r in gated if r.kind == RestrictionKind.CZ_RAT]
    if not rats:
        return
    where = None if workplace is None else workplace()
    require_notified(lab_id=lab_id, agents=rats, workplace_id=where)


def _require_gmo_authorisations(
    lab_id: int,
    gated: list[StrainRestriction],
    workplace: Callable[[], int | None] | None,
) -> None:
    """The GMOs among `gated` need the lab's authorisation (#182); the workplace is asked only
    then."""
    gmos = [
        GmoAgent(r.gmo_id, r.reference, r.gmo_category)
        for r in gated
        if r.kind == RestrictionKind.GMO
    ]
    if not gmos:
        return
    where = None if workplace is None else workplace()
    require_contained(lab_id=lab_id, agents=gmos, workplace_id=where)


def _require_health_notice(strain: Strain, workplace: Callable[[], int | None] | None) -> None:
    """A strain of risk group 2 to 4 needs the lab's notice to the public health authority (#184);
    the workplace is asked only then."""
    if strain.risk_group < 2:  # noqa: PLR2004 (act 258/2000 Sb., § 41(1): groups 2 to 4)
        return
    where = None if workplace is None else workplace()
    require_health_notice(lab_id=strain.lab_id, risk_group=strain.risk_group, workplace_id=where)


class VratAccessRequired(RuleViolation):
    """Act 281/2002 Sb., § 14a(4) to (6): a highly risky agent (VRAT) is handled only by a person
    on the access list of its workplace (#329) who holds a training from the last year (#330)."""

    default_code = "vrat_access_required"
    default_detail = (
        "You are not on the VRAT access list of this workplace with a security training from the"
        " last year: a highly risky agent (VRAT) is handled only by a person on it (act 281/2002"
        " Sb., § 14a)."
    )


def _is_vrat(strain: Strain) -> bool:
    """Whether the strain has an active VRAT restriction."""
    return StrainRestriction.objects.filter(
        strain=strain, ended_at__isnull=True, kind=RestrictionKind.CZ_VRAT
    ).exists()


def _require_vrat_hands(
    access: Access, strain: Strain, workplace: Callable[[], int | None] | None = None
) -> None:
    """A person takes the material of a VRAT strain only from the list of the workplace
    `workplace` gives, or of any workplace of the lab when the use has no place (#329, Mirek's
    decision of 2026-12-06), with a training that counts today (#330). Nothing is asked for a
    strain that is no VRAT. Caller holds the lab lock."""
    if not _is_vrat(strain):
        return
    if not Workplace.objects.filter(lab_id=strain.lab_id).exists():
        # No list can exist without a workplace: the register's refusal says what to do first.
        raise WorkplaceUnknown(attr="box")
    place = workplace() if workplace is not None else None
    if not has_vrat_access(
        user=access.user,
        lab=Lab(pk=strain.lab_id),
        at=timezone.now(),
        workplace_id=place,
    ):
        raise VratAccessRequired


class RatTrainingRequired(RuleViolation):
    """Act 281/2002 Sb., § 17c(1) d): "zajistit, aby osoba, která má přístup k rizikovému
    biologickému agens nebo toxinu, byla každoročně proškolena ..." (#397, gated like the VRAT
    security training of #330)."""

    default_code = "rat_training_required"
    default_detail = (
        "You hold no RAT security training of the lab from the last year: a risky agent (RAT) is"
        " handled only by a person trained every year (act 281/2002 Sb., § 17c(1) d))."
    )


def _is_rat(strain: Strain) -> bool:
    """Whether the strain has an active RAT restriction."""
    return StrainRestriction.objects.filter(
        strain=strain, ended_at__isnull=True, kind=RestrictionKind.CZ_RAT
    ).exists()


def _require_rat_training(access: Access, strain: Strain) -> None:
    """A person takes the material of a RAT strain only with a RAT security training of the lab
    that counts on the Czech day (labs.selectors.training_valid_until, a calendar year as #330).
    RAT has no access list (the act asks one for VRAT only), so the training is the whole gate.
    Nothing is asked for a strain that is no RAT."""
    if not _is_rat(strain):
        return
    if not is_trained(
        user=access.user, lab_id=strain.lab_id, day=permit_today(), kind=TrainingKind.RAT_SECURITY
    ):
        raise RatTrainingRequired


def _require_hands(
    access: Access, strain: Strain, workplace: Callable[[], int | None] | None = None
) -> None:
    """Who takes a strain's material may: a RAT needs its handler's RAT security training (#397),
    a VRAT the access list of its workplace with a VRAT security training (#329, #330); a strain
    that is both asks both. Caller holds the lab lock."""
    _require_rat_training(access, strain)
    _require_vrat_hands(access, strain, workplace)


def _at(place: int | None) -> Callable[[], int | None]:
    """A workplace already known, as _require_vrat_hands asks it."""
    return lambda: place


def _require_hands_at_each(
    access: Access, strain: Strain, workplaces: Callable[[], Iterable[int | None]]
) -> None:
    """_require_hands at every workplace `workplaces` gives: a step that takes several vials, or
    takes a vial from one workplace into another. The workplaces are read only for a VRAT (a RAT's
    training is the same at every workplace), so a strain that is neither costs two queries
    however many vials the step takes. Caller holds the lab lock."""
    _require_rat_training(access, strain)
    if not _is_vrat(strain):
        return
    for place in sorted(set(workplaces()), key=str):
        _require_vrat_hands(access, strain, _at(place))


def require_permit_scope(
    strain: Strain,
    *,
    adding: int = 0,
    confirmed: bool = False,
    workplace: Callable[[], int | None] | None = None,
) -> list[Within]:
    """A new use of a strain's material stays within the lab's permits (#170): each agent covered
    by a permit valid today, and a batch of `adding` vials within each agent's quantity. After
    the permit ends nothing new is grown or preserved: the vials are handed over or destroyed
    (act 281/2002 Sb., § 13 k)). A RAT needs the lab's notice to SÚJB made 14 days before (#181),
    at the workplace `workplace` gives when the use has a place (asked only for a RAT), or a
    diagnostic culture within its 30 days, and a GMO the lab's authorisation for its contained use
    there (#182). Returns what a person confirmed, for the event.
    Caller holds the lab lock."""
    gated = _gated_restrictions(strain)
    entries = [(r.kind, r.list_entry) for r in gated if r.kind in NEEDS_PERMIT]
    require_agents(lab_id=strain.lab_id, agents=[(kind, entry, None) for kind, entry in entries])
    _require_rat_notices(strain.lab_id, gated, workplace)
    _require_gmo_authorisations(strain.lab_id, gated, workplace)
    _require_health_notice(strain, workplace)
    if adding == 0:
        return []
    return require_within(
        lab_id=strain.lab_id,
        entries=[entry for _, entry in entries if entry is not None],
        held=lambda entry: held_of_agent(strain.lab_id, entry),
        adding=adding,
        confirmed=confirmed,
    )
