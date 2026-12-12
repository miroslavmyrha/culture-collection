"""Retention per record class and the anonymisation of an expired record (#356).

A record the law keeps for a period is never deleted (ADR 0005): once its period is over an
administrator may replace the names and addresses it stores with ANONYMISED, by a decision with
a reason that one event records. The rows, the trail of their row changes and every event stay.
The guards of the record's tables let exactly this through and nothing else (lineage 0026,
`lineage_anonymisation_only`); this module computes the same keep-until days in Python.

Classes and their periods:
- SÚJB register book: ten years from its close (decree 474/2002 Sb., § 6a). Its keepers' and its
  sheets' lines' names go with it.
- GMO diary: five years from its close (act 78/2004 Sb., § 19 b)). Its entries' names go with it.
- Destruction record: ten years from its completion, or from its entry in error (decided
  2026-12-08 for #356: a destruction of VRAT or RAT is a register movement, so the register's
  ten years; a quarantine pest's three years are shorter).
- VRAT access entry: ten years from its end (decided 2026-12-08 for #356: the list SÚJB checks
  sits with the register, so its ten years; an open entry is never expired).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from django.db.models import Model, QuerySet

from cultures.audit.context import audited_atomic
from cultures.audit.events import Change, record_event
from cultures.audit.registry import PERSONAL_CHANGED, RECORD_ANONYMISED
from cultures.biosafety.policy import PERMIT_TIME_ZONE, permit_today
from cultures.core.exceptions import NotFound, RuleViolation
from cultures.labs.models import VratAccess

from ..models import (
    DestructionRecord,
    GmoDiary,
    GmoDiaryEntry,
    RegisterBook,
    RegisterBookKeeper,
    RegisterLine,
)

ANONYMISED = "(anonymised)"
REGISTER_YEARS = 10
GMO_YEARS = 5
DESTRUCTION_YEARS = 10
VRAT_ACCESS_YEARS = 10

# The columns of each table that name or address a person, as the guards of lineage 0026 list them.
BOOK_FIELDS = (
    "statutory_name",
    "statutory_address",
    "recorded_by_name",
    "closed_by_name",
    "handed_over_by_name",
)
KEEPER_FIELDS = ("name", "address")
LINE_FIELDS = ("written_by_name", "signed_by_name")
DIARY_FIELDS = ("described_by_name", "closed_by_name")
ENTRY_FIELDS = ("decided_by_name", "written_by_name", "signed_by_name")
DESTRUCTION_FIELDS = (
    "recorded_by_name",
    "witness_name",
    "confirmed_by_name",
    "entered_in_error_by_name",
)
VRAT_ACCESS_FIELDS = ("person_name", "granted_by_name", "ended_by_name")


class RetentionNotOver(RuleViolation):
    default_code = "retention_not_over"
    default_detail = "The law keeps this record for longer."


def years_after(day: date, years: int) -> date:
    """`years` from `day`; 29 February goes to 1 March, as the keep-until of the GMO diary."""
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return day.replace(year=day.year + years, day=28) + timedelta(days=1)


def _czech_day(moment: datetime) -> date:
    return moment.astimezone(PERMIT_TIME_ZONE).date()


def _destruction_keep_until(record: DestructionRecord) -> date | None:
    ended = record.completed_at or record.entered_in_error_at
    return years_after(_czech_day(ended), DESTRUCTION_YEARS) if ended else None


def _vrat_access_keep_until(entry: VratAccess) -> date | None:
    return years_after(_czech_day(entry.ended_at), VRAT_ACCESS_YEARS) if entry.ended_at else None


@dataclass(frozen=True)
class RecordClass:
    """One class: its records, its keep-until day (None: kept, the period has not started), the
    fields it anonymises and the rows that go with a record."""

    code: str
    label: str
    source: str
    model: type[Model]
    fields: tuple[str, ...]
    keep_until: Callable[[Any], date | None]
    subject: str
    dependants: Callable[[Any], list[tuple[QuerySet[Any], tuple[str, ...]]]]


def _book_dependants(book: RegisterBook) -> list[tuple[QuerySet[Any], tuple[str, ...]]]:
    return [
        (RegisterBookKeeper.objects.filter(register_book=book), KEEPER_FIELDS),
        (RegisterLine.objects.filter(sheet__register_book=book), LINE_FIELDS),
    ]


def _diary_dependants(diary: GmoDiary) -> list[tuple[QuerySet[Any], tuple[str, ...]]]:
    return [(GmoDiaryEntry.objects.filter(diary=diary), ENTRY_FIELDS)]


def _none(_record: Any) -> list[tuple[QuerySet[Any], tuple[str, ...]]]:
    return []


CLASSES: dict[str, RecordClass] = {
    c.code: c
    for c in (
        RecordClass(
            "register_book",
            "SÚJB register book",
            "decree 474/2002 Sb., § 6a: ten years from the close",
            RegisterBook,
            BOOK_FIELDS,
            lambda b: b.keep_until,
            "register_book",
            _book_dependants,
        ),
        RecordClass(
            "gmo_diary",
            "GMO operating diary",
            "act 78/2004 Sb., § 19 b): five years from the end",
            GmoDiary,
            DIARY_FIELDS,
            lambda d: d.keep_until,
            "gmo_diary",
            _diary_dependants,
        ),
        RecordClass(
            "destruction_record",
            "Destruction record",
            "ten years from the completion, as the register (decision of 2026-12-08)",
            DestructionRecord,
            DESTRUCTION_FIELDS,
            _destruction_keep_until,
            "destruction_record",
            _none,
        ),
        RecordClass(
            "vrat_access",
            "VRAT access entry",
            "ten years from the end, as the register (decision of 2026-12-08)",
            VratAccess,
            VRAT_ACCESS_FIELDS,
            _vrat_access_keep_until,
            "vrat_access",
            _none,
        ),
    )
}


def is_expired(keep: date | None, today: date) -> bool:
    """Kept through its keep-until day; expired from the day after."""
    return keep is not None and keep < today


def retention_overview(today: date | None = None) -> list[dict[str, Any]]:
    """Per class: how many records, how many expired, and each expired record with its day."""
    today = today or permit_today()
    rows = []
    for record_class in CLASSES.values():
        records = list(record_class.model.objects.all())  # type: ignore[attr-defined]
        expired = [
            {
                "public_id": r.public_id,
                "keep_until": record_class.keep_until(r),
                "anonymised": not _anonymisable(r, record_class.fields),
            }
            for r in records
            if is_expired(record_class.keep_until(r), today)
        ]
        rows.append(
            {
                "class": record_class.code,
                "label": record_class.label,
                "source": record_class.source,
                "records": len(records),
                "expired": expired,
            }
        )
    return rows


def _anonymisable(row: Any, fields: tuple[str, ...]) -> bool:
    return any(getattr(row, f) and getattr(row, f) != ANONYMISED for f in fields)


def _anonymise_row(row: Any, fields: tuple[str, ...]) -> list[str]:
    """The fields of one row that held a value, now ANONYMISED; one UPDATE, the guard's path."""
    changed = [f for f in fields if getattr(row, f) and getattr(row, f) != ANONYMISED]
    if changed:
        type(row).objects.filter(pk=row.pk).update(**dict.fromkeys(changed, ANONYMISED))
    return changed


def _expired_row(spec: RecordClass, public_id: UUID) -> tuple[Any, date | None]:
    """The record locked, with its keep-until day; refused while the law keeps it."""
    row = spec.model.objects.select_for_update().filter(public_id=public_id).first()  # type: ignore[attr-defined]
    if row is None:
        raise NotFound("No record of this class has this public id.")
    keep = spec.keep_until(row)
    if not is_expired(keep, permit_today()):
        until = f"until {keep.isoformat()}" if keep else "for its period after it ends"
        raise RetentionNotOver(
            f"The law keeps this record {until} ({spec.source}): nothing is anonymised before.",
            attr="public_id",
        )
    return row, keep


def _anonymise_dependants(spec: RecordClass, row: Any) -> int:
    """The rows that go with the record, locked in key order; how many changed."""
    count = 0
    for queryset, fields in spec.dependants(row):
        for dependant in queryset.select_for_update().order_by("pk"):
            count += int(bool(_anonymise_row(dependant, fields)))
    return count


def record_anonymise(*, record_class: str, public_id: UUID, reason: str) -> int:
    """Anonymise one expired record and the rows that go with it, with one event; the number of
    rows changed. Refused while the law keeps it (RetentionNotOver), without a reason, or for an
    unknown class or record. The caller's audit context names the administrator."""
    reason = reason.strip()
    if not reason:
        raise RuleViolation("A reason is required.", code="reason_required", attr="reason")
    spec = CLASSES.get(record_class)
    if spec is None:
        raise NotFound("No record class has this code.")
    with audited_atomic():
        row, keep = _expired_row(spec, public_id)
        changed = _anonymise_row(row, spec.fields)
        count = int(bool(changed)) + _anonymise_dependants(spec, row)
        if count == 0:
            return 0
        record_event(
            RECORD_ANONYMISED,
            Change(
                spec.subject,
                row.public_id,
                {
                    **dict.fromkeys(changed, PERSONAL_CHANGED),
                    "record_class": [None, record_class],
                    "rows": [0, count],
                    "kept_until": [None, keep.isoformat() if keep else None],
                },
                lab_id=row.lab_id,
            ),
            reason=reason,
        )
    return count
