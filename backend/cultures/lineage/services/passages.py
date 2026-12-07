"""Passages, and the batches preserved from them with their vials."""

from dataclasses import dataclass
from datetime import date
from typing import Any

from django.db.models import Max
from django.utils import timezone

from cultures.audit.context import audited_atomic
from cultures.audit.events import Change, record_batch, record_event
from cultures.audit.registry import (
    BATCH_CREATED,
    PASSAGE_CREATED,
    VIAL_CREATED,
    VIAL_PLACED,
    VIALS_CREATED,
    VIALS_PLACED,
)
from cultures.biosafety.policy import permit_today
from cultures.core.constraints import save_arbitrated
from cultures.core.exceptions import NotFound
from cultures.growth.services import (
    Growth,
    check_growth,
    growth_fields,
    growth_of,
    growth_values,
    locked_growth,
)
from cultures.labs.access import Access
from cultures.labs.locks import lock_lab, require_committed
from cultures.labs.permissions import Perm
from cultures.storage.models import StorageUnit
from cultures.strains.models import Strain

from ..models import (
    BATCH_NUMBER_UNIQUE,
    MAX_VIALS_PER_BATCH,
    Batch,
    Method,
    Passage,
    Purpose,
    Vial,
    VialPlacement,
    VialStatus,
)
from ._shared import (
    BATCH,
    PASSAGE,
    VIAL,
    _check_may_store,
    _free_positions,
    _living_strain,
    _locked_box,
    _locked_vial,
    _ref,
    _require_vrat_hands,
    _transition,
    _where,
    normalised,
    require_permit_scope,
)
from .errors import (
    BatchNumberTaken,
    InvalidVial,
)
from .register import (
    Movement,
    _new_vials_workplace_id,
    _vial_workplace_id,
    register_movement_locked,
)


@dataclass(frozen=True)
class NewBatch:
    method: Method
    purpose: Purpose
    preserved_on: date
    vial_count: int
    cryoprotectant: str = ""
    # Place the new vials into this box, in fill order (row by row), or leave them unplaced.
    box: StorageUnit | None = None
    # #170: the person confirms the lab stays within a permit quantity the app does not measure.
    within_permit: bool = False


# Passages.


def _new_passage(
    strain: Strain, number: int, growth: Growth | None = None, **source: Any
) -> Passage:
    """A passage from a locked strain, grown under `growth`, or under the strain's own
    conditions as they are now when none is given. Insert-only: the conditions it records are
    the ones it was grown under, whatever the strain is given later."""
    strain_growth = growth_of(strain)
    used = (
        strain_growth
        if growth is None
        else locked_growth(growth, lab_id=strain.lab_id, current=strain_growth)
    )
    passage = Passage.objects.create(
        lab_id=strain.lab_id, strain=strain, number=number, **growth_fields(used), **source
    )
    values = {"number": number, **{k: _ref(v) for k, v in source.items()}, **growth_values(used)}
    record_event(
        PASSAGE_CREATED,
        Change(
            PASSAGE,
            passage.public_id,
            {k: [None, v] for k, v in values.items()},
            lab_id=strain.lab_id,
            strain_id=strain.public_id,
        ),
    )
    return passage


def passage_subculture(*, access: Access, parent: Passage, growth: Growth | None = None) -> Passage:
    """A subculture of a passage: the same strain, the parent's number plus one (D3). It is
    grown under `growth`, or under the strain's conditions when none is given."""
    if growth is not None:
        growth = check_growth(growth)
    with audited_atomic():
        lock_lab(parent.lab_id)
        require_committed(access, parent.lab_id, Perm.HANDLE_VIALS)
        fresh = Passage.objects.filter(pk=parent.pk).first()
        if fresh is None:
            raise NotFound
        strain = _living_strain(fresh.strain_id)
        require_permit_scope(strain)
        _require_vrat_hands(access, strain)
        return _new_passage(strain, fresh.number + 1, growth, source_passage=fresh)


def vial_revive(*, access: Access, vial: Vial, growth: Growth | None = None) -> Passage:
    """A vial is thawed or rehydrated and grown: it is consumed, and a passage starts from it,
    numbered one more than the passage its batch was preserved from. It is grown under
    `growth`, or under the strain's conditions when none is given (walkthrough T6)."""
    if growth is not None:
        growth = check_growth(growth)
    with audited_atomic():
        lock_lab(vial.lab_id)
        require_committed(access, vial.lab_id, Perm.HANDLE_VIALS)
        strain = _living_strain(vial.batch.strain_id)
        require_permit_scope(strain, workplace=lambda: _vial_workplace_id(vial))
        _require_vrat_hands(access, strain, lambda: _vial_workplace_id(vial))
        locked = _locked_vial(vial)
        number = Passage.objects.get(pk=locked.batch.passage_id).number + 1
        _transition(locked, VialStatus.CONSUMED, f"Revived as passage {number}.", access)
        return _new_passage(strain, number, growth, source_vial=locked)


# Batches.


def _check_batch(data: NewBatch) -> NewBatch:
    if not 1 <= data.vial_count <= MAX_VIALS_PER_BATCH:
        raise InvalidVial(f"A batch has 1 to {MAX_VIALS_PER_BATCH} vials.", attr="vial_count")
    if data.preserved_on > permit_today():
        raise InvalidVial("This date is in the future.", attr="preserved_on")
    return NewBatch(
        method=data.method,
        purpose=data.purpose,
        preserved_on=data.preserved_on,
        vial_count=data.vial_count,
        cryoprotectant=normalised(data.cryoprotectant),
        box=data.box,
        within_permit=data.within_permit,
    )


def batch_preserve(*, access: Access, passage: Passage, data: NewBatch) -> Batch:
    """One preservation of one passage: the batch, its vials numbered from 1, and with a box
    the vials placed in its free positions in fill order. All or nothing: a box with fewer
    free positions than vials refuses the whole batch."""
    data = _check_batch(data)
    with audited_atomic():
        lock_lab(passage.lab_id)
        require_committed(access, passage.lab_id, Perm.HANDLE_VIALS)
        strain = _living_strain(passage.strain_id)
        confirmed = require_permit_scope(
            strain,
            adding=data.vial_count,
            confirmed=data.within_permit,
            workplace=lambda: _new_vials_workplace_id(passage.lab_id, data.box),
        )
        _require_vrat_hands(
            access, strain, lambda: _new_vials_workplace_id(passage.lab_id, data.box)
        )
        box = None
        if data.box is not None:
            box = _locked_box(data.box, passage.lab_id)
            _check_may_store(box, strain)
            free = _free_positions(box)
            if len(free) < data.vial_count:
                raise InvalidVial(
                    f"This box has {len(free)} free positions, the batch {data.vial_count} vials.",
                    code="box_full",
                    attr="box",
                )
        top = Batch.objects.filter(strain=strain).aggregate(top=Max("number"))["top"] or 0
        batch = Batch(
            lab_id=strain.lab_id,
            strain=strain,
            passage=passage,
            number=top + 1,
            method=data.method,
            cryoprotectant=data.cryoprotectant,
            preserved_on=data.preserved_on,
            vial_count_created=data.vial_count,
            purpose=data.purpose,
        )
        save_arbitrated(batch, {BATCH_NUMBER_UNIQUE: BatchNumberTaken()})
        values: dict[str, Any] = {
            "number": batch.number,
            "passage": str(passage.public_id),
            "method": batch.method,
            "cryoprotectant": batch.cryoprotectant,
            "preserved_on": batch.preserved_on.isoformat(),
            "vial_count_created": batch.vial_count_created,
            "purpose": batch.purpose,
            "status": batch.status,
        }
        if confirmed:
            values["within_permit"] = [w.as_event() for w in confirmed]
        record_event(
            BATCH_CREATED,
            Change(
                BATCH,
                batch.public_id,
                {k: [None, v] for k, v in values.items()},
                lab_id=strain.lab_id,
                strain_id=strain.public_id,
            ),
        )
        vials = Vial.objects.bulk_create(
            Vial(lab_id=strain.lab_id, batch=batch, seq=seq)
            for seq in range(1, data.vial_count + 1)
        )
        record_batch(
            VIAL_CREATED,
            VIALS_CREATED,
            [
                Change(
                    VIAL,
                    vial.public_id,
                    {
                        "batch": [None, str(batch.public_id)],
                        "seq": [None, vial.seq],
                        "status": [None, vial.status],
                    },
                    lab_id=strain.lab_id,
                    strain_id=strain.public_id,
                )
                for vial in vials
            ],
        )
        if box is not None:
            _place_all(access, strain, box, vials, _free_positions(box))
        register_movement_locked(
            access=access,
            strain=strain,
            vials=vials,
            received=True,
            movement=Movement(
                note=f"Preserved as batch {batch.number} of passage {passage.number}"
            ),
            attr="box",
        )
    return batch


def _place_all(
    access: Access,
    strain: Strain,
    box: StorageUnit,
    vials: list[Vial],
    free: list[tuple[int, int]],
) -> None:
    now = timezone.now()
    placements = VialPlacement.objects.bulk_create(
        VialPlacement(
            lab_id=strain.lab_id,
            vial=vial,
            box=box,
            row=row,
            col=col,
            placed_at=now,
            placed_by=access.user,
        )
        for vial, (row, col) in zip(vials, free, strict=False)
    )
    record_batch(
        VIAL_PLACED,
        VIALS_PLACED,
        [
            Change(
                VIAL,
                placement.vial.public_id,
                {"location": [None, _where(placement)]},
                lab_id=strain.lab_id,
                strain_id=strain.public_id,
            )
            for placement in placements
        ],
    )
