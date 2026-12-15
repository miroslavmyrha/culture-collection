"""Reads of the lab's permits, and of the official lists (#169).

Every read of a lab's rows takes the access object, so the lab scope is part of the signature.
The lists have no lab: every signed-in user reads them, like the taxonomy (ADR 0008, D4).
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum

from django.db.models import (
    Case,
    CharField,
    DateField,
    F,
    IntegerField,
    Prefetch,
    Q,
    QuerySet,
    Value,
    When,
)
from django.db.models.functions import Cast, Least

from cultures.labs.access import Access
from cultures.labs.models import Lab
from cultures.labs.permissions import Perm
from cultures.taxonomy.models import Taxon

from . import lists
from .models import (
    AGENT_LISTS,
    CATEGORY_A_LIST,
    RISK_GROUP_LIST,
    DiagnosticDesignation,
    GmoAuthorisation,
    GmoOrganism,
    HealthNotice,
    LabAuthorisation,
    LabGmo,
    ListCode,
    MatchScope,
    PermitAgent,
    RatNotice,
    RatNoticeAgent,
    RegulatoryListEntry,
    RestrictionKind,
)
from .policy import EXPIRES_SOON_DAYS


class Standing(StrEnum):
    """Where a permit stands on a day, first match wins (policy.valid_on is the rule)."""

    ENDED = "ended"  # ended_on reached: revoked, surrendered or entered in error
    EXPIRED = "expired"  # the last valid day passed
    NOT_YET_VALID = "not_yet_valid"  # valid_from still ahead
    EXPIRES_SOON = "expires_soon"  # valid, its last valid day within EXPIRES_SOON_DAYS
    VALID = "valid"


# The screen's order: what a manager must act on first, then what holds, then the history.
_RANK = {
    Standing.EXPIRES_SOON: 0,
    Standing.VALID: 1,
    Standing.NOT_YET_VALID: 2,
    Standing.EXPIRED: 3,
    Standing.ENDED: 3,
}


def permit_list(*, access: Access, lab: Lab, today: date) -> QuerySet[LabAuthorisation]:
    """Every permit of one lab, ended ones included, each with its `standing` on `today` (a
    Czech day, policy.permit_today) and its `last_valid_day` (the expiry, or the day before an
    early end, whichever comes first; empty when neither is set). Empty unless the user may
    read the lab's permits.

    Order: expiring soon, then valid, both by the last valid day (none stated last); then not
    yet valid by start; then expired and ended, the most recent first.
    """
    horizon = today + timedelta(days=EXPIRES_SOON_DAYS)
    # ended_on is the first invalid day, so the day before it is the last valid one.
    day_before_end = Cast(F("ended_on") - timedelta(days=1), DateField())
    standing = Case(
        When(Q(ended_on__lte=today), then=Value(Standing.ENDED.value)),
        When(Q(expires_on__lt=today), then=Value(Standing.EXPIRED.value)),
        When(Q(valid_from__gt=today), then=Value(Standing.NOT_YET_VALID.value)),
        When(
            Q(expires_on__lte=horizon) | Q(ended_on__lte=horizon + timedelta(days=1)),
            then=Value(Standing.EXPIRES_SOON.value),
        ),
        default=Value(Standing.VALID.value),
        output_field=CharField(),
    )
    rank = Case(
        *(When(standing=value.value, then=Value(n)) for value, n in _RANK.items()),
        output_field=IntegerField(),
    )
    current = Q(rank__lte=1)
    agents = PermitAgent.objects.select_related("list_entry").order_by("pk")
    return (
        LabAuthorisation.objects.for_access(access, Perm.VIEW_LAB_PERMITS)
        .filter(lab=lab)
        .prefetch_related(Prefetch("agents", queryset=agents))
        # PostgreSQL's LEAST skips NULLs: either date alone, or NULL when both are.
        .annotate(
            standing=standing,
            last_valid_day=Least("expires_on", day_before_end, output_field=DateField()),
        )
        .annotate(rank=rank)
        .order_by(
            "rank",
            Case(When(current, then=F("last_valid_day"))).asc(nulls_last=True),
            Case(When(rank=2, then=F("valid_from"))).asc(),
            Case(When(rank=3, then=F("last_valid_day"))).desc(nulls_last=True),
            "kind",
            "pk",
        )
    )


# Which official list holds the entries a restriction of each kind names (#169). A GMO is on no
# list: its reference is the notification or permit of act 78/2004 Sb.
LIST_OF_KIND: dict[str, str] = {
    RestrictionKind.CZ_VRAT: ListCode.CZ_474_2002,
    RestrictionKind.CZ_RAT: ListCode.CZ_474_2002,
    RestrictionKind.DUAL_USE: ListCode.EU_2021_821_ANNEX_I,
    RestrictionKind.QUARANTINE_PEST: ListCode.EU_2019_2072_ANNEX_II,
}
# The kinds whose reference must be an entry of the list: the dual-use entry codes are the
# annex's own ("1C351.c"), so a reference that is not one of them is a mistake. A RAT is
# referred to by its entry too where a notice must cover it (#181, policy.require_notified),
# as a VRAT and a quarantine pest are where a permit must cover them (#170,
# policy.require_agents asks it with the lab's permits).
ENTRY_REQUIRED: frozenset[str] = frozenset({RestrictionKind.DUAL_USE})
# The Annex I entries of Regulation (EU) 2021/821 that name an organism: 1C351.a (human and
# zoonotic pathogens), 1C351.c (bacteria), 1C351.e (fungi) and 1C354 (plant pathogens). The
# other entries of 1C351 are toxins and 1C353 genetic elements, which decree 474/2002 Sb.
# lists in its own parts and not by the same name.
DUAL_USE_ORGANISM = re.compile(r"^(1C351\.(a|c|e)(\.|$)|1C354(\.|$))")


def list_entry(kind: str, reference: str) -> RegulatoryListEntry | None:
    """The entry of the current reading of the kind's list whose code is `reference`, or None.

    One query, and no lock: a list is never edited, and a new reading is loaded by a command
    (biosafety.lists), so the entry a caller resolves stays the entry it wrote.
    """
    code = LIST_OF_KIND.get(kind)
    if code is None:
        return None
    found: RegulatoryListEntry | None = (
        RegulatoryListEntry.objects.filter(list__code=code, list__is_current=True, code=reference)
        .select_related("list")
        .first()
    )
    return found


def also_a_cz_agent(entry: RegulatoryListEntry) -> RegulatoryListEntry | None:
    """The entry of decree 474/2002 Sb. that names the same organism as this dual-use entry.

    #169, the last box: an Annex I entry of 1C351.a, 1C351.c, 1C351.e or 1C354 that decree
    474/2002 Sb. also lists is a highly risky agent (VRAT, annex 1) or a risky one (annex 2),
    and the strain must carry that restriction as well. The two entries are the same organism
    when they derive the same scientific name at the same scope (biosafety.lists.match_of);
    nothing matches by substring, and an entry with no derived name pairs with nothing.
    """
    if not entry.match_name or not DUAL_USE_ORGANISM.match(entry.code):
        return None
    found: RegulatoryListEntry | None = (
        RegulatoryListEntry.objects.filter(
            list__code=ListCode.CZ_474_2002,
            list__is_current=True,
            match_name=entry.match_name,
            match_scope=entry.match_scope,
        )
        .exclude(restriction_kind="")
        .order_by("restriction_kind", "pk")
        .first()
    )
    return found


@dataclass(frozen=True)
class MatchNames:
    """The names a taxon is matched against (#169): whole names, and the genus of each."""

    exact: frozenset[str]
    genera: frozenset[str]
    # The genera that come only from a synonym of another genus than the accepted name's, each
    # with that synonym (#220): a genus-wide entry they reach is a suggestion to look at, not a
    # disagreement, because an old name in another genus is often a name the species left.
    borrowed: Mapping[str, str] = field(default_factory=dict)


def match_names_for(taxa: Iterable[Taxon]) -> dict[int, MatchNames]:
    """The names each of these taxa is matched against, by taxon id, in one query (#169).

    The one rule, for one taxon and for a thousand: the taxon's own name, the name of its
    accepted taxon when it is a synonym, and the names of every synonym of that accepted taxon,
    because one organism carries the same classification under each (ADR 0008, D4). The genus
    names are the first word of each, so a genus-wide entry of a list reaches a species of that
    genus.
    """
    wanted = {taxon.pk: taxon.accepted_id or taxon.pk for taxon in taxa}
    if not wanted:
        return {}
    roots = set(wanted.values())
    own: dict[int, str] = {}
    of_root: dict[int, set[str]] = defaultdict(set)
    rows = Taxon.objects.filter(
        Q(pk__in=roots | set(wanted)) | Q(accepted_id__in=roots)
    ).values_list("pk", "accepted_id", "name")
    for pk, accepted_id, name in rows:
        own[pk] = name
        of_root[accepted_id or pk].add(name)
    found: dict[int, MatchNames] = {}
    for pk, root in wanted.items():
        whole = of_root[root] | {own[pk]}
        exact = {lists.normalised(name) for name in whole}
        found[pk] = MatchNames(
            frozenset(exact),
            frozenset(name.split(" ")[0] for name in exact),
            _borrowed(whole, own[root]),
        )
    return found


def _borrowed(names: set[str], accepted: str) -> dict[str, str]:
    """The genera of these names other than the accepted name's, each with the first synonym of
    that genus as the taxonomy writes it, for the label (#220)."""
    accepted_genus = lists.normalised(accepted).split(" ")[0]
    borrowed: dict[str, str] = {}
    for name in sorted(names):
        if (genus := lists.normalised(name).split(" ")[0]) != accepted_genus:
            borrowed.setdefault(genus, name)
    return borrowed


def match_names(taxon: Taxon) -> tuple[set[str], set[str]]:
    """The names one taxon is matched against, and the genus names of each (#169)."""
    found = match_names_for([taxon])[taxon.pk]
    return set(found.exact), set(found.genera)


def matching(names: MatchNames) -> Q:
    """Which entries match these names, in SQL (#169): an entry of scope `exact` on one of the
    whole names, an entry of scope `genus` on the genus of one of them. Never a part of a name,
    and an entry with no name to match reaches nothing, because it has no scope either."""
    return Q(match_scope=MatchScope.EXACT, match_name__in=sorted(names.exact)) | Q(
        match_scope=MatchScope.GENUS, match_name__in=sorted(names.genera)
    )


def matches(entry: RegulatoryListEntry, names: MatchNames) -> bool:
    """The same question in Python, for a read that fetched the entries of many taxa at once
    (`entries_for`). A test compares it with `matching` on every entry of every list."""
    if entry.match_scope == MatchScope.EXACT:
        return entry.match_name in names.exact
    if entry.match_scope == MatchScope.GENUS:
        return entry.match_name in names.genera
    return False


def through_synonym(entry: RegulatoryListEntry, names: MatchNames) -> str:
    """The synonym of another genus through which a genus-wide entry reaches a taxon, or "".
    Such an entry is still suggested, with the synonym named, and is no disagreement (#220)."""
    if entry.match_scope != MatchScope.GENUS:
        return ""
    return names.borrowed.get(entry.match_name, "")


def list_matches(taxon: Taxon) -> QuerySet[RegulatoryListEntry]:
    """The entries of the current readings of the official lists that match a taxon (#169).

    A suggestion, never a classification: a person confirms one with a reason, through the
    services. Matching is `matching` above: whole names only, never a part of one.

    Two queries, with each entry's list for its source and version, and `through_synonym`, the
    synonym of another genus a genus-wide entry is reached through, or "" (#220).
    """
    names = match_names_for([taxon])[taxon.pk]
    through = Case(
        *(
            When(match_scope=MatchScope.GENUS, match_name=genus, then=Value(name))
            for genus, name in names.borrowed.items()
        ),
        default=Value(""),
        output_field=CharField(),
    )
    return (
        RegulatoryListEntry.objects.filter(
            matching(names), list__is_current=True, list__code__in=AGENT_LISTS
        )
        .annotate(through_synonym=through)
        .select_related("list")
        .order_by("list__code", "code", "pk")
    )


def entries_for(
    taxa: Iterable[Taxon], names: Mapping[int, MatchNames] | None = None
) -> dict[int, list[RegulatoryListEntry]]:
    """What the current readings of the lists say about each of these taxa, by taxon id (#169).

    `list_matches` for one taxon, for many at once: two queries whatever the number of taxa, one
    for the names and one for the entries of the union of them, then each entry placed under
    every taxon it matches, in the order `list_matches` gives.
    """
    names = match_names_for(taxa) if names is None else names
    if not names:
        return {}
    exact = {name for found in names.values() for name in found.exact}
    genera = {name for found in names.values() for name in found.genera}
    entries = list(
        RegulatoryListEntry.objects.filter(
            matching(MatchNames(frozenset(exact), frozenset(genera))),
            list__is_current=True,
            list__code__in=AGENT_LISTS,
        )
        .select_related("list")
        .order_by("list__code", "code", "pk")
    )
    return {pk: [e for e in entries if matches(e, found)] for pk, found in names.items()}


def risk_group_entries() -> QuerySet[RegulatoryListEntry]:
    """The entries a risk group may rest on (#169): the entries of the current reading of annex
    7 of government order 361/2007 Sb. that state a group.

    No lab and no access object: the lists are law, and every signed-in user reads them. The
    entries of the other three lists state no risk group, and a reading that was replaced states
    nothing any more, so neither is here.
    """
    return RegulatoryListEntry.objects.filter(
        list__code=RISK_GROUP_LIST, list__is_current=True, risk_group__isnull=False
    ).select_related("list")


def states_risk_group(entry: RegulatoryListEntry, risk_group: int) -> bool:
    """Whether the entry is one of the above and states that very group (#169).

    The one definition the service and the trigger of migration `strains/0018` both ask: a basis
    that points at a list entry points at an entry of the current annex 7 stating the group
    being recorded, and at nothing else.
    """
    return (
        entry.list.code == RISK_GROUP_LIST
        and entry.list.is_current
        and entry.risk_group == risk_group
    )


def rat_notice_list(*, access: Access, lab: Lab) -> QuerySet[RatNotice]:
    """Every RAT notice of one lab (#181), ended ones included, the latest first, each with its
    workplace and agents. Empty unless the user may read the lab's permits."""
    agents = RatNoticeAgent.objects.select_related("list_entry").order_by("pk")
    return (
        RatNotice.objects.for_access(access, Perm.VIEW_LAB_PERMITS)
        .filter(lab=lab)
        .select_related("workplace")
        .prefetch_related(Prefetch("agents", queryset=agents))
        .order_by("-notified_on", "-pk")
    )


def health_notice_list(*, access: Access, lab: Lab) -> QuerySet[HealthNotice]:
    """Every notice of one lab to the public health authority (#184), ended ones included, the
    latest first, each with its workplace. Empty unless the user may read the lab's permits."""
    return (
        HealthNotice.objects.for_access(access, Perm.VIEW_LAB_PERMITS)
        .filter(lab=lab)
        .select_related("workplace")
        .order_by("-notified_on", "-pk")
    )


def designation_list(*, access: Access, lab: Lab) -> QuerySet[DiagnosticDesignation]:
    """The lab's designations as a reference or diagnostic laboratory (#181), the latest first."""
    return (
        DiagnosticDesignation.objects.for_access(access, Perm.VIEW_LAB_PERMITS)
        .filter(lab=lab)
        .order_by("-valid_from", "-pk")
    )


def gmo_authorisation_list(*, access: Access, lab: Lab) -> QuerySet[GmoAuthorisation]:
    """Every GMO authorisation of one lab (#182), ended ones included, the latest first, each with
    its workplace, GMOs and renewals. Empty unless the user may read the lab's permits."""
    organisms = GmoOrganism.objects.select_related("gmo").order_by("added_on", "pk")
    return (
        GmoAuthorisation.objects.for_access(access, Perm.VIEW_LAB_PERMITS)
        .filter(lab=lab)
        .select_related("workplace")
        .prefetch_related(Prefetch("organisms", queryset=organisms), "renewals", "final_reports")
        .order_by("-filed_on", "-pk")
    )


def lab_gmo_list(*, access: Access, lab: Lab) -> QuerySet[LabGmo]:
    """The lab's list of GMOs (#182), by name: what a curator picks for a GMO restriction. Read
    by whoever reads the lab's strains."""
    return (
        LabGmo.objects.for_access(access, Perm.VIEW_STRAINS).filter(lab=lab).order_by("name", "pk")
    )


def category_a_entries(taxa: Iterable[Taxon]) -> dict[int, list[RegulatoryListEntry]]:
    """The entries of the ADR table of Category A (#401) each of these taxa matches, by taxon id,
    with what the table says of each (`category_a`). Two queries whatever the number of taxa.

    Matched the way every list is matched (`matching`): the taxon's name, its accepted name and
    every synonym of that, whole names only. The table names a species, so a genus reaches
    nothing; an entry named only in Czech (a virus) has no name to match and reaches nothing.
    """
    names = match_names_for(taxa)
    if not names:
        return {}
    exact = {name for found in names.values() for name in found.exact}
    entries = list(
        RegulatoryListEntry.objects.filter(
            match_scope=MatchScope.EXACT,
            match_name__in=sorted(exact),
            list__code=CATEGORY_A_LIST,
            list__is_current=True,
        )
        .select_related("list", "category_a")
        .order_by("code", "pk")
    )
    return {pk: [e for e in entries if matches(e, found)] for pk, found in names.items()}
