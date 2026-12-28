"""Reads of Home (#69): what waits for the signed-in person, the figures of their labs and what
their roles may do. Every read takes the access object and goes through `for_access` with the
permission the person needs to act on the item there, the same one the page that handles it
checks. So an item appears for exactly the people who may handle it, and in the labs where they
may.

Nothing here reads a location: a vial is named by its label and found on its strain's page,
where the masking of ADR 0009 applies. Nothing names a person either: a requester is an
institution, a permit a reference.

Each kind is one query with a window over it, capped at WAITING_LIMIT rows with the total, so the
number of queries is the same for one row and for a thousand. A kind the person may act on in no
lab sends no query at all.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

from django.db.models import (
    Case,
    CharField,
    Count,
    DateField,
    Exists,
    F,
    Max,
    Min,
    Model,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
    When,
    Window,
)
from django.db.models.functions import Coalesce, RowNumber, TruncDate

from cultures.biosafety.models import (
    AuthorisationKind,
    GmoAuthorisation,
    GmoAuthorisationKind,
    GmoOrganism,
    HealthNotice,
    Issuer,
    LabAuthorisation,
    PermitAgent,
    RatNoticeAgent,
    RestrictionKind,
)
from cultures.biosafety.policy import (
    DIAGNOSTIC_DAYS,
    DIAGNOSTIC_WARN_DAYS,
    EXPIRES_SOON_DAYS,
    GMO_EXPIRY_WARN_DAYS,
    NEEDS_PERMIT,
    OPEN_END,
    PERMIT_TIME_ZONE,
    RAT_NOTICE_DAYS,
    diagnostic_until,
    gmo_covers,
    gmo_end_day,
    gmo_ended,
    gmo_final_report_due,
    gmo_last_day,
    permit_today,
    valid_on,
)
from cultures.deposits.models import Condition, Deposit, DepositStatus
from cultures.distribution.models import (
    DistributionRequest,
    RecipientPermit,
    RequestStatus,
    ShipmentPreparation,
)
from cultures.distribution.selectors import regulated_line
from cultures.distribution.services import border
from cultures.labs.access import Access
from cultures.labs.models import (
    Lab,
    Membership,
    RegisterKeeper,
    Training,
    TrainingKind,
    VratAccess,
)
from cultures.labs.permissions import Perm, Role, role_has
from cultures.labs.selectors import COUNTED_TRAINING, czech_day, training_valid_until
from cultures.lineage.models import (
    HELD,
    PASSING,
    Batch,
    BatchStatus,
    CheckKind,
    DestructionRecord,
    DestructionStatus,
    DestructionVial,
    GmoDiary,
    GmoDiaryEntry,
    RegisterBook,
    RegisterBookKeeper,
    RegisterLine,
    RegisterSheet,
    StatutoryRepresentative,
    Vial,
    VialStatus,
)
from cultures.lineage.quarantine_end import end_notices_due
from cultures.lineage.selectors import (
    escape_due,
    escape_notices_of_this_loss,
    latest_result,
    loss_reports_of_this_loss,
    reportable_loss,
)
from cultures.storage.selectors import free_positions
from cultures.strains.models import Strain, StrainRestriction
from cultures.strains.selectors import diagnostic_start

WAITING_LIMIT = 20  # rows per kind; the group's total says how many wait
# A permit that ends within this many days waits for a manager: the window of the permits screen.
EXPIRY_DAYS = EXPIRES_SOON_DAYS
OPEN_REQUESTS = (
    RequestStatus.SUBMITTED,
    RequestStatus.APPROVED,
    RequestStatus.AWAITING_CONFIRMATION,
)
TO_CHECK = (DepositStatus.RECEIVED, DepositStatus.CHECKING)


class Kind(StrEnum):
    """What waits, in the order Home lists the groups: losses to report to the police first (the
    act asks it without undue delay), then intake, bench, decisions, dispatch, permits,
    destruction and its confirmation."""

    LOSS_TO_REPORT = "loss_to_report"
    ESCAPE_TO_NOTIFY = "escape_to_notify"
    BORDER_NOTICE_OWED = "border_notice_owed"
    QUARANTINE_END_TO_NOTIFY = "quarantine_end_to_notify"
    DEPOSIT_RECEIVED = "deposit_received"
    DEPOSIT_CHECKING = "deposit_checking"
    BATCH_CHECKS_MISSING = "batch_checks_missing"
    BATCH_TO_RELEASE = "batch_to_release"
    BATCH_ON_HOLD = "batch_on_hold"
    REQUEST_TO_DECIDE = "request_to_decide"
    SHIPMENT_TO_CONFIRM = "shipment_to_confirm"
    REQUEST_TO_SHIP = "request_to_ship"
    RECIPIENT_PERMIT_EXPIRING = "recipient_permit_expiring"
    LAB_PERMIT_EXPIRING = "lab_permit_expiring"
    LAB_PERMIT_AGENTS_MISSING = "lab_permit_agents_missing"
    VIALS_UNDER_ENDED_PERMIT = "vials_under_ended_permit"
    RAT_WITHOUT_NOTICE = "rat_without_notice"
    HEALTH_NOTICE_MISSING = "health_notice_missing"
    GMO_WITHOUT_AUTHORISATION = "gmo_without_authorisation"
    GMO_PERMIT_EXPIRING = "gmo_permit_expiring"
    DIAGNOSTIC_CULTURE_DUE = "diagnostic_culture_due"
    VIALS_TO_DESTROY = "vials_to_destroy"
    DESTRUCTION_TO_CONFIRM = "destruction_to_confirm"
    REGISTER_TO_SIGN = "register_to_sign"
    REGISTER_BOOK_TO_COMPLETE = "register_book_to_complete"
    REGISTER_BOOK_TO_HAND_OVER = "register_book_to_hand_over"
    REGISTER_BOOK_STATUTORY_TO_SIGN = "register_book_statutory_to_sign"
    GMO_DIARY_TO_SIGN = "gmo_diary_to_sign"
    GMO_HANDLER_WITHOUT_NAME = "gmo_handler_without_name"
    VRAT_TRAINING_RUNS_OUT = "vrat_training_runs_out"
    VRAT_ACCESS_STOPPED = "vrat_access_stopped"
    GMO_FINAL_REPORT_DUE = "gmo_final_report_due"
    GMO_TRAINING_RUNS_OUT = "gmo_training_runs_out"
    GMO_WORK_STOPPED = "gmo_work_stopped"
    RAT_TRAINING_RUNS_OUT = "rat_training_runs_out"
    RAT_WORK_STOPPED = "rat_work_stopped"


# Who may act on each kind: the permission the handling page checks. The one source: every query
# below scopes its rows by these, per kind (_scoped), never by a permission of its own.
KIND_PERM: dict[Kind, Perm] = {
    # Act 281/2002 Sb., § 5(5) (#159): the managers answer to the authority, as for a permit.
    Kind.LOSS_TO_REPORT: Perm.APPROVE_REGULATED,
    # #184: every loss of a VRAT or quarantine pest vial is an escape its authority is told of.
    Kind.ESCAPE_TO_NOTIFY: Perm.APPROVE_REGULATED,
    # #172: a VRAT or RAT that left or entered the Czech Republic, SÚJB told within 5 days.
    Kind.BORDER_NOTICE_OWED: Perm.APPROVE_REGULATED,
    # #162: ÚKZÚZ is told of the end of the activity with quarantine material a month ahead (its
    # guide for confinement facilities, 2022): the managers answer to ÚKZÚZ, as for a permit.
    Kind.QUARANTINE_END_TO_NOTIFY: Perm.APPROVE_REGULATED,
    Kind.DEPOSIT_RECEIVED: Perm.MANAGE_DEPOSITS,
    Kind.DEPOSIT_CHECKING: Perm.MANAGE_DEPOSITS,
    Kind.BATCH_CHECKS_MISSING: Perm.HANDLE_VIALS,
    Kind.BATCH_TO_RELEASE: Perm.RELEASE_BATCHES,
    Kind.BATCH_ON_HOLD: Perm.RELEASE_BATCHES,
    Kind.REQUEST_TO_DECIDE: Perm.MANAGE_DISTRIBUTION,
    Kind.SHIPMENT_TO_CONFIRM: Perm.MANAGE_DISTRIBUTION,
    Kind.REQUEST_TO_SHIP: Perm.MANAGE_DISTRIBUTION,
    # Renewing a permit is the managers' business: they answer to the authority.
    Kind.RECIPIENT_PERMIT_EXPIRING: Perm.APPROVE_REGULATED,
    Kind.LAB_PERMIT_EXPIRING: Perm.APPROVE_REGULATED,
    # #170: a permit with no agents covers none, and material held after its permit ended is
    # handed over or destroyed (act 281/2002 Sb., § 13 k)): the managers answer for both.
    Kind.LAB_PERMIT_AGENTS_MISSING: Perm.APPROVE_REGULATED,
    Kind.VIALS_UNDER_ENDED_PERMIT: Perm.APPROVE_REGULATED,
    # #181: a RAT held with no notice to SÚJB in force, and a diagnostic culture whose 30 days
    # run out (act 281/2002 Sb., § 17a(1), (4) b)): the managers answer to SÚJB for both.
    Kind.RAT_WITHOUT_NOTICE: Perm.APPROVE_REGULATED,
    Kind.DIAGNOSTIC_CULTURE_DUE: Perm.APPROVE_REGULATED,
    # #184: a strain of risk group 2 to 4 held with no notice to the public health authority
    # (act 258/2000 Sb., § 41(1)).
    Kind.HEALTH_NOTICE_MISSING: Perm.APPROVE_REGULATED,
    # #182: a GMO held with no authorisation for its contained use, and a GMO permit whose last
    # day comes within 90 days (act 78/2004 Sb., § 4(2), § 16c(4)): the managers answer for both.
    Kind.GMO_WITHOUT_AUTHORISATION: Perm.APPROVE_REGULATED,
    Kind.GMO_PERMIT_EXPIRING: Perm.APPROVE_REGULATED,
    Kind.VIALS_TO_DESTROY: Perm.MANAGE_STRAINS,
    # #160, ADR 0009: a manager other than the recorder confirms a regulated strain's record.
    Kind.DESTRUCTION_TO_CONFIRM: Perm.CONFIRM_DESTRUCTION,
    # #171: the lines of the register a keeper signs (decree 474/2002 Sb., § 4 odst. 1). Shown
    # only to the lab's register keepers, a person and not a role (_register_to_sign).
    Kind.REGISTER_TO_SIGN: Perm.VIEW_REGISTER,
    # #355: a book whose opening page waits for its holder, statutory body and a designated
    # person's signature (decree 474/2002 Sb., § 5 odst. 3 a)). Shown only to the lab's keepers.
    Kind.REGISTER_BOOK_TO_COMPLETE: Perm.VIEW_REGISTER,
    # #355: a VRAT book whose lab no longer holds a VRAT permit goes to SÚJB whole (act 281/2002
    # Sb., § 16 odst. 3): the managers answer to SÚJB for it.
    Kind.REGISTER_BOOK_TO_HAND_OVER: Perm.APPROVE_REGULATED,
    # #355: a book's opening page waits for the statutory body's signature (Mirek's decision of
    # 2026-12-07). Shown only to the lab's statutory representatives, a person and not a role.
    Kind.REGISTER_BOOK_STATUTORY_TO_SIGN: Perm.VIEW_REGISTER,
    # #183: the GMO diary entries a keeper signs and a diary whose handling is not described
    # (decree 209/2004 Sb., § 8 odst. 3 a), f)). Shown only to the lab's register keepers.
    Kind.GMO_DIARY_TO_SIGN: Perm.HANDLE_VIALS,
    # #183: a member who handles a lab's GMO with no first and last name recorded cannot move it,
    # the diary keeps the names (Mirek's decision of 2026-12-06): the managers see who.
    Kind.GMO_HANDLER_WITHOUT_NAME: Perm.MANAGE_MEMBERS,
    # #330: a person on a VRAT access list whose security training runs out within 30 days, and
    # one whose access stopped counting (no training from the last year, or an entry left
    # without a workplace by #329): the managers keep the lists (act 281/2002 Sb., § 14a).
    Kind.VRAT_TRAINING_RUNS_OUT: Perm.MANAGE_MEMBERS,
    Kind.VRAT_ACCESS_STOPPED: Perm.MANAGE_MEMBERS,
    # #354: an authorisation whose contained use ended and whose final report the ministry has not
    # been recorded as receiving (act 78/2004 Sb., § 19 d)): the managers answer for it.
    Kind.GMO_FINAL_REPORT_DUE: Perm.APPROVE_REGULATED,
    # #354: a member who handles a lab's GMO whose GMO training runs out within 30 days, and one
    # who holds none from the last year and so moves none of the lab's GMO (act 78/2004 Sb.,
    # § 19 g)): the managers record the trainings.
    Kind.GMO_TRAINING_RUNS_OUT: Perm.MANAGE_MEMBERS,
    Kind.GMO_WORK_STOPPED: Perm.MANAGE_MEMBERS,
    # #397: the same for a member who handles a lab's RAT and its RAT security training (act
    # 281/2002 Sb., § 17c(1) d)).
    Kind.RAT_TRAINING_RUNS_OUT: Perm.MANAGE_MEMBERS,
    Kind.RAT_WORK_STOPPED: Perm.MANAGE_MEMBERS,
}


class Target(StrEnum):
    """The page where an item is handled; the SPA builds the URL from it and the ids."""

    DEPOSIT = "deposit"
    STRAIN = "strain"
    REQUEST = "request"
    REQUESTERS = "requesters"
    PERMITS = "permits"
    REGISTER = "register"
    REGISTER_BOOK = "register_book"
    GMO_DIARY = "gmo_diary"
    LAB = "lab"


@dataclass(frozen=True)
class Item:
    kind: Kind
    lab_id: int
    subject: str
    reason: str
    since: date  # the Czech day it started to wait
    target: Target
    target_id: UUID | None
    due: date | None = None  # the last valid day of an expiring permit
    needs_manager: bool = False
    # A vial on its strain's Material tab (target STRAIN): the page narrows to it (#159).
    vial_id: UUID | None = None

    def __post_init__(self) -> None:
        if isinstance(self.since, datetime):  # a moment becomes its Czech day
            object.__setattr__(self, "since", self.since.astimezone(PERMIT_TIME_ZONE).date())


@dataclass(frozen=True)
class Group:
    kind: Kind
    total: int
    items: list[Item]


def _capped(rows: QuerySet[Any], *, partition: list[Any], order: list[Any]) -> QuerySet[Any]:
    """At most WAITING_LIMIT rows per partition, each with `total`, the partition's size."""
    ranked: QuerySet[Any] = rows.annotate(
        rank=Window(RowNumber(), partition_by=partition, order_by=order),
        total=Window(Count("pk"), partition_by=partition),
    )
    return ranked.filter(rank__lte=WAITING_LIMIT)


def _scoped[T: Model](model: type[T], access: Access, kinds: Sequence[Kind]) -> QuerySet[T] | None:
    """The rows of the labs where the person may act on any of the kinds, each kind by its own
    permission (KIND_PERM), or None when there is no such lab. A query that tells several kinds
    apart annotates `kind` and filters by _kind_in_its_labs too."""
    if not any(access.labs_with(KIND_PERM[kind]) for kind in kinds):
        return None
    manager: Any = model._default_manager
    rows: QuerySet[T] | None = None
    for kind in kinds:
        scoped: QuerySet[T] = manager.for_access(access, KIND_PERM[kind])
        rows = scoped if rows is None else rows | scoped
    return rows


def _kind_in_its_labs(access: Access, kinds: Sequence[Kind]) -> Q:
    """Each kind only from the labs where the person holds its permission."""
    where = Q(pk__in=[])
    for kind in kinds:
        where |= Q(kind=kind.value, lab__in=access.labs_with(KIND_PERM[kind]))
    return where


def _groups(items: Iterable[tuple[Item, int]]) -> list[Group]:
    by_kind: dict[Kind, list[Item]] = defaultdict(list)
    totals: dict[Kind, int] = {}
    for item, total in items:
        by_kind[item.kind].append(item)
        totals[item.kind] = total
    return [Group(kind, totals[kind], by_kind[kind]) for kind in Kind if kind in by_kind]


DEPOSIT_KINDS = (Kind.DEPOSIT_RECEIVED, Kind.DEPOSIT_CHECKING)


def _deposits(access: Access) -> list[tuple[Item, int]]:
    scoped = _scoped(Deposit, access, DEPOSIT_KINDS)
    if scoped is None:
        return []
    received = Case(
        When(status=DepositStatus.RECEIVED, then=Value(Kind.DEPOSIT_RECEIVED.value)),
        default=Value(Kind.DEPOSIT_CHECKING.value),
        output_field=CharField(),
    )
    rows = _capped(
        scoped.filter(status__in=TO_CHECK)
        .annotate(kind=received)
        .filter(_kind_in_its_labs(access, DEPOSIT_KINDS)),
        partition=[F("kind")],
        order=[F("received_on").asc(), F("pk").asc()],
    )
    items = []
    for d in rows:
        if vars(d)["kind"] == Kind.DEPOSIT_RECEIVED:
            kind, reason = Kind.DEPOSIT_RECEIVED, "Received, not checked yet"
        else:
            kind, reason = Kind.DEPOSIT_CHECKING, "In checking: accept it as a strain or reject it"
        if d.condition != Condition.INTACT:
            reason += f". Arrived: {Condition(d.condition).label.lower()}"
        item = Item(
            kind, d.lab_id, d.name_as_received, reason, d.received_on, Target.DEPOSIT, d.public_id
        )
        items.append((item, vars(d)["total"]))
    return items


BATCH_KINDS = (Kind.BATCH_CHECKS_MISSING, Kind.BATCH_TO_RELEASE, Kind.BATCH_ON_HOLD)


def _batches(access: Access) -> list[tuple[Item, int]]:
    """Pending batches whose latest checks did not all pass wait for the bench (technicians and
    up); those whose checks passed, and batches on hold, wait for a curator's release."""
    scoped = _scoped(Batch, access, BATCH_KINDS)
    if scoped is None:
        return []
    complete = Q(**{f"latest_{kind}__in": PASSING for kind in CheckKind})
    kind = Case(
        When(status=BatchStatus.ON_HOLD, then=Value(Kind.BATCH_ON_HOLD.value)),
        When(complete, then=Value(Kind.BATCH_TO_RELEASE.value)),
        default=Value(Kind.BATCH_CHECKS_MISSING.value),
        output_field=CharField(),
    )
    rows = (
        scoped.filter(status__in=[BatchStatus.PENDING_CHECK, BatchStatus.ON_HOLD])
        .select_related("strain")
        .annotate(**{f"latest_{k}": latest_result(k) for k in CheckKind})
        .annotate(kind=kind)
        .filter(_kind_in_its_labs(access, BATCH_KINDS))
    )
    capped = _capped(
        rows,
        partition=[F("kind")],
        order=[Coalesce("status_changed_at", "created_at").asc(), F("pk").asc()],
    )
    items = []
    for b in capped:
        facts = vars(b)
        subject = f"{_number(b.strain)} batch {b.number}"
        reason, since = _batch_waits_for(b, facts)
        item = Item(
            Kind(facts["kind"]), b.lab_id, subject, reason, since, Target.STRAIN, b.strain.public_id
        )
        items.append((item, facts["total"]))
    return items


def _batch_waits_for(batch: Batch, facts: dict[str, Any]) -> tuple[str, datetime | date]:
    """Why this batch is on the list and since when: its hold reason, that its checks passed and
    it waits for a release, or which passed check it still misses."""
    since: datetime | date = batch.status_changed_at or batch.created_at
    if facts["kind"] == Kind.BATCH_ON_HOLD:
        return _one_line(batch.status_reason) or "On hold", since
    if facts["kind"] == Kind.BATCH_TO_RELEASE:
        return "Identity, purity and viability passed: release it or hold it", since
    missing = [k.label.lower() for k in CheckKind if facts[f"latest_{k}"] not in PASSING]
    return f"No passed {_and(missing)} check yet", since


REQUEST_KINDS = (Kind.REQUEST_TO_DECIDE, Kind.SHIPMENT_TO_CONFIRM, Kind.REQUEST_TO_SHIP)


def _requests(access: Access) -> list[tuple[Item, int]]:
    """Requests to decide and to ship, and prepared shipments for a second person: never for the
    one who approved the request or prepared the shipment (ADR 0009, the service refuses them)."""
    scoped = _scoped(DistributionRequest, access, REQUEST_KINDS)
    if scoped is None:
        return []
    preparation = ShipmentPreparation.objects.filter(
        request=OuterRef("pk"), withdrawn_at__isnull=True
    )
    kind = Case(
        When(status=RequestStatus.SUBMITTED, then=Value(Kind.REQUEST_TO_DECIDE.value)),
        When(status=RequestStatus.APPROVED, then=Value(Kind.REQUEST_TO_SHIP.value)),
        default=Value(Kind.SHIPMENT_TO_CONFIRM.value),
        output_field=CharField(),
    )
    user = access.user.pk
    rows = (
        scoped.filter(status__in=OPEN_REQUESTS)
        .select_related("requester")
        .annotate(
            kind=kind,
            regulated=regulated_line(),
            prepared_by_id=Subquery(preparation.values("prepared_by_id")[:1]),
            prepared_at=Subquery(preparation.values("prepared_at")[:1]),
        )
        .filter(_kind_in_its_labs(access, REQUEST_KINDS))
        .filter(
            ~Q(kind=Kind.SHIPMENT_TO_CONFIRM)
            | (Q(prepared_by_id__isnull=False) & ~Q(prepared_by_id=user) & ~Q(decided_by_id=user))
        )
    )
    capped = _capped(
        rows,
        partition=[F("kind")],
        order=[F("year").asc(), F("number").asc(), F("pk").asc()],
    )
    items = []
    for r in capped:
        facts = vars(r)
        subject = f"Request {r.label}, {r.requester.institution}"
        regulated = bool(facts["regulated"])
        if facts["kind"] == Kind.REQUEST_TO_DECIDE:
            reason = (
                "A regulated strain: a manager approves it"
                if regulated
                else "Entered: approve it or reject it"
            )
            since: datetime = r.created_at
        elif facts["kind"] == Kind.REQUEST_TO_SHIP:
            reason = (
                "Approved: prepare the shipment, a second person confirms it"
                if regulated
                else "Approved: ship the reserved vials"
            )
            since = r.decided_at or r.created_at
        else:
            reason = "Prepared: a second person confirms the shipment"
            since = facts["prepared_at"]
        needs_manager = regulated and facts["kind"] == Kind.REQUEST_TO_DECIDE
        item = Item(
            Kind(facts["kind"]),
            r.lab_id,
            subject,
            reason,
            since,
            Target.REQUEST,
            r.public_id,
            needs_manager=needs_manager,
        )
        items.append((item, facts["total"]))
    return items


def _expiring(access: Access, today: date) -> list[tuple[Item, int]]:
    """Recipient permits and lab permits still in force whose last valid day is within
    EXPIRY_DAYS (Czech days, biosafety.policy.permit_today)."""
    window = Q(
        ended_on__isnull=True,
        expires_on__gte=today,
        expires_on__lte=today + timedelta(days=EXPIRY_DAYS),
    )
    order = [F("expires_on").asc(), F("pk").asc()]
    items: list[tuple[Item, int]] = []
    recipients = _scoped(RecipientPermit, access, [Kind.RECIPIENT_PERMIT_EXPIRING])
    capped = (
        []
        if recipients is None
        else _capped(
            recipients.filter(window).select_related("requester"), partition=[], order=order
        )
    )
    for p in capped:
        item = Item(
            Kind.RECIPIENT_PERMIT_EXPIRING,
            p.lab_id,
            f"{p.reference}, {p.requester.institution}",
            f"{p.get_kind_display()}: ask the requester for the renewal",
            p.created_at,
            Target.REQUESTERS,
            None,
            due=p.expires_on,
        )
        items.append((item, vars(p)["total"]))
    lab_permits = _scoped(LabAuthorisation, access, [Kind.LAB_PERMIT_EXPIRING])
    own = (
        []
        if lab_permits is None
        else _capped(
            lab_permits.filter(window).annotate(held=_vials_covered()),
            partition=[],
            order=order,
        )
    )
    for a in own:
        held = vars(a)["held"] or 0
        material = (
            f"; it covers {held} vial{'s' if held != 1 else ''} the lab holds" if held else ""
        )
        item = Item(
            Kind.LAB_PERMIT_EXPIRING,
            a.lab_id,
            f"{a.get_issuer_display()} {a.permit_reference}",
            f"{a.get_kind_display()}: staff record the renewal{material}",
            a.created_at,
            Target.PERMITS,
            None,
            due=a.expires_on,
        )
        items.append((item, vars(a)["total"]))
    return items


def _same_agent(restriction: Any, *, lab: Any) -> Q:
    """A permit agent of the lab that names the restriction's entry: the same list and code."""
    return Q(
        authorisation__lab_id=lab,
        authorisation__kind=OuterRef(f"{restriction}kind"),
        list_entry__list__code=OuterRef(f"{restriction}list_entry__list__code"),
        list_entry__code=OuterRef(f"{restriction}list_entry__code"),
    )


def _vials_covered() -> Subquery:
    """How many vials the lab holds of the agents a permit (the outer row) covers (#170)."""
    agent = PermitAgent.objects.filter(
        authorisation=OuterRef(OuterRef(OuterRef("pk"))),
        list_entry__list__code=OuterRef("list_entry__list__code"),
        list_entry__code=OuterRef("list_entry__code"),
    )
    named = StrainRestriction.objects.filter(
        strain=OuterRef("batch__strain"), ended_at__isnull=True
    ).filter(Exists(agent))
    vials = (
        Vial.objects.filter(lab=OuterRef("lab"), status__in=sorted(HELD))
        .filter(Exists(named))
        .values("lab")
        .annotate(n=Count("pk"))
        .values("n")[:1]
    )
    return Subquery(vials)


def _permits_without_agents(access: Access, today: date) -> list[tuple[Item, int]]:
    """Permits in force or still to come with no agent recorded (#170): they cover none, so
    staff record what each covers from the paper permit. The oldest record first."""
    scoped = _scoped(LabAuthorisation, access, [Kind.LAB_PERMIT_AGENTS_MISSING])
    if scoped is None:
        return []
    rows = _capped(
        scoped.filter(
            Q(ended_on__isnull=True) | Q(ended_on__gt=today),
            Q(expires_on__isnull=True) | Q(expires_on__gte=today),
        ).exclude(Exists(PermitAgent.objects.filter(authorisation=OuterRef("pk")))),
        partition=[],
        order=[F("created_at").asc(), F("pk").asc()],
    )
    items = []
    for a in rows:
        item = Item(
            Kind.LAB_PERMIT_AGENTS_MISSING,
            a.lab_id,
            f"{a.get_issuer_display()} {a.permit_reference}",
            f"{a.get_kind_display()}: staff record the agents and quantities it covers;"
            " until then it covers none",
            a.created_at,
            Target.PERMITS,
            None,
        )
        items.append((item, vars(a)["total"]))
    return items


def _vials_under_ended_permits(access: Access, today: date) -> list[tuple[Item, int]]:
    """Vials the lab still holds of an agent a permit of the lab covered until it ended, and no
    permit valid today covers (#170): hand them over to another holder or destroy them, without
    undue delay (act 281/2002 Sb., § 13 k)). One item per strain, the earliest end first; the
    label, never the place. Since: the Czech day the last such permit stopped being valid."""
    scoped = _scoped(Vial, access, [Kind.VIALS_UNDER_ENDED_PERMIT])
    if scoped is None:
        return []
    lab = OuterRef(OuterRef("lab_id"))
    ended = (Q(authorisation__ended_on__lte=today) | Q(authorisation__expires_on__lt=today)) & Q(
        authorisation__valid_from__lte=today
    )
    valid = (
        Q(authorisation__valid_from__lte=today)
        & (Q(authorisation__expires_on__isnull=True) | Q(authorisation__expires_on__gte=today))
        & (Q(authorisation__ended_on__isnull=True) | Q(authorisation__ended_on__gt=today))
    )
    covered_until = PermitAgent.objects.filter(_same_agent("", lab=lab), ended)
    covered_now = PermitAgent.objects.filter(_same_agent("", lab=lab), valid)
    uncovered = StrainRestriction.objects.filter(
        strain=OuterRef("batch__strain"),
        ended_at__isnull=True,
        kind__in=sorted(NEEDS_PERMIT),
        list_entry__isnull=False,
    ).filter(Exists(covered_until), ~Exists(covered_now))
    ended_day = (
        PermitAgent.objects.filter(_same_agent("", lab=lab), ended)
        .annotate(
            day=Coalesce(
                "authorisation__ended_on",
                F("authorisation__expires_on") + timedelta(days=1),
                output_field=DateField(),
            )
        )
        .order_by("-day")
        .values("day")[:1]
    )
    last_end = uncovered.annotate(day=Subquery(ended_day)).order_by("-day").values("day")[:1]
    rows = list(
        scoped.filter(status__in=sorted(HELD))
        .filter(Exists(uncovered))
        .annotate(ended_day=Subquery(last_end))
        .values("lab_id", "batch__strain__public_id", "batch__strain__accession_number")
        .annotate(vials=Count("pk"), since=Max("ended_day"))
        .order_by("since", "batch__strain__accession_number")
    )
    items = []
    for row in rows[:WAITING_LIMIT]:
        vials = row["vials"]
        item = Item(
            Kind.VIALS_UNDER_ENDED_PERMIT,
            row["lab_id"],
            row["batch__strain__accession_number"] or "A strain without a number",
            f"{vials} vial{'s' if vials != 1 else ''} held after the permit ended: hand them over"
            " to another holder or destroy them without undue delay (act 281/2002 Sb., § 13 k))",
            row["since"] or today,
            Target.STRAIN,
            row["batch__strain__public_id"],
        )
        items.append((item, len(rows)))
    return items


def _rat_restrictions(today: date) -> tuple[QuerySet[StrainRestriction], Exists]:
    """The active RAT restrictions of the outer vial's strain, and the condition that a notice
    of its lab in force today, made 14 days before, names the agent at any workplace (#181)."""
    notified = RatNoticeAgent.objects.filter(
        notice__lab_id=OuterRef("lab_id"),
        list_entry__list__code=OuterRef("list_entry__list__code"),
        list_entry__code=OuterRef("list_entry__code"),
        notice__notified_on__lte=today - timedelta(days=RAT_NOTICE_DAYS),
    ).filter(Q(notice__ended_on__isnull=True) | Q(notice__ended_on__gt=today))
    rats = StrainRestriction.objects.filter(
        strain=OuterRef("batch__strain"), ended_at__isnull=True, kind=RestrictionKind.CZ_RAT
    )
    return rats, Exists(notified)


def _rat_without_notice(access: Access, today: date) -> list[tuple[Item, int]]:
    """Vials of a RAT the lab holds that no notice to SÚJB in force covers (#181), a culture from
    a diagnostic sample left out (its own item): nothing new is done with them until staff
    record the notice. One item per strain."""
    scoped = _scoped(Vial, access, [Kind.RAT_WITHOUT_NOTICE])
    if scoped is None:
        return []
    rats, notified = _rat_restrictions(today)
    uncovered = rats.filter(diagnostic_culture=False).exclude(notified)
    rows = list(
        scoped.filter(status__in=sorted(HELD))
        .filter(Exists(uncovered))
        .values("lab_id", "batch__strain__public_id", "batch__strain__accession_number")
        .annotate(vials=Count("pk"), since=Min("created_at"))
        .order_by("since", "batch__strain__accession_number")
    )
    items = []
    for row in rows[:WAITING_LIMIT]:
        vials = row["vials"]
        item = Item(
            Kind.RAT_WITHOUT_NOTICE,
            row["lab_id"],
            row["batch__strain__accession_number"] or "A strain without a number",
            f"{vials} vial{'s' if vials != 1 else ''} of a RAT no notice to SÚJB covers: staff"
            " record the notice; until then nothing new is done with it (act 281/2002 Sb.,"
            " § 17a(1))",
            row["since"],
            Target.STRAIN,
            row["batch__strain__public_id"],
        )
        items.append((item, len(rows)))
    return items


def _health_notice_missing(access: Access, today: date) -> list[tuple[Item, int]]:
    """Vials of a strain of risk group 2 to 4 the lab holds that no notice to the public health
    authority in force covers (#184, act 258/2000 Sb., § 41(1)): nothing new is done with them
    until staff record the notice. One item per strain."""
    scoped = _scoped(Vial, access, [Kind.HEALTH_NOTICE_MISSING])
    if scoped is None:
        return []
    covering = HealthNotice.objects.filter(
        lab_id=OuterRef("lab_id"),
        notified_on__lte=today,
        highest_group__gte=OuterRef("batch__strain__risk_group"),
    ).filter(Q(ended_on__isnull=True) | Q(ended_on__gt=today))
    rows = list(
        scoped.filter(status__in=sorted(HELD), batch__strain__risk_group__gte=2)
        .exclude(Exists(covering))
        .values(
            "lab_id",
            "batch__strain__public_id",
            "batch__strain__accession_number",
            "batch__strain__risk_group",
        )
        .annotate(vials=Count("pk"), since=Min("created_at"))
        .order_by("since", "batch__strain__accession_number")
    )
    items = []
    for row in rows[:WAITING_LIMIT]:
        vials = row["vials"]
        item = Item(
            Kind.HEALTH_NOTICE_MISSING,
            row["lab_id"],
            row["batch__strain__accession_number"] or "A strain without a number",
            f"{vials} vial{'s' if vials != 1 else ''} of risk group"
            f" {row['batch__strain__risk_group']} no notice to the public health authority"
            " covers: staff record the notice; until then nothing new is done with it (act"
            " 258/2000 Sb., § 41(1))",
            row["since"],
            Target.STRAIN,
            row["batch__strain__public_id"],
        )
        items.append((item, len(rows)))
    return items


def _diagnostic_due(row: Any, today: date) -> tuple[date, int, int, UUID, Strain] | None:
    """One strain's diagnostic culture when its last day without a notice is within
    DIAGNOSTIC_WARN_DAYS or past: (last day, lab, vials, strain id, strain)."""
    strain = Strain.objects.get(pk=row["batch__strain_id"])
    restriction = StrainRestriction.objects.filter(
        strain=strain, ended_at__isnull=True, diagnostic_culture=True
    ).first()
    if restriction is None:
        return None
    last = diagnostic_until(diagnostic_start(restriction)) - timedelta(days=1)
    if last - today >= timedelta(days=DIAGNOSTIC_WARN_DAYS):
        return None
    return last, row["lab_id"], row["vials"], row["batch__strain__public_id"], strain


def _diagnostic_cultures_due(access: Access, today: date) -> list[tuple[Item, int]]:
    """Cultures from a diagnostic sample held without a notice whose 30 days, counted from the
    day the lab received the sample, end within DIAGNOSTIC_WARN_DAYS or have ended (#181;
    § 17a(4) b)): destroy, ship or notify. One item per strain, the earliest end first; due is
    the last day held without a notice. The candidates are few (a designated workplace's
    diagnostic cultures), so the start of each is read per strain."""
    scoped = _scoped(Vial, access, [Kind.DIAGNOSTIC_CULTURE_DUE])
    if scoped is None:
        return []
    rats, notified = _rat_restrictions(today)
    diagnostic = rats.filter(diagnostic_culture=True).exclude(notified)
    rows = list(
        scoped.filter(status__in=sorted(HELD))
        .filter(Exists(diagnostic))
        .values("lab_id", "batch__strain_id", "batch__strain__public_id")
        .annotate(vials=Count("pk"))
    )
    due = sorted(
        (found for row in rows if (found := _diagnostic_due(row, today)) is not None),
        key=lambda found: (found[0], found[4].accession_number or ""),
    )
    items = []
    for last, lab_id, vials, strain_id, strain in due[:WAITING_LIMIT]:
        state = "ran out on" if last < today else "runs out on"
        item = Item(
            Kind.DIAGNOSTIC_CULTURE_DUE,
            lab_id,
            strain.accession_number or "A strain without a number",
            f"{vials} vial{'s' if vials != 1 else ''} of a culture from a diagnostic sample: its"
            f" time without a notice {state} {last.isoformat()}; destroy it, ship it or notify"
            " SÚJB (act 281/2002 Sb., § 17a(4) b))",
            last - timedelta(days=DIAGNOSTIC_DAYS - 1),
            Target.STRAIN,
            strain_id,
            due=last,
        )
        items.append((item, len(due)))
    return items


def _gmo_uncovered[R: Mapping[str, Any]](rows: list[R], today: date) -> list[R]:
    """The rows whose GMO no authorisation of its lab covers today at any workplace (#182). Three
    queries whatever the number of rows: the rows, their GMO restrictions, the GMOs named."""
    strains = {row["batch__strain_id"] for row in rows}
    restrictions = list(
        StrainRestriction.objects.filter(
            strain_id__in=strains, ended_at__isnull=True, kind=RestrictionKind.GMO
        ).values_list("strain_id", "gmo_id", "gmo_category")
    )
    named: dict[int, list[GmoOrganism]] = {}
    for organism in (
        GmoOrganism.objects.filter(authorisation__lab_id__in={row["lab_id"] for row in rows})
        .select_related("authorisation")
        .prefetch_related("authorisation__renewals")
    ):
        named.setdefault(organism.gmo_id, []).append(organism)
    by_strain: dict[int, list[tuple[int | None, int | None]]] = {}
    for strain_id, gmo_id, category in restrictions:
        by_strain.setdefault(strain_id, []).append((gmo_id, category))
    return [
        row
        for row in rows
        if any(
            gmo_id is None or not any(gmo_covers(o, category, today) for o in named.get(gmo_id, []))
            for gmo_id, category in by_strain.get(row["batch__strain_id"], [])
        )
    ]


def _gmo_without_authorisation(access: Access, today: date) -> list[tuple[Item, int]]:
    """Vials of a GMO the lab holds that no authorisation for its contained use covers today
    (#182; act 78/2004 Sb., § 4(2)): nothing new is done with them until staff record the
    authorisation. One item per strain."""
    scoped = _scoped(Vial, access, [Kind.GMO_WITHOUT_AUTHORISATION])
    if scoped is None:
        return []
    gmos = StrainRestriction.objects.filter(
        strain=OuterRef("batch__strain"), ended_at__isnull=True, kind=RestrictionKind.GMO
    )
    rows = list(
        scoped.filter(status__in=sorted(HELD))
        .filter(Exists(gmos))
        .values(
            "lab_id",
            "batch__strain_id",
            "batch__strain__public_id",
            "batch__strain__accession_number",
        )
        .annotate(vials=Count("pk"), since=Min("created_at"))
        .order_by("since", "batch__strain__accession_number")
    )
    uncovered = _gmo_uncovered(rows, today) if rows else []
    items = []
    for row in uncovered[:WAITING_LIMIT]:
        vials = row["vials"]
        item = Item(
            Kind.GMO_WITHOUT_AUTHORISATION,
            row["lab_id"],
            row["batch__strain__accession_number"] or "A strain without a number",
            f"{vials} vial{'s' if vials != 1 else ''} of a GMO no authorisation for its contained"
            " use covers: staff record it; until then nothing new is done with it (act 78/2004"
            " Sb., § 4(2))",
            row["since"],
            Target.STRAIN,
            row["batch__strain__public_id"],
        )
        items.append((item, len(uncovered)))
    return items


def _gmo_permits_expiring(access: Access, today: date) -> list[tuple[Item, int]]:
    """GMO permits in force whose last day comes within GMO_EXPIRY_WARN_DAYS, with no renewal
    asked in time waiting (#182; § 16c(4): a renewal is asked at least 60 days before)."""
    scoped = _scoped(GmoAuthorisation, access, [Kind.GMO_PERMIT_EXPIRING])
    if scoped is None:
        return []
    permits = scoped.filter(kind=GmoAuthorisationKind.PERMIT).prefetch_related("renewals")
    due = sorted(
        (
            (last, permit)
            for permit in permits.order_by("pk")
            if not gmo_ended(permit, today)
            and (last := gmo_last_day(permit, permit.renewals.all())) != OPEN_END
            and today <= last <= today + timedelta(days=GMO_EXPIRY_WARN_DAYS)
        ),
        key=lambda found: (found[0], found[1].pk),
    )
    items = []
    for last, permit in due[:WAITING_LIMIT]:
        item = Item(
            Kind.GMO_PERMIT_EXPIRING,
            permit.lab_id,
            f"MŽP {permit.reference}",
            "GMO permit: ask the ministry to renew it at least 60 days before its last day (act"
            " 78/2004 Sb., § 16c(4)), then staff record the request",
            permit.created_at,
            Target.PERMITS,
            None,
            due=last,
        )
        items.append((item, len(due)))
    return items


def _vials_to_destroy(access: Access) -> list[tuple[Item, int]]:
    """Vials marked to destroy and in no destruction record yet, one item per batch: the label,
    never the place. A vial in a record that waits for its confirmation waits for a manager
    instead (_destructions_to_confirm). PostgreSQL has no window over grouped rows in one level,
    so the groups come back whole (one per batch with such vials, few) and are capped here."""
    scoped = _scoped(Vial, access, [Kind.VIALS_TO_DESTROY])
    if scoped is None:
        return []
    in_a_record = DestructionVial.objects.filter(
        vial=OuterRef("pk"), record__status=DestructionStatus.VALID
    )
    rows = list(
        scoped.filter(status=VialStatus.TO_DESTROY)
        .exclude(Exists(in_a_record))
        .values(
            "lab_id", "batch__number", "batch__strain__public_id", "batch__strain__accession_number"
        )
        .annotate(vials=Count("pk"), since=Min("status_changed_at"))
        .order_by("since", "batch__strain__accession_number", "batch__number")
    )
    items = []
    for row in rows[:WAITING_LIMIT]:
        number = row["batch__strain__accession_number"] or "A strain without a number"
        vials = row["vials"]
        item = Item(
            Kind.VIALS_TO_DESTROY,
            row["lab_id"],
            f"{number} batch {row['batch__number']}",
            f"{vials} vial{'s' if vials != 1 else ''} marked to destroy",
            row["since"],
            Target.STRAIN,
            row["batch__strain__public_id"],
        )
        items.append((item, len(rows)))
    return items


def _destructions_to_confirm(access: Access) -> list[tuple[Item, int]]:
    """Destruction records of regulated strains that wait for a manager's confirmation (#160),
    one item each, the oldest first. The recorder sees their own too: Home says that another
    manager confirms it, and the confirm button says so as well."""
    scoped = _scoped(DestructionRecord, access, [Kind.DESTRUCTION_TO_CONFIRM])
    if scoped is None:
        return []
    rows = _capped(
        scoped.filter(status=DestructionStatus.VALID, completed_at__isnull=True)
        .select_related("strain")
        .annotate(
            vial_count=Subquery(
                DestructionVial.objects.filter(record=OuterRef("pk"))
                .values("record")
                .annotate(n=Count("pk"))
                .values("n")[:1]
            )
        ),
        partition=[],
        order=[F("recorded_at").asc(), F("pk").asc()],
    )
    items = []
    for record in rows:
        count = vars(record)["vial_count"]
        item = Item(
            Kind.DESTRUCTION_TO_CONFIRM,
            record.lab_id,
            f"{_number(record.strain)} destruction {record.label}",
            f"{count} vial{'s' if count != 1 else ''}: a manager other than the recorder confirms",
            record.recorded_at,
            Target.STRAIN,
            record.strain.public_id,
        )
        items.append((item, vars(record)["total"]))
    return items


def _losses_to_report(access: Access) -> list[tuple[Item, int]]:
    """Vials lost while their strain was a VRAT or RAT whose report to the police is not
    recorded (#159, lineage.selectors.reportable_loss), one item each, the oldest loss first: the
    label, never the place. A found vial is not lost and drops out."""
    scoped = _scoped(Vial, access, [Kind.LOSS_TO_REPORT])
    if scoped is None:
        return []
    rows = _capped(
        scoped.filter(reportable_loss())
        .exclude(Exists(loss_reports_of_this_loss()))
        .select_related("batch__strain"),
        partition=[],
        order=[F("status_changed_at").asc(), F("pk").asc()],
    )
    items = []
    for v in rows:
        strain = v.batch.strain
        item = Item(
            Kind.LOSS_TO_REPORT,
            v.lab_id,
            f"{_number(strain)} / {v.batch.number} / {v.seq}",
            "Lost: report it to the police without undue delay (act 281/2002 Sb., § 5(5)),"
            " then record the day and the reference",
            v.status_changed_at,
            Target.STRAIN,
            strain.public_id,
            vial_id=v.public_id,
        )
        items.append((item, vars(v)["total"]))
    return items


ESCAPE_TEXT = {
    Issuer.SUJB: "Lost, so escaped: notify SÚJB without undue delay (act 281/2002 Sb., § 13 l),"
    " § 17c(1) c)),"
    " then record the day and the reference",
    Issuer.UKZUZ: "Lost, so escaped: notify ÚKZÚZ immediately (Regulation (EU) 2019/829,"
    " Art. 8(b)), then record the day and the reference",
}


def _escapes_to_notify(access: Access) -> list[tuple[Item, int]]:
    """Vials lost while their strain was a VRAT or a quarantine pest whose notice of the escape
    is not recorded (#184, lineage.selectors.escape_due), one item per vial and authority, the
    oldest loss first."""
    scoped = _scoped(Vial, access, [Kind.ESCAPE_TO_NOTIFY])
    if scoped is None:
        return []
    items = []
    for authority, text in ESCAPE_TEXT.items():
        rows = _capped(
            scoped.filter(escape_due(authority))
            .exclude(Exists(escape_notices_of_this_loss(authority)))
            .select_related("batch__strain"),
            partition=[],
            order=[F("status_changed_at").asc(), F("pk").asc()],
        )
        for v in rows:
            strain = v.batch.strain
            item = Item(
                Kind.ESCAPE_TO_NOTIFY,
                v.lab_id,
                f"{_number(strain)} / {v.batch.number} / {v.seq}",
                text,
                v.status_changed_at,
                Target.STRAIN,
                strain.public_id,
                vial_id=v.public_id,
            )
            items.append((item, vars(v)["total"]))
    return items


def _lines_waiting(count: int) -> str:
    return f"{count} {'line waits' if count == 1 else 'lines wait'} for a keeper's signature"


def _keeper_labs(access: Access) -> list[int]:
    """The labs whose register the person keeps (#171): their register lines and GMO diary
    entries (#183) wait for them."""
    return list(
        RegisterKeeper.objects.filter(
            user=access.user, ended_at__isnull=True, user__is_active=True
        ).values_list("lab_id", flat=True)
    )


def _register_to_sign(access: Access, lab_ids: list[int]) -> list[tuple[Item, int]]:
    """The register sheets with lines a keeper has not signed (#171), for the lab's keepers: one
    item per sheet, the oldest unsigned line first. An opening line waits to be compared with
    the paper book."""
    if not lab_ids:
        return []
    unsigned = RegisterLine.objects.filter(sheet=OuterRef("pk"), signed_by__isnull=True)
    rows = _capped(
        RegisterSheet.objects.filter(lab_id__in=lab_ids, lab__memberships__user=access.user)
        .filter(Exists(unsigned))
        .annotate(
            since=Subquery(unsigned.order_by("number").values("entered_on")[:1]),
            count=Subquery(unsigned.values("sheet").annotate(n=Count("pk")).values("n")[:1]),
            opening=Exists(unsigned.filter(number=1)),
        )
        .select_related("workplace"),
        partition=[],
        order=[F("since").asc(), F("pk").asc()],
    )
    items = []
    for sheet in rows:
        where = f" at {sheet.workplace.name}" if sheet.workplace else ""
        book = "VRAT" if sheet.book == "cz_vrat" else "RAT"
        reason = (
            "Compare the opening stock with the paper book and sign it"
            if vars(sheet)["opening"]
            else _lines_waiting(vars(sheet)["count"])
        )
        item = Item(
            Kind.REGISTER_TO_SIGN,
            sheet.lab_id,
            f"{book} sheet {sheet.ordinal}{where}: {_one_line(sheet.agent_name, 80)}",
            reason,
            vars(sheet)["since"],
            Target.REGISTER,
            sheet.public_id,
        )
        items.append((item, vars(sheet)["total"]))
    return items


def _book_subject(book: RegisterBook) -> str:
    group = "VRAT" if book.book == "cz_vrat" else "RAT"
    return f"{group} register book {book.number} at {book.workplace.name}"


def _books_to_complete(access: Access, lab_ids: list[int]) -> list[tuple[Item, int]]:
    """Open books with sheets whose opening page lacks what a keeper gives (#355): the holder, the
    day records start, or a designated person's signature. For the lab's keepers, one item per
    book. The statutory body's signature waits for the statutory representatives instead
    (`_books_to_sign_statutory`), each person asked only for what they can do."""
    if not lab_ids:
        return []
    unsigned = ~Exists(RegisterBookKeeper.objects.filter(register_book=OuterRef("pk")))
    missing = (
        Q(holder_name="") | Q(holder_seat="") | Q(holder_ico="") | Q(records_from__isnull=True)
    )
    rows = _capped(
        RegisterBook.objects.filter(lab_id__in=lab_ids, closed_on__isnull=True)
        .filter(lab__memberships__user=access.user)
        .filter(Exists(RegisterSheet.objects.filter(register_book=OuterRef("pk"))))
        .filter(missing | unsigned)
        .annotate(since=TruncDate("created_at", tzinfo=PERMIT_TIME_ZONE))
        .select_related("workplace"),
        partition=[],
        order=[F("since").asc(), F("pk").asc()],
    )
    items = []
    for book in rows:
        item = Item(
            Kind.REGISTER_BOOK_TO_COMPLETE,
            book.lab_id,
            _book_subject(book),
            "Record the opening page and sign it as a designated person",
            vars(book)["since"],
            Target.REGISTER_BOOK,
            book.public_id,
        )
        items.append((item, vars(book)["total"]))
    return items


def _books_to_sign_statutory(access: Access) -> list[tuple[Item, int]]:
    """Open books with sheets whose opening page the statutory body has not signed (#355), for
    the lab's statutory representatives: one item per book."""
    lab_ids = list(
        StatutoryRepresentative.objects.filter(
            user=access.user, ended_at__isnull=True, user__is_active=True
        ).values_list("lab_id", flat=True)
    )
    if not lab_ids:
        return []
    rows = _capped(
        RegisterBook.objects.filter(
            lab_id__in=lab_ids, closed_on__isnull=True, statutory_signed_at__isnull=True
        )
        .filter(lab__memberships__user=access.user)
        .filter(Exists(RegisterSheet.objects.filter(register_book=OuterRef("pk"))))
        .annotate(since=TruncDate("created_at", tzinfo=PERMIT_TIME_ZONE))
        .select_related("workplace"),
        partition=[],
        order=[F("since").asc(), F("pk").asc()],
    )
    items = []
    for book in rows:
        item = Item(
            Kind.REGISTER_BOOK_STATUTORY_TO_SIGN,
            book.lab_id,
            _book_subject(book),
            "Sign the opening page for the statutory body",
            vars(book)["since"],
            Target.REGISTER_BOOK,
            book.public_id,
        )
        items.append((item, vars(book)["total"]))
    return items


def _books_to_hand_over(access: Access, today: date) -> list[tuple[Item, int]]:
    """VRAT books of a lab that held a VRAT permit and holds none valid today, not handed over to
    SÚJB (#355, act 281/2002 Sb., § 16 odst. 3: "Při zániku nebo zrušení povolení je držitel
    povolení povinen odevzdat Úřadu celou evidenci"). For the lab's managers, one item per book."""
    lab_ids = access.labs_with(KIND_PERM[Kind.REGISTER_BOOK_TO_HAND_OVER])
    if not lab_ids:
        return []
    vrat = LabAuthorisation.objects.filter(lab=OuterRef("lab"), kind=AuthorisationKind.CZ_VRAT)
    rows = _capped(
        RegisterBook.objects.filter(lab_id__in=lab_ids, book="cz_vrat", handed_over_on__isnull=True)
        # One query for every lab: it held a VRAT permit and holds none valid today.
        .filter(Exists(vrat.filter(valid_from__lte=today)), ~Exists(vrat.filter(valid_on(today))))
        .annotate(since=TruncDate("created_at", tzinfo=PERMIT_TIME_ZONE))
        .select_related("workplace"),
        partition=[],
        order=[F("since").asc(), F("pk").asc()],
    )
    items = []
    for book in rows:
        reason = (
            "The lab's VRAT permit ended: record the book's handover to SÚJB"
            if book.closed_on is not None
            else "The lab's VRAT permit ended: close the book and hand the whole register to SÚJB"
        )
        item = Item(
            Kind.REGISTER_BOOK_TO_HAND_OVER,
            book.lab_id,
            _book_subject(book),
            reason,
            vars(book)["since"],
            Target.REGISTER_BOOK,
            book.public_id,
        )
        items.append((item, vars(book)["total"]))
    return items


def _entries_waiting(count: int) -> str:
    return f"{count} {'entry waits' if count == 1 else 'entries wait'} for a keeper's signature"


def _gmo_diary_to_sign(access: Access, lab_ids: list[int]) -> list[tuple[Item, int]]:
    """The open GMO diaries with entries a keeper has not signed or with no description of the
    handling (#183), for the lab's keepers: one item per diary."""
    if not lab_ids:
        return []
    unsigned = GmoDiaryEntry.objects.filter(diary=OuterRef("pk"), signed_by__isnull=True)
    rows = _capped(
        GmoDiary.objects.filter(lab_id__in=lab_ids, closed_on__isnull=True)
        .filter(lab__memberships__user=access.user)
        .filter(Exists(unsigned) | Q(description=""))
        .annotate(
            since=Coalesce(
                Subquery(unsigned.order_by("number").values("entered_on")[:1]),
                TruncDate("created_at", tzinfo=PERMIT_TIME_ZONE),
            ),
            count=Coalesce(
                Subquery(unsigned.values("diary").annotate(n=Count("pk")).values("n")[:1]), 0
            ),
        )
        .select_related("authorisation__workplace"),
        partition=[],
        order=[F("since").asc(), F("pk").asc()],
    )
    items = []
    for diary in rows:
        authorisation = diary.authorisation
        count = vars(diary)["count"]
        reason = (
            "Describe the handling the diary records"
            if not diary.description
            else _entries_waiting(count)
        )
        item = Item(
            Kind.GMO_DIARY_TO_SIGN,
            diary.lab_id,
            f"GMO diary {authorisation.reference} at {authorisation.workplace.name}",
            reason,
            vars(diary)["since"],
            Target.GMO_DIARY,
            diary.public_id,
        )
        items.append((item, vars(diary)["total"]))
    return items


def _gmo_handlers_without_name(access: Access) -> list[tuple[Item, int]]:
    """Members who handle the vials of a lab holding a GMO authorisation and have no first and
    last name recorded (#183): the GMO diary keeps the names of who moves, writes and signs, so
    they cannot move the lab's GMO until an administrator records it. One item per member, for
    the lab's managers."""
    lab_ids = access.labs_with(KIND_PERM[Kind.GMO_HANDLER_WITHOUT_NAME])
    if not lab_ids:
        return []
    authorised = GmoAuthorisation.objects.filter(lab=OuterRef("lab"), ended_on__isnull=True)
    rows = list(
        Membership.objects.filter(
            lab_id__in=lab_ids,
            role__in=[r for r in Role if role_has(r, Perm.HANDLE_VIALS)],
            user__is_active=True,
        )
        .filter(Q(user__first_name="") | Q(user__last_name=""))
        .filter(Exists(authorised))
        .select_related("user")
        .order_by("created_at", "pk")[: WAITING_LIMIT + 1]
    )
    items = []
    for member in rows[:WAITING_LIMIT]:
        item = Item(
            Kind.GMO_HANDLER_WITHOUT_NAME,
            member.lab_id,
            member.user.username,
            "No first and last name recorded: the GMO diary keeps the name of who moves, writes"
            " and signs, so this member moves none of the lab's GMO until an administrator"
            " records the name",
            member.created_at,
            Target.PERMITS,
            None,
        )
        items.append((item, len(rows)))
    return items


# Home warns a manager this many days before a VRAT security training runs out (#330, Mirek's
# decision of 2026-12-06: 30 days).
VRAT_TRAINING_WARN_DAYS = 30


def _vrat_access_to_renew(access: Access, today: date) -> list[tuple[Item, int]]:
    """The open entries of the VRAT access lists the person manages whose holder's security
    training runs out within VRAT_TRAINING_WARN_DAYS (it still counts), and those whose access
    stopped counting: no training of the last year, or no workplace (an entry #329 could not
    place). One item per entry, for the lab's managers (#329, #330)."""
    lab_ids = access.labs_with(KIND_PERM[Kind.VRAT_ACCESS_STOPPED])
    if not lab_ids:
        return []
    latest = Subquery(
        Training.objects.filter(
            COUNTED_TRAINING,
            lab_id=OuterRef("lab_id"),
            user_id=OuterRef("user_id"),
            kind=TrainingKind.VRAT_SECURITY,
            trained_on__lte=today,
        )
        .order_by("-trained_on")
        .values("trained_on")[:1]
    )
    entries = (
        VratAccess.objects.filter(lab_id__in=lab_ids, ended_at__isnull=True)
        .annotate(trained_on=latest)
        .select_related("user", "workplace")
        .order_by("created_at", "pk")
    )
    soon: list[Item] = []
    stopped: list[Item] = []
    for entry in entries:
        item = _vrat_renewal(entry, today)
        if item is not None:
            (soon if item.kind == Kind.VRAT_TRAINING_RUNS_OUT else stopped).append(item)
    soon.sort(key=lambda item: item.due or today)  # the first to run out first
    stopped.sort(key=lambda item: item.since)  # the longest stopped first, then as put on
    return [
        *((item, len(soon)) for item in soon[:WAITING_LIMIT]),
        *((item, len(stopped)) for item in stopped[:WAITING_LIMIT]),
    ]


def _vrat_renewal(entry: VratAccess, today: date) -> Item | None:
    """What Home says of one open entry: its access stopped (no workplace, a manager's own entry
    no second manager confirmed yet, or the latest training ran out or none was recorded: waiting
    since the day after its year, or since the entry), its training runs out within
    VRAT_TRAINING_WARN_DAYS (due its last day), or nothing."""
    person = entry.person_name or entry.user.username
    put_on = czech_day(entry.created_at)
    if entry.workplace is None:
        return _vrat_stopped(entry, f"{person} (no workplace)", NO_WORKPLACE, put_on)
    subject = f"{person} ({entry.workplace.name})"
    if entry.awaits_confirmation:
        return _vrat_stopped(entry, subject, NOT_CONFIRMED, put_on)
    trained_on: date | None = getattr(entry, "trained_on", None)
    if trained_on is None:
        return _vrat_stopped(entry, subject, NO_TRAINING, put_on)
    last = training_valid_until(trained_on)
    if last < today:
        return _vrat_stopped(entry, subject, NO_TRAINING, max(put_on, last + timedelta(days=1)))
    if last > today + timedelta(days=VRAT_TRAINING_WARN_DAYS):
        return None
    reason = f"The security training counts through {last.isoformat()}"
    return Item(
        Kind.VRAT_TRAINING_RUNS_OUT,
        entry.lab_id,
        subject,
        reason,
        trained_on,
        Target.LAB,
        None,
        due=last,
    )


NO_WORKPLACE = (
    "On the list before the lists were kept per workplace: it counts nowhere until the person is"
    " entered for a workplace"
)
NO_TRAINING = (
    "No VRAT security training from the last year: the access counts for nothing until a"
    " training is recorded"
)
NOT_CONFIRMED = (
    "A manager's own entry: it counts for nothing until another manager of the lab confirms it"
)


def _vrat_stopped(entry: VratAccess, subject: str, reason: str, since: date) -> Item:
    return Item(Kind.VRAT_ACCESS_STOPPED, entry.lab_id, subject, reason, since, Target.LAB, None)


def _gmo_final_reports_due(access: Access, today: date) -> list[tuple[Item, int]]:
    """GMO authorisations whose contained use ended (policy.gmo_end_day) and whose final report
    is not recorded as sent (#354; act 78/2004 Sb., § 19 d): within 60 days of the end), the
    soonest due first. Nothing waits for the report; Home lists it until it is recorded."""
    scoped = _scoped(GmoAuthorisation, access, [Kind.GMO_FINAL_REPORT_DUE])
    if scoped is None:
        return []
    ended = scoped.filter(final_reports__isnull=True).select_related("workplace")
    due = sorted(
        (
            (gmo_final_report_due(end), end, found)
            for found in ended.prefetch_related("renewals").order_by("pk")
            if (end := gmo_end_day(found, found.renewals.all(), today)) is not None
        ),
        key=lambda row: (row[0], row[2].pk),
    )
    items = []
    for last, end, found in due[:WAITING_LIMIT]:
        when = "was due" if last < today else "is due"
        item = Item(
            Kind.GMO_FINAL_REPORT_DUE,
            found.lab_id,
            f"MŽP {found.reference} ({found.workplace.name})",
            f"Contained use ended on {end.isoformat()}: the final report to the ministry {when}"
            f" by {last.isoformat()} (act 78/2004 Sb., § 19 d))",
            end,
            Target.PERMITS,
            None,
            due=last,
        )
        items.append((item, len(due)))
    return items


def _quarantine_ends_to_notify(access: Access, today: date) -> list[tuple[Item, int]]:
    """The notices of the end of the quarantine activity ÚKZÚZ is owed (#162,
    lineage.quarantine_end): a permit ending within END_NOTICE_LEAD_DAYS that no other permit
    carries on, and a quarantine pest strain whose last material was destroyed. One query, two
    when a strain owes."""
    labs = access.labs_with(KIND_PERM[Kind.QUARANTINE_END_TO_NOTIFY])
    due = end_notices_due(labs, today)
    items: list[tuple[Item, int]] = []
    for d in due[:WAITING_LIMIT]:
        permit = f"ÚKZÚZ {d.authorisation.permit_reference}"
        if d.strain is None:
            subject = permit
            reason = (
                f"The quarantine activity under it ends on {d.ends_on.isoformat()}: notify ÚKZÚZ at"
                f" least a month before, by {d.notify_by.isoformat()} (ÚKZÚZ guide for"
                " confinement facilities)"
            )
        else:
            subject = f"{d.strain.accession_number or d.strain.name_as_received}, {permit}"
            reason = (
                f"The last material of this quarantine pest was destroyed on"
                f" {d.ends_on.isoformat()}: notify ÚKZÚZ of the end of the activity with it"
            )
        item = Item(
            Kind.QUARANTINE_END_TO_NOTIFY,
            d.authorisation.lab_id,
            subject,
            reason,
            d.since,
            Target.PERMITS,
            None,
            due=d.notify_by,
        )
        items.append((item, len(due)))
    return items


# Home warns a manager this many days before a GMO training runs out (#354, Mirek's decision of
# 2026-12-08: as the VRAT security training of #330).
GMO_TRAINING_WARN_DAYS = 30
NO_GMO_TRAINING = (
    "No GMO training from the last year: moves none of the lab's GMO and writes nothing in its"
    " diary until a training is recorded (act 78/2004 Sb., § 19 g))"
)


def _gmo_training_to_renew(access: Access, today: date) -> list[tuple[Item, int]]:
    """Members who handle the vials of a lab holding a GMO authorisation not ended (#354): those
    whose latest GMO training runs out within GMO_TRAINING_WARN_DAYS, and those with none that
    counts today, who move none of the lab's GMO. One item per member, for the managers. A member
    with no name is listed for the name first (gmo_handler_without_name)."""
    return _handler_training_to_renew(
        access,
        today,
        HandlerTraining(
            kind=TrainingKind.GMO,
            runs_out=Kind.GMO_TRAINING_RUNS_OUT,
            stopped=Kind.GMO_WORK_STOPPED,
            stopped_reason=NO_GMO_TRAINING,
            counts="The GMO training counts through {}",
            warn_days=GMO_TRAINING_WARN_DAYS,
            holds=Exists(
                GmoAuthorisation.objects.filter(lab=OuterRef("lab"), ended_on__isnull=True)
            ),
            named_only=True,
        ),
    )


# Home warns a manager this many days before a RAT security training runs out (#397: as the
# VRAT security training of #330 and the GMO training of #354).
RAT_TRAINING_WARN_DAYS = 30
NO_RAT_TRAINING = (
    "No RAT security training from the last year: handles none of the lab's RAT until a training"
    " is recorded (act 281/2002 Sb., § 17c(1) d))"
)


def _rat_training_to_renew(access: Access, today: date) -> list[tuple[Item, int]]:
    """Members who handle the vials of a lab holding a strain with an active RAT restriction
    (#397, the people with access to its RAT): those whose latest RAT security training runs out
    within RAT_TRAINING_WARN_DAYS, and those with none that counts today, who handle none of the
    lab's RAT. One item per member, for the managers."""
    return _handler_training_to_renew(
        access,
        today,
        HandlerTraining(
            kind=TrainingKind.RAT_SECURITY,
            runs_out=Kind.RAT_TRAINING_RUNS_OUT,
            stopped=Kind.RAT_WORK_STOPPED,
            stopped_reason=NO_RAT_TRAINING,
            counts="The RAT security training counts through {}",
            warn_days=RAT_TRAINING_WARN_DAYS,
            holds=Exists(
                StrainRestriction.objects.filter(
                    strain__lab=OuterRef("lab"),
                    kind=RestrictionKind.CZ_RAT,
                    ended_at__isnull=True,
                )
            ),
            named_only=False,
        ),
    )


@dataclass(frozen=True)
class HandlerTraining:
    """A yearly training every handler of a lab holding some material needs (#354 GMO, #397
    RAT): its kind, the two Home kinds, the texts, the warning days, which labs hold the material
    (an Exists on the membership's lab) and whether members without a name are left to another
    item."""

    kind: str
    runs_out: Kind
    stopped: Kind
    stopped_reason: str
    counts: str
    warn_days: int
    holds: Exists
    named_only: bool


def _handler_training_to_renew(
    access: Access, today: date, spec: HandlerTraining
) -> list[tuple[Item, int]]:
    """The handlers (technician and up, active) of the labs the person manages that hold the
    material: who run out within the warning days (the first to run out first), and who hold no
    training that counts today (the longest stopped first)."""
    lab_ids = access.labs_with(KIND_PERM[spec.stopped])
    if not lab_ids:
        return []
    soon: list[Item] = []
    stopped: list[Item] = []
    for member in _handlers(lab_ids, today, spec):
        item = _handler_renewal(member, today, spec)
        if item is not None:
            (soon if item.kind == spec.runs_out else stopped).append(item)
    soon.sort(key=lambda item: item.due or today)
    stopped.sort(key=lambda item: item.since)
    return [
        *((item, len(soon)) for item in soon[:WAITING_LIMIT]),
        *((item, len(stopped)) for item in stopped[:WAITING_LIMIT]),
    ]


def _handlers(lab_ids: frozenset[int], today: date, spec: HandlerTraining) -> QuerySet[Membership]:
    """The active handlers of `lab_ids` whose lab holds the material, each with the day of their
    latest training of the kind taken by `today` (`trained_on`, None without one), in the order
    they joined. One query."""
    latest = Subquery(
        Training.objects.filter(
            COUNTED_TRAINING,
            lab_id=OuterRef("lab_id"),
            user_id=OuterRef("user_id"),
            kind=spec.kind,
            trained_on__lte=today,
        )
        .order_by("-trained_on")
        .values("trained_on")[:1]
    )
    members = Membership.objects.filter(
        lab_id__in=lab_ids,
        role__in=[r for r in Role if role_has(r, Perm.HANDLE_VIALS)],
        user__is_active=True,
    ).filter(spec.holds)
    if spec.named_only:
        members = members.exclude(Q(user__first_name="") | Q(user__last_name=""))
    return members.annotate(trained_on=latest).select_related("user").order_by("created_at", "pk")


def _handler_renewal(member: Membership, today: date, spec: HandlerTraining) -> Item | None:
    """What Home says of one member: their work stopped (no training, or the latest ran out:
    waiting since the day after its year, or since they joined), their training runs out within
    the warning days (due its last day), or nothing."""
    subject = member.user.username
    trained_on: date | None = getattr(member, "trained_on", None)
    joined = czech_day(member.created_at)
    if trained_on is None:
        return _handler_stopped(member, subject, joined, spec)
    last = training_valid_until(trained_on)
    if last < today:
        return _handler_stopped(member, subject, max(joined, last + timedelta(days=1)), spec)
    if last > today + timedelta(days=spec.warn_days):
        return None
    return Item(
        spec.runs_out,
        member.lab_id,
        subject,
        spec.counts.format(last.isoformat()),
        trained_on,
        Target.LAB,
        None,
        due=last,
    )


def _handler_stopped(member: Membership, subject: str, since: date, spec: HandlerTraining) -> Item:
    return Item(spec.stopped, member.lab_id, subject, spec.stopped_reason, since, Target.LAB, None)


BORDER_TEXT = (
    "{what} {country} on {day}: notify SÚJB by {last} (act 281/2002 Sb., § 14(5), § 17b(1)),"
    " then record the day and the reference"
)


def _border_item(target: DistributionRequest | Deposit) -> Item:
    if isinstance(target, Deposit):
        day, what, country, subject = (
            target.received_on,
            "Came from",
            target.sent_from,
            target.name_as_received,
        )
        where, name = Target.DEPOSIT, target.public_id
    else:
        day, what, country, subject = (
            border.crossed_on(target),
            "Left for",
            target.destination_country,
            f"Request {target.label}",
        )
        where, name = Target.REQUEST, target.public_id
    last = border.sujb_last_day(day)
    reason = BORDER_TEXT.format(
        what=what, country=country, day=day.isoformat(), last=last.isoformat()
    )
    return Item(Kind.BORDER_NOTICE_OWED, target.lab_id, subject, reason, day, where, name, due=last)


def _border_notices_owed(access: Access) -> list[tuple[Item, int]]:
    """Requests shipped abroad and deposits sent from abroad with a VRAT or RAT whose notice to
    SÚJB is not recorded (#172, distribution.services.border), the oldest crossing first; at most
    WAITING_LIMIT of each, the total of both."""
    requests = _scoped(DistributionRequest, access, [Kind.BORDER_NOTICE_OWED])
    deposits = _scoped(Deposit, access, [Kind.BORDER_NOTICE_OWED])
    if requests is None or deposits is None:
        return []
    shipped = (
        border.exports_owed()
        .filter(pk__in=requests.values("pk"))
        .select_related("shipment")
        .order_by("shipment__shipped_at", "pk")
    )
    received = (
        border.imports_owed().filter(pk__in=deposits.values("pk")).order_by("received_on", "pk")
    )
    found: list[DistributionRequest | Deposit] = [
        *shipped[:WAITING_LIMIT],
        *received[:WAITING_LIMIT],
    ]
    total = len(found)
    if total >= WAITING_LIMIT:
        total = shipped.count() + received.count()
    return [(_border_item(t), total) for t in found]


def waiting(*, access: Access) -> list[Group]:
    """What waits for the person, by kind, oldest first in each."""
    today = permit_today()
    keeps = _keeper_labs(access)
    return _groups(
        [
            *_deposits(access),
            *_batches(access),
            *_requests(access),
            *_expiring(access, today),
            *_permits_without_agents(access, today),
            *_vials_under_ended_permits(access, today),
            *_rat_without_notice(access, today),
            *_health_notice_missing(access, today),
            *_diagnostic_cultures_due(access, today),
            *_gmo_without_authorisation(access, today),
            *_gmo_permits_expiring(access, today),
            *_vials_to_destroy(access),
            *_destructions_to_confirm(access),
            *_losses_to_report(access),
            *_escapes_to_notify(access),
            *_border_notices_owed(access),
            *_quarantine_ends_to_notify(access, today),
            *_register_to_sign(access, keeps),
            *_books_to_complete(access, keeps),
            *_books_to_hand_over(access, today),
            *_books_to_sign_statutory(access),
            *_gmo_diary_to_sign(access, keeps),
            *_gmo_handlers_without_name(access),
            *_vrat_access_to_renew(access, today),
            *_gmo_final_reports_due(access, today),
            *_gmo_training_to_renew(access, today),
            *_rat_training_to_renew(access, today),
        ]
    )


# My labs


class Action(StrEnum):
    """What Home offers to start, by role in the lab."""

    RECEIVE_DEPOSIT = "receive_deposit"
    RECORD_CHECK = "record_check"
    FIND_VIAL = "find_vial"
    ENTER_REQUEST = "enter_request"


ACTION_PERM: dict[Action, Perm] = {
    Action.RECEIVE_DEPOSIT: Perm.MANAGE_DEPOSITS,
    Action.RECORD_CHECK: Perm.HANDLE_VIALS,
    # Finding a vial is for taking it out of a box: bench work, like the scan on a box page.
    Action.FIND_VIAL: Perm.HANDLE_VIALS,
    Action.ENTER_REQUEST: Perm.MANAGE_DISTRIBUTION,
}


@dataclass
class LabFigures:
    lab: Lab
    role: Role
    strains: int = 0
    batches: dict[str, int] = field(default_factory=dict)
    vials_available: int = 0
    # Vials by state (#81), only where the person holds VIEW_LAB_FIGURES (managers), else None.
    vials: dict[str, int] | None = None
    free_positions: int = 0
    open_requests: int = 0
    # Only where the person decides on them (curators and up), else None: the lab tabs show them.
    requests_to_decide: int | None = None
    deposits_to_check: int | None = None
    actions: list[Action] = field(default_factory=list)


def _counts(rows: QuerySet[Any], key: str = "lab_id") -> dict[Any, int]:
    return {row[key]: row["n"] for row in rows}


def _vials_by_state(access: Access) -> dict[int, dict[str, int]]:
    """Every state with its count (0 for none) for each lab where the person holds
    VIEW_LAB_FIGURES (#81), one grouped query for all of them. A count is no location: regulated
    vials count like the others (ADR 0009 masks the place, lineage.selectors)."""
    labs = access.labs_with(Perm.VIEW_LAB_FIGURES)
    by_state = {lab_id: dict.fromkeys(VialStatus.values, 0) for lab_id in labs}
    if not by_state:
        return {}
    rows = Vial.objects.for_access(access, Perm.VIEW_LAB_FIGURES).values("lab_id", "status")
    for row in rows.annotate(n=Count("pk")).order_by():
        by_state[row["lab_id"]][row["status"]] = row["n"]
    return by_state


BY_LAB = ("lab_id",)


def _count_material(access: Access, figures: dict[int, LabFigures]) -> None:
    """The strains, the batches by status and the available vials of each lab, one grouped query
    each, as the person may see them."""
    strains = Strain.objects.for_access(access, Perm.VIEW_STRAINS).values(*BY_LAB)
    for lab_id, n in _counts(strains.annotate(n=Count("pk")).order_by()).items():
        figures[lab_id].strains = n
    batches = Batch.objects.for_access(access, Perm.VIEW_STRAINS).values("lab_id", "status")
    for row in batches.annotate(n=Count("pk")).order_by():
        figures[row["lab_id"]].batches[row["status"]] = row["n"]
    vials = Vial.objects.for_access(access, Perm.VIEW_STRAINS).filter(status=VialStatus.AVAILABLE)
    for lab_id, n in _counts(vials.values(*BY_LAB).annotate(n=Count("pk")).order_by()).items():
        figures[lab_id].vials_available = n


def _count_storage(access: Access, figures: dict[int, LabFigures]) -> None:
    """The vials by state, where the person holds VIEW_LAB_FIGURES, and the free positions."""
    for lab_id, states in _vials_by_state(access).items():
        figures[lab_id].vials = states
    for lab_id, n in free_positions(access=access).items():
        figures[lab_id].free_positions = n


def _count_requests(access: Access, figures: dict[int, LabFigures]) -> None:
    """The open requests of each lab, and the ones waiting for a decision where the person
    decides on them (else the figure stays None and the lab's tabs leave it out)."""
    requests = DistributionRequest.objects.for_access(access, Perm.VIEW_DISTRIBUTION)
    deciders = access.labs_with(KIND_PERM[Kind.REQUEST_TO_DECIDE])
    for row in (
        requests.filter(status__in=OPEN_REQUESTS)
        .values("lab_id", "status")
        .annotate(n=Count("pk"))
        .order_by()
    ):
        entry = figures[row["lab_id"]]
        entry.open_requests += row["n"]
        if row["status"] == RequestStatus.SUBMITTED and entry.lab.pk in deciders:
            entry.requests_to_decide = row["n"]
    for lab_id in deciders:
        figures[lab_id].requests_to_decide = figures[lab_id].requests_to_decide or 0


def _count_deposits(access: Access, figures: dict[int, LabFigures]) -> None:
    """The deposits still to check, where the person checks them (else the figure stays None)."""
    checkers = access.labs_with(KIND_PERM[Kind.DEPOSIT_RECEIVED])
    if not checkers:
        return
    deposits = Deposit.objects.for_access(access, KIND_PERM[Kind.DEPOSIT_RECEIVED]).filter(
        status__in=TO_CHECK
    )
    counted = _counts(deposits.values(*BY_LAB).annotate(n=Count("pk")).order_by())
    for lab_id in checkers:
        figures[lab_id].deposits_to_check = counted.get(lab_id, 0)


def _set_actions(access: Access, figures: dict[int, LabFigures]) -> None:
    """The actions the person may start in each lab: the screens show no other."""
    for entry in figures.values():
        entry.actions = [a for a in Action if access.can(ACTION_PERM[a], entry.lab.pk)]


def my_labs(*, access: Access) -> list[LabFigures]:
    """One entry per lab the person is in, by name, with the lab's figures as the person may see
    them. One step per group of figures, one grouped query per figure for all labs together."""
    labs = list(Lab.objects.for_access(access, Perm.VIEW_LAB).order_by("name", "pk"))
    if not labs:
        return []
    figures = {lab.pk: LabFigures(lab, access.roles[lab.pk]) for lab in labs}
    _count_material(access, figures)
    _count_storage(access, figures)
    _count_requests(access, figures)
    _count_deposits(access, figures)
    _set_actions(access, figures)
    return list(figures.values())


def _number(strain: Strain) -> str:
    return strain.accession_number or "A strain without a number"


def _one_line(text: str, limit: int = 120) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _and(words: list[str]) -> str:
    if len(words) <= 1:
        return "".join(words)
    return f"{', '.join(words[:-1])} or {words[-1]}"
