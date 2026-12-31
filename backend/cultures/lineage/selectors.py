"""Reads of passages, batches, their checks and vials. Every one takes the access object, so the
lab scope is in the signature.

A vial row carries `regulated` (its strain has an active restriction) and its open placement.
The serializers leave the location out of every regulated row: the list is the same for every
reader, a holder of the location grant included (ADR 0009, amendment of 2026-10-19).
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import (
    Case,
    Count,
    DecimalField,
    Exists,
    F,
    OuterRef,
    Prefetch,
    Q,
    QuerySet,
    Subquery,
    Sum,
    When,
)
from django.db.models.functions import Coalesce

from cultures.audit.models import AuditEvent
from cultures.audit.registry import VIAL_LOCATION_REVEALED
from cultures.biosafety.models import COUNTED_UNITS, AuthorisationKind, LabAuthorisation
from cultures.biosafety.policy import PERMIT_TIME_ZONE, valid_on
from cultures.labs.access import Access
from cultures.labs.models import Lab, Membership, RegisterKeeper
from cultures.labs.permissions import Perm
from cultures.storage.models import StorageUnit, UnitKind
from cultures.strains.models import Strain, StrainRestriction
from cultures.strains.selectors import is_regulated

from .distributable import distributable
from .models import (
    ESCAPE_NOTIFIED_KINDS,
    LOSS_REPORTED_KINDS,
    Batch,
    BatchCheck,
    CheckKind,
    CheckStatus,
    DestructionRecord,
    DestructionVial,
    GmoDiary,
    GmoDiaryEntry,
    Passage,
    RegisterBook,
    RegisterBookKeeper,
    RegisterLine,
    RegisterLineKind,
    RegisterSheet,
    StatutoryRepresentative,
    Vial,
    VialEscapeNotice,
    VialLossReport,
    VialPlacement,
    VialStatus,
)


def passage_list(*, access: Access, lab: Lab) -> QuerySet[Passage]:
    """The passages of one lab the user may view, with their sources' public ids, oldest first."""
    return (
        Passage.objects.for_access(access, Perm.VIEW_STRAINS)
        .filter(lab=lab)
        .select_related(
            "strain",
            "growth_medium",
            "source_deposit",
            "source_passage",
            "source_vial__batch__passage",
        )
        .order_by("strain_id", "number", "created_at", "pk")
    )


def latest_result(kind: CheckKind) -> Subquery:
    """The result of the batch's latest valid check of the kind, or null (one index scan). The
    batch list shows it, and Home (#69) tells a batch to check from one to release by it."""
    return Subquery(
        BatchCheck.objects.filter(batch=OuterRef("pk"), kind=kind, status=CheckStatus.VALID)
        .order_by("-checked_on", "-pk")
        .values("result")[:1]
    )


def batch_list(*, access: Access, lab: Lab) -> QuerySet[Batch]:
    """The batches of one lab the user may view, with their passage, how many vials are still
    available and how many of them may be distributed, and the result of the latest valid check
    of each kind (`latest_identity`, `latest_purity`, `latest_viability`), by strain and
    number."""
    return (
        Batch.objects.for_access(access, Perm.VIEW_STRAINS)
        .filter(lab=lab)
        .select_related("strain", "passage")
        .annotate(vials_available=Count("vials", filter=Q(vials__status=VialStatus.AVAILABLE)))
        .annotate(
            vials_distributable=Case(When(distributable(), then=F("vials_available")), default=0),
            **{f"latest_{kind}": latest_result(kind) for kind in CheckKind},
        )
        .order_by("strain_id", "number", "pk")
    )


def check_list(*, access: Access, lab: Lab) -> QuerySet[BatchCheck]:
    """The checks of one lab the user may view, entered in error included, newest first: by the
    day checked, then the order recorded."""
    return (
        BatchCheck.objects.for_access(access, Perm.VIEW_STRAINS)
        .filter(lab=lab)
        .select_related("batch__strain", "performed_by", "vial", "supersedes")
        .order_by("-checked_on", "-pk")
    )


def vials_for_distribution(*, access: Access, lab: Lab, perm: Perm) -> QuerySet[Vial]:
    """The vials that may be reserved and sent (#18 relies on it): available, of a released
    distribution batch of a strain that supplies. Never a seed vial, never one of a batch
    pending its checks, on hold or exhausted. `perm` is what the caller may do with them."""
    return (
        Vial.objects.for_access(access, perm)
        .filter(lab=lab, status=VialStatus.AVAILABLE)
        .filter(distributable("batch__"))
        .select_related("batch__strain")
        .order_by("batch__strain_id", "batch__number", "seq", "pk")
    )


# A vial's label as printed: "<accession number> / <batch> / <seq>" ("MYC 42 / 1 / 3"). The
# spaces around the slashes may be missing, as a person types it.
LABEL = re.compile(r"(?P<accession>\S.*?)\s*/\s*(?P<batch>\d{1,9})\s*/\s*(?P<seq>\d{1,9})")


def code_match(text: str) -> Q:
    """What a person types or a scanner sends (#15, #76): the vial's barcode exactly, or its
    label, the accession number without regard to case. Spaces are folded first."""
    text = " ".join(text.split())
    match = Q(barcode=text)
    label = LABEL.fullmatch(text)
    if label is not None:
        match |= Q(
            batch__strain__accession_number__iexact=label["accession"],
            batch__number=int(label["batch"]),
            seq=int(label["seq"]),
        )
    return match


def vials_by_code(vials: QuerySet[Vial], text: str) -> QuerySet[Vial]:
    """Applied to a scoped queryset only: the box scan and the top bar's search share it."""
    return vials.filter(code_match(text))


def _regulated() -> Exists:
    return is_regulated("batch__strain_id")


def _listed_at_loss(kinds: tuple[str, ...] = LOSS_REPORTED_KINDS) -> Exists:
    """A restriction of `kinds` (cz_vrat or cz_rat by default) of the vial's strain was in force
    when the vial took its current status (status_changed_at): created at or before that
    moment, not ended by then."""
    at = OuterRef("status_changed_at")
    return Exists(
        StrainRestriction.objects.filter(
            strain_id=OuterRef("batch__strain_id"),
            kind__in=kinds,
            created_at__lte=at,
        ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=at))
    )


def reportable_loss() -> Q:
    """Vials in a loss the police must be told of (#159, act 281/2002 Sb., § 5(5)): lost while
    their strain was a VRAT or RAT. The one definition the report service, the vial list and
    Home read; the loss report's trigger (migration 0012) holds the same in SQL. A found vial is
    no longer lost, so its loss leaves this set, reported or not."""
    return Q(status=VialStatus.LOST) & Q(_listed_at_loss())


def loss_reports_of_this_loss() -> QuerySet[VialLossReport]:
    """The report of the loss the outer vial is in: one at most (one per vial and loss)."""
    return VialLossReport.objects.filter(vial=OuterRef("pk"), lost_at=OuterRef("status_changed_at"))


def escape_due(authority: str) -> Q:
    """Vials in a loss `authority` must be told of as an escape (#184): lost while their strain
    was a VRAT or RAT (SÚJB) or a quarantine pest (ÚKZÚZ). Every such loss is an escape, Mirek's
    decision of 2026-12-06 (RAT since #397). The service, the vial list and Home read this one
    definition."""
    kinds = tuple(k for k, who in ESCAPE_NOTIFIED_KINDS.items() if who == authority)
    return Q(status=VialStatus.LOST) & Q(_listed_at_loss(kinds))


def escape_notices_of_this_loss(authority: str) -> QuerySet[VialEscapeNotice]:
    """The notice to `authority` of the loss the outer vial is in: one at most."""
    return VialEscapeNotice.objects.filter(
        vial=OuterRef("pk"), lost_at=OuterRef("status_changed_at"), authority=authority
    )


def _escape_annotations() -> dict[str, Any]:
    """For each authority (#184): `escape_<authority>_due`, and the notice's day and reference
    once recorded (`escape_<authority>_on`, `escape_<authority>_reference`, else None)."""
    found: dict[str, Any] = {}
    for authority in sorted(set(ESCAPE_NOTIFIED_KINDS.values())):
        notice = escape_notices_of_this_loss(authority)
        found[f"escape_{authority}_due"] = Case(
            When(escape_due(authority), then=True), default=False
        )
        found[f"escape_{authority}_on"] = Subquery(notice.values("notified_on")[:1])
        found[f"escape_{authority}_reference"] = Subquery(notice.values("reference")[:1])
    return found


def vial_list(*, access: Access, lab: Lab) -> QuerySet[Vial]:
    """The vials of one lab the user may view, by strain, batch and number, each with
    `regulated`, its open placement (`open_placements`, at most one) and, for a vial in a loss
    the police must be told of, `loss_reportable` with the report's day and reference once
    recorded (`loss_reported_on`, `loss_reference`, else None)."""
    report = loss_reports_of_this_loss()
    return (
        Vial.objects.for_access(access, Perm.VIEW_STRAINS)
        .filter(lab=lab)
        .select_related("batch__strain")
        .annotate(
            regulated=_regulated(),
            loss_reportable=Case(When(reportable_loss(), then=True), default=False),
            loss_reported_on=Subquery(report.values("reported_on")[:1]),
            loss_reference=Subquery(report.values("reference")[:1]),
            **_escape_annotations(),
        )
        .prefetch_related(
            Prefetch(
                "placements",
                queryset=VialPlacement.objects.filter(removed_at__isnull=True).select_related(
                    "box"
                ),
                to_attr="open_placements",
            )
        )
        .order_by("batch__strain_id", "batch__number", "seq", "pk")
    )


def box_list(*, access: Access, lab: Lab) -> QuerySet[StorageUnit]:
    """The boxes of one lab the user may view, retired ones included, in tree order."""
    return (
        StorageUnit.objects.for_access(access, Perm.VIEW_STORAGE)
        .filter(lab=lab, kind=UnitKind.BOX)
        .order_by("path")
    )


@dataclass(frozen=True)
class BoxPosition:
    """One taken position of a box: the vial in it, or `masked` and no vial (ADR 0009)."""

    row: int
    col: int
    masked: bool
    vial: Vial | None


def box_positions(*, access: Access, box: StorageUnit) -> list[BoxPosition]:
    """The taken positions of one box, by row and column, in one query for the whole grid. The
    vial of a regulated strain is left out here, so no caller can show it: a reader learns that
    the position is taken, never by what (ADR 0009, #233)."""
    placements = (
        VialPlacement.objects.for_access(access, Perm.VIEW_STRAINS)
        .filter(box=box, removed_at__isnull=True)
        .select_related("vial__batch__strain__taxon")
        .annotate(regulated=is_regulated("vial__batch__strain_id"))
        .order_by("row", "col", "pk")
    )
    return [_position(p) for p in placements]


def _position(placement: VialPlacement) -> BoxPosition:
    masked = bool(vars(placement)["regulated"])
    return BoxPosition(placement.row, placement.col, masked, None if masked else placement.vial)


def box_paths(boxes: Iterable[StorageUnit]) -> dict[int, list[str]]:
    """The names from the root down to each box, in one query for all of them."""
    paths = {box.pk: list(box.path) for box in boxes}
    ids = {pk for path in paths.values() for pk in path}
    names = dict(StorageUnit.objects.filter(pk__in=ids).values_list("pk", "name"))
    return {box: [names[pk] for pk in path] for box, path in paths.items()}


def open_placement(vial: Vial) -> VialPlacement | None:
    """The vial's open placement from the prefetch of vial_list (at most one), or None."""
    found: list[VialPlacement] = vars(vial)["open_placements"]
    return found[0] if found else None


def walk_order(vials: Iterable[Vial]) -> list[Vial]:
    """Rows of vial_list in the order one walk through the storage picks them up (#143).

    First the vials whose place a reader sees, by the path of their box, each level as the
    storage tree lists what a unit holds (by slot, units without one last, then name:
    storage.selectors.unit_children), then by row and column. Then the vials of a regulated
    strain that are in a box, in the order they came: their place is masked (ADR 0009), and a
    spot among the others would tell where they are. Then the vials in no box. One query for
    the units on the paths, none when no place is shown."""
    shown: list[tuple[Vial, VialPlacement]] = []
    masked: list[Vial] = []
    elsewhere: list[Vial] = []
    for vial in vials:
        placement = open_placement(vial)
        if placement is None:
            elsewhere.append(vial)
        elif vars(vial)["regulated"]:
            masked.append(vial)
        else:
            shown.append((vial, placement))
    ids = {pk for _, placement in shown for pk in placement.box.path}
    units = (
        {
            pk: (slot is None, slot or 0, name, pk)
            for pk, slot, name in StorageUnit.objects.filter(pk__in=ids).values_list(
                "pk", "slot", "name"
            )
        }
        if ids
        else {}
    )

    def walk(row: tuple[Vial, VialPlacement]) -> tuple[list[tuple[bool, int, str, int]], int, int]:
        placement = row[1]
        return ([units[pk] for pk in placement.box.path], placement.row, placement.col)

    return [vial for vial, _ in sorted(shown, key=walk)] + masked + elsewhere


def boxes_to_fill(access: Access) -> QuerySet[StorageUnit]:
    """The boxes a vial may be put into: any lab where the user handles vials. The service
    keeps the vial's own lab and asks may_store."""
    return StorageUnit.objects.for_access(access, Perm.HANDLE_VIALS).filter(kind=UnitKind.BOX)


def passages_to_preserve(access: Access) -> QuerySet[Passage]:
    return Passage.objects.for_access(access, Perm.HANDLE_VIALS)


def batches_to_check(access: Access) -> QuerySet[Batch]:
    """Batches of any lab where the user handles vials: the view keeps the URL's lab."""
    return Batch.objects.for_access(access, Perm.HANDLE_VIALS)


def vials_to_check(access: Access) -> QuerySet[Vial]:
    """Vials of any lab where the user handles vials: the service keeps the batch's own."""
    return Vial.objects.for_access(access, Perm.HANDLE_VIALS)


def checks_to_correct(access: Access) -> QuerySet[BatchCheck]:
    return BatchCheck.objects.for_access(access, Perm.HANDLE_VIALS)


def destruction_list(*, access: Access, lab: Lab) -> QuerySet[DestructionRecord]:
    """The destruction records of one lab the user may view (#160), entered in error included,
    newest first, each with its vials (accession, batch and number, never a place)."""
    return (
        DestructionRecord.objects.for_access(access, Perm.VIEW_STRAINS)
        .filter(lab=lab)
        .select_related(
            "strain",
            "witness",
            "authorisation",
            "recorded_by",
            "confirmed_by",
            "entered_in_error_by",
        )
        .prefetch_related(
            Prefetch(
                "vials",
                queryset=DestructionVial.objects.select_related("vial__batch").order_by(
                    "vial__batch__number", "vial__seq"
                ),
            )
        )
        .order_by("-recorded_at", "-pk")
    )


def strains_to_destroy(access: Access) -> QuerySet[Strain]:
    """Strains of any lab where the user handles vials: the view keeps the URL's lab."""
    return Strain.objects.for_access(access, Perm.HANDLE_VIALS)


def witnesses(access: Access) -> QuerySet[Membership]:
    """Memberships of the labs where the user handles vials: the view keeps the URL's lab, the
    service the role (a witness handles vials too)."""
    return Membership.objects.for_access(access, Perm.HANDLE_VIALS).select_related("user")


def _czech_midnight(day: date) -> datetime:
    """The start of a Czech day (Europe/Prague), the day of biosafety.policy.permit_today."""
    return datetime.combine(day, time.min, tzinfo=PERMIT_TIME_ZONE)


def reveal_list(
    *,
    access: Access,
    lab: Lab,
    since: date | None = None,
    until: date | None = None,
    person: UUID | None = None,
) -> QuerySet[AuditEvent]:
    """The reveals of the lab's regulated locations (#83, ADR 0009), newest first: who, which
    vial, when. Only the events of vial_location_revealed, which hold no location; nothing here
    reads a placement or a box. `since` and `until` are Czech days, both included; `person` is a
    user's public id.

    The person comes from the event's actor at read time (ADR 0005): username and names as the
    user row holds them now, so an erased person reads as the tombstone, with `erased_at` set.
    The vial and the strain come from their rows in the same lab by the public ids the event
    holds. One query, whatever the page size."""
    vial = Vial.objects.filter(public_id=OuterRef("subject_id"), lab_id=OuterRef("lab_id"))
    strain = Strain.objects.filter(public_id=OuterRef("strain_id"), lab_id=OuterRef("lab_id"))
    rows = (
        AuditEvent.objects.for_access(access, Perm.VIEW_REVEALS)
        .filter(lab=lab, event_type=VIAL_LOCATION_REVEALED.code)
        .annotate(
            person_id=F("actor__public_id"),
            person_username=F("actor__username"),
            person_first_name=F("actor__first_name"),
            person_last_name=F("actor__last_name"),
            person_erased_at=F("actor__erased_at"),
            vial_seq=Subquery(vial.values("seq")[:1]),
            batch_number=Subquery(vial.values("batch__number")[:1]),
            accession_number=Subquery(strain.values("accession_number")[:1]),
        )
        .order_by("-occurred_at", "-pk")
    )
    if since is not None:
        rows = rows.filter(occurred_at__gte=_czech_midnight(since))
    if until is not None:
        rows = rows.filter(occurred_at__lt=_czech_midnight(until + timedelta(days=1)))
    if person is not None:
        rows = rows.filter(actor__public_id=person)
    return rows


# --- The VRAT and RAT register (#171) ----------------------------------------------------------


def is_keeper(lab_id: int, user_id: int) -> bool:
    """An open designation to keep the lab's register, of an active member of the lab."""
    return (
        RegisterKeeper.objects.filter(
            lab_id=lab_id, user_id=user_id, ended_at__isnull=True, user__is_active=True
        ).exists()
        and Membership.objects.filter(lab_id=lab_id, user_id=user_id).exists()
    )


def is_statutory(lab_id: int, user_id: int) -> bool:
    """An open statutory representative of the lab (#355), an active member of it."""
    return (
        StatutoryRepresentative.objects.filter(
            lab_id=lab_id, user_id=user_id, ended_at__isnull=True, user__is_active=True
        ).exists()
        and Membership.objects.filter(lab_id=lab_id, user_id=user_id).exists()
    )


def may_read_register(access: Access, lab: Lab) -> bool:
    """Curators and managers (vials.view_register), the lab's register keepers and its statutory
    representatives (#355)."""
    return (
        access.can(Perm.VIEW_REGISTER, lab.pk)
        or is_keeper(lab.pk, access.user.pk)
        or is_statutory(lab.pk, access.user.pk)
    )


def register_sheets(*, access: Access, lab: Lab) -> QuerySet[RegisterSheet]:
    """The register's sheets of one lab, per workplace, book and ordinal, each with its last
    number, its stock and how many lines wait for a signature. A counted sheet states the stock
    of its last line. A measured one states its opening with what its lines received and issued,
    none while a line waits for its quantity: past an issue the last line by number is a
    correction signed before it (#521), and its stock is not the sheet's any more."""
    if not may_read_register(access, lab):
        return RegisterSheet.objects.none()
    last = RegisterLine.objects.filter(sheet=OuterRef("pk")).order_by("-number")
    lines = RegisterLine.objects.filter(sheet=OuterRef("pk"))
    moved = Case(
        When(kind=RegisterLineKind.OPENING, then=F("stock")),
        default=Coalesce(F("received"), Decimal(0)) - Coalesce(F("issued"), Decimal(0)),
    )
    return (
        RegisterSheet.objects.filter(lab=lab)
        .select_related("workplace")
        .annotate(
            unsigned=Count("lines", filter=Q(lines__signed_by__isnull=True)),
            last_number=Subquery(last.values("number")[:1]),
            stock=Case(
                When(unit__in=sorted(COUNTED_UNITS), then=Subquery(last.values("stock")[:1])),
                When(Exists(lines.filter(stock__isnull=True)), then=None),
                default=Subquery(lines.values("sheet").annotate(total=Sum(moved)).values("total")),
                output_field=DecimalField(max_digits=14, decimal_places=3),
            ),
            opening_signed=Exists(
                RegisterLine.objects.filter(sheet=OuterRef("pk"), number=1, signed_by__isnull=False)
            ),
        )
        .order_by("workplace__name", "book", "agent_key", "ordinal", "pk")
    )


def vrat_permit_ended(lab_id: int, day: date) -> bool:
    """The lab held a VRAT permit and holds none valid on `day` (#355): its whole register goes to
    SÚJB (act 281/2002 Sb., § 16 odst. 3)."""
    permits = LabAuthorisation.objects.filter(lab_id=lab_id, kind=AuthorisationKind.CZ_VRAT)
    return (
        permits.filter(valid_from__lte=day).exists() and not permits.filter(valid_on(day)).exists()
    )


def register_books(*, access: Access, lab: Lab) -> QuerySet[RegisterBook]:
    """The register books of one lab (#355), per workplace, group and number, with how many
    sheets they hold, how many lines wait for a signature and how many designated persons signed
    their opening page."""
    if not may_read_register(access, lab):
        return RegisterBook.objects.none()
    return (
        RegisterBook.objects.filter(lab=lab)
        .select_related("workplace")
        # One call per relation: mypy joins two querysets of different models to object.
        .prefetch_related(
            Prefetch("keepers", queryset=RegisterBookKeeper.objects.order_by("signed_at", "pk"))
        )
        .prefetch_related(
            Prefetch("sheets", queryset=RegisterSheet.objects.order_by("ordinal", "pk"))
        )
        .annotate(
            sheet_count=Count("sheets", distinct=True),
            signed_keepers=Count("keepers", distinct=True),
            unsigned=Count(
                "sheets__lines", filter=Q(sheets__lines__signed_by__isnull=True), distinct=True
            ),
        )
        .order_by("workplace__name", "book", "number", "pk")
    )


def register_lines(*, access: Access, lab: Lab) -> QuerySet[RegisterLine]:
    """The register's lines of one lab, in sheet and number order, with who wrote and signed
    each and the line a correction corrects."""
    if not may_read_register(access, lab):
        return RegisterLine.objects.none()
    return (
        RegisterLine.objects.filter(lab=lab)
        .select_related("sheet", "written_by", "signed_by", "corrects")
        .order_by("sheet_id", "number")
    )


# --- the GMO operating diary (#183) -------------------------------------------------------------


def may_read_diary(access: Access, lab: Lab) -> bool:
    """Members who handle the lab's vials (technicians and up) and its register keepers."""
    return access.can(Perm.HANDLE_VIALS, lab.pk) or is_keeper(lab.pk, access.user.pk)


def gmo_diaries(*, access: Access, lab: Lab) -> QuerySet[GmoDiary]:
    """The GMO diaries of one lab, one per authorisation, with how many entries they hold and how
    many wait for a signature."""
    if not may_read_diary(access, lab):
        return GmoDiary.objects.none()
    return (
        GmoDiary.objects.filter(lab=lab)
        .select_related("authorisation__workplace", "described_by", "closed_by")
        .annotate(
            entry_count=Count("entries"),
            unsigned=Count("entries", filter=Q(entries__signed_by__isnull=True)),
        )
        .order_by("authorisation__workplace__name", "authorisation__reference")
    )


def gmo_diary_entries(*, access: Access, lab: Lab) -> QuerySet[GmoDiaryEntry]:
    """The entries of the lab's GMO diaries, in diary and number order, with who wrote, decided
    and signed each, its strain and GMO and the entry a correction corrects."""
    if not may_read_diary(access, lab):
        return GmoDiaryEntry.objects.none()
    return (
        GmoDiaryEntry.objects.filter(lab=lab)
        .select_related(
            "diary", "strain", "gmo", "corrects", "decided_by", "written_by", "signed_by"
        )
        .order_by("diary_id", "number")
    )
