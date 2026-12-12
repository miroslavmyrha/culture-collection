"""Which restriction kinds a lab may hold today, and which agents in what quantity (ADR 0009, Lab
authorisation; #170).

A cz_vrat or quarantine_pest strain enters a lab only while the lab holds a
valid authorisation of that kind. Valid on a day D: valid_from <= D, D <=
expires_on when the permit states an expiry, and D < ended_on when it ended
early. Days are Czech calendar days: the permits are issued by Czech
authorities and state their dates in local time, so 00:30 on the day after the
expiry in Prague is already after it, while UTC still says the day before.

A permit covers the agents recorded with it (models.PermitAgent): an agent is covered when a
permit of its kind, valid today, names its entry of the list (require_agents). A batch preserved
of it stays within the quantity the permit states (require_within). After the last permit that
covered an agent ends, the lab only hands its vials over or destroys them (act 281/2002 Sb.,
§ 13 k)): every new use asks require_agents and is refused.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone

from cultures.core.exceptions import RuleViolation

from .models import (
    COUNTED_UNITS,
    AuthorisationKind,
    DiagnosticDesignation,
    GmoAuthorisation,
    GmoAuthorisationKind,
    GmoOrganism,
    GmoPermitRenewal,
    HealthNotice,
    LabAuthorisation,
    PermitAgent,
    QuantityUnit,
    RatNoticeAgent,
    RegulatoryListEntry,
    RestrictionKind,
)

PERMIT_TIME_ZONE = ZoneInfo("Europe/Prague")
NEEDS_PERMIT = frozenset(AuthorisationKind.values)
# A permit whose last valid day is at most this many days ahead "expires soon": Home lists it
# for the managers and the permits screen puts it first. A planning choice, not a legal rule:
# 30 days is the general deadline for an authority's decision from the start of the proceedings
# (act 500/2004 Sb., § 71(3)), so a renewal applied for on the first day of the window can be
# decided before the old permit ends; a special act may set another deadline.
EXPIRES_SOON_DAYS = 30

_WHAT = {
    AuthorisationKind.CZ_VRAT: "SÚJB permit for highly risky agents (VRAT)",
    AuthorisationKind.QUARANTINE_PEST: "ÚKZÚZ permit for quarantine pests",
}


# How the entry of each kind is written, for the sentence that asks for one.
_ENTRY_EXAMPLE = {
    AuthorisationKind.CZ_VRAT: "annex-1 I.II 2",
    AuthorisationKind.QUARANTINE_PEST: "B.2.2",
}


class AgentNotCovered(RuleViolation):
    """Act 281/2002 Sb., § 13 a): the holder handles the agents only within the permit (#170)."""

    default_code = "agent_not_covered"
    default_detail = "No valid permit of the lab covers this agent."


class AgentEntryRequired(RuleViolation):
    """A permit names its agents by their entry of the list, so a restriction whose reference is
    no entry cannot be matched with it (#170)."""

    default_code = "agent_entry_required"
    default_detail = "A permit covers agents by their entry of the list: enter the entry."


class OverPermitQuantity(RuleViolation):
    default_code = "over_permit_quantity"
    default_detail = "The lab would hold more of this agent than its permit allows."


class WithinPermitUnconfirmed(RuleViolation):
    default_code = "within_permit_unconfirmed"
    default_detail = "Confirm the lab stays within the quantity of its permit."


class AuthorisationRequired(RuleViolation):
    default_code = "lab_authorisation_required"
    default_detail = "The lab holds no valid permit for this restriction."

    def __init__(self, kind: AuthorisationKind | None = None, *, attr: str | None = None) -> None:
        self.kind = kind
        detail = None if kind is None else f"The lab holds no valid {_WHAT[kind]} today."
        super().__init__(detail, attr=attr)


def permit_today() -> date:
    return timezone.now().astimezone(PERMIT_TIME_ZONE).date()


def valid_on(day: date) -> Q:
    return (
        Q(valid_from__lte=day)
        & (Q(expires_on__isnull=True) | Q(expires_on__gte=day))
        & (Q(ended_on__isnull=True) | Q(ended_on__gt=day))
    )


def require_authorisation(
    *, lab_id: int, kinds: Iterable[tuple[RestrictionKind, str | None]]
) -> None:
    """Refuse the first restriction whose kind needs a permit the lab does not hold today.

    `kinds` pairs each restriction kind with the input field it came from, for the error.
    Caller holds the lab lock (labs.locks.lock_lab), so no authorisation of the lab is
    added or ended between this read and the caller's commit.
    """
    today = permit_today()
    for kind, attr in kinds:
        if kind not in NEEDS_PERMIT:
            continue
        held = LabAuthorisation.objects.filter(valid_on(today), lab_id=lab_id, kind=kind)
        if not held.exists():
            raise AuthorisationRequired(AuthorisationKind(kind), attr=attr)


def covering(lab_id: int, entry: RegulatoryListEntry, day: date) -> list[PermitAgent]:
    """The agents of the lab's permits valid on `day` that name this entry: the same list and
    code, in whatever reading of the list each was recorded."""
    return list(
        PermitAgent.objects.filter(
            authorisation__lab_id=lab_id,
            authorisation__kind=entry.restriction_kind,
            list_entry__list__code=entry.list.code,
            list_entry__code=entry.code,
        )
        .filter(
            Q(authorisation__valid_from__lte=day),
            Q(authorisation__expires_on__isnull=True) | Q(authorisation__expires_on__gte=day),
            Q(authorisation__ended_on__isnull=True) | Q(authorisation__ended_on__gt=day),
        )
        .order_by("pk")
    )


def require_agents(
    *, lab_id: int, agents: Iterable[tuple[str, RegulatoryListEntry | None, str | None]]
) -> None:
    """Refuse the first agent no valid permit of the lab covers today (#170).

    `agents` gives each restriction's kind, its list entry (None when its reference names none)
    and the input field it came from. A kind that needs no permit passes; one with no valid
    permit at all is refused as require_authorisation refuses it. Caller holds the lab lock.
    """
    today = permit_today()
    for kind, entry, attr in agents:
        if kind not in NEEDS_PERMIT:
            continue
        what = AuthorisationKind(kind)
        require_authorisation(lab_id=lab_id, kinds=[(RestrictionKind(kind), attr)])
        if entry is None:
            raise AgentEntryRequired(
                f"A permit covers agents by their entry of the list: enter the entry, for example"
                f" {_ENTRY_EXAMPLE[what]}.",
                attr=attr,
            )
        if not covering(lab_id, entry, today):
            raise AgentNotCovered(
                f"No valid {_WHAT[what]} of the lab covers {entry.code}.", attr=attr
            )


@dataclass(frozen=True)
class Within:
    """What a person confirmed: the lab stays within a quantity the app does not measure."""

    entry: str
    quantity: Decimal
    unit: str

    def as_event(self) -> dict[str, Any]:
        return {"entry": self.entry, "quantity": written(self.quantity), "unit": self.unit}


def written(quantity: Decimal) -> str:
    """A quantity as a permit writes it: no trailing zeros, no exponent ("0.5", "40")."""
    return format(quantity.normalize(), "f")


def require_within(
    *,
    lab_id: int,
    entries: Iterable[RegulatoryListEntry],
    held: Callable[[RegulatoryListEntry], int],
    adding: int,
    confirmed: bool,
) -> list[Within]:
    """A batch of `adding` vials of a strain whose agents are `entries` stays within the most of
    each agent its permits allow at one time (act 281/2002 Sb., § 11(3) d) and § 13 a); #170).

    Several valid permits naming one agent add up, each in its own unit (Mirek's decision of
    2026-11-30: each permit sets the quantity the lab may hold under it). A unit that counts
    pieces is compared with the vials of the agent the lab holds (`held`), one vial one piece;
    pieces of different units never add up, and the largest of their sums applies, since a vial
    is one piece of any of them. A unit the app does not measure (a mass, a volume, CFU) needs
    `confirmed`, asked only when no unit counts pieces, and its sum is returned for the event.
    Caller holds the lab lock and has asked require_agents.
    """
    today = permit_today()
    confirmations: list[Within] = []
    for entry in entries:
        totals = _totals(covering(lab_id, entry, today))
        counted = [t for t in totals if t.unit in COUNTED_UNITS]
        if counted:
            limit = max(counted, key=lambda t: t.quantity)
            now = held(entry)
            if now + adding > limit.quantity:
                raise OverPermitQuantity(
                    f"{limit.allow} at most {limit.amount} of {entry.code} held at one time,"
                    f" counted as vials; the lab holds {now} and the batch adds {adding}.",
                    attr="vial_count",
                )
            continue
        for total in totals:
            if not confirmed:
                raise WithinPermitUnconfirmed(
                    f"{total.allow} at most {total.amount} of {entry.code} held at one time,"
                    " a quantity the app does not measure. Confirm the lab stays within it.",
                    attr="within_permit",
                )
            confirmations.append(Within(entry.code, total.quantity, total.unit))
    return confirmations


@dataclass(frozen=True)
class _Total:
    """What the valid permits of one agent allow together in one unit."""

    unit: str
    quantity: Decimal
    permits: int

    @property
    def amount(self) -> str:
        return f"{written(self.quantity)} {QuantityUnit(self.unit).label}"

    @property
    def allow(self) -> str:
        return (
            "The permit allows" if self.permits == 1 else "The lab's valid permits allow together"
        )


def _totals(agents: Iterable[PermitAgent]) -> list[_Total]:
    """The quantities of the agents summed per unit, in the order the units first appear."""
    sums: dict[str, tuple[Decimal, int]] = {}
    for agent in agents:
        quantity, permits = sums.get(agent.unit, (Decimal(0), 0))
        sums[agent.unit] = (quantity + agent.quantity, permits + 1)
    return [_Total(unit, quantity, permits) for unit, (quantity, permits) in sums.items()]


# #181: a RAT is handled at a workplace only after the lab notified SÚJB, 14 days before
# (act 281/2002 Sb., § 17a(1): "... je povinna ohlásit tuto skutečnost Úřadu 14 dnů před
# uskutečněním tohoto nakládání."). Counted by the administrative code like every period here
# (period_end, Mirek's decision of 2026-12-05, #352): the 14 days run from the day after the
# delivery and end on the 14th day after it, and handling on that day is 14 days after the
# notice: delivered on 1 December, handled from 15 December. Open question Q-SUJB-10 asks SÚJB.
RAT_NOTICE_DAYS = 14


def period_end(event: date, days: int) -> date:
    """The last day of a period of `days` days that follows `event`, counted by the
    administrative code (act 500/2004 Sb., § 40(1) a): "Do běhu lhůty se nezapočítává den, kdy
    došlo ke skutečnosti určující počátek lhůty"): the event's own day is not counted, so the
    period ends on the `days`-th day after it. One count for the RAT notice and the GMO
    notification (Mirek's decision of 2026-12-05, #352)."""
    return event + timedelta(days=days)


# § 17a(4) b): a reference or diagnostic laboratory holds a culture from a diagnostic sample
# without a notice "po dobu kratší než 30 dnů": on days 0 to 29 counted from the Czech day the
# lab received the sample (Mirek's decision of 2026-12-02); on day 30 nothing new is done with it.
DIAGNOSTIC_DAYS = 30
# Home warns this many days before a diagnostic culture's 30 days run out. Mirek chose more than
# the first draft's 7; 14 is the coordinator's assumption, for him to change (ADR 0009).
DIAGNOSTIC_WARN_DAYS = 14
RAT_ENTRY_EXAMPLE = "annex-2 I.II 3"


class NoticeRequired(RuleViolation):
    """Act 281/2002 Sb., § 17a(1): a RAT is handled only after the notice to SÚJB (#181)."""

    default_code = "rat_notice_required"
    default_detail = "No notice of the lab to SÚJB covers this agent."


class DiagnosticCultureOverdue(RuleViolation):
    """§ 17a(4) b): a culture from a diagnostic sample is held without a notice for less than
    30 days; after them it is destroyed, shipped or notified (#181)."""

    default_code = "diagnostic_culture_overdue"
    default_detail = "The 30 days of this diagnostic culture have run out."


class DiagnosticDesignationRequired(RuleViolation):
    default_code = "diagnostic_designation_required"
    default_detail = (
        "Only a reference or diagnostic laboratory holds a culture from a diagnostic sample"
        " without a notice."
    )


class HealthNoticeRequired(RuleViolation):
    """Act 258/2000 Sb., § 41(1): agents of risk groups 2 to 4 are first used only after the
    notice to the public health authority, made at least 30 days before (#184)."""

    default_code = "health_notice_required"
    default_detail = "No notice of the lab to the public health authority covers this group."


@dataclass(frozen=True)
class RatAgent:
    """One RAT restriction as require_notified asks it: its entry (None when its reference names
    none), the input field for the error, and for a culture from a diagnostic sample the Czech
    day it was recorded."""

    entry: RegulatoryListEntry | None
    attr: str | None = None
    diagnostic_since: date | None = None


def handled_from(notified_on: date) -> date:
    """The first day a notice delivered on `notified_on` covers its agents: the last day of its
    14 days, when the notice was made 14 days before (period_end, #352, Q-SUJB-10)."""
    return period_end(notified_on, RAT_NOTICE_DAYS)


# Act 258/2000 Sb., § 41(1): the notice "nejméně 30 dnů před zahájením práce" (#184).
HEALTH_NOTICE_DAYS = 30


def health_from(notified_on: date) -> date:
    """The first day a public health notice delivered on `notified_on` covers its groups: the
    last day of its 30 days, the count of the RAT notice (period_end, #352): delivered on
    1 December, used from 31 December."""
    return period_end(notified_on, HEALTH_NOTICE_DAYS)


def _health_notices(lab_id: int, day: date, workplace_id: int | None) -> list[HealthNotice]:
    found = HealthNotice.objects.filter(lab_id=lab_id, notified_on__lte=day).filter(
        Q(ended_on__isnull=True) | Q(ended_on__gt=day)
    )
    if workplace_id is not None:
        found = found.filter(workplace_id=workplace_id)
    return list(found.order_by("notified_on", "pk"))


def require_health_notice(
    *, lab_id: int, risk_group: int, workplace_id: int | None = None, attr: str | None = None
) -> None:
    """Refuse a strain of risk group 2 to 4 the lab may not use today (#184, act 258/2000 Sb.,
    § 41(1)): a notice of the lab in force today covers the group, made so that today is at
    least its 30th day after delivery, at `workplace_id` (any workplace of the lab when the use
    has no place yet). Group 1 needs none. Caller holds the lab lock."""
    if risk_group < 2:  # noqa: PLR2004 (§ 41(1) names groups 2 to 4)
        return
    today = permit_today()
    where = "at this workplace" if workplace_id is not None else "at any workplace"
    notices = [
        n for n in _health_notices(lab_id, today, workplace_id) if n.highest_group >= risk_group
    ]
    if any(health_from(n.notified_on) <= today for n in notices):
        return
    if notices:
        first = notices[0]
        raise HealthNoticeRequired(
            f"The lab notified {first.authority} of risk group {first.highest_group} on"
            f" {first.notified_on.isoformat()}: it may use it from"
            f" {health_from(first.notified_on).isoformat()}.",
            attr=attr,
        )
    raise HealthNoticeRequired(
        f"No notice of the lab to the public health authority covers risk group {risk_group}"
        f" {where}.",
        attr=attr,
    )


def designated(lab_id: int, day: date, workplace_id: int | None = None) -> bool:
    """A workplace of the lab, `workplace_id` or any when None, is a reference or diagnostic
    laboratory on `day` (§ 17a(4) b), decision of 2026-12-02)."""
    found = DiagnosticDesignation.objects.filter(
        Q(ended_on__isnull=True) | Q(ended_on__gt=day), lab_id=lab_id, valid_from__lte=day
    )
    if workplace_id is not None:
        found = found.filter(workplace_id=workplace_id)
    return found.exists()


def notice_since(
    lab_id: int, entry: RegulatoryListEntry, day: date, workplace_id: int | None = None
) -> date | None:
    """The earliest day a notice of the lab in force on `day` names this entry (the same list and
    code), at `workplace_id` or at any workplace of the lab when None; None when none does."""
    found = (
        RatNoticeAgent.objects.filter(
            notice__lab_id=lab_id,
            list_entry__list__code=entry.list.code,
            list_entry__code=entry.code,
            notice__notified_on__lte=day,
        )
        .filter(Q(notice__ended_on__isnull=True) | Q(notice__ended_on__gt=day))
        .filter(**({} if workplace_id is None else {"notice__workplace_id": workplace_id}))
        .order_by("notice__notified_on")
        .values_list("notice__notified_on", flat=True)
        .first()
    )
    return found


def diagnostic_until(since: date) -> date:
    """The first Czech day a diagnostic culture recorded on `since` is no longer held without a
    notice."""
    return since + timedelta(days=DIAGNOSTIC_DAYS)


def require_notified(
    *, lab_id: int, agents: Iterable[RatAgent], workplace_id: int | None = None
) -> None:
    """Refuse the first RAT the lab may not handle today (#181): a notice of the lab names it,
    made so that today is at least its 14th day, at the workplace `workplace_id` (any workplace
    of the lab when the use has no place yet: an accession, a restriction, a passage). A culture
    from a diagnostic sample at a designated workplace passes without a notice for 30 days from
    the day the sample was received. Caller holds the lab lock."""
    today = permit_today()
    where = "at this workplace" if workplace_id is not None else "at any workplace"
    for agent in agents:
        entry = agent.entry
        if entry is None:
            raise AgentEntryRequired(
                "A notice covers agents by their entry of the list: enter the entry, for example"
                f" {RAT_ENTRY_EXAMPLE}.",
                attr=agent.attr,
            )
        since = notice_since(lab_id, entry, today, workplace_id)
        if since is not None and handled_from(since) <= today:
            continue
        if agent.diagnostic_since is not None and designated(lab_id, today, workplace_id):
            until = diagnostic_until(agent.diagnostic_since)
            if today < until:
                continue
            raise DiagnosticCultureOverdue(
                f"This culture from a diagnostic sample was held without a notice until"
                f" {(until - timedelta(days=1)).isoformat()}: destroy it, ship it or notify"
                " SÚJB.",
                attr=agent.attr,
            )
        if since is not None:
            raise NoticeRequired(
                f"The lab notified SÚJB of {entry.code} on {since.isoformat()}: it may handle it"
                f" from {handled_from(since).isoformat()}.",
                attr=agent.attr,
            )
        raise NoticeRequired(
            f"No notice of the lab to SÚJB covers {entry.code} {where}.", attr=agent.attr
        )


def require_designated_for(lab_id: int, *, attr: str | None = None) -> None:
    """A RAT recorded as a culture from a diagnostic sample needs a designated workplace of the
    lab today; the strain has no place yet, so any of them."""
    if not designated(lab_id, permit_today()):
        raise DiagnosticDesignationRequired(attr=attr)


# #182: contained use of a GMO needs the lab's authorisation at the workplace (act 78/2004 Sb.,
# § 4(2): "Oprávnění k uzavřenému nakládání vzniká na základě povolení k uzavřenému nakládání,
# popřípadě oznámení."). § 16a(3): "Uzavřené nakládání první kategorie rizika může být zahájeno
# ihned po podání oznámení. Uzavřené nakládání druhé kategorie rizika může být zahájeno po
# uplynutí 45 dnů ode dne podání oznámení, ... Se souhlasem ministerstva lze uzavřené nakládání
# druhé kategorie rizika zahájit i před uplynutím této lhůty". Mirek's decision of 2026-12-03: the
# 45 days are counted by the administrative code (act 500/2004 Sb., § 40(1) a): a period starts on
# the day after the event), so they end on the 45th day after filing and the use starts the day
# after: filed on 1 October, used from 16 November. Open question Q-MZP-1 asks the ministry.
GMO_CATEGORY_2_DAYS = 45
# § 16c(4): a renewal asked for "nejpozději do 60 dnů přede dnem uplynutí platnosti povolení"
# keeps the permit covering until the decision.
GMO_RENEWAL_DAYS = 60
# Home warns managers this many days before a GMO permit's last day, so the 60 days of a renewal
# request are met (decision of 2026-12-02).
GMO_EXPIRY_WARN_DAYS = 90
OPEN_END = date.max


class GmoAuthorisationRequired(RuleViolation):
    """Act 78/2004 Sb., § 4(2): contained use of a GMO only under the lab's authorisation (#182)."""

    default_code = "gmo_authorisation_required"
    default_detail = "No GMO authorisation of the lab covers this GMO."


@dataclass(frozen=True)
class GmoAgent:
    """One GMO restriction as require_contained asks it: the GMO of the lab's list it points to
    (None for a restriction recorded before #182), its name for the sentence, its risk category,
    and the input field for the error."""

    gmo_id: int | None
    name: str
    category: int | None
    attr: str | None = None


def gmo_name(text: str) -> str:
    """A GMO's name as it is stored: one space between words. Two names of one lab that differ
    only in case are one GMO (models.LabGmo's unique index on Lower(name))."""
    return " ".join(text.split())


def gmo_start(authorisation: GmoAuthorisation) -> date:
    """The first day an authorisation covers the GMOs it names (§ 16(2), § 16a(3)): a permit from
    its legal effect, a category 1 notification from its filing, a category 2 one from the day
    after its 45 days or the ministry's earlier consent."""
    if authorisation.kind == GmoAuthorisationKind.PERMIT:
        assert authorisation.effective_on is not None  # noqa: S101 (a permit has it, a CHECK)
        return authorisation.effective_on
    if authorisation.category == 1:
        return authorisation.filed_on
    # "po uplynutí 45 dnů": the day after the period's last day.
    day = period_end(authorisation.filed_on, GMO_CATEGORY_2_DAYS) + timedelta(days=1)
    consent = authorisation.consent_on
    return day if consent is None else min(day, consent)


def gmo_last_day(authorisation: GmoAuthorisation, renewals: Iterable[GmoPermitRenewal]) -> date:
    """The last day an authorisation covers, its end aside: OPEN_END for a notification; for a
    permit its expiry, moved by every renewal asked for in time (§ 16c(4)): a granted one to its
    new last day, a refused one to the day before the decision, one not decided yet to OPEN_END."""
    if authorisation.kind != GmoAuthorisationKind.PERMIT:
        return OPEN_END
    assert authorisation.expires_on is not None  # noqa: S101 (a permit has it, a CHECK)
    last = authorisation.expires_on
    for renewal in sorted(renewals, key=lambda r: (r.requested_on, r.pk)):
        if renewal.requested_on > last - timedelta(days=GMO_RENEWAL_DAYS):
            continue  # asked too late: it keeps nothing
        if renewal.decided_on is None:
            return OPEN_END
        if renewal.renewed_until is not None:
            last = max(last, renewal.renewed_until)
        else:
            last = max(last, renewal.decided_on - timedelta(days=1))
    return last


def gmo_ended(authorisation: GmoAuthorisation, day: date) -> bool:
    return authorisation.ended_on is not None and authorisation.ended_on <= day


# § 19 d): "zaslat ministerstvu do 60 dnů od ukončení nakládání s geneticky modifikovanými
# organismy závěrečnou zprávu o průběhu a důsledcích této činnosti" (#354).
GMO_FINAL_REPORT_DAYS = 60


def gmo_end_day(
    authorisation: GmoAuthorisation, renewals: Iterable[GmoPermitRenewal], day: date
) -> date | None:
    """The Czech day contained use under the authorisation ended, as of `day`, or None while it
    lasts (#354): its recorded end (ended_on, the day it stopped covering); else, for a permit, its
    last day once that has passed with no renewal keeping it (gmo_last_day). A notification ends
    only by its recorded end."""
    if authorisation.ended_on is not None:
        return authorisation.ended_on if authorisation.ended_on <= day else None
    last = gmo_last_day(authorisation, renewals)
    return last if last != OPEN_END and last < day else None


def gmo_final_report_due(end_day: date) -> date:
    """The last day the final report reaches the ministry: 60 days after the end, counted by the
    administrative code like every period of the project (period_end, #352)."""
    return period_end(end_day, GMO_FINAL_REPORT_DAYS)


def _organism_start(organism: GmoOrganism) -> date:
    """A GMO a risk assessment added is usable from that day (§ 16a(4)), and never before its
    authorisation."""
    return max(gmo_start(organism.authorisation), organism.added_on)


def _gmo_refusal(agent: GmoAgent, found: list[GmoOrganism], today: date, where: str) -> str:
    """Why none of the GMOs found by its name covers the agent today, the most useful reason."""
    if agent.gmo_id is None:
        return (
            f"The restriction names {agent.name} as text, not a GMO of the lab's list: a curator"
            " records it again with the GMO picked from the list."
        )
    if not found:
        return f"No GMO authorisation of the lab names {agent.name} {where}."
    category = agent.category or 1
    fit = [o for o in found if o.category >= category]
    if not fit:
        highest = max(o.category for o in found)
        return (
            f"{agent.name} is of risk category {category}: the lab's authorisation names it of"
            f" category {highest}."
        )
    return _time_refusal(agent, fit, today)


def _time_refusal(agent: GmoAgent, fit: list[GmoOrganism], today: date) -> str:
    """Why the GMOs that name the agent at its category do not cover it today: not yet, ran out,
    or ended."""
    live = [o for o in fit if not gmo_ended(o.authorisation, today)]
    waiting = sorted((o for o in live if _organism_start(o) > today), key=_organism_start)
    if waiting:
        return (
            f"The authorisation {waiting[0].authorisation.reference} covers {agent.name} from"
            f" {_organism_start(waiting[0]).isoformat()}."
        )
    if live:
        organism = live[0]
        last = gmo_last_day(organism.authorisation, organism.authorisation.renewals.all())
        return (
            f"The permit {organism.authorisation.reference} for {agent.name} ran out on"
            f" {last.isoformat()}."
        )
    ended = fit[0].authorisation
    assert ended.ended_on is not None  # noqa: S101 (none live: every one ended)
    return (
        f"The authorisation {ended.reference} for {agent.name} ended on"
        f" {ended.ended_on.isoformat()}."
    )


def gmo_covers(organism: GmoOrganism, category: int | None, day: date) -> bool:
    """The GMO of an authorisation covers a restriction of `category` on `day`."""
    authorisation = organism.authorisation
    return (
        organism.category >= (category or 1)
        and not gmo_ended(authorisation, day)
        and _organism_start(organism)
        <= day
        <= gmo_last_day(authorisation, authorisation.renewals.all())
    )


def require_contained(
    *, lab_id: int, agents: Iterable[GmoAgent], workplace_id: int | None = None
) -> None:
    """Refuse the first GMO the lab may not use today (#182): an authorisation of the lab at the
    workplace `workplace_id` (any workplace of the lab when the use has no place yet: an
    accession, a restriction, a passage) names it, of its risk category or higher (§ 15(2)), and
    covers it today. Caller holds the lab lock."""
    today = permit_today()
    where = "at this workplace" if workplace_id is not None else "at any workplace"
    for agent in agents:
        found = (
            list(
                GmoOrganism.objects.filter(authorisation__lab_id=lab_id, gmo_id=agent.gmo_id)
                .filter(
                    **(
                        {}
                        if workplace_id is None
                        else {"authorisation__workplace_id": workplace_id}
                    )
                )
                .select_related("authorisation")
                .prefetch_related("authorisation__renewals")
                .order_by("pk")
            )
            if agent.gmo_id is not None
            else []
        )
        if any(gmo_covers(organism, agent.category, today) for organism in found):
            continue
        raise GmoAuthorisationRequired(_gmo_refusal(agent, found, today, where), attr=agent.attr)
