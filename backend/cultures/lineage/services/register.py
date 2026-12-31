"""The VRAT and RAT register (#171): act 281/2002 Sb., § 16 and § 17 odst. 4, decree 474/2002
Sb., § 4 to § 6a and Annex 3, ADR 0009 amendment of 2026-12-01.

The app writes the register as the vials move: one line per movement on the sheet of each agent
of the strain (its active VRAT or RAT restriction with a list entry) and of each workplace the
vials are counted in. A sheet opens with an opening line, the stock the lab held before the
movement that opened it. A register keeper of the lab signs every line, with a fresh second
factor (the view asks it), in order; in a unit the app does not measure the keeper gives the
quantity when signing. A mistake is corrected by a new line that names it.

Every function here runs under the lab lock its caller holds (the movements) or takes it.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Max
from django.utils import timezone

from cultures.audit.context import audited_atomic
from cultures.audit.events import Change, record_event
from cultures.audit.registry import (
    REGISTER_BOOK_OPENED,
    REGISTER_LINE_SIGNED,
    REGISTER_LINE_WRITTEN,
    REGISTER_SHEET_CLOSED,
    REGISTER_SHEET_OPENED,
)
from cultures.biosafety.models import COUNTED_UNITS, PermitAgent, QuantityUnit, RestrictionKind
from cultures.biosafety.policy import covering, permit_today
from cultures.core.exceptions import Conflict, Forbidden, NotFound, RuleViolation
from cultures.labs.access import Access
from cultures.labs.locks import lock_lab
from cultures.labs.models import Workplace
from cultures.storage.models import StorageUnit
from cultures.strains.models import Strain, StrainRestriction
from cultures.users.names import full_name, signing_name
from cultures.users.signin import fresh_at

from ..models import (
    REGISTER_BOOKS,
    RegisterBook,
    RegisterLine,
    RegisterLineKind,
    RegisterSheet,
    Vial,
    VialPlacement,
    VialStatus,
)
from ..selectors import is_keeper

BOOK = "register_book"
SHEET = "register_sheet"
# The places a quantity has, as the line's columns store it.
DECIMALS = 3
LINE = "register_line"

# The vials a register counts as the lab's stock of an agent: physically held, in a box or out of
# one, reserved, quarantined, or marked to destroy and not destroyed yet. Consumed, distributed,
# lost, destroyed and entered in error are out (an issue); a lost vial found again comes back (a
# receipt).
IN_STOCK: frozenset[VialStatus] = frozenset(
    {VialStatus.AVAILABLE, VialStatus.RESERVED, VialStatus.QUARANTINED, VialStatus.TO_DESTROY}
)


class StaleSecondFactor(Forbidden):
    """A signature without a second factor within the step-up window (#353): the service checks
    it, not only the view, so no other caller signs without one."""

    default_code = "step_up_required"
    default_detail = "Confirm with your second factor first."


class NotARegisterKeeper(Forbidden):
    default_code = "not_a_register_keeper"
    default_detail = "Only a register keeper of the lab signs or corrects its register."


class EarlierLineUnsigned(RuleViolation):
    default_code = "earlier_line_unsigned"
    default_detail = "Sign the earlier lines of this sheet first."


# Why a correction on a measured sheet waits (#521): it builds on the stock of the lines above it,
# which a keeper gives when signing them.
LINES_ABOVE_UNSIGNED = (
    "Sign every line of this sheet first: in a measured unit a correction builds on the stock of"
    " the line above it."
)
# The one exception (Mirek's decisions of 2026-12-28 and 2026-12-30, #521): when the first unsigned
# line is an issue, which the sheet may hold too little for, a correction of the wrong line above it
# receives what more there was, and is signed before the issue, one correction at a time.
PAST_AN_ISSUE_RECEIVES = (
    "Past an unsigned issue a correction only receives: it gives the stock the issue takes from."
)
CORRECTION_FIRST = "Sign the correction below this issue first: the issue takes from its stock."
CORRECTION_WAITS = (
    "Sign the correction written past the issue first: another one builds on its stock."
)


class LineSigned(RuleViolation):
    default_code = "line_signed"
    default_detail = "This line is signed already."


class RegisterSheetClosed(Conflict):
    default_code = "register_sheet_closed"
    default_detail = (
        "This sheet is closed: the permit's unit for the agent changed, and its lines go on the"
        " agent's new sheet."
    )


class InvalidRegisterLine(RuleViolation):
    default_code = "invalid"


@dataclass(frozen=True)
class Movement:
    """What a line says beside its quantity: the supplier or recipient (name, seat, IČO), the kind
    and number of the document, and a note."""

    note: str
    counterparty: str = ""
    document: str = ""


def moves_stock(old: VialStatus | None, new: VialStatus) -> bool | None:
    """A receipt (True), an issue (False) or no movement of the register's stock (None)."""
    was, now = old in IN_STOCK, new in IN_STOCK
    if was == now:
        return None
    return now


def _agents(strain: Strain) -> list[StrainRestriction]:
    """The strain's active VRAT and RAT restrictions: one sheet each per workplace."""
    return list(
        StrainRestriction.objects.filter(
            strain=strain, kind__in=REGISTER_BOOKS, ended_at__isnull=True
        )
        .select_related("list_entry__list")
        .order_by("pk")
    )


def _agent_key(restriction: StrainRestriction) -> str:
    entry = restriction.list_entry
    if entry is None:
        return f"ref:{restriction.reference}"
    return f"{entry.list.code}:{entry.code}"


# Why a VRAT or RAT vial counts in no workplace (Mirek's decision of 2026-12-01: the register is
# kept per workplace, act 281/2002 Sb., § 16 odst. 2), as the refusal says it.
NO_WORKPLACE = (
    "The lab has no workplace recorded for its register: staff record it before a VRAT or RAT"
    " is preserved or moved."
)
NO_PLACE = (
    "In a lab with several workplaces a VRAT or RAT vial is kept in a box: the register is kept"
    " per workplace, and the box tells which."
)
UNIT_WITHOUT_WORKPLACE = (
    "This box is under no workplace of the lab: a curator sets the workplace of its freezer or"
    " tank first."
)


class WorkplaceUnknown(RuleViolation):
    default_code = "workplace_unknown"
    default_detail = NO_WORKPLACE


def _resolve(vial: Vial) -> tuple[Workplace | None, str]:
    """The workplace a vial counts in, or None with the reason. The workplace of the storage
    unit that holds the vial, or held it last (a found vial counts where it was lost): the
    nearest unit up the tree that names one. In a lab with exactly one workplace a vial never
    placed, or placed under no workplace, counts there."""
    placement = (
        VialPlacement.objects.filter(vial=vial)
        .select_related("box")
        .order_by("-placed_at", "-pk")
        .first()
    )
    if placement is not None:
        found = _unit_workplace(placement.box)
        if found is not None:
            return found, ""
    places = list(Workplace.objects.filter(lab_id=vial.lab_id).order_by("pk")[:2])
    if len(places) == 1:
        return places[0], ""
    if not places:
        return None, NO_WORKPLACE
    return None, UNIT_WITHOUT_WORKPLACE if placement is not None else NO_PLACE


def resolve_workplace(vial: Vial) -> Workplace | None:
    """The workplace a vial counts in, or None (the GMO diary, #183, takes any of the lab)."""
    return _resolve(vial)[0]


def _workplace_of(vial: Vial, attr: str | None = None) -> Workplace:
    workplace, reason = _resolve(vial)
    if workplace is None:
        raise WorkplaceUnknown(reason, attr=attr)
    return workplace


def _unit_workplace(box: StorageUnit) -> Workplace | None:
    ids = [*box.path, box.pk]
    units: dict[int, int] = {}
    for pk, workplace_id in StorageUnit.objects.filter(
        pk__in=ids, workplace__isnull=False
    ).values_list("pk", "workplace_id"):
        if workplace_id is not None:
            units[pk] = workplace_id
    for pk in reversed(ids):
        if pk in units:
            return Workplace.objects.get(pk=units[pk])
    return None


def _unit_for(lab_id: int, restriction: StrainRestriction) -> str:
    """The unit of a new sheet: the unit of the permit that covers the agent (#170), a counted
    one first; the unit of the lab's latest permit that named it when none is valid now; pieces
    of vials (ampule) for RAT, which no permit covers, and for an agent no permit ever named."""
    entry = restriction.list_entry
    if restriction.kind != "cz_vrat" or entry is None:
        return QuantityUnit.AMPOULE
    held = covering(lab_id, entry, permit_today())
    counted = [a.unit for a in held if a.unit in COUNTED_UNITS]
    if counted:
        return counted[0]
    if held:
        return held[0].unit
    latest = (
        PermitAgent.objects.filter(
            authorisation__lab_id=lab_id,
            list_entry__list__code=entry.list.code,
            list_entry__code=entry.code,
        )
        .order_by("-authorisation__valid_from", "-pk")
        .first()
    )
    return latest.unit if latest is not None else QuantityUnit.AMPOULE


def _held_vials(lab_id: int, key: str, workplace: Workplace) -> int:
    """The vials of the agent the lab holds now in the workplace, as the register counts them."""
    vials = Vial.objects.filter(
        lab_id=lab_id,
        status__in=IN_STOCK,
        batch__strain__restrictions__kind__in=REGISTER_BOOKS,
        batch__strain__restrictions__ended_at__isnull=True,
    ).distinct()
    count = 0
    for vial in vials.select_related("batch__strain"):
        keys = {_agent_key(r) for r in _agents(vial.batch.strain)}
        if key in keys and _same(_resolve(vial)[0], workplace):
            count += 1
    return count


def _diary_text(movement: Movement) -> str:
    """A movement as the GMO diary says it (#183): its note and its document."""
    return " ".join(part for part in (movement.note, movement.document) if part) or "Moved"


def _same(a: Workplace | None, b: Workplace | None) -> bool:
    return (a.pk if a else None) == (b.pk if b else None)


def register_movement_locked(
    *,
    access: Access,
    strain: Strain,
    vials: Sequence[Vial],
    received: bool,
    movement: Movement,
    attr: str | None = None,
) -> list[RegisterLine]:
    """The lines of one movement of the strain's vials, after their status changed: per agent of
    the strain and per workplace the vials count in, one line with their count. The caller holds
    the lab lock. A strain with no VRAT or RAT restriction writes nothing."""
    from .diary import diary_movement_locked  # noqa: PLC0415 (diary reads this module)

    # One read of the strain's active restrictions serves the register and the GMO diary (#183).
    active = list(
        StrainRestriction.objects.filter(
            strain=strain, kind__in=(*REGISTER_BOOKS, RestrictionKind.GMO), ended_at__isnull=True
        )
        .select_related("list_entry__list")
        .order_by("pk")
    )
    diary_movement_locked(
        access=access,
        strain=strain,
        vials=vials,
        received=received,
        text=_diary_text(movement),
        restrictions=[r for r in active if r.kind == RestrictionKind.GMO],
    )
    restrictions = [r for r in active if r.kind in REGISTER_BOOKS]
    if not restrictions or not vials:
        return []
    by_workplace: dict[int, list[Vial]] = defaultdict(list)
    places: dict[int, Workplace] = {}
    for vial in vials:
        workplace = _workplace_of(vial, attr)
        key = workplace.pk
        by_workplace[key].append(vial)
        places[key] = workplace
    lines = []
    for restriction in restrictions:
        for key, moved in by_workplace.items():
            sheet = _sheet(access, strain, restriction, places[key], received, len(moved))
            lines.append(_write(access, sheet, received, moved, movement, strain))
    return lines


def _sheet(  # noqa: PLR0917 (the movement's parts, read once each)
    access: Access,
    strain: Strain,
    restriction: StrainRestriction,
    workplace: Workplace,
    received: bool,
    moved: int,
) -> RegisterSheet:
    """The open sheet of the agent in the workplace, in the unit of the permit that covers it
    now. When it has none, or its sheet is in another unit (a new permit states another one,
    Mirek's decision of 2026-12-01), the old sheet closes and a new one opens with its opening
    line: the stock held before this movement."""
    agent = _agent_key(restriction)
    book = open_book(strain.lab_id, workplace, restriction.kind)
    found = (
        RegisterSheet.objects.filter(register_book=book, closed_at__isnull=True)
        .filter(agent_key=agent)
        .first()
    )
    if found is not None:
        if found.unit == _unit_for(strain.lab_id, restriction):
            return found
        _close(found, strain)
    now_held = _held_vials(strain.lab_id, agent, workplace)
    before = now_held - moved if received else now_held + moved
    return _open_sheet(
        access=access,
        lab_id=strain.lab_id,
        workplace=workplace,
        restriction=restriction,
        vials=max(before, 0),
        strain=strain,
    )


def _close(sheet: RegisterSheet, strain: Strain) -> None:
    """The sheet stays readable, its lines are still signed, and it takes no new line (the
    trigger) but a correction past an issue (_past_an_issue)."""
    sheet.closed_at = timezone.now()
    sheet.save(update_fields=["closed_at", "updated_at"])
    record_event(
        REGISTER_SHEET_CLOSED,
        Change(
            SHEET,
            sheet.public_id,
            {"closed_at": [None, sheet.closed_at.isoformat()], "unit": [sheet.unit, None]},
            lab_id=sheet.lab_id,
            strain_id=strain.public_id,
        ),
    )


def open_book(lab_id: int, workplace: Workplace, kind: str) -> RegisterBook:
    """The open book of the workplace and group (#355), or a new one: the first, or the next
    after a close (decree 474/2002 Sb., § 5 odst. 5: a closed book takes no record, so the
    records go on in a new one). Its opening page waits for a keeper (Home). Caller holds the
    lab lock."""
    found = RegisterBook.objects.filter(
        lab_id=lab_id, workplace=workplace, book=kind, closed_on__isnull=True
    ).first()
    if found is not None:
        return found
    last = RegisterBook.objects.filter(lab_id=lab_id, workplace=workplace, book=kind).aggregate(
        m=Max("number")
    )["m"]
    book = RegisterBook.objects.create(
        lab_id=lab_id, workplace=workplace, book=kind, number=(last or 0) + 1
    )
    record_event(
        REGISTER_BOOK_OPENED,
        Change(
            BOOK,
            book.public_id,
            {
                "book": [None, kind],
                "number": [None, book.number],
                "workplace": [None, str(workplace.public_id)],
            },
            lab_id=lab_id,
        ),
    )
    return book


def _open_sheet(
    *,
    access: Access,
    lab_id: int,
    workplace: Workplace,
    restriction: StrainRestriction,
    vials: int,
    strain: Strain | None = None,
) -> RegisterSheet:
    """A new sheet with its opening line (line 1, the stock held when it opens), in the open
    book of its workplace and group, numbered next in that book. In a counted unit the stock is
    the vials; in a measured one it stays empty until a keeper signs it with the quantity of
    their paper book. Caller holds the lab lock."""
    unit = _unit_for(lab_id, restriction)
    book = open_book(lab_id, workplace, restriction.kind)
    last = RegisterSheet.objects.filter(register_book=book).aggregate(m=Max("ordinal"))["m"]
    entry = restriction.list_entry
    sheet = RegisterSheet.objects.create(
        lab_id=lab_id,
        workplace=workplace,
        book=restriction.kind,
        register_book=book,
        list_entry=entry,
        agent_key=_agent_key(restriction),
        agent_name=entry.name if entry is not None else restriction.reference,
        unit=unit,
        ordinal=(last or 0) + 1,
    )
    record_event(
        REGISTER_SHEET_OPENED,
        Change(
            SHEET,
            sheet.public_id,
            {
                "book": [None, sheet.book],
                "agent": [None, sheet.agent_key],
                "unit": [None, sheet.unit],
                "ordinal": [None, sheet.ordinal],
                "workplace": [None, str(workplace.public_id)],
            },
            lab_id=lab_id,
            strain_id=strain.public_id if strain is not None else None,
        ),
    )
    stock = Decimal(vials) if unit in COUNTED_UNITS else None
    _insert(
        access,
        sheet,
        kind=RegisterLineKind.OPENING,
        stock=stock,
        vials=vials,
        movement=Movement(note="Opening stock"),
        strain=strain,
    )
    return sheet


def _write(  # noqa: PLR0917 (the movement's parts, read once each)
    access: Access,
    sheet: RegisterSheet,
    received: bool,
    moved: Sequence[Vial],
    movement: Movement,
    strain: Strain,
) -> RegisterLine:
    count = len(moved)
    counted = sheet.unit in COUNTED_UNITS
    quantity = Decimal(count) if counted else None
    previous = sheet.lines.order_by("-number").values_list("stock", flat=True).first()
    stock = None
    if quantity is not None and previous is not None:
        stock = previous + quantity if received else previous - quantity
        # Below zero the sheet disagrees with the vials: the stock stays empty until a keeper
        # writes a correction, never a number the vials do not bear out.
        if stock < 0:
            stock = None
    return _insert(
        access,
        sheet,
        kind=RegisterLineKind.RECEIPT if received else RegisterLineKind.ISSUE,
        received=quantity if received else None,
        issued=None if received else quantity,
        stock=stock,
        vials=count,
        movement=movement,
        strain=strain,
    )


def _insert(
    access: Access,
    sheet: RegisterSheet,
    *,
    kind: str,
    vials: int,
    movement: Movement,
    received: Decimal | None = None,
    issued: Decimal | None = None,
    stock: Decimal | None = None,
    corrects: RegisterLine | None = None,
    strain: Strain | None = None,
) -> RegisterLine:
    last = sheet.lines.aggregate(m=Max("number"))["m"]
    line = RegisterLine.objects.create(
        lab_id=sheet.lab_id,
        sheet=sheet,
        number=(last or 0) + 1,
        kind=kind,
        entered_on=permit_today(),
        received=received,
        issued=issued,
        stock=stock,
        vials=vials,
        counterparty=movement.counterparty,
        document=movement.document,
        note=movement.note,
        corrects=corrects,
        written_by=access.user,
        # Kept as they are now (#351): a movement's line keeps its mover's name when one is
        # recorded; the keeper's own lines (opening, correction) were refused without one.
        written_by_name=full_name(access.user),
    )
    record_event(
        REGISTER_LINE_WRITTEN,
        Change(
            LINE,
            line.public_id,
            {
                "sheet": [None, str(sheet.public_id)],
                "number": [None, line.number],
                "kind": [None, kind],
                "received": [None, _text(received)],
                "issued": [None, _text(issued)],
                "stock": [None, _text(stock)],
                "vials": [None, vials],
                "document": [None, movement.document],
                "note": [None, movement.note],
                "corrects": [None, str(corrects.public_id) if corrects else None],
                "counterparty": [None, "changed" if movement.counterparty else ""],
            },
            lab_id=sheet.lab_id,
            strain_id=strain.public_id if strain is not None else None,
        ),
    )
    return line


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


# --- what a register keeper does ---------------------------------------------------------------


def _require_keeper(access: Access, lab_id: int) -> None:
    if not is_keeper(lab_id, access.user.pk):
        raise NotARegisterKeeper


def _locked_line(line: RegisterLine) -> RegisterLine:
    locked = (
        RegisterLine.objects.select_for_update(of=("self",))
        .select_related("sheet")
        .filter(pk=line.pk)
        .first()
    )
    if locked is None:
        raise NotFound
    return locked


def register_line_sign(
    *,
    access: Access,
    line: RegisterLine,
    factor_at: object,
    quantity: Decimal | None = None,
) -> RegisterLine:
    """A register keeper signs a line (the column "Podpis určené osoby"), the earlier lines of
    its sheet signed first. In a measured unit the keeper gives the quantity the line moved (the
    opening: the stock), and the stock follows from the line before; a correction states its
    quantity when written and takes none. In a counted unit the app knows it and a quantity
    given is refused. A signature takes a second factor within the
    step-up window: `factor_at` is the session's VERIFIED_AT (#353), checked here and recorded
    in the event."""
    if not fresh_at(factor_at):
        raise StaleSecondFactor
    with audited_atomic():
        lock_lab(line.lab_id)
        _require_keeper(access, line.lab_id)
        locked = _locked_line(line)
        if locked.signed_by_id is not None:
            raise LineSigned
        # The signer's name stays on the line (#351, decree 474/2002 Sb. § 5(3) a) 5).
        name = signing_name(access.user)
        # In a measured unit the quantity given sets the stock, so the lines are signed in order;
        # in pieces the app knows every quantity and they are signed in any order (Mirek's
        # decision of 2026-12-01).
        measured = locked.sheet.unit not in COUNTED_UNITS
        if measured:
            _in_order(locked)
        changes: dict[str, list[object]] = {}
        if locked.sheet.unit in COUNTED_UNITS:
            if quantity is not None:
                raise InvalidRegisterLine(
                    "The app counts this unit itself: give no quantity.", attr="quantity"
                )
        else:
            changes = _measured(locked, quantity)
        locked.signed_by, locked.signed_at = access.user, timezone.now()
        locked.signed_by_name = name
        locked.save(
            update_fields=[
                "signed_by",
                "signed_at",
                "signed_by_name",
                "received",
                "issued",
                "stock",
                "updated_at",
            ]
        )
        record_event(
            REGISTER_LINE_SIGNED,
            Change(
                LINE,
                locked.public_id,
                {
                    "signed_by": [None, str(access.user.public_id)],
                    "fresh_second_factor": [None, True],
                    **changes,
                },
                lab_id=locked.lab_id,
            ),
        )
    return locked


def _in_order(locked: RegisterLine) -> None:
    """A measured sheet signs in number order (Mirek's decision of 2026-12-01), but for the one
    exception of #521: a correction written past an unsigned issue, with its stock, is signed
    before that issue, whatever lines stand between, and the issue waits for it."""
    earlier = (
        locked.sheet.lines.filter(number__lt=locked.number, signed_by__isnull=True)
        .order_by("number")
        .values_list("kind", flat=True)
        .first()
    )
    first = locked.kind == RegisterLineKind.CORRECTION and locked.stock is not None
    if earlier is not None and not (first and earlier == RegisterLineKind.ISSUE):
        raise EarlierLineUnsigned
    if locked.kind == RegisterLineKind.ISSUE and _correction_waits(locked.sheet):
        raise EarlierLineUnsigned(CORRECTION_FIRST)


def _correction_waits(sheet: RegisterSheet) -> bool:
    """Whether a correction that carries its stock waits for its signature (#521). No line is
    signed and no other correction written before it, so its stock still follows then."""
    return sheet.lines.filter(
        kind=RegisterLineKind.CORRECTION, signed_by__isnull=True, stock__isnull=False
    ).exists()


def _measured_stock(sheet: RegisterSheet) -> Decimal | None:
    """The stock of a measured sheet now: its opening with what its signed lines received and
    issued, None before the opening is signed. A sum, so it asks neither the numbers nor the
    clock which line was signed last: a correction past an issue is signed before it (#521),
    and two lines may share a time."""
    signed = sheet.lines.filter(signed_by__isnull=False).values_list("stock", "received", "issued")
    opening = signed.filter(kind=RegisterLineKind.OPENING).first()
    if opening is None:
        return None
    moved = signed.exclude(kind=RegisterLineKind.OPENING)
    return sum(
        ((received or Decimal(0)) - (issued or Decimal(0)) for _, received, issued in moved),
        opening[0] or Decimal(0),
    )


def _measured(locked: RegisterLine, quantity: Decimal | None) -> dict[str, list[object]]:
    """The quantity a keeper gives a line in a measured unit, and the stock that follows. A
    correction states its quantity when written (register_line_correct) and takes none here
    (#464): it keeps the stock it was written with. Only a correction written before #521, while
    a line above it was unsigned, has none yet and takes the stock that follows from the lines
    signed before it (_corrected)."""
    before = _measured_stock(locked.sheet) or Decimal(0)
    if locked.kind == RegisterLineKind.CORRECTION:
        if quantity is not None:
            raise InvalidRegisterLine(
                "A correction states its quantity when written: give no quantity.",
                attr="quantity",
            )
        if locked.stock is None:
            locked.stock = _corrected(before, locked)
        return _signed_columns(locked)
    amount = _given(quantity)
    if locked.kind == RegisterLineKind.OPENING:
        locked.stock = amount
    elif locked.kind == RegisterLineKind.RECEIPT:
        locked.received, locked.stock = amount, before + amount
    else:
        if amount > before:
            raise InvalidRegisterLine(
                f"The sheet holds {before} {locked.sheet.get_unit_display()}: an issue takes no"
                " more than that.",
                attr="quantity",
            )
        locked.issued, locked.stock = amount, before - amount
    return _signed_columns(locked)


def _corrected(before: Decimal, line: RegisterLine) -> Decimal:
    """The stock after a correction written before #521 while a line above it was unsigned: the
    stock before it with what more it received or issued (register_line_correct writes one of
    the two). Such rows stay in a database written before lineage 0033. A new correction on a
    measured sheet carries its stock."""
    stock = before + (line.received or Decimal(0)) - (line.issued or Decimal(0))
    if stock < 0:
        raise InvalidRegisterLine("The stock would fall below zero.", attr="quantity")
    return stock


def _signed_columns(locked: RegisterLine) -> dict[str, list[object]]:
    return {
        "received": [None, _text(locked.received)],
        "issued": [None, _text(locked.issued)],
        "stock": [None, _text(locked.stock)],
    }


def _given(quantity: Decimal | None) -> Decimal:
    if quantity is None or quantity < 0:
        raise InvalidRegisterLine("Give the quantity of this line in its unit.", attr="quantity")
    if quantity.as_tuple().exponent < -DECIMALS:  # type: ignore[operator]
        raise InvalidRegisterLine("Give at most three decimal places.", attr="quantity")
    return quantity


def _correction(received: Decimal | None, issued: Decimal | None, note: str) -> Decimal:
    """The amount of a correction: a receipt or an issue, above zero, with its note."""
    if not note:
        raise InvalidRegisterLine("Say what the correction corrects.", attr="note")
    if (received is None) == (issued is None):
        raise InvalidRegisterLine("Give either a receipt or an issue.", attr="received")
    amount = received if received is not None else issued
    assert amount is not None  # noqa: S101 (one of the two, above)
    if amount <= 0:
        raise InvalidRegisterLine("Give a quantity above zero.", attr="received")
    return amount


def register_line_correct(
    *,
    access: Access,
    line: RegisterLine,
    received: Decimal | None,
    issued: Decimal | None,
    note: str,
) -> RegisterLine:
    """A keeper corrects a line by a new one that names it (decree 474/2002 Sb., § 5 odst. 4:
    "aby bylo možno zjistit obsah původního záznamu"): what more the lab received or issued, and
    why. The stock follows; the line is signed like any other. In a measured unit it is written
    when _may_correct_measured allows it (#521), so its stock is known then and one below zero is
    refused then, never later at its signature. A closed sheet takes one only past an issue
    (#526)."""
    note = note.strip()
    amount = _correction(received, issued, note)
    with audited_atomic():
        lock_lab(line.lab_id)
        _require_keeper(access, line.lab_id)
        signing_name(access.user)  # § 5(4): a correction names who made it (#351)
        locked = _locked_line(line)
        sheet = locked.sheet
        if sheet.closed_at is not None and not _past_an_issue(sheet):
            raise RegisterSheetClosed
        if sheet.unit in COUNTED_UNITS:
            if amount != amount.to_integral_value():
                raise InvalidRegisterLine("This unit counts whole pieces.", attr="received")
        else:
            _may_correct_measured(sheet, received)
        previous = (
            sheet.lines.order_by("-number").values_list("stock", flat=True).first()
            if sheet.unit in COUNTED_UNITS
            else _measured_stock(sheet)
        )
        stock = None
        if previous is not None:
            stock = previous + amount if received is not None else previous - amount
            if stock < 0:
                raise InvalidRegisterLine("The stock would fall below zero.", attr="issued")
        return _insert(
            access,
            sheet,
            kind=RegisterLineKind.CORRECTION,
            received=received,
            issued=issued,
            stock=stock,
            vials=0,
            movement=Movement(note=note),
            corrects=locked,
        )


def _first_unsigned(sheet: RegisterSheet) -> str | None:
    """The kind of the first line of the sheet no keeper signed yet."""
    return (
        sheet.lines.filter(signed_by__isnull=True)
        .order_by("number")
        .values_list("kind", flat=True)
        .first()
    )


def _past_an_issue(sheet: RegisterSheet) -> bool:
    """Whether a closed sheet still takes a correction (Mirek's decision of 2026-12-30, #526): a
    measured one whose first unsigned line is an issue. It may hold too little for it, and
    without a correction the issue is never signed and the book never closes."""
    return sheet.unit not in COUNTED_UNITS and _first_unsigned(sheet) == RegisterLineKind.ISSUE


def _may_correct_measured(sheet: RegisterSheet, received: Decimal | None) -> None:
    """A correction on a measured sheet is written once every line above it is signed (Mirek's
    decision of 2026-12-27), or when the first unsigned line is an issue, which the sheet may
    hold too little for, whatever follows it, and then it only receives (his decisions of
    2026-12-28 and 2026-12-30, #521). The next one waits until it is signed: both would build on
    one stock."""
    first = _first_unsigned(sheet)
    if first is None:
        return
    field = "received" if received is not None else "issued"
    if first != RegisterLineKind.ISSUE:
        raise EarlierLineUnsigned(LINES_ABOVE_UNSIGNED, attr=field)
    if _correction_waits(sheet):
        raise EarlierLineUnsigned(CORRECTION_WAITS, attr=field)
    if received is None:
        raise InvalidRegisterLine(PAST_AN_ISSUE_RECEIVES, attr="issued")


def register_open(*, access: Access, lab_id: int) -> list[RegisterSheet]:
    """A keeper opens a sheet for every agent the lab holds and has none yet, with its opening
    stock, ready to be compared with the paper book and signed (decision of 2026-11-30)."""
    with audited_atomic():
        lock_lab(lab_id)
        _require_keeper(access, lab_id)
        signing_name(access.user)  # the opening stock names its keeper (#351)
        opened: list[RegisterSheet] = []
        for strain, restriction, workplace, count in _held_agents(lab_id):
            exists = RegisterSheet.objects.filter(
                register_book__lab_id=lab_id,
                register_book__workplace=workplace,
                register_book__book=restriction.kind,
                register_book__closed_on__isnull=True,
                agent_key=_agent_key(restriction),
                closed_at__isnull=True,
            ).exists()
            if not exists:
                opened.append(
                    _open_sheet(
                        access=access,
                        lab_id=lab_id,
                        workplace=workplace,
                        restriction=restriction,
                        vials=count,
                        strain=strain,
                    )
                )
    return opened


def _held_agents(
    lab_id: int,
) -> Iterable[tuple[Strain, StrainRestriction, Workplace, int]]:
    """Per agent and workplace, the vials the lab holds, with one strain and restriction that
    name it. A vial that counts in no workplace (none recorded, or several and no box) is left
    to the refusal of its next movement."""
    counts: dict[tuple[str, str, int], int] = defaultdict(int)
    first: dict[tuple[str, str, int], tuple[Strain, StrainRestriction, Workplace]] = {}
    vials = Vial.objects.filter(lab_id=lab_id, status__in=IN_STOCK).select_related("batch__strain")
    for vial in vials.order_by("pk"):
        strain = vial.batch.strain
        workplace = _resolve(vial)[0]
        if workplace is None:
            continue
        for restriction in _agents(strain):
            key = (restriction.kind, _agent_key(restriction), workplace.pk)
            counts[key] += 1
            first.setdefault(key, (strain, restriction, workplace))
    for key, count in counts.items():
        strain, restriction, workplace = first[key]
        yield strain, restriction, workplace, count


# --- transfers between workplaces ------------------------------------------------------------


def _vial_workplace_id(vial: Vial) -> int | None:
    """The workplace a vial counts in now, or None when it counts nowhere (#181: a revived RAT
    needs the notice of that workplace)."""
    workplace = _resolve(vial)[0]
    return None if workplace is None else workplace.pk


def _new_vials_workplace_id(lab_id: int, box: StorageUnit | None) -> int | None:
    """The workplace new vials will count in: the box's, or the lab's only workplace (#181: a
    preserved RAT needs the notice of that workplace)."""
    if box is not None:
        found = _unit_workplace(box)
        if found is not None:
            return found.pk
    places = list(
        Workplace.objects.filter(lab_id=lab_id).order_by("pk").values_list("pk", flat=True)[:2]
    )
    return places[0] if len(places) == 1 else None


def register_workplaces_locked(vials: Sequence[Vial]) -> dict[int, Workplace | None]:
    """Where each vial of a VRAT or RAT strain counts now, read before a move (the caller holds
    the lab lock); None for one that counted nowhere yet. Vials of other strains are left out
    with one query, whatever their number."""
    strain_ids = {vial.batch.strain_id for vial in vials}
    # A GMO strain's vials too: its operating diary records a move between workplaces (#183).
    registered = set(
        StrainRestriction.objects.filter(
            strain_id__in=strain_ids,
            kind__in=(*REGISTER_BOOKS, RestrictionKind.GMO),
            ended_at__isnull=True,
        ).values_list("strain_id", flat=True)
    )
    return {vial.pk: _resolve(vial)[0] for vial in vials if vial.batch.strain_id in registered}


def register_transfer_locked(
    *,
    access: Access,
    vials: Sequence[Vial],
    before: dict[int, Workplace | None],
    attr: str | None = None,
) -> list[RegisterLine]:
    """After the vials moved: those held that now count in another workplace leave the old
    workplace's sheet (an issue) and enter the new one's (a receipt), per agent, naming the
    other workplace, in the caller's transaction (act 281/2002 Sb., § 16 odst. 2). Where they
    go must be a workplace (Mirek's decision of 2026-12-01)."""
    from .diary import diary_transfer_locked  # noqa: PLC0415 (diary reads this module)

    if not before:
        return []
    active = _moved_restrictions(vials, before)
    diary_transfer_locked(
        access=access,
        vials=vials,
        before=before,
        restrictions=[r for r in active if r.kind == RestrictionKind.GMO],
    )
    books = [r for r in active if r.kind in REGISTER_BOOKS]
    lines: list[RegisterLine] = []
    for (strain, old, new), moved in _transfers(vials, _in_books(vials, before, books), attr):
        for restriction in (r for r in books if r.strain_id == strain.pk):
            lines.extend(_transfer_lines(access, strain, restriction, old, new, moved))
    return lines


def _moved_restrictions(
    vials: Sequence[Vial], before: dict[int, Workplace | None]
) -> list[StrainRestriction]:
    """One read of the moved strains' VRAT, RAT and GMO restrictions, for the register and the
    GMO diary (#183)."""
    strain_ids = {vial.batch.strain_id for vial in vials if vial.pk in before}
    return list(
        StrainRestriction.objects.filter(
            strain_id__in=strain_ids,
            kind__in=(*REGISTER_BOOKS, RestrictionKind.GMO),
            ended_at__isnull=True,
        )
        .select_related("list_entry__list")
        .order_by("pk")
    )


def _in_books(
    vials: Sequence[Vial],
    before: dict[int, Workplace | None],
    books: Sequence[StrainRestriction],
) -> dict[int, Workplace | None]:
    """Where the vials of a VRAT or RAT strain counted before the move: the register's part."""
    strains = {r.strain_id for r in books}
    return {v.pk: before[v.pk] for v in vials if v.pk in before and v.batch.strain_id in strains}


Transfer = tuple[Strain, Workplace | None, Workplace]


def _transfers(
    vials: Sequence[Vial], before: dict[int, Workplace | None], attr: str | None
) -> list[tuple[Transfer, list[Vial]]]:
    """The held vials that changed workplace, grouped by strain, old and new workplace."""
    groups: dict[tuple[int, int | None, int], tuple[Transfer, list[Vial]]] = {}
    for vial in vials:
        if vial.pk not in before or vial.status not in IN_STOCK:
            continue
        old, new = before[vial.pk], _workplace_of(vial, attr)
        if _same(old, new):
            continue
        key = (vial.batch.strain_id, old.pk if old else None, new.pk)
        groups.setdefault(key, ((vial.batch.strain, old, new), []))[1].append(vial)
    return list(groups.values())


def _transfer_lines(  # noqa: PLR0917 (the transfer's parts)
    access: Access,
    strain: Strain,
    restriction: StrainRestriction,
    old: Workplace | None,
    new: Workplace,
    moved: list[Vial],
) -> list[RegisterLine]:
    """The issue on the old workplace's sheet (none for a vial that counted nowhere yet) and the
    receipt on the new one."""
    lines = []
    if old is not None:
        out = _sheet(access, strain, restriction, old, False, len(moved))
        lines.append(
            _write(access, out, False, moved, Movement(note=f"Moved to {new.name}"), strain)
        )
    into = _sheet(access, strain, restriction, new, True, len(moved))
    note = f"Moved from {old.name}" if old is not None else "Placed in a box"
    lines.append(_write(access, into, True, moved, Movement(note=note), strain))
    return lines
