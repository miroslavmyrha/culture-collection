"""Every write on storage: units added, changed, moved, put out of service and retired, and the
box types staff manage.

Each unit service runs in audited_atomic() and records one event. Lock order, as
everywhere: the lab row first (labs.locks.lock_lab), then the unit's row. Under
the lab lock each service re-reads the actor's role, so a curator demoted after
the request built its access object is refused. A refusal raises before
anything is written, or rolls back what was, so it changes nothing and records
nothing.

The database holds the tree on its own (migration 0003): the path trigger
refuses a parent in another lab, a kind the parent may not hold and a cycle,
and keeps every path below a moved unit right. The services check the same
rules first, so a person gets a message on the field, not a server error.

Units are never deleted (a trigger refuses it): a unit that is gone is retired,
and only once nothing is in it. A retired unit changes no more.
"""

import unicodedata
from dataclasses import dataclass
from typing import Any

from django.db.models import Max, Min, Model, Q
from django.utils import timezone

from cultures.audit.context import audited_atomic
from cultures.audit.events import Change, record_event
from cultures.audit.registry import (
    BOX_TYPE_CHANGED,
    BOX_TYPE_CREATED,
    STORAGE_UNIT_CHANGED,
    STORAGE_UNIT_CREATED,
    STORAGE_UNIT_MOVED,
    STORAGE_UNIT_STATUS_CHANGED,
    STORAGE_UNIT_WORKPLACE_SET,
)
from cultures.core.constraints import save_arbitrated
from cultures.core.exceptions import Conflict, DomainError, NotFound, RuleViolation
from cultures.labs.access import Access
from cultures.labs.locks import lock_lab, require_committed
from cultures.labs.models import Lab, Workplace
from cultures.labs.permissions import Perm
from cultures.lineage.models import VialPlacement

from .models import (
    BOX_TYPE_NAME_UNIQUE,
    KIND_SPEC,
    MAX_COLS,
    MAX_ROWS,
    MAX_TEMPERATURE_C,
    MIN_TEMPERATURE_C,
    UNIT_BARCODE_UNIQUE,
    UNIT_NAME_UNIQUE,
    UNIT_SLOT_UNIQUE,
    BoxType,
    StorageUnit,
    UnitKind,
    UnitStatus,
    may_hold,
)

STORAGE_UNIT = "storage_unit"
BOX_TYPE = "box_type"
# Which status may follow which. Retired is final; the same status again changes nothing.
NEXT_STATUS: dict[UnitStatus, frozenset[UnitStatus]] = {
    UnitStatus.ACTIVE: frozenset({UnitStatus.OUT_OF_SERVICE, UnitStatus.RETIRED}),
    UnitStatus.OUT_OF_SERVICE: frozenset({UnitStatus.ACTIVE, UnitStatus.RETIRED}),
    UnitStatus.RETIRED: frozenset(),
}


class InvalidUnit(DomainError):
    """A field error (400 with the field): the form shows it there."""

    default_code = "invalid"


class UnitRetired(Conflict):
    default_code = "unit_retired"
    default_detail = "This unit is retired and changes no more."


class UnitNotEmpty(RuleViolation):
    default_code = "unit_not_empty"
    default_detail = "The unit still holds units that are not retired: move or retire them first."


class BoxOccupied(DomainError):
    """A field error on purpose: the form shows it on the box type."""

    default_code = "box_occupied"
    default_detail = "Vials occupy positions of this box, so its size stays as it is."

    def __init__(self, detail: str | None = None, *, attr: str | None = "box_type") -> None:
        super().__init__(detail, attr=attr)


@dataclass(frozen=True)
class NewUnit:
    kind: UnitKind
    name: str
    parent: StorageUnit | None = None
    slot: int | None = None
    barcode: str = ""
    temperature_c: int | None = None
    max_risk_group: int | None = None
    box_type: BoxType | None = None


@dataclass(frozen=True)
class UnitFields:
    """What a unit's edit form changes. Kind, parent and status have their own services."""

    name: str
    barcode: str = ""
    temperature_c: int | None = None
    max_risk_group: int | None = None
    box_type: BoxType | None = None


def normalised(text: str) -> str:
    """One space between words, NFC."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def box_occupied(box: StorageUnit) -> bool:
    """Whether a vial sits in a position of the box: its rows and columns are frozen from then on.

    Counts its open placements (lineage.VialPlacement, #16). Every service that changes a box's
    size or retires a box asks this, under the lab lock that every placement takes too.
    """
    return box.placements.filter(removed_at__isnull=True).exists()


def held_risk_group(unit: StorageUnit) -> int | None:
    """The highest risk group of a strain with a vial placed in the unit or anything below it,
    None when nothing is. A cap may not go below it (ADR 0008, storage amendment)."""
    held = VialPlacement.objects.filter(
        removed_at__isnull=True, box__path__contains=[unit.pk]
    ).aggregate(top=Max("vial__batch__strain__risk_group"))
    top: int | None = held["top"]
    return top


def _cap_above(unit: StorageUnit) -> int | None:
    """The lowest cap of the units holding this one, None for a root."""
    caps = StorageUnit.objects.filter(pk__in=unit.path[:-1], max_risk_group__isnull=False)
    lowest: int | None = caps.aggregate(cap=Min("max_risk_group"))["cap"]
    return lowest


def _check_cap_holds(held: int | None, cap: int | None, attr: str) -> None:
    if held is not None and cap is not None and cap < held:
        raise InvalidUnit(
            f"Vials of risk group {held} are stored here: the cap cannot go below {held}.",
            code="cap_below_held",
            attr=attr,
        )


# Checks on the input alone: no query, so they run before any lock.


def _checked_label(fields: UnitFields) -> tuple[str, str]:
    """What the unit is called: a name, and a barcode without spaces. Returns both as stored."""
    name = normalised(fields.name)
    if not name:
        raise InvalidUnit("Enter a name.", attr="name")
    barcode = fields.barcode.strip()
    if any(c.isspace() for c in barcode):
        raise InvalidUnit("A barcode has no spaces.", attr="barcode")
    return name, barcode


def _check_temperature(temperature: int | None) -> None:
    """A temperature a freezer or tank can hold, or none at all."""
    if temperature is not None and not MIN_TEMPERATURE_C <= temperature <= MAX_TEMPERATURE_C:
        raise InvalidUnit(
            f"Enter a temperature from {MIN_TEMPERATURE_C} to {MAX_TEMPERATURE_C} °C.",
            attr="temperature_c",
        )


def _check_cap(cap: int | None, *, is_root: bool) -> None:
    """The highest risk group the unit may hold (ADR 0009): a freezer or tank states it, and a
    stated one is a risk group."""
    if cap is None and is_root:
        raise InvalidUnit(
            "A freezer or tank states the highest risk group it may hold.", attr="max_risk_group"
        )
    if cap is not None and cap not in (1, 2, 3, 4):
        raise InvalidUnit("A risk group is 1, 2, 3 or 4.", attr="max_risk_group")


def _check_box_type(kind: UnitKind, fields: UnitFields) -> None:
    """Only a kind with a grid (KIND_SPEC) has a box type, and it has one."""
    grid = KIND_SPEC[kind].grid
    if grid and fields.box_type is None:
        raise InvalidUnit("Choose the box type.", attr="box_type")
    if not grid and fields.box_type is not None:
        raise InvalidUnit("Only a box has a box type.", attr="box_type")


def _check_fields(kind: UnitKind, fields: UnitFields, *, is_root: bool) -> UnitFields:
    """The fields alone, in the order their refusals come: the label, the temperature, the risk
    group cap, the box type."""
    name, barcode = _checked_label(fields)
    _check_temperature(fields.temperature_c)
    _check_cap(fields.max_risk_group, is_root=is_root)
    _check_box_type(kind, fields)
    return UnitFields(name, barcode, fields.temperature_c, fields.max_risk_group, fields.box_type)


def _check_slot(slot: int | None) -> None:
    if slot is not None and slot < 1:
        raise InvalidUnit("Slots are counted from 1.", attr="slot")


# Under the lab lock.


def _check_parent(lab_id: int, kind: UnitKind, parent: StorageUnit | None) -> None:
    """The parent as committed now: same lab, active, and a kind that may hold this one."""
    if not KIND_SPEC[kind].held_by:
        if parent is not None:
            raise InvalidUnit(
                "A freezer or tank stands on its own: nothing holds it.", attr="parent"
            )
        return
    if parent is None:
        raise InvalidUnit("Choose the unit that holds it.", attr="parent")
    if parent.lab_id != lab_id:
        # The same text as an unknown unit: the field never tells one lab from another.
        raise InvalidUnit("Invalid storage unit.", code="does_not_exist", attr="parent")
    if parent.status != UnitStatus.ACTIVE:
        raise InvalidUnit(
            "This unit is out of service or retired: nothing goes in.",
            code="parent_not_active",
            attr="parent",
        )
    if not may_hold(UnitKind(parent.kind), kind):
        raise InvalidUnit(
            f"A {UnitKind(parent.kind).label.lower()} cannot hold a {kind.label.lower()}.",
            code="kind_not_allowed",
            attr="parent",
        )


def _fresh_parent(parent: StorageUnit | None) -> StorageUnit | None:
    if parent is None:
        return None
    fresh = StorageUnit.objects.filter(pk=parent.pk).first()
    if fresh is None:
        raise InvalidUnit("Invalid storage unit.", code="does_not_exist", attr="parent")
    return fresh


def _locked_unit(unit: StorageUnit) -> StorageUnit:
    locked = StorageUnit.objects.select_for_update().filter(pk=unit.pk).first()
    if locked is None:
        raise NotFound
    if locked.is_retired:
        raise UnitRetired
    return locked


def _unique_errors() -> dict[str, DomainError]:
    """Fresh exceptions per call: a raised exception carries its traceback."""
    return {
        UNIT_NAME_UNIQUE: InvalidUnit(
            "A unit here has this name already.", code="unique", attr="name"
        ),
        UNIT_SLOT_UNIQUE: InvalidUnit("Another unit is in this slot.", code="unique", attr="slot"),
        UNIT_BARCODE_UNIQUE: InvalidUnit(
            "Another unit of the lab has this barcode.", code="unique", attr="barcode"
        ),
    }


def _public_path(unit: StorageUnit) -> list[str]:
    """The public ids from the root down to the unit: what a move event records."""
    ids = dict(StorageUnit.objects.filter(pk__in=unit.path).values_list("pk", "public_id"))
    return [str(ids[pk]) for pk in unit.path]


def _ref(obj: Model | None) -> str | None:
    return None if obj is None else str(obj.public_id)  # type: ignore[attr-defined]


def _values(unit: StorageUnit) -> dict[str, Any]:
    return {
        "name": unit.name,
        "barcode": unit.barcode,
        "temperature_c": unit.temperature_c,
        "max_risk_group": unit.max_risk_group,
        "box_type": _ref(unit.box_type),
        "rows": unit.rows,
        "cols": unit.cols,
    }


def unit_create(*, access: Access, lab: Lab, data: NewUnit) -> StorageUnit:
    """A freezer or tank on its own, or a rack or box inside an active unit of the same lab."""
    kind = UnitKind(data.kind)
    fields = _check_fields(
        kind,
        UnitFields(data.name, data.barcode, data.temperature_c, data.max_risk_group, data.box_type),
        is_root=not KIND_SPEC[kind].held_by,
    )
    _check_slot(data.slot)
    if data.slot is not None and data.parent is None:
        raise InvalidUnit("Only a unit inside another has a slot.", attr="slot")
    with audited_atomic():
        locked_lab = lock_lab(lab.pk)
        require_committed(access, locked_lab.pk, Perm.MANAGE_STORAGE)
        parent = _fresh_parent(data.parent)
        _check_parent(locked_lab.pk, kind, parent)
        box_type = fields.box_type
        unit = StorageUnit(
            lab=locked_lab,
            kind=kind,
            name=fields.name,
            parent=parent,
            slot=data.slot,
            barcode=fields.barcode or None,
            temperature_c=fields.temperature_c,
            max_risk_group=fields.max_risk_group,
            box_type=box_type,
            rows=box_type.rows if box_type else None,
            cols=box_type.cols if box_type else None,
        )
        save_arbitrated(unit, _unique_errors())
        unit.refresh_from_db(fields=["path"])
        values = {
            "kind": unit.kind,
            "parent": _ref(parent),
            "slot": unit.slot,
            "status": unit.status,
            **_values(unit),
        }
        record_event(
            STORAGE_UNIT_CREATED,
            Change(
                STORAGE_UNIT,
                unit.public_id,
                {k: [None, v] for k, v in values.items()},
                lab_id=locked_lab.pk,
            ),
        )
    return unit


def _check_new_cap(locked: StorageUnit, cap: int | None, before: dict[str, Any]) -> None:
    """A cap that changed still covers the risk group the unit holds, and what stands above it
    (ADR 0009). Caller holds the lab lock and the unit's row."""
    if cap == before["max_risk_group"]:
        return
    caps = [c for c in (cap, _cap_above(locked)) if c is not None]
    _check_cap_holds(held_risk_group(locked), min(caps, default=None), "max_risk_group")


def _apply_box_type(locked: StorageUnit, new_type: BoxType | None) -> None:
    """A box takes its size from its type again, only while no position is occupied (#16 counts
    the placements). Caller holds the lab lock and the unit's row."""
    if new_type is None or new_type.pk == locked.box_type_id:
        return
    if box_occupied(locked):
        raise BoxOccupied
    locked.box_type, locked.rows, locked.cols = new_type, new_type.rows, new_type.cols


def unit_update(*, access: Access, unit: StorageUnit, fields: UnitFields) -> StorageUnit:
    """Name, barcode, temperature, risk group cap, and for a box its type, which sets its size
    again while no position is occupied. Nothing changed records nothing."""
    with audited_atomic():
        lock_lab(unit.lab_id)
        require_committed(access, unit.lab_id, Perm.MANAGE_STORAGE)
        locked = _locked_unit(unit)
        kind = UnitKind(locked.kind)
        checked = _check_fields(kind, fields, is_root=locked.parent_id is None)
        before = _values(locked)
        locked.name = checked.name
        locked.barcode = checked.barcode or None
        locked.temperature_c = checked.temperature_c
        locked.max_risk_group = checked.max_risk_group
        _check_new_cap(locked, checked.max_risk_group, before)
        _apply_box_type(locked, checked.box_type)
        after = _values(locked)
        changes = {k: [before[k], v] for k, v in after.items() if before[k] != v}
        if not changes:
            return locked
        save_arbitrated(
            locked,
            _unique_errors(),
            update_fields=[
                "name",
                "barcode",
                "temperature_c",
                "max_risk_group",
                "box_type",
                "rows",
                "cols",
                "updated_at",
            ],
        )
        record_event(
            STORAGE_UNIT_CHANGED,
            Change(STORAGE_UNIT, locked.public_id, changes, lab_id=locked.lab_id),
        )
    return locked


def unit_move(
    *, access: Access, unit: StorageUnit, parent: StorageUnit, slot: int | None
) -> StorageUnit:
    """Into another active unit of the lab that may hold it, with everything it holds. Never
    into itself or anything below it. The same place again changes nothing."""
    _check_slot(slot)
    with audited_atomic():
        lock_lab(unit.lab_id)
        require_committed(access, unit.lab_id, Perm.MANAGE_STORAGE)
        locked = _locked_unit(unit)
        target = _fresh_parent(parent)
        assert target is not None  # noqa: S101 (parent is required here)
        if locked.pk in target.path:
            raise InvalidUnit(
                "A unit cannot go inside itself or a unit it holds.", code="cycle", attr="parent"
            )
        _check_parent(locked.lab_id, UnitKind(locked.kind), target)  # refuses a root too
        if target.pk == locked.parent_id and slot == locked.slot:
            return locked
        if target.pk != locked.parent_id:
            facts = vars(StorageUnit.objects.filter(pk=target.pk).with_path_facts().get())
            _check_cap_holds(held_risk_group(locked), facts["effective_max_risk_group"], "parent")
        old_parent = locked.parent
        old_slot, old_path = locked.slot, _public_path(locked)
        vials = _held_vials(locked)
        before = _register().register_workplaces_locked(vials)
        locked.parent, locked.slot = target, slot
        save_arbitrated(locked, _unique_errors(), update_fields=["parent", "slot", "updated_at"])
        locked.refresh_from_db(fields=["path"])
        record_event(
            STORAGE_UNIT_MOVED,
            Change(
                STORAGE_UNIT,
                locked.public_id,
                {
                    "parent": [_ref(old_parent), str(target.public_id)],
                    "slot": [old_slot, slot],
                    "path": [old_path, _public_path(locked)],
                },
                lab_id=locked.lab_id,
            ),
        )
        # #171: the vials it holds may now count in another workplace's register.
        _register().register_transfer_locked(
            access=access, vials=vials, before=before, attr="parent"
        )
    return locked


def _register() -> Any:
    """lineage's register (#171): lineage's services build on storage's, so read at call time."""
    from cultures.lineage.services import register  # noqa: PLC0415 (lineage imports storage)

    return register


def _held_vials(unit: StorageUnit) -> list[Any]:
    """The vials in boxes at or under the unit, with their strains (for the register)."""
    units = StorageUnit.objects.filter(Q(pk=unit.pk) | Q(path__contains=[unit.pk]))
    return [
        placement.vial
        for placement in VialPlacement.objects.filter(
            removed_at__isnull=True, box__in=units
        ).select_related("vial__batch__strain")
    ]


def unit_set_status(
    *, access: Access, unit: StorageUnit, status: UnitStatus, reason: str
) -> StorageUnit:
    """Out of service and back, or retired for good once it holds nothing. With a reason."""
    reason = reason.strip()
    if not reason:
        raise RuleViolation("A reason is required.", code="reason_required", attr="reason")
    with audited_atomic():
        lock_lab(unit.lab_id)
        require_committed(access, unit.lab_id, Perm.MANAGE_STORAGE)
        locked = _locked_unit(unit)
        old = UnitStatus(locked.status)
        if status == old:
            return locked
        if status not in NEXT_STATUS[old]:
            raise InvalidUnit("This status cannot follow the current one.", attr="status")
        if status == UnitStatus.RETIRED:
            held = StorageUnit.objects.filter(parent=locked).exclude(status=UnitStatus.RETIRED)
            if held.exists() or (locked.kind == UnitKind.BOX and box_occupied(locked)):
                raise UnitNotEmpty
            locked.retired_at = timezone.now()
        locked.status = status
        locked.save(update_fields=["status", "retired_at", "updated_at"])
        record_event(
            STORAGE_UNIT_STATUS_CHANGED,
            Change(STORAGE_UNIT, locked.public_id, {"status": [old, status]}, lab_id=locked.lab_id),
            reason=reason,
        )
    return locked


# Box types: global, changed by staff in admin (no lab, so no lab lock and no role).


def _check_box_type_name(name: str) -> str:
    name = normalised(name)
    if not name:
        raise InvalidUnit("Enter a name.", attr="name")
    return name


def box_type_create(*, name: str, rows: int, cols: int) -> BoxType:
    name = _check_box_type_name(name)
    if not 1 <= rows <= MAX_ROWS:
        raise InvalidUnit(f"A box has 1 to {MAX_ROWS} rows.", attr="rows")
    if not 1 <= cols <= MAX_COLS:
        raise InvalidUnit(f"A box has 1 to {MAX_COLS} columns.", attr="cols")
    with audited_atomic():
        box_type = BoxType(name=name, rows=rows, cols=cols)
        save_arbitrated(
            box_type, {BOX_TYPE_NAME_UNIQUE: InvalidUnit("This name is taken.", attr="name")}
        )
        record_event(
            BOX_TYPE_CREATED,
            Change(
                BOX_TYPE,
                box_type.public_id,
                {"name": [None, name], "rows": [None, rows], "cols": [None, cols]},
            ),
        )
    return box_type


def box_type_rename(*, box_type: BoxType, name: str) -> BoxType:
    """Only the name: the boxes made from a type keep the size they copied."""
    name = _check_box_type_name(name)
    with audited_atomic():
        locked = BoxType.objects.select_for_update().filter(pk=box_type.pk).first()
        if locked is None:
            raise NotFound
        if locked.name == name:
            return locked
        old, locked.name = locked.name, name
        save_arbitrated(
            locked, {BOX_TYPE_NAME_UNIQUE: InvalidUnit("This name is taken.", attr="name")}
        )
        record_event(BOX_TYPE_CHANGED, Change(BOX_TYPE, locked.public_id, {"name": [old, name]}))
    return locked


class WorkplaceSet(Conflict):
    default_code = "workplace_set"
    default_detail = "This unit's workplace is set already; the register lines name it."


def unit_set_workplace(*, access: Access, unit: StorageUnit, workplace: Workplace) -> StorageUnit:
    """The workplace whose register counts what the unit and the units under it hold (#171).
    Set once (the unit trigger of storage 0005): the lines already written name it."""
    with audited_atomic():
        lock_lab(unit.lab_id)
        require_committed(access, unit.lab_id, Perm.MANAGE_STORAGE)
        locked = _locked_unit(unit)
        if workplace.lab_id != locked.lab_id:
            raise InvalidUnit("Invalid workplace.", code="does_not_exist", attr="workplace")
        if locked.workplace_id is not None:
            raise WorkplaceSet
        locked.workplace = workplace
        locked.save(update_fields=["workplace", "updated_at"])
        record_event(
            STORAGE_UNIT_WORKPLACE_SET,
            Change(
                STORAGE_UNIT,
                locked.public_id,
                {"workplace": [None, str(workplace.public_id)]},
                lab_id=locked.lab_id,
            ),
        )
    return locked
