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
from datetime import date
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone

from cultures.core.exceptions import RuleViolation

from .models import (
    COUNTED_UNITS,
    AuthorisationKind,
    LabAuthorisation,
    PermitAgent,
    QuantityUnit,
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
