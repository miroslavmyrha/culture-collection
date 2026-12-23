"""What the strain workflows share (#234): their errors, their inputs, the checks of a value and
the locks of a row. The workflows are the modules beside this one.
"""

import re
import unicodedata
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from cultures.biosafety import selectors as biosafety_lists
from cultures.biosafety.models import LabGmo, RegulatoryListEntry, RestrictionKind
from cultures.biosafety.policy import GmoAgent, RatAgent, permit_today
from cultures.core.exceptions import Conflict, DomainError, NotFound, RuleViolation

from ..models import (
    DUAL_USE_ENTRY,
    EU_ACT,
    PARTIAL_DATE,
    Strain,
    StrainRestriction,
    StrainStatus,
)

STRAIN = "strain"
RISK_GROUP_REFUSED = 4
ACCESSION_REASON = "Identification at accession"
MAX_RESTRICTIONS = 10
# How a refusal names the restriction decree 474/2002 Sb. asks for (#169).
_WHAT: dict[str, str] = {
    RestrictionKind.CZ_VRAT: "highly risky agent (VRAT)",
    RestrictionKind.CZ_RAT: "risky agent (RAT)",
}


class InvalidStrain(DomainError):
    """A field error (400 with the field): the form shows it there."""

    default_code = "invalid"


class RiskGroupRefused(DomainError):
    """A field error on purpose: the form shows it on the risk group."""

    default_code = "risk_group_4_refused"
    default_detail = "The collection does not hold risk group 4 agents."

    def __init__(self, detail: str | None = None, *, attr: str | None = "risk_group") -> None:
        super().__init__(detail, attr=attr)


class DualUseEntryUnknown(DomainError):
    """#169: the reference of a dual-use item is an entry the current reading of Annex I of
    Regulation (EU) 2021/821 holds, and nothing else."""

    default_code = "dual_use_entry_unknown"
    default_detail = "Annex I of Regulation (EU) 2021/821 has no entry with this code."


class EntryOfAnotherKind(RuleViolation):
    """#419: an entry of decree 474/2002 Sb. gives one restriction, annex 1 a VRAT and annex 2 a
    RAT, so a restriction of the other kind does not name it. A diagnostic culture is a RAT only
    (act 281/2002 Sb., § 17a(4) b)); a VRAT needs the SÚJB permit (§ 6(1)). The guard of
    migration 0016 refuses such a row too."""

    default_code = "entry_of_another_kind"
    default_detail = "This entry gives another restriction: record that restriction instead."

    def __init__(self, entry_kind: str | None = None, *, attr: str | None = None) -> None:
        detail = (
            None
            if entry_kind is None
            else f"This entry lists a {_WHAT[entry_kind]}: record that restriction instead."
        )
        super().__init__(detail, attr=attr)


class RestrictionRequiredByEntry(RuleViolation):
    """#169: an Annex I entry of 1C351.a, 1C351.c, 1C351.e or 1C354 that decree 474/2002 Sb.
    also lists is a VRAT or a RAT, so the strain carries that restriction too."""

    default_code = "restriction_required_by_entry"
    default_detail = "Decree 474/2002 Sb. also lists this agent: record its restriction too."

    def __init__(self, kind: RestrictionKind | None = None, *, attr: str | None = None) -> None:
        self.kind = kind
        detail = (
            None
            if kind is None
            else f"Decree 474/2002 Sb. lists this agent as a {_WHAT[kind]}:"
            " record that restriction too."
        )
        super().__init__(detail, attr=attr)


class RestrictionHeldByDualUse(RuleViolation):
    """#169: a VRAT or RAT restriction does not end while a dual-use entry of the same strain
    names an agent decree 474/2002 Sb. lists as that agent."""

    default_code = "restriction_held_by_dual_use"
    default_detail = (
        "A dual-use entry of this strain names an agent decree 474/2002 Sb. lists: end that"
        " restriction first."
    )


class RiskGroupEntryMismatch(RuleViolation):
    """#169: a risk group that rests on a list entry rests on an entry of the current reading of
    annex 7 of government order 361/2007 Sb. that states that very group."""

    default_code = "risk_group_entry_mismatch"
    default_detail = (
        "This entry of annex 7 of government order 361/2007 Sb. does not state that risk group."
    )


class StrainDeaccessioned(Conflict):
    """#20: deaccessioned is terminal. The strain and its history stay; nothing of it changes."""

    default_code = "strain_deaccessioned"
    default_detail = "This strain has left the collection: it changes no more."


class StrainPending(Conflict):
    default_code = "strain_pending"
    default_detail = "This strain is not in the collection yet."


@dataclass(frozen=True)
class RestrictionInput:
    kind: RestrictionKind
    reference: str
    act: str = ""
    gmo_category: int | None = None
    # cz_rat only: a culture from a diagnostic sample held without a notice (#181).
    diagnostic_culture: bool = False
    # gmo only (#182): the GMO of the lab's list, picked by its public id; a catalogue row or a
    # seed names it by its name in `reference` instead. Resolved by _resolve_gmos, which fills
    # `gmo_pk` and writes the GMO's own name into `reference`.
    gmo: uuid.UUID | None = None
    gmo_pk: int | None = None


def normalised(text: str) -> str:
    """One space between words, NFC."""
    return " ".join(unicodedata.normalize("NFC", text).split())


# Checks on the input alone: no query, so they run before any lock.


def _check_risk_group(risk_group: int, attr: str = "risk_group") -> None:
    if risk_group == RISK_GROUP_REFUSED:
        raise RiskGroupRefused(attr=attr)
    if risk_group not in (1, 2, 3):
        raise InvalidStrain("A risk group is 1, 2 or 3.", attr=attr)


def _check_not_future(day: date, attr: str) -> None:
    if day > permit_today():
        raise InvalidStrain("This date is in the future.", attr=attr)


def check_partial_date(text: str, attr: str) -> None:
    """YYYY, YYYY-MM or YYYY-MM-DD, a real day, not after today."""
    if not text:
        return
    if not re.fullmatch(PARTIAL_DATE, text):
        raise InvalidStrain("Use YYYY, YYYY-MM or YYYY-MM-DD.", attr=attr)
    parts = [int(p) for p in text.split("-")]
    try:
        first = date(parts[0], parts[1] if len(parts) > 1 else 1, parts[2] if len(parts) > 2 else 1)  # noqa: PLR2004
    except ValueError:
        raise InvalidStrain("This day does not exist.", attr=attr) from None
    if first > permit_today():
        raise InvalidStrain("This date is in the future.", attr=attr)


def _check_diagnostic(restriction: RestrictionInput, prefix: str) -> None:
    """#181: only a RAT is held as a culture from a diagnostic sample."""
    if restriction.diagnostic_culture and restriction.kind != RestrictionKind.CZ_RAT:
        raise InvalidStrain(
            "Only a RAT is held as a culture from a diagnostic sample.",
            attr=f"{prefix}diagnostic_culture",
        )


def _check_reference(restriction: RestrictionInput, reference: str, prefix: str) -> None:
    if reference:
        return
    # #182: a GMO is named as its authorisation names it, it is on no list.
    if restriction.kind != RestrictionKind.GMO:
        raise InvalidStrain("Enter the list entry.", attr=f"{prefix}reference")
    if restriction.gmo is None:
        raise InvalidStrain("Choose the GMO from the lab's list.", attr=f"{prefix}gmo")


def _check_act(restriction: RestrictionInput, reference: str, act: str, prefix: str) -> None:
    if restriction.kind != RestrictionKind.DUAL_USE:
        if act:
            raise InvalidStrain("Only a dual-use item names an act.", attr=f"{prefix}act")
        return
    if not re.fullmatch(DUAL_USE_ENTRY, reference):
        raise InvalidStrain(
            "Enter an Annex I entry of 1C351, 1C353 or 1C354, for example 1C351.c.",
            attr=f"{prefix}reference",
        )
    if not re.fullmatch(EU_ACT, act):
        raise InvalidStrain(
            "Enter the act Annex I was read in, for example (EU) 2025/2003.",
            attr=f"{prefix}act",
        )


def _check_gmo_category(restriction: RestrictionInput, prefix: str) -> None:
    if restriction.kind == RestrictionKind.GMO:
        if restriction.gmo_category not in (1, 2, 3, 4):
            raise InvalidStrain("Choose the category, I to IV.", attr=f"{prefix}gmo_category")
    elif restriction.gmo_category is not None:
        raise InvalidStrain("Only a GMO has a category.", attr=f"{prefix}gmo_category")


def check_restriction(restriction: RestrictionInput, prefix: str = "") -> RestrictionInput:
    """The fields a kind needs, and only those. Returns it normalised."""
    reference = normalised(restriction.reference)
    act = normalised(restriction.act)
    _check_reference(restriction, reference, prefix)
    _check_act(restriction, reference, act, prefix)
    _check_gmo_category(restriction, prefix)
    _check_diagnostic(restriction, prefix)
    return replace(restriction, reference=reference, act=act)


def _check_reason(reason: str) -> str:
    """Before any write: the identification row and the event both need one."""
    if not reason.strip():
        raise RuleViolation("A reason is required.", code="reason_required", attr="reason")
    return reason.strip()


def _check_basis(basis: str, attr: str = "basis") -> str:
    """Before any write: every risk group states what it rests on, in words (#174, #169).

    The words are the person's (a list entry, a catalogue, a publication) and are required even
    where the group was read from an official list. Government order 361/2007 Sb., Annex 7,
    Part A: an agent that is not in groups 2 to 4 of the list is not thereby in group 1, so no
    group follows from a list alone.
    """
    if not basis.strip():
        raise RuleViolation(
            "A basis is required: name the list entry or the source.",
            code="basis_required",
            attr=attr,
        )
    return basis.strip()


def _check_basis_entry(
    entry: RegulatoryListEntry | None, risk_group: int, attr: str = "basis_entry"
) -> RegulatoryListEntry | None:
    """#169: where a basis points at a list entry, the entry is one of the current reading of
    annex 7 of government order 361/2007 Sb. that states the very group being recorded.

    No query: the entry was read with its list. `biosafety.selectors.states_risk_group` is the
    one definition, and the guard of migration 0018 asks the same of every writer.
    """
    if entry is not None and not biosafety_lists.states_risk_group(entry, risk_group):
        raise RiskGroupEntryMismatch(attr=attr)
    return entry


def _restriction_values(r: StrainRestriction | RestrictionInput) -> dict[str, Any]:
    values: dict[str, Any] = {
        "kind": r.kind,
        "reference": r.reference,
        "act": r.act,
        "gmo_category": r.gmo_category,
    }
    # #181: named only when set, so every other restriction reads as before.
    if r.diagnostic_culture:
        values["diagnostic_culture"] = True

    return values


def _gmo_agents(restrictions: Sequence[RestrictionInput], prefix: str) -> list[GmoAgent]:
    """The GMOs among new restrictions, resolved (_resolve_gmos), as policy.require_contained asks
    them (#182); `prefix` + the index names the input field."""
    return [
        GmoAgent(r.gmo_pk, r.reference, r.gmo_category, f"{prefix}{i}.gmo")
        for i, r in enumerate(restrictions)
        if r.kind == RestrictionKind.GMO
    ]


def _resolve_gmos(
    lab_id: int, restrictions: Sequence[RestrictionInput], prefix: str = ""
) -> list[RestrictionInput]:
    """Each GMO restriction with the GMO of the lab's list it names (#182, decision of
    2026-12-03): by its public id, or by its name for a catalogue row or a seed. A GMO the list
    does not hold is refused: staff record the lab's GMOs with its authorisations."""
    resolved = []
    for i, r in enumerate(restrictions):
        if r.kind != RestrictionKind.GMO:
            resolved.append(r)
            continue
        found = LabGmo.objects.filter(lab_id=lab_id)
        found = found.filter(public_id=r.gmo) if r.gmo else found.filter(name__iexact=r.reference)
        gmo = found.first()
        if gmo is None:
            raise InvalidStrain(
                "Choose a GMO of the lab's list: staff record the lab's GMOs with its"
                " authorisations.",
                attr=f"{prefix}{i}.gmo",
            )
        resolved.append(replace(r, reference=gmo.name, gmo=gmo.public_id, gmo_pk=gmo.pk))
    return resolved


def _rat_agents(
    restrictions: list[tuple[RestrictionInput, RegulatoryListEntry | None]],
    prefix: str,
    today: date,
) -> list[RatAgent]:
    """The RAT among new restrictions, as policy.require_notified asks them (#181); `prefix` +
    the index names the input field."""
    return [
        RatAgent(entry, f"{prefix}{i}.reference", today if r.diagnostic_culture else None)
        for i, (r, entry) in enumerate(restrictions)
        if r.kind == RestrictionKind.CZ_RAT
    ]


def _entry_of(restriction: RestrictionInput, prefix: str = "") -> RegulatoryListEntry | None:
    """The official list entry the reference names (#169), or None when no list holds it.

    A dual-use item must have one: its reference is an Annex I entry code of Regulation (EU)
    2021/821 and nothing else, and the database refuses a reference the current reading of the
    annex does not hold (migration 0016).
    """
    entry = biosafety_lists.list_entry(restriction.kind, restriction.reference)
    if entry is None and restriction.kind in biosafety_lists.ENTRY_REQUIRED:
        raise DualUseEntryUnknown(attr=f"{prefix}reference")
    if entry is not None and entry.restriction_kind != restriction.kind:
        raise EntryOfAnotherKind(entry.restriction_kind, attr=f"{prefix}reference")
    return entry


def _require_cz_agent(
    entries: Sequence[RegulatoryListEntry | None], held: Collection[str], prefix: str = ""
) -> None:
    """#169, the last box: a dual-use entry of 1C351.a, 1C351.c, 1C351.e or 1C354 that decree
    474/2002 Sb. also lists needs that restriction on the same strain. `held` is the kinds the
    strain has active, the ones being written included. The deferred trigger of migration 0016
    asks the same at commit, for every writer."""
    for index, entry in enumerate(entries):
        if entry is None:
            continue
        counterpart = biosafety_lists.also_a_cz_agent(entry)
        if counterpart is None or counterpart.restriction_kind in held:
            continue
        raise RestrictionRequiredByEntry(
            RestrictionKind(counterpart.restriction_kind),
            attr=f"{prefix}{index}.reference" if prefix else "reference",
        )


def _active_kinds(strain: Strain) -> set[str]:
    """The restriction kinds the strain has active now. Caller holds the strain's row."""
    return set(
        StrainRestriction.objects.filter(strain=strain, ended_at__isnull=True).values_list(
            "kind", flat=True
        )
    )


def _locked_strain(strain: Strain) -> Strain:
    """The strain locked, in the collection: a deaccessioned one changes no more (#20)."""
    locked = Strain.objects.select_for_update().filter(pk=strain.pk).select_related("lab").first()
    if locked is None:
        raise NotFound
    if locked.status == StrainStatus.DEACCESSIONED:
        raise StrainDeaccessioned
    if locked.status == StrainStatus.PENDING:
        raise StrainPending
    return locked


def _entry_code(entry: RegulatoryListEntry | None) -> str | None:
    """How an event names a list entry (#169): its code in its list, never its row id."""
    return None if entry is None else entry.code
