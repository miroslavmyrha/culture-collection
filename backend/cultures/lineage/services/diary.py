"""The GMO operating diary (#183): decree 209/2004 Sb., § 8 odst. 3 to 8, act 78/2004 Sb., § 19
b), ADR 0009 amendment of 2026-12-05.

One diary per GMO authorisation (#182), so per workplace, opened by its first entry or by staff.
A movement of a GMO strain's vials writes its entry in the diary of every authorisation that
names the strain's GMO at the vials' workplace (the same transaction as the movement's register
lines, #171); people write inspections, incidents, deviations and primary data. A register keeper
of the lab signs every entry with a fresh second factor (Mirek's decision of 2026-12-05: like the
SÚJB register). A mistake is corrected by a new entry naming it, with the reason and who decided.
The diary closes once with the final report the expert adviser assessed positively, and is kept
five years from that day.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from django.db.models import Max
from django.utils import timezone

from cultures.audit.context import audited_atomic
from cultures.audit.events import Change, record_event
from cultures.audit.registry import (
    GMO_DIARY_CLOSED,
    GMO_DIARY_DESCRIBED,
    GMO_DIARY_ENTRY_SIGNED,
    GMO_DIARY_ENTRY_WRITTEN,
    GMO_DIARY_OPENED,
)
from cultures.biosafety.models import GmoAuthorisation, GmoOrganism, RestrictionKind
from cultures.biosafety.policy import gmo_covers, permit_today
from cultures.core.exceptions import Conflict, Forbidden, NotFound, RuleViolation
from cultures.labs.access import Access
from cultures.labs.locks import lock_lab
from cultures.labs.models import Membership, TrainingKind, Workplace
from cultures.labs.permissions import Perm
from cultures.labs.selectors import is_trained
from cultures.strains.models import Strain, StrainRestriction
from cultures.users.models import User
from cultures.users.names import NameMissing as BaseNameMissing
from cultures.users.names import full_name, has_name, signing_name
from cultures.users.signin import fresh_at

from ..models import (
    GMO_DIARY_KEEP_YEARS,
    MANUAL_DIARY_KINDS,
    GmoDiary,
    GmoDiaryEntry,
    GmoDiaryEntryKind,
    Vial,
)
from ..selectors import is_keeper
from .register import IN_STOCK, StaleSecondFactor, resolve_workplace

DIARY = "gmo_diary"
ENTRY = "gmo_diary_entry"
TEXT_MAX = 4000
REPORT_MAX = 100  # the final report reference column


class NotADiaryWriter(Forbidden):
    default_code = "not_a_diary_writer"
    default_detail = (
        "Only a member who handles the lab's vials, or a register keeper, writes in its GMO diary."
    )


class NotADiaryKeeper(Forbidden):
    default_code = "not_a_register_keeper"
    default_detail = "Only a register keeper of the lab signs, describes or closes its GMO diary."


class DiaryClosed(Conflict):
    default_code = "gmo_diary_closed"
    default_detail = "This GMO diary is closed with its final report: it takes no new entry."


class EntrySigned(RuleViolation):
    default_code = "gmo_diary_entry_signed"
    default_detail = "This entry is signed already."


class InvalidDiaryEntry(RuleViolation):
    default_code = "invalid"


class NameMissing(BaseNameMissing):
    default_detail = (
        "Your first and last name are not recorded: the GMO diary keeps the name of who moves,"
        " writes and signs, so an administrator records them before you move a GMO or write in"
        " its diary."
    )


class GmoTrainingRequired(RuleViolation):
    """Act 78/2004 Sb., § 19 g): "zajistit školení zaměstnanců před zahájením nakládání s
    geneticky modifikovanými organismy a jejich proškolování ..., nejméně však jedenkrát za rok"
    (#354, Mirek's decision of 2026-12-08: gated like the VRAT security training of #330)."""

    default_code = "gmo_training_required"
    default_detail = (
        "You hold no GMO training of the lab from the last year: the lab records it before you"
        " move a GMO or write in its diary (act 78/2004 Sb., § 19 g))."
    )


def _require_gmo_training(user: User, lab_id: int) -> None:
    """Who moves a lab's GMO or writes its diary holds a GMO training of the lab that counts on
    the Czech day (labs.selectors.training_valid_until, a calendar year as #330)."""
    if not is_trained(user=user, lab_id=lab_id, day=permit_today(), kind=TrainingKind.GMO):
        raise GmoTrainingRequired


# --- names kept on the record (Mirek's decision of 2026-12-05) --------------------------------


def _full_name(user: User) -> str:
    return full_name(user)


def _signing_name(user: User, attr: str | None = None) -> str:
    """The first and last name of who signs, writes by hand, decides or closes (decree 209/2004
    Sb., § 8 odst. 3 f), 6: "jméno a podpis"), kept on the record as they are now: erasing the
    person later clears the user's names, never the diary's. Refused when either is missing."""
    if not has_name(user) and attr is None:
        raise NameMissing
    return signing_name(user, attr)


@dataclass(frozen=True)
class ManualEntry:
    """What a person writes (decree 209/2004 Sb., § 8 odst. 3 b) to e))."""

    kind: str
    text: str
    result: str = ""
    reason: str = ""
    occurred_on: date | None = None


def keep_until(closed_on: date) -> date:
    """Five years from the close, at least (act 78/2004 Sb., § 19 b): "nejméně 5 let"): a close
    on 29 February keeps to 1 March."""
    try:
        return closed_on.replace(year=closed_on.year + GMO_DIARY_KEEP_YEARS)
    except ValueError:
        return closed_on.replace(year=closed_on.year + GMO_DIARY_KEEP_YEARS, day=28) + timedelta(
            days=1
        )


# --- opening, reading who may ---------------------------------------------------------------


def may_write(access: Access, lab_id: int) -> bool:
    """Members who handle the lab's vials (technicians and up) and its register keepers."""
    return access.can(Perm.HANDLE_VIALS, lab_id) or is_keeper(lab_id, access.user.pk)


def _require_writer(access: Access, lab_id: int) -> None:
    if not may_write(access, lab_id):
        raise NotADiaryWriter


def _require_keeper(access: Access, lab_id: int) -> None:
    if not is_keeper(lab_id, access.user.pk):
        raise NotADiaryKeeper


def _diary_for(
    access: Access, authorisation: GmoAuthorisation, strain: Strain | None = None
) -> GmoDiary:
    """The authorisation's diary, opened now when it has none. The caller holds the lab lock."""
    found = GmoDiary.objects.filter(authorisation=authorisation).first()
    if found is not None:
        return found
    diary = GmoDiary.objects.create(lab_id=authorisation.lab_id, authorisation=authorisation)
    record_event(
        GMO_DIARY_OPENED,
        Change(
            DIARY,
            diary.public_id,
            {"authorisation": [None, str(authorisation.public_id)]},
            lab_id=diary.lab_id,
            strain_id=strain.public_id if strain is not None else None,
        ),
    )
    return diary


def gmo_diary_open(*, access: Access, authorisation: GmoAuthorisation) -> GmoDiary:
    """Staff open the diary of an authorisation before its first movement."""
    with audited_atomic():
        lock_lab(authorisation.lab_id)
        _require_writer(access, authorisation.lab_id)
        return _diary_for(access, authorisation)


def _locked_diary(diary: GmoDiary) -> GmoDiary:
    locked = GmoDiary.objects.select_for_update(of=("self",)).filter(pk=diary.pk).first()
    if locked is None:
        raise NotFound
    if locked.closed_on is not None:
        raise DiaryClosed
    return locked


def _insert(
    access: Access,
    diary: GmoDiary,
    *,
    kind: str,
    text: str,
    result: str = "",
    reason: str = "",
    occurred_on: date | None = None,
    strain: Strain | None = None,
    gmo_id: int | None = None,
    vials: int | None = None,
    received: bool | None = None,
    corrects: GmoDiaryEntry | None = None,
    decided_by: User | None = None,
) -> GmoDiaryEntry:
    _require_gmo_training(access.user, diary.lab_id)
    last = diary.entries.aggregate(m=Max("number"))["m"]
    entry = GmoDiaryEntry.objects.create(
        lab_id=diary.lab_id,
        diary=diary,
        number=(last or 0) + 1,
        kind=kind,
        entered_on=permit_today(),
        text=text,
        result=result,
        reason=reason,
        occurred_on=occurred_on,
        strain=strain,
        gmo_id=gmo_id,
        vials=vials,
        received=received,
        corrects=corrects,
        decided_by=decided_by,
        decided_by_name=_signing_name(decided_by, "decided_by") if decided_by else "",
        written_by=access.user,
        written_by_name=_signing_name(access.user),
    )
    record_event(
        GMO_DIARY_ENTRY_WRITTEN,
        Change(
            ENTRY,
            entry.public_id,
            {
                "diary": [None, str(diary.public_id)],
                "number": [None, entry.number],
                "kind": [None, kind],
                "text": [None, text],
                "result": [None, result],
                "reason": [None, reason],
                "occurred_on": [None, occurred_on.isoformat() if occurred_on else None],
                "vials": [None, vials],
                "received": [None, received],
                "corrects": [None, str(corrects.public_id) if corrects else None],
                "decided_by": [None, str(decided_by.public_id) if decided_by else None],
            },
            lab_id=diary.lab_id,
            strain_id=strain.public_id if strain is not None else None,
        ),
    )
    return entry


# --- what a movement writes -----------------------------------------------------------------


def _gmo_restrictions(strain: Strain) -> list[StrainRestriction]:
    return list(
        StrainRestriction.objects.filter(
            strain=strain, kind=RestrictionKind.GMO, ended_at__isnull=True, gmo__isnull=False
        ).order_by("pk")
    )


def _authorisations(
    lab_id: int, restriction: StrainRestriction, workplace_id: int | None, day: date
) -> list[GmoAuthorisation]:
    """The authorisations that name the GMO of the restriction at the workplace (any of the lab
    when the vials count in none), covering it today; when none covers it any more (a shipment
    or a destruction of material no authorisation covers, which R-GMO-07 lets go), the latest
    that ever named it there."""
    organisms = list(
        GmoOrganism.objects.filter(authorisation__lab_id=lab_id, gmo_id=restriction.gmo_id)
        .filter(**({} if workplace_id is None else {"authorisation__workplace_id": workplace_id}))
        .select_related("authorisation")
        .prefetch_related("authorisation__renewals")
        .order_by("authorisation_id", "pk")
    )
    covering = [o for o in organisms if gmo_covers(o, restriction.gmo_category, day)]
    chosen = covering or organisms[-1:]
    seen: dict[int, GmoAuthorisation] = {}
    for organism in chosen:
        seen.setdefault(organism.authorisation_id, organism.authorisation)
    return list(seen.values())


@dataclass(frozen=True)
class _Moved:
    """What a movement's entry says: its text, the vials and their direction."""

    text: str
    vials: int
    received: bool


def _write_moved(
    access: Access,
    strain: Strain,
    restrictions: Sequence[StrainRestriction],
    where: int | None,
    moved: _Moved,
) -> list[GmoDiaryEntry]:
    """One entry per GMO of the strain and per authorisation that names it at the workplace
    `where` (any of the lab when None), in its open diary."""
    day = permit_today()
    entries = []
    for restriction in restrictions:
        for authorisation in _authorisations(strain.lab_id, restriction, where, day):
            diary = _diary_for(access, authorisation, strain)
            if diary.closed_on is not None:
                continue
            entries.append(
                _insert(
                    access,
                    diary,
                    kind=GmoDiaryEntryKind.MOVEMENT,
                    text=moved.text,
                    strain=strain,
                    gmo_id=restriction.gmo_id,
                    vials=moved.vials,
                    received=moved.received,
                )
            )
    return entries


def diary_movement_locked(
    *,
    access: Access,
    strain: Strain,
    vials: Sequence[Vial],
    received: bool,
    text: str,
    restrictions: Sequence[StrainRestriction] | None = None,
) -> list[GmoDiaryEntry]:
    """The entries of one movement of a GMO strain's vials, after their status changed: per GMO
    of the strain and per authorisation that names it where the vials count, one entry with
    their count. The caller holds the lab lock. A strain with no GMO restriction writes nothing;
    a GMO no authorisation ever named writes nothing (Home shows it, R-GMO-07)."""
    found = restrictions if restrictions is not None else _gmo_restrictions(strain)
    gmos = [r for r in found if r.gmo_id]
    if not gmos or not vials:
        return []
    workplace = resolve_workplace(vials[0])
    where = workplace.pk if workplace is not None else None
    return _write_moved(access, strain, gmos, where, _Moved(text, len(vials), received))


Move = tuple[Strain, Workplace, Workplace, int]


def _moves(
    vials: Sequence[Vial], before: dict[int, Workplace | None]
) -> dict[tuple[int, int, int], Move]:
    """The held vials that now count in another workplace, counted by strain, old and new."""
    groups: dict[tuple[int, int, int], Move] = {}
    for vial in vials:
        old = before.get(vial.pk)
        new = resolve_workplace(vial) if old is not None else None
        if old is None or new is None or old.pk == new.pk or vial.status not in IN_STOCK:
            continue
        key = (vial.batch.strain_id, old.pk, new.pk)
        strain, *_, count = groups.get(key, (vial.batch.strain, old, new, 0))
        groups[key] = (strain, old, new, count + 1)
    return groups


def diary_transfer_locked(
    *,
    access: Access,
    vials: Sequence[Vial],
    before: dict[int, Workplace | None],
    restrictions: Sequence[StrainRestriction],
) -> list[GmoDiaryEntry]:
    """After a move: a GMO strain's held vials that now count in another workplace, so another
    contained space, leave the old authorisation's diary ("moved to") and enter the new one's
    ("moved from"), in the caller's transaction (Mirek's decision of 2026-12-06, like the SÚJB
    register's transfer lines). A vial that counted nowhere before or counts nowhere now moves
    in no diary."""
    gmos = [r for r in restrictions if r.gmo_id]
    groups = _moves(vials, before)
    entries: list[GmoDiaryEntry] = []
    for strain, old, new, count in groups.values():
        mine = [r for r in gmos if r.strain_id == strain.pk]
        entries += _write_moved(
            access, strain, mine, old.pk, _Moved(f"Moved to workplace {new.name}", count, False)
        )
        entries += _write_moved(
            access, strain, mine, new.pk, _Moved(f"Moved from workplace {old.name}", count, True)
        )
    return entries


def diary_accession_locked(*, access: Access, strain: Strain) -> list[GmoDiaryEntry]:
    """A GMO strain accessioned: an entry in the diary of every authorisation that names its GMO
    (any workplace of the lab: the strain has no place yet), no vials yet. The caller holds the
    lab lock."""
    moved = _Moved(f"Accessioned as {strain.accession_number}", 0, True)
    return _write_moved(access, strain, _gmo_restrictions(strain), None, moved)


# --- what people write ------------------------------------------------------------------------


def _clean(value: str, attr: str, required: str | None = None) -> str:
    value = value.strip()
    if required is not None and not value:
        raise InvalidDiaryEntry(required, attr=attr)
    if len(value) > TEXT_MAX:
        raise InvalidDiaryEntry(f"Use at most {TEXT_MAX} characters.", attr=attr)
    return value


def _check_result(entry: ManualEntry) -> str:
    inspection = entry.kind == GmoDiaryEntryKind.INSPECTION
    result = _clean(entry.result, "result", "Give the inspection's result." if inspection else None)
    if result and not inspection:
        raise InvalidDiaryEntry("Only an inspection has a result.", attr="result")
    return result


def _check_deviation(entry: ManualEntry) -> str:
    """A deviation's reason and day (§ 8 odst. 5), and no reason or day on another kind."""
    deviation = entry.kind == GmoDiaryEntryKind.DEVIATION
    reason = _clean(entry.reason, "reason", "Say why the handling deviated." if deviation else None)
    if reason and not deviation:
        raise InvalidDiaryEntry("Only a deviation has a reason.", attr="reason")
    if deviation and entry.occurred_on is None:
        raise InvalidDiaryEntry(
            "Give the day the deviation was decided or happened.", attr="occurred_on"
        )
    if not deviation and entry.occurred_on is not None:
        raise InvalidDiaryEntry("Only a deviation has a day of its own.", attr="occurred_on")
    if entry.occurred_on is not None and entry.occurred_on > permit_today():
        raise InvalidDiaryEntry("The day is not in the future.", attr="occurred_on")
    return reason


def _check_manual(entry: ManualEntry) -> ManualEntry:
    if entry.kind not in MANUAL_DIARY_KINDS:
        raise InvalidDiaryEntry(
            "Choose an inspection, an incident, a deviation or primary data.", attr="kind"
        )
    text = _clean(entry.text, "text", "Say what happened.")
    result = _check_result(entry)
    reason = _check_deviation(entry)
    return ManualEntry(entry.kind, text, result, reason, entry.occurred_on)


def gmo_diary_entry_write(*, access: Access, diary: GmoDiary, entry: ManualEntry) -> GmoDiaryEntry:
    """A member writes an inspection, an incident, a deviation or primary data (decree 209/2004
    Sb., § 8 odst. 3 b) to e), odst. 5)."""
    checked = _check_manual(entry)
    with audited_atomic():
        lock_lab(diary.lab_id)
        _require_writer(access, diary.lab_id)
        locked = _locked_diary(diary)
        return _insert(
            access,
            locked,
            kind=checked.kind,
            text=checked.text,
            result=checked.result,
            reason=checked.reason,
            occurred_on=checked.occurred_on,
        )


def _decider(lab_id: int, decided_by: User | None) -> User:
    if (
        decided_by is None
        or not decided_by.is_active
        or not Membership.objects.filter(lab_id=lab_id, user=decided_by).exists()
    ):
        raise InvalidDiaryEntry(
            "Name the member of the lab who decided the correction.", attr="decided_by"
        )
    return decided_by


def gmo_diary_entry_correct(
    *, access: Access, entry: GmoDiaryEntry, text: str, reason: str, decided_by: User | None
) -> GmoDiaryEntry:
    """A correction is a new entry naming the corrected one, which stays readable, with the
    reason and who decided it; who made it is its writer (decree 209/2004 Sb., § 8 odst. 6)."""
    text = _clean(text, "text", "Say what the entry should have said.")
    reason = _clean(reason, "reason", "Say why the entry is corrected.")
    with audited_atomic():
        lock_lab(entry.lab_id)
        _require_writer(access, entry.lab_id)
        decider = _decider(entry.lab_id, decided_by)
        corrected = GmoDiaryEntry.objects.filter(pk=entry.pk).select_related("diary").first()
        if corrected is None:
            raise NotFound
        locked = _locked_diary(corrected.diary)
        return _insert(
            access,
            locked,
            kind=GmoDiaryEntryKind.CORRECTION,
            text=text,
            reason=reason,
            corrects=corrected,
            decided_by=decider,
        )


# --- what a register keeper does --------------------------------------------------------------


def gmo_diary_entry_sign(
    *, access: Access, entry: GmoDiaryEntry, factor_at: object
) -> GmoDiaryEntry:
    """A register keeper signs an entry, in any order (decree 209/2004 Sb., § 8 odst. 3 f):
    "jméno a podpis osoby"). A signature takes a second factor within the step-up window:
    `factor_at` is the session's VERIFIED_AT, checked here (as the register since #353)."""
    if not fresh_at(factor_at):
        raise StaleSecondFactor
    with audited_atomic():
        lock_lab(entry.lab_id)
        _require_keeper(access, entry.lab_id)
        locked = GmoDiaryEntry.objects.select_for_update(of=("self",)).filter(pk=entry.pk).first()
        if locked is None:
            raise NotFound
        if locked.signed_by_id is not None:
            raise EntrySigned
        name = _signing_name(access.user)
        locked.signed_by, locked.signed_at, locked.signed_by_name = (
            access.user,
            timezone.now(),
            name,
        )
        locked.save(update_fields=["signed_by", "signed_at", "signed_by_name", "updated_at"])
        record_event(
            GMO_DIARY_ENTRY_SIGNED,
            Change(
                ENTRY,
                locked.public_id,
                {"signed_by": [None, str(access.user.public_id)]},
                lab_id=locked.lab_id,
            ),
        )
    return locked


def gmo_diary_describe(
    *, access: Access, diary: GmoDiary, description: str, factor_at: object
) -> GmoDiary:
    """A keeper describes the handling once, as the notification or permit states it (decree
    209/2004 Sb., § 8 odst. 3 a)); a later change is a deviation entry (§ 8 odst. 5)."""
    description = _clean(description, "description", "Describe the handling.")
    if not fresh_at(factor_at):
        raise StaleSecondFactor
    with audited_atomic():
        lock_lab(diary.lab_id)
        _require_keeper(access, diary.lab_id)
        locked = _locked_diary(diary)
        if locked.description:
            raise InvalidDiaryEntry(
                "The handling is described already: a change is a deviation entry.",
                attr="description",
            )
        locked.description, locked.described_by = description, access.user
        locked.described_by_name = _signing_name(access.user)
        locked.save(
            update_fields=["description", "described_by", "described_by_name", "updated_at"]
        )
        record_event(
            GMO_DIARY_DESCRIBED,
            Change(
                DIARY, locked.public_id, {"description": [None, description]}, lab_id=locked.lab_id
            ),
        )
    return locked


def gmo_diary_close(
    *,
    access: Access,
    diary: GmoDiary,
    closed_on: date,
    final_report: str,
    assessment: str,
    factor_at: object,
) -> GmoDiary:
    """A keeper closes the diary with the final report the expert adviser assessed positively
    (decree 209/2004 Sb., § 8 odst. 8), every entry signed; it is kept five years from that day
    (act 78/2004 Sb., § 19 b))."""
    final_report = _clean(final_report, "final_report", "Give the final report's reference.")
    if len(final_report) > REPORT_MAX:
        raise InvalidDiaryEntry(f"Use at most {REPORT_MAX} characters.", attr="final_report")
    assessment = _clean(assessment, "assessment", "Give the expert adviser's assessment.")
    if closed_on > permit_today():
        raise InvalidDiaryEntry("The day is not in the future.", attr="closed_on")
    if not fresh_at(factor_at):
        raise StaleSecondFactor
    with audited_atomic():
        lock_lab(diary.lab_id)
        _require_keeper(access, diary.lab_id)
        locked = _locked_diary(diary)
        if locked.entries.filter(signed_by__isnull=True).exists():
            raise InvalidDiaryEntry("Sign every entry before the diary closes.", attr="closed_on")
        kept = keep_until(closed_on)
        locked.closed_on, locked.final_report, locked.assessment = (
            closed_on,
            final_report,
            assessment,
        )
        locked.closed_by, locked.keep_until = access.user, kept
        locked.closed_by_name = _signing_name(access.user)
        locked.save(
            update_fields=[
                "closed_on",
                "final_report",
                "assessment",
                "closed_by",
                "closed_by_name",
                "keep_until",
                "updated_at",
            ]
        )
        record_event(
            GMO_DIARY_CLOSED,
            Change(
                DIARY,
                locked.public_id,
                {
                    "closed_on": [None, closed_on.isoformat()],
                    "final_report": [None, final_report],
                    "assessment": [None, assessment],
                    "keep_until": [None, kept.isoformat()],
                },
                lab_id=locked.lab_id,
            ),
        )
    return locked
