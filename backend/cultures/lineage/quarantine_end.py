"""What ÚKZÚZ is owed about the end of the activity with quarantine material (#162).

The ÚKZÚZ guide for confinement facilities (2022): "oznámit ukončení činnosti alespoň 1 měsíc
před plánovaným termínem ukončení" (docs/compliance.md D-14, R-QEND-01, R-QEND-02). Home asks a
manager for the notice from END_NOTICE_LEAD_DAYS before a quarantine pest permit's last valid
day, unless another quarantine pest permit of the lab that covers the same pests carries the
activity on (#394), and once the last material of a quarantine pest strain of the lab was
destroyed. A recorded notice settles it.
Only ends and destructions on or after the Czech day the feature was deployed count (Mirek's
decision of 2026-12-09): that day is QuarantineEndWatch.since, recorded by lineage 0028.
"""

import calendar
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from django.contrib.postgres.expressions import ArraySubquery
from django.db.models import Exists, Max, OuterRef, Q, QuerySet, Subquery, Value
from django.db.models.functions import Concat

from cultures.biosafety.models import (
    AuthorisationKind,
    LabAuthorisation,
    PermitAgent,
    RestrictionKind,
)
from cultures.biosafety.policy import PERMIT_TIME_ZONE
from cultures.strains.models import Strain, StrainRestriction

from .models import QuarantineEndNotice, QuarantineEndOccasion, QuarantineEndWatch, Vial, VialStatus

# The reminder starts this many Czech days before the permit's last valid day: the issue's 45,
# two weeks ahead of the guide's month.
END_NOTICE_LEAD_DAYS = 45
# Material still held: the strain's activity goes on while any of these is in the lab.
HELD = (
    VialStatus.AVAILABLE,
    VialStatus.RESERVED,
    VialStatus.QUARANTINED,
    VialStatus.TO_DESTROY,
)


def month_before(day: date) -> date:
    """The same day of the month before, or that month's last day when it has no such day
    (31 March gives 28 or 29 February): "1 měsíc před" counted back by the calendar month, as the
    Administrative Procedure Code § 40(1) c) counts months forward (Q-UKZUZ-6 asks ÚKZÚZ)."""
    year, month = (day.year, day.month - 1) if day.month > 1 else (day.year - 1, 12)
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def last_valid_day(authorisation: LabAuthorisation) -> date | None:
    """The expiry, or the day before an early end, whichever comes first; None when neither is
    set (biosafety.selectors.permit_list reads it the same way)."""
    days = [d for d in (authorisation.expires_on, authorisation.ended_on) if d is not None]
    if authorisation.ended_on is not None:
        days[-1] = authorisation.ended_on - timedelta(days=1)
    return min(days) if days else None


@dataclass(frozen=True)
class EndDue:
    """One notice ÚKZÚZ is owed: the occasion, its permit, the strain for the last material, the
    day the activity ends or ended, and the last day to notify."""

    occasion: QuarantineEndOccasion
    authorisation: LabAuthorisation
    strain: Strain | None
    ends_on: date
    notify_by: date

    @property
    def since(self) -> date:
        """The Czech day the item started to wait on Home."""
        if self.strain is not None:
            return self.ends_on
        return self.ends_on - timedelta(days=END_NOTICE_LEAD_DAYS)


def _pests(permit: LabAuthorisation) -> set[str]:
    """The agents the permit covers, each as its list and code ("annex-ii B.2.2"): the same
    entry in whatever reading of the list (biosafety.policy.covering)."""
    return set(getattr(permit, "pests", None) or ())


def _carried_on(permit: LabAuthorisation, others: list[LabAuthorisation], last: date) -> bool:
    """Another quarantine pest permit of the lab valid on the day after `last` that covers every
    agent of this one (#394): the activity with those pests does not end, it moves to that
    permit. ÚKZÚZ grants a permit for its pests and for a limited period (Regulation (EU)
    2016/2031, Art. 8(3); Delegated Regulation (EU) 2019/829, Art. 5). What is unknown carries
    nothing on, so the notice is asked: a permit with no agent recorded is carried on by none,
    and a permit recorded before #394 without its last day carries none on."""
    pests = _pests(permit)
    if not pests:
        return False
    after = last + timedelta(days=1)
    for other in others:
        if other.pk == permit.pk or other.valid_from > after:
            continue
        other_last = last_valid_day(other)
        if other_last is not None and other_last >= after and pests <= _pests(other):
            return True
    return False


def _watch_since() -> Subquery:
    """The Czech day the reminders start: one row, written by the migration (lineage 0028)."""
    return Subquery(QuarantineEndWatch.objects.values("since")[:1])


def _since(row: object) -> date | None:
    return getattr(row, "watch_since", None)


def _permits(lab_ids: Iterable[int]) -> list[LabAuthorisation]:
    notified = QuarantineEndNotice.objects.filter(
        authorisation=OuterRef("pk"), occasion=QuarantineEndOccasion.AUTHORISATION_ENDS
    )
    return list(
        LabAuthorisation.objects.filter(
            lab_id__in=list(lab_ids), kind=AuthorisationKind.QUARANTINE_PEST
        )
        .annotate(
            notified=Exists(notified),
            watch_since=_watch_since(),
            # The agents each covers, in the same query: _carried_on compares them (#394).
            pests=ArraySubquery(
                PermitAgent.objects.filter(authorisation=OuterRef("pk")).values(
                    key=Concat("list_entry__list__code", Value(" "), "list_entry__code")
                )
            ),
            # Whether the lab has a strain whose last material is gone: the strains are read only
            # then, so Home asks one query, two only when a strain owes a notice.
            strain_gone=Exists(_gone_strains().filter(lab_id=OuterRef("lab_id"))),
        )
        .order_by("lab_id", "valid_from", "pk")
    )


def _asked_end(permit: LabAuthorisation, today: date) -> date | None:
    """The permit's last valid day when Home asks about it today: within the lead, on or after
    the day the reminders start, and not notified yet."""
    last = last_valid_day(permit)
    since = _since(permit)
    if last is None or since is None or last < since or getattr(permit, "notified", False):
        return None
    return last if today >= last - timedelta(days=END_NOTICE_LEAD_DAYS) else None


def _ending(permits: list[LabAuthorisation], today: date) -> list[EndDue]:
    due: list[EndDue] = []
    for permit in permits:
        last = _asked_end(permit, today)
        if last is None:
            continue
        others = [p for p in permits if p.lab_id == permit.lab_id]
        if _carried_on(permit, others, last):
            continue
        due.append(
            EndDue(QuarantineEndOccasion.AUTHORISATION_ENDS, permit, None, last, month_before(last))
        )
    return due


def _permit_on(permits: list[LabAuthorisation], lab_id: int, day: date) -> LabAuthorisation | None:
    """The lab's quarantine pest permit valid on `day`, else the one that started last."""
    own = [p for p in permits if p.lab_id == lab_id]
    for permit in own:
        last = last_valid_day(permit)
        if permit.valid_from <= day and (last is None or last >= day):
            return permit
    return max(own, key=lambda p: (p.valid_from, p.pk), default=None)


def _gone_strains() -> QuerySet[Strain]:
    """Strains with a quarantine pest restriction in force, a destroyed vial and none held, not
    notified yet: their last material is gone."""
    vials = Vial.objects.filter(batch__strain=OuterRef("pk"))
    quarantine = StrainRestriction.objects.filter(
        strain=OuterRef("pk"), kind=RestrictionKind.QUARANTINE_PEST, ended_at__isnull=True
    )
    notified = QuarantineEndNotice.objects.filter(
        strain=OuterRef("pk"), occasion=QuarantineEndOccasion.LAST_MATERIAL
    )
    return (
        Strain.objects.filter(Exists(quarantine), Exists(vials.filter(status=VialStatus.DESTROYED)))
        .exclude(Exists(vials.filter(status__in=HELD)))
        .exclude(Exists(notified))
    )


def _strains_gone(lab_ids: Iterable[int]) -> list[Strain]:
    return list(
        _gone_strains()
        .filter(lab_id__in=list(lab_ids))
        .annotate(
            destroyed_at=Max(
                "batches__vials__status_changed_at",
                filter=Q(batches__vials__status=VialStatus.DESTROYED),
            ),
            watch_since=_watch_since(),
        )
        .order_by("lab_id", "pk")
    )


def end_notices_due(lab_ids: Iterable[int], today: date) -> list[EndDue]:
    """Every notice ÚKZÚZ is owed in these labs on `today` (a Czech day): one query, and a
    second for the strains only when a lab has one whose last material is gone. A strain's notice
    hangs on a permit, so a lab without a quarantine pest permit owes none."""
    labs = list(lab_ids)
    if not labs:
        return []
    permits = _permits(labs)
    due = _ending(permits, today)
    with_gone = {p.lab_id for p in permits if getattr(p, "strain_gone", False)}
    for strain in _strains_gone(with_gone) if with_gone else []:
        gone = _gone(strain, permits)
        if gone is not None:
            due.append(gone)
    return due


def _gone(strain: Strain, permits: list[LabAuthorisation]) -> EndDue | None:
    """The notice the strain's last material owes: from the Czech day of its last destruction, on
    or after the day the reminders start, on the permit in force that day."""
    destroyed = getattr(strain, "destroyed_at", None)
    since = _since(strain)
    if destroyed is None or since is None:
        return None
    day = destroyed.astimezone(PERMIT_TIME_ZONE).date()
    permit = _permit_on(permits, strain.lab_id, day)
    if day < since or permit is None:
        return None
    return EndDue(QuarantineEndOccasion.LAST_MATERIAL, permit, strain, day, day)
