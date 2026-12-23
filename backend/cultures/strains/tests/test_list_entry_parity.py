"""The restriction guards restate Python rules by hand (ADR 0010, #419): which list entry a
restriction of each kind points at (`_entry_of` with the permit and notice checks that ask for
the entry, R-KIND-10), and when a dual-use entry needs the decree's restriction beside it
(`_require_cz_agent` and `_check_end_allowed`, R-KIND-11). These tests are built from the
Python enums and the loaded lists and ask both sides the same question, so a change on one side
that the other does not follow fails here, in either direction."""

import re
from collections.abc import Callable
from functools import partial
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from cultures.biosafety.models import (
    LIST_RESTRICTIONS,
    AuthorisationKind,
    DiagnosticDesignation,
    ListCode,
    MatchScope,
    RegulatoryList,
    RegulatoryListEntry,
    RestrictionKind,
)
from cultures.biosafety.selectors import also_a_cz_agent, list_entry
from cultures.core.exceptions import DomainError
from cultures.labs.access import Access
from cultures.labs.models import Lab, Workplace
from cultures.labs.tests.conftest import NOTICE_DAY, authorise_test_gmos, make_lab
from cultures.strains import services
from cultures.strains.models import DUAL_USE_ENTRY, Strain, StrainRestriction
from cultures.strains.services import RestrictionInput
from cultures.strains.services._shared import (
    RestrictionHeldByDualUse,
    RestrictionRequiredByEntry,
    _active_kinds,
    _require_cz_agent,
)
from cultures.strains.services.restrictions import _check_end_allowed
from cultures.users.models import User

from .conftest import MakeStrain, _constraints, make_permit
from .test_models import raw_end

pytestmark = pytest.mark.django_db

ACT = "(EU) 2025/2003"
WORDS = "the words of an annex"
NOT_HELD = "1C351.a.99"  # written as an Annex I entry, and the annex holds none
ENTRY_GUARD = (
    "points at an entry of the current reading of its own list",
    "names an entry Annex I",
    "name the entry of their list",
    "points at no entry",
)
CZ_AGENT_GUARD = ("needs its own restriction",)


class Kept(Exception):
    """Rolls back a savepoint whose write was accepted."""


def refused_by_the_table(messages: tuple[str, ...], write: Callable[[], Any]) -> bool:
    """True when the write, with the checks of its commit, fails with one of the guard's messages,
    False when the table takes it. Any other refusal is a broken test, not an answer."""
    try:
        with transaction.atomic():
            _constraints("DEFERRED")
            write()
            _constraints("IMMEDIATE")
            raise Kept
    except Kept:
        return False
    except IntegrityError as error:
        assert any(one in str(error) for one in messages), error
        return True


# R-KIND-10: every kind, with no entry and with an entry of each list, under every reference.

# One entry per list and restriction it gives; a list that gives none has one entry here too.
SAMPLES = [
    (code, kind) for code in ListCode.values for kind in (sorted(LIST_RESTRICTIONS[code]) or [""])
]
KINDS = [(kind, False) for kind in RestrictionKind] + [(RestrictionKind.CZ_RAT, True)]


def entry_cases() -> list[Any]:
    cases = []
    for kind, diagnostic in KINDS:
        for sample in [None, *SAMPLES]:
            said = "no entry" if sample is None else " ".join(sample).strip()
            cases.append(
                pytest.param(
                    kind,
                    diagnostic,
                    sample,
                    id=f"{kind.value}{' diagnostic' if diagnostic else ''}, {said}",
                )
            )
    return cases


def sample_entry(sample: tuple[str, str]) -> RegulatoryListEntry:
    code, kind = sample
    found = (
        RegulatoryListEntry.objects.filter(
            list__code=code, list__is_current=True, restriction_kind=kind
        )
        .order_by("code")
        .first()
    )
    assert found is not None, sample
    return found


@pytest.fixture
def references() -> list[str]:
    return [WORDS, NOT_HELD, *(sample_entry(sample).code for sample in SAMPLES)]


@pytest.fixture
def lab() -> Lab:
    """Its GMO permit comes with `ready`, which names its own GMOs."""
    return make_lab(name="Mycology", code="MYC", gmo_authorisation=False)


@pytest.fixture
def ready(lab: Lab, make_strain: MakeStrain, references: list[str]) -> Strain:
    """A strain of a lab whose every other gate is open: permits and a notice that name the
    entries, a designated workplace, and a GMO of its list under every reference."""
    for kind in AuthorisationKind:
        make_permit(lab, kind, covers=references)
    place = Workplace.objects.get(lab=lab)
    authorise_test_gmos(lab, place, tuple(references))
    DiagnosticDesignation.objects.create(
        lab=lab, workplace=place, valid_from=NOTICE_DAY, basis="Invented for the test."
    )
    return make_strain()


def fields_of(kind: RestrictionKind, *, diagnostic: bool) -> dict[str, Any]:
    return {
        "act": ACT if kind == RestrictionKind.DUAL_USE else "",
        "gmo_category": 1 if kind == RestrictionKind.GMO else None,
        "diagnostic_culture": diagnostic,
    }


REFUSED = "refused"


def entry_the_service_writes(
    access: Access, strain: Strain, restriction: RestrictionInput
) -> int | str | None:
    """The entry of the row the service writes, or REFUSED. A row it hands to the table and the
    guard refuses is one the service takes: the entry it resolved is its answer."""
    try:
        with transaction.atomic():
            added = services.strain_restriction_add(
                access=access, strain=strain, restriction=restriction, reason="Parity test."
            )
            answer = added.list_entry_id
            raise Kept
    except Kept:
        return answer
    except DomainError:
        return REFUSED
    except IntegrityError as error:
        assert any(one in str(error) for one in ENTRY_GUARD), error
        entry = list_entry(restriction.kind, restriction.reference)
        return None if entry is None else entry.pk


def answers(
    access: Access,
    strain: Strain,
    restriction: RestrictionInput,
    entry: RegulatoryListEntry | None,
) -> tuple[bool, bool]:
    """Whether Python and whether the table refuse this row: the reference with this entry."""
    written = entry_the_service_writes(access, strain, restriction)
    fields = fields_of(restriction.kind, diagnostic=restriction.diagnostic_culture)
    table = refused_by_the_table(
        ENTRY_GUARD,
        lambda: StrainRestriction.objects.create(
            lab=strain.lab,
            strain=strain,
            kind=restriction.kind,
            reference=restriction.reference,
            list_entry=entry,
            **fields,
        ),
    )
    return written != (None if entry is None else entry.pk), table


@pytest.mark.rule("R-KIND-10")
@pytest.mark.parametrize(("kind", "diagnostic", "sample"), entry_cases())
def test_the_table_refuses_a_list_entry_exactly_when_the_service_does(
    *,
    kind: RestrictionKind,
    diagnostic: bool,
    sample: tuple[str, str] | None,
    ready: Strain,
    references: list[str],
    curator_access: Access,
    as_curator: Any,
) -> None:
    entry = None if sample is None else sample_entry(sample)
    service, table = {}, {}
    for reference in references:
        restriction = RestrictionInput(kind, reference, **fields_of(kind, diagnostic=diagnostic))
        service[reference], table[reference] = answers(curator_access, ready, restriction, entry)
    assert table == service
    # Both sides take the row only under the entry's own code, and a GMO only with no entry.
    own = kind == RestrictionKind.GMO if sample is None else sample[1] == kind
    assert all(table.values()) is not own


@pytest.mark.rule("R-KIND-10")
@pytest.mark.parametrize("sample", [s for s in SAMPLES if s[1]], ids=" ".join)
def test_both_sides_refuse_the_entry_of_a_replaced_reading(
    sample: tuple[str, str], ready: Strain, curator_access: Access, as_curator: Any
) -> None:
    """The next reading holds an entry of the same code: the service writes that one, so a row
    that points at the replaced one is refused."""
    old = sample_entry(sample)
    replace_reading(old)
    new = sample_entry_coded(old.code, old.list.code)
    kind = RestrictionKind(sample[1])
    restriction = RestrictionInput(kind, old.code, **fields_of(kind, diagnostic=False))
    assert new.pk != old.pk
    assert answers(curator_access, ready, restriction, old) == (True, True)
    assert answers(curator_access, ready, restriction, new) == (False, False)


def replace_reading(entry: RegulatoryListEntry, **changes: Any) -> None:
    """A newer reading of the entry's list that holds this entry alone, with `changes`."""
    was = entry.list
    RegulatoryList.objects.filter(pk=was.pk).update(is_current=False)
    kept = {"id", "public_id", "created_at", "updated_at"}
    reading = RegulatoryList.objects.create(
        **{
            f.attname: getattr(was, f.attname)
            for f in RegulatoryList._meta.concrete_fields
            if f.name not in {*kept, "file_sha256", "is_current"}
        },
        file_sha256="f" * 64,
        is_current=True,
    )
    RegulatoryListEntry.objects.create(
        **{
            f.attname: getattr(entry, f.attname)
            for f in RegulatoryListEntry._meta.concrete_fields
            if f.name not in {*kept, "list"}
        }
        | changes,
        list=reading,
    )


def sample_entry_coded(code: str, list_code: str) -> RegulatoryListEntry:
    return RegulatoryListEntry.objects.get(code=code, list__code=list_code, list__is_current=True)


# R-KIND-11: every dual-use entry of the annex, beside each set of the decree's restrictions.

DECREE = (RestrictionKind.CZ_VRAT, RestrictionKind.CZ_RAT)
HELD: list[dict[RestrictionKind, bool]] = [
    {},
    *({kind: True} for kind in DECREE),
    *({kind: False} for kind in DECREE),
    dict.fromkeys(DECREE, True),
]


def restrict(
    strain: Strain, kind: RestrictionKind, entry: RegulatoryListEntry, *, active: bool = True
) -> StrainRestriction:
    return StrainRestriction.objects.create(
        lab=strain.lab,
        strain=strain,
        kind=kind,
        reference=entry.code,
        list_entry=entry,
        ended_at=None if active else timezone.now(),
        end_reason="" if active else "Delisted.",
        **fields_of(kind, diagnostic=False),
    )


def dual_use_entries() -> list[RegulatoryListEntry]:
    """Every entry a restriction can name: both sides refuse a code DUAL_USE_ENTRY does not match
    (R-KIND-02) before this rule is asked."""
    entries = RegulatoryListEntry.objects.filter(
        list__code=ListCode.EU_2021_821_ANNEX_I, list__is_current=True
    ).order_by("code")
    return [e for e in entries if re.fullmatch(DUAL_USE_ENTRY, e.code)]


def asked_by_python(strain: Strain, entry: RegulatoryListEntry) -> bool:
    try:
        _require_cz_agent([entry], _active_kinds(strain) | {RestrictionKind.DUAL_USE})
    except RestrictionRequiredByEntry:
        return True
    return False


@pytest.mark.rule("R-KIND-11")
@pytest.mark.parametrize(
    "held",
    HELD,
    ids=lambda held: (
        ", ".join(f"{k.value} {'active' if on else 'ended'}" for k, on in held.items()) or "none"
    ),
)
def test_the_table_asks_the_decrees_restriction_exactly_when_the_service_does(
    held: dict[RestrictionKind, bool], make_strain: MakeStrain
) -> None:
    strain = make_strain()
    for kind, active in held.items():
        restrict(strain, kind, sample_entry((ListCode.CZ_474_2002, kind)), active=active)
    entries = dual_use_entries()
    service = {e.code: asked_by_python(strain, e) for e in entries}
    table = {
        e.code: refused_by_the_table(
            CZ_AGENT_GUARD, partial(restrict, strain, RestrictionKind.DUAL_USE, e)
        )
        for e in entries
    }
    assert table == service
    # Some entries ask and some do not, except where both restrictions are held.
    both = sum(held.values()) == len(DECREE)
    assert set(service.values()) == ({False} if both else {True, False})


@pytest.mark.rule("R-KIND-11")
@pytest.mark.parametrize(
    ("changes", "asked"),
    [({}, True), ({"match_scope": MatchScope.GENUS}, False), ({"match_name": "mockia"}, False)],
    ids=["as it was", "another scope", "another name"],
)
def test_both_sides_pair_the_entries_by_name_and_scope_in_the_current_reading(
    *, changes: dict[str, str], asked: bool, make_strain: MakeStrain
) -> None:
    """No pair of this version's lists differs in scope alone, so a newer reading of the decree
    makes one; the replaced reading still holds the pair and asks for nothing."""
    pairs = ((e, also_a_cz_agent(e)) for e in dual_use_entries())
    dual_use, agent = next((e, found) for e, found in pairs if found)
    replace_reading(agent, **changes)
    strain = make_strain()
    table = refused_by_the_table(
        CZ_AGENT_GUARD, lambda: restrict(strain, RestrictionKind.DUAL_USE, dual_use)
    )
    assert table == asked_by_python(strain, dual_use) == asked


@pytest.mark.rule("R-KIND-11")
@pytest.mark.parametrize("active", [True, False], ids=["active", "ended"])
@pytest.mark.parametrize("ending", DECREE)
@pytest.mark.parametrize("also", [*DECREE, None])
def test_the_table_holds_the_decrees_restriction_exactly_when_the_service_does(
    *,
    also: RestrictionKind | None,
    ending: RestrictionKind,
    active: bool,
    make_strain: MakeStrain,
    curator: User,
    manager: User,
) -> None:
    """A strain with both restrictions of the decree and a dual-use entry the decree lists as
    `also`: which of the two may end."""
    strain = make_strain()
    rows = {k: restrict(strain, k, sample_entry((ListCode.CZ_474_2002, k))) for k in DECREE}
    dual_use = next(
        e
        for e in dual_use_entries()
        if ((found := also_a_cz_agent(e)) and found.restriction_kind) == also
    )
    restrict(strain, RestrictionKind.DUAL_USE, dual_use, active=active)
    try:
        _check_end_allowed(rows[ending])
        service = False
    except RestrictionHeldByDualUse:
        service = True
    table = refused_by_the_table(
        CZ_AGENT_GUARD, lambda: raw_end(rows[ending], curator, manager, "Delisted.")
    )
    assert table == service == (active and ending == also)
