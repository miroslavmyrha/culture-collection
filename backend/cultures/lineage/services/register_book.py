"""The register book (#355): its opening page, the designated persons' signatures, its close
and its handover to SÚJB. Decree 474/2002 Sb., § 4 odst. 1, § 5 odst. 3 a) and b), odst. 5,
§ 6a; act 281/2002 Sb., § 16 odst. 3; Mirek's decisions of 2026-12-06.

A book opens by itself with its first sheet (register.open_book). A register keeper records its
opening page, each keeper signs it with their permanent address, a keeper closes it, and a keeper
records its handover to SÚJB. Every one of these is a signature: a second factor within the
step-up window, checked here (`factor_at`, the session's VERIFIED_AT). The names and addresses are
stored on the book as they are now and outlast an erasure (GDPR Art. 6(1)(c), 17(3)(b)).
"""

import re
from datetime import date, timedelta

from django.db.models import Max
from django.utils import timezone

from cultures.audit.context import audited_atomic, current_context
from cultures.audit.events import Change, record_event
from cultures.audit.registry import (
    REGISTER_BOOK_CLOSED,
    REGISTER_BOOK_HANDED_OVER,
    REGISTER_BOOK_OPENING_RECORDED,
    REGISTER_BOOK_SIGNED,
    REGISTER_BOOK_STATUTORY_SIGNED,
    STATUTORY_DESIGNATED,
    STATUTORY_ENDED,
)
from cultures.biosafety.policy import permit_today
from cultures.core.constraints import save_arbitrated
from cultures.core.exceptions import Conflict, DomainError, Forbidden, NotFound, RuleViolation
from cultures.labs.access import Access
from cultures.labs.locks import lock_lab
from cultures.labs.models import Lab, Membership
from cultures.labs.services import NotAMember
from cultures.users.models import User
from cultures.users.names import signing_name
from cultures.users.signin import fresh_at

from ..models import (
    REGISTER_BOOK_KEEP_YEARS,
    STATUTORY_OPEN_UNIQUE,
    RegisterBook,
    RegisterBookKeeper,
    RegisterLine,
    StatutoryRepresentative,
)
from ..selectors import is_statutory
from .register import BOOK, StaleSecondFactor, _require_keeper

Ico = re.compile(r"[0-9]{8}")
NAME_MAX = 200
SEAT_MAX = 300
PERSON_MAX = 301
ADDRESS_MAX = 300
REFERENCE_MAX = 100
REASON_MAX = 2000


class InvalidRegisterBook(RuleViolation):
    default_code = "invalid"


class RegisterBookClosed(Conflict):
    default_code = "register_book_closed"
    default_detail = (
        "This book is closed: it takes no further record (decree 474/2002 Sb., § 5(5))."
    )


class RegisterBookSigned(RuleViolation):
    default_code = "register_book_signed"
    default_detail = "You signed this book's opening page already."


class RegisterBookStatutorySigned(RuleViolation):
    default_code = "register_book_statutory_signed"
    default_detail = "The statutory body signed this book's opening page already."


class NotAStatutoryRepresentative(Forbidden):
    default_code = "not_a_statutory_representative"
    default_detail = "Only a statutory representative of the lab signs for its statutory body."


class AlreadyStatutory(DomainError):
    default_code = "already_statutory"
    default_detail = "This member represents the statutory body already."

    def __init__(self, detail: str | None = None, *, attr: str | None = "user") -> None:
        super().__init__(detail, attr=attr)


class StatutoryEnded(Conflict):
    default_code = "statutory_ended"
    default_detail = "This statutory representative has ended already."


class RegisterBookHandedOver(RuleViolation):
    default_code = "register_book_handed_over"
    default_detail = "This book's handover to SÚJB is recorded already."


def book_keep_until(closed_on: date) -> date:
    """Ten years from the close (decree 474/2002 Sb., § 6a: "po dobu 10 let od data jejího
    uzavření"): a close on 29 February keeps to 1 March."""
    try:
        return closed_on.replace(year=closed_on.year + REGISTER_BOOK_KEEP_YEARS)
    except ValueError:
        return closed_on.replace(
            year=closed_on.year + REGISTER_BOOK_KEEP_YEARS, day=28
        ) + timedelta(days=1)


def _text(value: str, attr: str, limit: int, missing: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise InvalidRegisterBook(missing, attr=attr)
    if len(cleaned) > limit:
        raise InvalidRegisterBook(f"Use at most {limit} characters.", attr=attr)
    return cleaned


def _not_future(day: date, attr: str) -> None:
    if day > permit_today():
        raise InvalidRegisterBook("The day is not in the future.", attr=attr)


def _locked(book: RegisterBook) -> RegisterBook:
    found = RegisterBook.objects.select_for_update().filter(pk=book.pk).first()
    if found is None:
        raise NotFound
    return found


def _signature(access: Access, book: RegisterBook, factor_at: object) -> RegisterBook:
    """The common start of every signature on a book: a fresh second factor, the lab lock, a
    keeper of the lab, the book locked. Caller holds an audited transaction."""
    if not fresh_at(factor_at):
        raise StaleSecondFactor
    lock_lab(book.lab_id)
    _require_keeper(access, book.lab_id)
    return _locked(book)


def _open(locked: RegisterBook) -> RegisterBook:
    if locked.closed_on is not None:
        raise RegisterBookClosed
    return locked


def register_book_opening(
    *,
    access: Access,
    book: RegisterBook,
    holder_name: str,
    holder_seat: str,
    holder_ico: str,
    records_from: date,
    factor_at: object,
) -> RegisterBook:
    """A keeper records the opening page of an open book (decree 474/2002 Sb., § 5 odst. 3 a)
    1 and 2): the holder's name, seat and IČO and the day the records start. Written again while
    the book is open; the row audit keeps every earlier version (§ 5 odst. 4). The statutory body
    signs for itself (register_book_statutory_sign)."""
    values = {
        "holder_name": _text(holder_name, "holder_name", NAME_MAX, "Give the holder's name."),
        "holder_seat": _text(holder_seat, "holder_seat", SEAT_MAX, "Give the holder's seat."),
        "holder_ico": _text(holder_ico, "holder_ico", 8, "Give the holder's IČO."),
    }
    if not Ico.fullmatch(values["holder_ico"]):
        raise InvalidRegisterBook("An IČO has eight digits.", attr="holder_ico")
    _not_future(records_from, "records_from")
    with audited_atomic():
        locked = _open(_signature(access, book, factor_at))
        name = signing_name(access.user)
        changes: dict[str, list[object]] = {}
        for field, value in values.items():
            old = getattr(locked, field)
            if old != value:
                changes[field] = [old or None, value]
            setattr(locked, field, value)
        if locked.records_from != records_from:
            changes["records_from"] = [
                locked.records_from.isoformat() if locked.records_from else None,
                records_from.isoformat(),
            ]
        locked.records_from = records_from
        locked.recorded_by, locked.recorded_by_name = access.user, name
        locked.save(
            update_fields=[*values, "records_from", "recorded_by", "recorded_by_name", "updated_at"]
        )
        record_event(
            REGISTER_BOOK_OPENING_RECORDED,
            Change(BOOK, locked.public_id, changes, lab_id=locked.lab_id),
        )
    return locked


def register_book_statutory_sign(
    *, access: Access, book: RegisterBook, address: str, factor_at: object
) -> RegisterBook:
    """A statutory representative of the lab signs the opening page of an open book for the
    statutory body, with their first and last name and permanent address as they are now
    (decree 474/2002 Sb., § 5 odst. 3 a) 4; Mirek's decision of 2026-12-07), once, with a fresh
    second factor."""
    address = _text(address, "address", ADDRESS_MAX, "Give your permanent address.")
    if not fresh_at(factor_at):
        raise StaleSecondFactor
    with audited_atomic():
        lock_lab(book.lab_id)
        if not is_statutory(book.lab_id, access.user.pk):
            raise NotAStatutoryRepresentative
        locked = _open(_locked(book))
        if locked.statutory_signed_at is not None:
            raise RegisterBookStatutorySigned
        locked.statutory_name = signing_name(access.user)
        locked.statutory_address = address
        locked.statutory_by, locked.statutory_signed_at = access.user, timezone.now()
        locked.save(
            update_fields=[
                "statutory_name",
                "statutory_address",
                "statutory_by",
                "statutory_signed_at",
                "updated_at",
            ]
        )
        record_event(
            REGISTER_BOOK_STATUTORY_SIGNED,
            Change(
                BOOK,
                locked.public_id,
                {
                    "statutory_by": [None, str(access.user.public_id)],
                    "statutory_name": [None, "changed"],
                    "statutory_address": [None, "changed"],
                    "fresh_second_factor": [None, True],
                },
                lab_id=locked.lab_id,
            ),
        )
    return locked


def statutory_designate(*, lab: Lab, user: User, by: User, reason: str) -> StatutoryRepresentative:
    """An administrator (`by`) records an active member of the lab as a representative of its
    statutory body for the register books, with a reason."""
    reason = _text(reason, "reason", REASON_MAX, "A reason is required.")
    with audited_atomic():
        lock_lab(lab.pk)
        member = Membership.objects.filter(lab_id=lab.pk, user=user, user__is_active=True)
        if not member.exists():
            raise NotAMember(attr="user")
        made = StatutoryRepresentative(lab_id=lab.pk, user=user, designated_by=by, reason=reason)
        save_arbitrated(made, {STATUTORY_OPEN_UNIQUE: AlreadyStatutory()})
        record_event(
            STATUTORY_DESIGNATED,
            Change(
                "statutory_representative",
                made.public_id,
                {"user": [None, str(user.public_id)]},
                lab_id=lab.pk,
            ),
            reason=reason,
        )
    return made


def statutory_end(
    *, representative: StatutoryRepresentative, reason: str
) -> StatutoryRepresentative:
    """An administrator ends a statutory representative, with a reason. The row stays: the
    books it signed keep the name."""
    reason = _text(reason, "reason", REASON_MAX, "A reason is required.")
    with audited_atomic():
        lock_lab(representative.lab_id)
        locked = (
            StatutoryRepresentative.objects.select_for_update()
            .filter(pk=representative.pk)
            .select_related("user")
            .first()
        )
        if locked is None:
            raise NotFound
        if locked.ended_at is not None:
            raise StatutoryEnded
        locked.ended_at, locked.ended_by = timezone.now(), current_context().actor
        locked.end_reason = reason
        locked.save(update_fields=["ended_at", "ended_by", "end_reason", "updated_at"])
        record_event(
            STATUTORY_ENDED,
            Change(
                "statutory_representative",
                locked.public_id,
                {"user": [str(locked.user.public_id), None]},
                lab_id=locked.lab_id,
            ),
            reason=reason,
        )
    return locked


def register_book_sign(
    *, access: Access, book: RegisterBook, address: str, factor_at: object
) -> RegisterBookKeeper:
    """A keeper signs the opening page of an open book as a designated person, with their first
    and last name and permanent address as they are now (decree 474/2002 Sb., § 5 odst. 3 a) 5),
    once."""
    address = _text(address, "address", ADDRESS_MAX, "Give your permanent address.")
    with audited_atomic():
        locked = _open(_signature(access, book, factor_at))
        name = signing_name(access.user)
        if RegisterBookKeeper.objects.filter(register_book=locked, user=access.user).exists():
            raise RegisterBookSigned
        signed = RegisterBookKeeper.objects.create(
            lab_id=locked.lab_id,
            register_book=locked,
            user=access.user,
            name=name,
            address=address,
            signed_at=timezone.now(),
        )
        record_event(
            REGISTER_BOOK_SIGNED,
            Change(
                BOOK,
                locked.public_id,
                {
                    "signed_by": [None, str(access.user.public_id)],
                    "fresh_second_factor": [None, True],
                },
                lab_id=locked.lab_id,
            ),
        )
    return signed


def register_book_close(
    *, access: Access, book: RegisterBook, closed_on: date, reason: str, factor_at: object
) -> RegisterBook:
    """A keeper closes an open book (decree 474/2002 Sb., § 5 odst. 3 a) 3 and odst. 5), every
    line of its sheets signed; the day of its last record is kept with the close, and it is kept
    ten years from the close (§ 6a). A closed book takes no further sheet or line (the triggers);
    the next movement of its workplace and group opens a new book."""
    reason = _text(reason, "reason", REASON_MAX, "Say why the book closes.")
    _not_future(closed_on, "closed_on")
    with audited_atomic():
        locked = _open(_signature(access, book, factor_at))
        lines = RegisterLine.objects.filter(sheet__register_book=locked)
        if lines.filter(signed_by__isnull=True).exists():
            raise InvalidRegisterBook(
                "Sign every line of the book's sheets before it closes.", attr="closed_on"
            )
        last = lines.aggregate(m=Max("entered_on"))["m"]
        if last is not None and closed_on < last:
            raise InvalidRegisterBook(
                f"The book's last record is of {last.isoformat()}: it closes on that day or later.",
                attr="closed_on",
            )
        kept = book_keep_until(closed_on)
        locked.closed_on, locked.close_reason, locked.last_record_on = closed_on, reason, last
        locked.closed_by, locked.closed_by_name = access.user, signing_name(access.user)
        locked.keep_until = kept
        locked.save(
            update_fields=[
                "closed_on",
                "close_reason",
                "last_record_on",
                "closed_by",
                "closed_by_name",
                "keep_until",
                "updated_at",
            ]
        )
        record_event(
            REGISTER_BOOK_CLOSED,
            Change(
                BOOK,
                locked.public_id,
                {
                    "closed_on": [None, closed_on.isoformat()],
                    "reason": [None, reason],
                    "last_record_on": [None, last.isoformat() if last else None],
                    "keep_until": [None, kept.isoformat()],
                    "fresh_second_factor": [None, True],
                },
                lab_id=locked.lab_id,
            ),
        )
    return locked


def register_book_handover(
    *,
    access: Access,
    book: RegisterBook,
    handed_over_on: date,
    reference: str,
    factor_at: object,
) -> RegisterBook:
    """A keeper records that a closed book went to SÚJB, its day and reference (act 281/2002 Sb.,
    § 16 odst. 3: "odevzdat Úřadu celou evidenci"), once."""
    reference = _text(reference, "reference", REFERENCE_MAX, "Give the handover's reference.")
    _not_future(handed_over_on, "handed_over_on")
    with audited_atomic():
        locked = _signature(access, book, factor_at)
        if locked.closed_on is None:
            raise InvalidRegisterBook(
                "Close the book before it is handed over.", attr="handed_over_on"
            )
        if locked.handed_over_on is not None:
            raise RegisterBookHandedOver
        if handed_over_on < locked.closed_on:
            raise InvalidRegisterBook(
                "A book is handed over on the day it closed or later.", attr="handed_over_on"
            )
        locked.handed_over_on, locked.handover_reference = handed_over_on, reference
        locked.handed_over_by, locked.handed_over_by_name = access.user, signing_name(access.user)
        locked.save(
            update_fields=[
                "handed_over_on",
                "handover_reference",
                "handed_over_by",
                "handed_over_by_name",
                "updated_at",
            ]
        )
        record_event(
            REGISTER_BOOK_HANDED_OVER,
            Change(
                BOOK,
                locked.public_id,
                {
                    "handed_over_on": [None, handed_over_on.isoformat()],
                    "reference": [None, reference],
                    "fresh_second_factor": [None, True],
                },
                lab_id=locked.lab_id,
            ),
        )
    return locked
