"""A correction of the register is decided twice (ADR 0010, #521): register_line_correct refuses one
on a measured sheet while its first unsigned line is no issue, one that issues past an issue, one
while another waits for its signature, and one that would take the stock below zero. Lineage 0033
asks the same of lineage_registerline_guard at its INSERT, and lineage 0034 what a closed sheet
still takes (#526). Every unit of QuantityUnit in every state of STATES, open and closed, against
a receipt, an issue of the whole stock and one above it, through the runtime role. Both sides
write it, or both refuse."""

import time as clock
from decimal import Decimal
from itertools import product

import pytest
from django.db import IntegrityError, InternalError, transaction
from django.db.backends.utils import CursorWrapper
from django.db.models import Max
from django.utils import timezone

from cultures.audit.context import audit_context
from cultures.audit.models import Channel
from cultures.biosafety.models import COUNTED_UNITS, QuantityUnit
from cultures.biosafety.policy import permit_today
from cultures.deposits.tests.support import as_actor
from cultures.labs import services as labs
from cultures.labs.access import access_for
from cultures.labs.models import Lab, Workplace
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import member_of
from cultures.lineage import services
from cultures.lineage.models import RegisterLine, RegisterLineKind, RegisterSheet
from cultures.lineage.services.register import open_book
from cultures.users.models import User

pytestmark = pytest.mark.django_db
DB_ERRORS = (IntegrityError, InternalError)
OPENING = Decimal(5)
# The sheet below which a keeper writes the correction: what happened to it after its opening line
# was written (a movement writes a line of 1, "correct" receives 1 more through the service, "sign
# n" signs line n), and what a measured sheet takes then: any correction, receipts only, or none.
STATES: dict[str, tuple[tuple[str, ...], str]] = {
    "every line signed": (("sign 1",), "any"),
    "the opening unsigned": ((), "none"),
    "the opening unsigned, then an issue": (("issue",), "none"),
    "a correction unsigned": (("sign 1", "correct"), "none"),
    "a correction unsigned, then an issue": (("sign 1", "correct", "issue"), "none"),
    "an issue unsigned": (("sign 1", "issue"), "receipts"),
    "an issue, then a receipt": (("sign 1", "issue", "receipt"), "receipts"),
    "an issue, then a receipt and an issue": (("sign 1", "issue", "receipt", "issue"), "receipts"),
    "a receipt, then an issue": (("sign 1", "receipt", "issue"), "none"),
    "an issue, a receipt and an unsigned correction": (
        ("sign 1", "issue", "receipt", "correct"),
        "none",
    ),
    "an issue, a receipt and a signed correction": (
        ("sign 1", "issue", "receipt", "correct", "sign 4"),
        "receipts",
    ),
    "an issue signed after its correction, then an issue": (
        ("sign 1", "issue", "issue", "correct", "sign 4", "sign 2"),
        "receipts",
    ),
    "every line signed, an issue last": (
        ("sign 1", "issue", "correct", "sign 3", "sign 2"),
        "any",
    ),
}
# What the keeper writes against the stock of the line above (received, issued).
CORRECTIONS = ("a receipt", "an issue of the whole stock", "an issue above the stock")


def _amounts(name: str, stock: Decimal | None) -> tuple[Decimal | None, Decimal | None]:
    whole = stock if stock is not None else OPENING
    amounts: dict[str, tuple[Decimal | None, Decimal | None]] = {
        "a receipt": (Decimal(1), None),
        "an issue of the whole stock": (None, whole),
        "an issue above the stock": (None, whole + 1),
    }
    return amounts[name]


@pytest.fixture
def register_keeper(lab: Lab, manager: User) -> User:
    user = member_of(lab, Role.TECHNICIAN, "register-keeper")
    with as_actor(manager):
        labs.register_keeper_designate(lab=lab, user=user, by=manager, reason="Keeps the book.")
    return user


def _opening(lab: Lab, unit: str, name: str) -> RegisterLine:
    """The opening line of a new sheet of the unit, unsigned."""
    workplace = Workplace.objects.get(lab=lab)
    book = open_book(lab.pk, workplace, "cz_vrat")
    last = RegisterSheet.objects.filter(register_book=book).aggregate(m=Max("ordinal"))["m"]
    sheet = RegisterSheet.objects.create(
        lab=lab,
        workplace=workplace,
        book="cz_vrat",
        register_book=book,
        agent_key=f"test:{unit}:{name}",
        agent_name="Mockia vulgaris (invented)",
        unit=unit,
        ordinal=(last or 0) + 1,
    )
    return _line(sheet, RegisterLineKind.OPENING)


def _line(sheet: RegisterSheet, kind: str) -> RegisterLine:
    """The next line as a movement writes it: with its quantity and stock in a counted unit,
    without them in a measured one."""
    above = sheet.lines.order_by("-number").first()
    quantity = Decimal(1) if sheet.unit in COUNTED_UNITS else None
    received = quantity if kind == RegisterLineKind.RECEIPT else None
    issued = quantity if kind == RegisterLineKind.ISSUE else None
    if above is None:
        stock = OPENING if quantity is not None else None
    else:
        stock = _stock(above.stock, received, issued) if quantity is not None else None
    return RegisterLine.objects.create(
        lab_id=sheet.lab_id,
        sheet=sheet,
        number=above.number + 1 if above is not None else 1,
        kind=kind,
        entered_on=permit_today(),
        received=received,
        issued=issued,
        stock=stock,
        vials=1,
        note="Written by a movement",
    )


def _sign(line: RegisterLine, keeper: User) -> None:
    given = {RegisterLineKind.OPENING: OPENING, RegisterLineKind.CORRECTION: None}
    measured = line.sheet.unit not in COUNTED_UNITS
    services.register_line_sign(
        access=access_for(keeper),
        line=line,
        factor_at=clock.time(),
        quantity=given.get(RegisterLineKind(line.kind), Decimal(1)) if measured else None,
    )


def _sheet(lab: Lab, keeper: User, unit: str, name: str, *, closed: bool = False) -> RegisterLine:
    """The last line of a new sheet of the unit in the state of that name, closed after it."""
    with audit_context(channel=Channel.API, actor=keeper, request_id="req-sheet"):
        opening = _opening(lab, unit, f"{name}:{closed}")
        sheet = opening.sheet
        for step in STATES[name][0]:
            if step == "correct":
                services.register_line_correct(
                    access=access_for(keeper),
                    line=opening,
                    received=Decimal(1),
                    issued=None,
                    note="Weighed again.",
                )
            elif step.startswith("sign "):
                _sign(sheet.lines.get(number=int(step.removeprefix("sign "))), keeper)
            else:
                _line(sheet, step)
    if closed:
        RegisterSheet.objects.filter(pk=sheet.pk).update(closed_at=timezone.now())
    last = sheet.lines.order_by("-number").first()
    assert last is not None
    return last


def _written_by_the_service(
    above: RegisterLine, keeper: User, received: Decimal | None, issued: Decimal | None
) -> bool:
    """Whether register_line_correct writes the correction; rolled back either way."""
    try:
        with (
            transaction.atomic(),
            audit_context(channel=Channel.API, actor=keeper, request_id="req-fix"),
        ):
            services.register_line_correct(
                access=access_for(keeper),
                line=above,
                received=received,
                issued=issued,
                note="Weighed again.",
            )
            transaction.set_rollback(True)
    except (
        services.InvalidRegisterLine,
        services.EarlierLineUnsigned,
        services.RegisterSheetClosed,
    ):
        return False
    return True


def _correction(
    above: RegisterLine,
    keeper: User,
    received: Decimal | None,
    issued: Decimal | None,
    stock: Decimal | None,
) -> None:
    """The row the service writes below `above`, written past it."""
    RegisterLine.objects.create(
        lab_id=above.lab_id,
        sheet_id=above.sheet_id,
        number=above.number + 1,
        kind=RegisterLineKind.CORRECTION,
        entered_on=permit_today(),
        received=received,
        issued=issued,
        stock=stock,
        vials=0,
        note="Weighed again.",
        corrects=above,
        written_by=keeper,
    )


def _written_by_the_table(
    above: RegisterLine,
    keeper: User,
    received: Decimal | None,
    issued: Decimal | None,
    stock: Decimal | None,
) -> bool:
    """Whether the table takes the row past every service; rolled back either way."""
    try:
        with transaction.atomic():
            _correction(above, keeper, received, issued, stock)
            transaction.set_rollback(True)
    except DB_ERRORS:
        return False
    return True


def _stock_now(above: RegisterLine) -> Decimal | None:
    """The stock a correction builds on: the last line's in a counted unit, what the signed lines
    leave in a measured one."""
    if above.sheet.unit in COUNTED_UNITS:
        return above.stock
    now: Decimal | None = None
    for line in above.sheet.lines.filter(signed_by__isnull=False).order_by("number"):
        now = line.stock if now is None else _stock(now, line.received, line.issued)
    return now


def _stock(now: Decimal | None, received: Decimal | None, issued: Decimal | None) -> Decimal | None:
    """The stock the service writes with the correction."""
    if now is None:
        return None
    return now + (received or Decimal(0)) - (issued or Decimal(0))


@pytest.mark.rule("R-REG-04")
def test_the_table_takes_a_correction_exactly_when_the_service_does(
    *, lab: Lab, register_keeper: User, runtime_role: CursorWrapper
) -> None:
    answers: dict[tuple[str, str, bool, str], bool] = {}
    for unit in QuantityUnit.values:
        for state, closed in product(STATES, (False, True)):
            above = _sheet(lab, register_keeper, unit, state, closed=closed)
            now = _stock_now(above)
            for name in CORRECTIONS:
                received, issued = _amounts(name, now)
                service = _written_by_the_service(above, register_keeper, received, issued)
                stock = _stock(now, received, issued)
                table = _written_by_the_table(above, register_keeper, received, issued, stock)
                case = (unit, state, closed, name)
                assert table == service, (*case, "service", service, "table", table)
                answers[case] = service
    for (unit, state, closed, name), written in answers.items():
        takes = "any" if unit in COUNTED_UNITS else STATES[state][1]
        if closed and takes == "any":
            takes = "none"
        expected = {
            "any": name != "an issue above the stock",
            "receipts": name == "a receipt",
            "none": False,
        }[takes]
        assert written == expected, (unit, state, closed, name)


@pytest.mark.rule("R-REG-04")
def test_a_closed_sheet_takes_no_line_of_a_movement_even_past_an_issue(
    *, lab: Lab, register_keeper: User, runtime_role: CursorWrapper
) -> None:
    for unit in (QuantityUnit.MG, QuantityUnit.AMPOULE):
        above = _sheet(lab, register_keeper, unit, "an issue unsigned", closed=True)
        for kind in (RegisterLineKind.RECEIPT, RegisterLineKind.ISSUE):
            with (
                pytest.raises(DB_ERRORS, match="a closed register sheet takes no new line"),
                transaction.atomic(),
            ):
                _line(above.sheet, kind)


@pytest.mark.rule("R-REG-04")
def test_both_sides_build_on_one_stock_when_the_signatures_share_a_time(
    *, lab: Lab, register_keeper: User, runtime_role: CursorWrapper
) -> None:
    """The opening of 5, then an issue of 2 signed after its correction of 1, all at one moment:
    the sheet holds 4, though the correction has the higher number and says 6."""
    with audit_context(channel=Channel.API, actor=register_keeper, request_id="req-sheet"):
        opening = _opening(lab, QuantityUnit.MG, "one moment")
    sheet = opening.sheet
    moment = timezone.now()

    def signed(line: RegisterLine, **columns: Decimal) -> None:
        RegisterLine.objects.filter(pk=line.pk).update(
            signed_by=register_keeper, signed_at=moment, **columns
        )

    signed(opening, stock=OPENING)
    issue = _line(sheet, RegisterLineKind.ISSUE)
    with audit_context(channel=Channel.API, actor=register_keeper, request_id="req-fix"):
        fixed = services.register_line_correct(
            access=access_for(register_keeper),
            line=opening,
            received=Decimal(1),
            issued=None,
            note="Weighed again.",
        )
    assert fixed.stock == Decimal(6)
    signed(fixed)
    signed(issue, issued=Decimal(2), stock=Decimal(4))
    for received, issued, written in (
        (Decimal(1), None, True),
        (None, Decimal(4), True),
        (None, Decimal(5), False),
    ):
        answer = _written_by_the_service(fixed, register_keeper, received, issued)
        stock = _stock(Decimal(4), received, issued)
        table = _written_by_the_table(fixed, register_keeper, received, issued, stock)
        assert (answer, table) == (written, written), (received, issued)
    # The stock of the correction, last by number and by any order of one moment, is not taken.
    assert not _written_by_the_table(fixed, register_keeper, Decimal(1), None, Decimal(7))


@pytest.mark.rule("R-REG-04")
def test_the_table_wants_a_measured_correction_with_the_stock_that_follows(
    *, lab: Lab, register_keeper: User, runtime_role: CursorWrapper
) -> None:
    above = _sheet(lab, register_keeper, QuantityUnit.MG, "every line signed")
    for stock in (None, Decimal("5.5")):
        with pytest.raises(DB_ERRORS, match="stock that follows"), transaction.atomic():
            _correction(above, register_keeper, Decimal(1), None, stock)
    counted = _sheet(lab, register_keeper, QuantityUnit.AMPOULE, "the opening unsigned")
    # A counted sheet is not asked: its corrections stay as they were.
    assert _written_by_the_table(counted, register_keeper, Decimal(1), None, None)
