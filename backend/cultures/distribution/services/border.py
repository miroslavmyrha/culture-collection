"""Notices when regulated material crosses the Czech border (#172).

Every foreign recipient or sender counts, EU states included (Mirek's decision of 2026-12-08;
Q-SUJB-6, Q-MZP-3): distribution sends to EU states only (DestinationRefused), so every
shipment abroad crosses.

- A GMO leaving: the ministry is told "nejpozději 5 dnů před uskutečněním dovozu nebo vývozu"
  (act 78/2004 Sb., § 25(5)). The shipment is confirmed from the 5th day after the notice,
  counted by the administrative code (biosafety.policy.period_end, one count, #352): a notice
  made on 1 December lets the GMO leave from 6 December.
- A GMO coming in a deposit from abroad (Mirek's decision of 2026-12-09, the import of the same
  § 25(5)): the deposit is not accepted as a GMO strain until its notice to the ministry is
  recorded; a notice made fewer than 5 days before the receipt is recorded and marked late. The
  app learns that the material is a GMO when the deposit is accepted, so the gate stands there.
- A VRAT or RAT leaving or entering: SÚJB is told "do 5 dnů ode dne uskutečnění" (act 281/2002
  Sb., § 14(5), § 17b(1)): the last day is the 5th day after the crossing (period_end); Home
  lists it until the notice is recorded; a late notice is recorded and marked late, never
  refused. The crossing is the shipment's Czech day, or a deposit's received_on.
- The carrier of a VRAT is informed and that is documented (§ 13 i)): recorded on the
  preparation, required before a VRAT shipment is prepared and again before it is confirmed.
"""

from collections.abc import Sequence
from datetime import date, timedelta
from typing import TYPE_CHECKING

from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from cultures.audit.context import audited_atomic
from cultures.audit.events import Change, record_event
from cultures.audit.registry import BORDER_NOTICE_RECORDED, DEPOSIT_BORDER_NOTICE_RECORDED
from cultures.biosafety.models import RestrictionKind
from cultures.biosafety.policy import PERMIT_TIME_ZONE, period_end, permit_today
from cultures.core.constraints import save_arbitrated
from cultures.core.exceptions import Conflict, RuleViolation
from cultures.deposits.models import Deposit, DepositStatus
from cultures.labs.access import Access
from cultures.labs.locks import lock_lab, require_committed
from cultures.labs.permissions import Perm
from cultures.strains.models import Strain, StrainRestriction
from cultures.strains.selectors import regulating_restrictions
from cultures.users.names import signing_name

from ..models import (
    BORDER_NOTICE_ONE_PER_DEPOSIT,
    BORDER_NOTICE_ONE_PER_REQUEST,
    BorderNotice,
    BorderNoticeKind,
    DistributionRequest,
    RequestStatus,
    ShipmentPreparation,
)
from ._shared import REQUEST, _locked_request, normalised
from .errors import InvalidDistribution

if TYPE_CHECKING:  # strains.services imports this package
    from cultures.strains.services import RestrictionInput

HOME_COUNTRY = "CZ"
# The audit subject of a deposit, as deposits.services names it (no import: deposits imports this
# package through strains).
DEPOSIT = "deposit"
GMO_NOTICE_DAYS = 5  # act 78/2004 Sb., § 25(5)
SUJB_NOTICE_DAYS = 5  # act 281/2002 Sb., § 14(5), § 17b(1)
SUJB_KINDS = (RestrictionKind.CZ_VRAT, RestrictionKind.CZ_RAT)
REFERENCE_LENGTH = 100
CONTENT_LENGTH = 2000
CARRIER_LENGTH = 2000


class GmoNoticeRequired(RuleViolation):
    default_code = "gmo_border_notice_required"


class GmoImportNoticeRequired(RuleViolation):
    default_code = "gmo_import_notice_required"


class CarrierNotInformed(RuleViolation):
    default_code = "carrier_not_informed"
    default_detail = (
        "Record that the carrier was told the nature of a VRAT and its safe handling, and how"
        " that is documented (act 281/2002 Sb., § 13 i)): withdraw this preparation and prepare"
        " the shipment again with it."
    )


class BorderNoticeNotDue(RuleViolation):
    default_code = "border_notice_not_due"
    default_detail = "No notice of this kind is owed for it."


class BorderNoticed(Conflict):
    default_code = "border_notice_recorded"
    default_detail = "This notice is recorded already."


def abroad(country: str) -> bool:
    """A country other than the Czech Republic: every one counts, EU states included."""
    return bool(country) and country != HOME_COUNTRY


def _gmo(strains: list[Strain]) -> list[Strain]:
    ids = set(
        regulating_restrictions()
        .filter(strain__in=strains, kind=RestrictionKind.GMO)
        .values_list("strain_id", flat=True)
    )
    return [s for s in strains if s.pk in ids]


def gmo_leaves_from(notified_on: date) -> date:
    """The first day a GMO may leave after a notice made on `notified_on`: the 5th day after it."""
    return period_end(notified_on, GMO_NOTICE_DAYS)


def check_gmo_notice(locked: DistributionRequest, strains: list[Strain], today: date) -> None:
    """A GMO leaving for another state: its notice to the ministry is recorded and made at the
    latest 5 days before today (act 78/2004 Sb., § 25(5))."""
    gmo = _gmo(strains)
    if not gmo or not abroad(locked.destination_country):
        return
    names = ", ".join(str(s.accession_number) for s in gmo)
    notice = locked.border_notices.filter(kind=BorderNoticeKind.MINISTRY_GMO).first()
    if notice is None:
        raise GmoNoticeRequired(
            f"{names} leaves the Czech Republic for {locked.destination_country}: record the"
            " notice to the ministry, made at the latest 5 days before the GMO leaves (act"
            " 78/2004 Sb., § 25(5))."
        )
    first = gmo_leaves_from(notice.notified_on)
    if first > today:
        raise GmoNoticeRequired(
            f"The ministry was told on {notice.notified_on.isoformat()}: {names} may leave from"
            f" {first.isoformat()}, 5 days after the notice (act 78/2004 Sb., § 25(5))."
        )


def gmo_import_last_day(received_on: date) -> date:
    """The last day a notice to the ministry is in time for a GMO received on `received_on`: the
    day whose 5th day after it (policy.period_end) is the receipt (received on 6 December: 1
    December)."""
    return received_on - timedelta(days=GMO_NOTICE_DAYS)


def check_gmo_import_notice(deposit: Deposit, restrictions: Sequence["RestrictionInput"]) -> None:
    """A deposit from abroad accepted as a GMO: its notice to the ministry is recorded first
    (act 78/2004 Sb., § 25(5); decision of 2026-12-09)."""
    if not abroad(deposit.sent_from) or not any(
        r.kind == RestrictionKind.GMO for r in restrictions
    ):
        return
    noticed = BorderNotice.objects.filter(
        deposit=deposit, kind=BorderNoticeKind.MINISTRY_GMO_IMPORT
    ).exists()
    if not noticed:
        raise GmoImportNoticeRequired(
            f"{deposit.name_as_received} came from {deposit.sent_from} and is a GMO: record the"
            " notice to the ministry of its import, made at the latest 5 days before it came"
            " (act 78/2004 Sb., § 25(5)), before the deposit is accepted."
        )


def carrier_needed(strains: list[Strain]) -> bool:
    """A VRAT among the strains: its carrier is informed and that is documented (§ 13 i))."""
    return (
        regulating_restrictions().filter(strain__in=strains, kind=RestrictionKind.CZ_VRAT).exists()
    )


def check_carrier_input(strains: list[Strain], informed_on: date | None, information: str) -> None:
    """At the preparation of a VRAT shipment: when and how the carrier was informed."""
    if not carrier_needed(strains):
        return
    if informed_on is None:
        raise InvalidDistribution(
            "Give the day the carrier was told the nature of the VRAT and its safe handling"
            " (act 281/2002 Sb., § 13 i)).",
            code="required",
            attr="carrier_informed_on",
        )
    if informed_on > permit_today():
        raise InvalidDistribution("This date is in the future.", attr="carrier_informed_on")
    if not information:
        raise InvalidDistribution(
            "Say how informing the carrier is documented.",
            code="required",
            attr="carrier_information",
        )
    if len(information) > CARRIER_LENGTH:
        raise InvalidDistribution(
            f"At most {CARRIER_LENGTH} characters.", code="max_length", attr="carrier_information"
        )


def check_carrier_informed(prepared: ShipmentPreparation, strains: list[Strain]) -> None:
    """At the confirmation: the preparation holds the carrier's information for a VRAT (one
    prepared before #172 holds none)."""
    if carrier_needed(strains) and prepared.carrier_informed_on is None:
        raise CarrierNotInformed


def _crossing_listed(strain_path: str, moment_path: str) -> Exists:
    """A VRAT or RAT restriction of the strain at `strain_path` in force at `moment_path`."""
    return Exists(
        StrainRestriction.objects.filter(
            strain_id=OuterRef(strain_path),
            kind__in=SUJB_KINDS,
            created_at__lte=OuterRef(moment_path),
        ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=OuterRef(moment_path)))
    )


def exports_owed() -> QuerySet[DistributionRequest]:
    """Requests shipped abroad with a VRAT or RAT line on the day it left whose notice to SÚJB
    is not recorded. Home and the service read this one definition."""
    from ..models import RequestLine  # noqa: PLC0415 (a local name for the subquery)

    listed = Exists(
        RequestLine.objects.filter(request_id=OuterRef("pk")).filter(
            _crossing_listed("strain_id", "request__shipment__shipped_at")
        )
    )
    noticed = BorderNotice.objects.filter(
        kind=BorderNoticeKind.SUJB_EXPORT, request_id=OuterRef("pk")
    )
    return (
        DistributionRequest.objects.filter(status=RequestStatus.SHIPPED)
        .exclude(destination_country=HOME_COUNTRY)
        .filter(listed)
        .exclude(Exists(noticed))
    )


def imports_owed() -> QuerySet[Deposit]:
    """Deposits sent from abroad, accepted as a strain that is a VRAT or RAT at its acceptance,
    whose notice to SÚJB is not recorded. A deposit whose sending country is not recorded
    owes nothing (Deposit.sent_from)."""
    noticed = BorderNotice.objects.filter(
        kind=BorderNoticeKind.SUJB_IMPORT, deposit_id=OuterRef("pk")
    )
    return (
        Deposit.objects.filter(status=DepositStatus.ACCEPTED)
        .exclude(sent_from="")
        .exclude(sent_from=HOME_COUNTRY)
        .filter(_crossing_listed("strain_id", "decided_at"))
        .exclude(Exists(noticed))
    )


def crossed_on(target: DistributionRequest | Deposit) -> date:
    """The Czech day the material crossed: the shipment's, or the deposit's received_on."""
    if isinstance(target, Deposit):
        return target.received_on
    return target.shipment.shipped_at.astimezone(PERMIT_TIME_ZONE).date()


def sujb_last_day(crossed: date) -> date:
    return period_end(crossed, SUJB_NOTICE_DAYS)


def _checked_text(
    reference: str, content: str, notified_on: date, *, ministry: bool
) -> tuple[str, str]:
    reference = normalised(reference)
    if not reference:
        raise InvalidDistribution(
            "Give the reference the authority gave the notice.", code="required", attr="reference"
        )
    if len(reference) > REFERENCE_LENGTH:
        raise InvalidDistribution(
            f"At most {REFERENCE_LENGTH} characters.", code="max_length", attr="reference"
        )
    if notified_on > permit_today():
        raise InvalidDistribution("This date is in the future.", attr="notified_on")
    content = content.strip()
    if ministry and not content:
        raise InvalidDistribution(
            "Say what the notice told the ministry: the kind and quantity of the GMOs and the"
            " expected exit or entry point (act 78/2004 Sb., § 25(5)).",
            code="required",
            attr="content",
        )
    if not ministry and content:
        raise InvalidDistribution("A notice to SÚJB records no content here.", attr="content")
    if len(content) > CONTENT_LENGTH:
        raise InvalidDistribution(
            f"At most {CONTENT_LENGTH} characters.", code="max_length", attr="content"
        )
    return reference, content


def _record(
    access: Access,
    *,
    kind: str,
    lab_id: int,
    notified_on: date,
    reference: str,
    content: str,
    last_day: date | None,
    request: DistributionRequest | None = None,
    deposit: Deposit | None = None,
) -> BorderNotice:
    notice = BorderNotice(
        lab_id=lab_id,
        kind=kind,
        request=request,
        deposit=deposit,
        notified_on=notified_on,
        reference=reference,
        content=content,
        last_day=last_day,
        late=last_day is not None and notified_on > last_day,
        recorded_by=access.user,
        recorded_by_name=signing_name(access.user),
        recorded_at=timezone.now(),
    )
    save_arbitrated(
        notice,
        {
            BORDER_NOTICE_ONE_PER_REQUEST: BorderNoticed(),
            BORDER_NOTICE_ONE_PER_DEPOSIT: BorderNoticed(),
        },
    )
    record_event(
        DEPOSIT_BORDER_NOTICE_RECORDED if deposit is not None else BORDER_NOTICE_RECORDED,
        Change(
            DEPOSIT if deposit is not None else REQUEST,
            (deposit or request).public_id,  # type: ignore[union-attr]
            {
                "border_notice": [None, str(notice.public_id)],
                "kind": [None, kind],
                "notified_on": [None, notified_on.isoformat()],
                "reference": [None, reference],
                "content": [None, content],
                "last_day": [None, last_day.isoformat() if last_day else None],
                "late": [None, notice.late],
            },
            lab_id=lab_id,
        ),
    )
    return notice


def request_border_notice(
    *,
    access: Access,
    request: DistributionRequest,
    kind: str,
    notified_on: date,
    reference: str,
    content: str = "",
) -> BorderNotice:
    """Records the notice of a request crossing the border: to the ministry before a GMO leaves,
    or to SÚJB after a VRAT or RAT left."""
    if kind not in (BorderNoticeKind.MINISTRY_GMO, BorderNoticeKind.SUJB_EXPORT):
        raise InvalidDistribution("Choose the notice to the ministry or to SÚJB.", attr="kind")
    ministry = kind == BorderNoticeKind.MINISTRY_GMO
    reference, content = _checked_text(reference, content, notified_on, ministry=ministry)
    with audited_atomic():
        locked = _locked_request(access, request, Perm.MANAGE_DISTRIBUTION)
        strains = list(Strain.objects.filter(request_lines__request=locked).distinct())
        if ministry:
            if locked.status == RequestStatus.SHIPPED or not abroad(locked.destination_country):
                raise BorderNoticeNotDue
            if not _gmo(strains):
                raise BorderNoticeNotDue
            last_day = None
        else:
            if not exports_owed().filter(pk=locked.pk).exists():
                raise BorderNoticeNotDue
            crossed = crossed_on(locked)
            if notified_on < crossed:
                raise InvalidDistribution(
                    "The notice is not dated before the shipment left.", attr="notified_on"
                )
            last_day = sujb_last_day(crossed)
        return _record(
            access,
            kind=kind,
            lab_id=locked.lab_id,
            notified_on=notified_on,
            reference=reference,
            content=content,
            last_day=last_day,
            request=locked,
        )


UNDECIDED = (DepositStatus.RECEIVED, DepositStatus.CHECKING)


def gmo_import_open(deposit: Deposit) -> bool:
    """A deposit from abroad not decided yet, without a notice to the ministry of a GMO import:
    one may be recorded (the acceptance as a GMO asks it)."""
    return (
        abroad(deposit.sent_from)
        and deposit.status in UNDECIDED
        and not BorderNotice.objects.filter(
            deposit=deposit, kind=BorderNoticeKind.MINISTRY_GMO_IMPORT
        ).exists()
    )


def _import_last_day(locked: Deposit, kind: str, notified_on: date) -> date:
    """The last day of a deposit's notice, or BorderNoticeNotDue when it owes none now."""
    if kind == BorderNoticeKind.MINISTRY_GMO_IMPORT:
        if not abroad(locked.sent_from) or locked.status not in UNDECIDED:
            raise BorderNoticeNotDue
        return gmo_import_last_day(locked.received_on)
    if not imports_owed().filter(pk=locked.pk).exists():
        raise BorderNoticeNotDue
    if notified_on < locked.received_on:
        raise InvalidDistribution(
            "The notice is not dated before the deposit arrived.", attr="notified_on"
        )
    return sujb_last_day(locked.received_on)


def deposit_border_notice(
    *,
    access: Access,
    deposit: Deposit,
    notified_on: date,
    reference: str,
    kind: str = BorderNoticeKind.SUJB_IMPORT,
    content: str = "",
) -> BorderNotice:
    """Records the notice of a deposit that came from abroad: to SÚJB after a VRAT or RAT
    entered, or to the ministry of a GMO import before the deposit is accepted."""
    if kind not in (BorderNoticeKind.SUJB_IMPORT, BorderNoticeKind.MINISTRY_GMO_IMPORT):
        raise InvalidDistribution("Choose the notice to SÚJB or to the ministry.", attr="kind")
    ministry = kind == BorderNoticeKind.MINISTRY_GMO_IMPORT
    reference, content = _checked_text(reference, content, notified_on, ministry=ministry)
    with audited_atomic():
        lock_lab(deposit.lab_id)
        require_committed(access, deposit.lab_id, Perm.MANAGE_DEPOSITS)
        locked = Deposit.objects.select_for_update().get(pk=deposit.pk)
        return _record(
            access,
            kind=kind,
            lab_id=locked.lab_id,
            notified_on=notified_on,
            reference=reference,
            content=content,
            last_day=_import_last_day(locked, kind, notified_on),
            deposit=locked,
        )


def _export_due(request: DistributionRequest, kinds: set[str]) -> list[dict[str, object]]:
    if BorderNoticeKind.SUJB_EXPORT in kinds or not exports_owed().filter(pk=request.pk).exists():
        return []
    return [{"kind": BorderNoticeKind.SUJB_EXPORT, "last_day": sujb_last_day(crossed_on(request))}]


OPEN_TO_SHIP = (
    RequestStatus.SUBMITTED,
    RequestStatus.APPROVED,
    RequestStatus.AWAITING_CONFIRMATION,
)


def _ministry_due(request: DistributionRequest, kinds: set[str]) -> list[dict[str, object]]:
    if request.status not in OPEN_TO_SHIP or BorderNoticeKind.MINISTRY_GMO in kinds:
        return []
    strains = list(Strain.objects.filter(request_lines__request=request).distinct())
    return [{"kind": BorderNoticeKind.MINISTRY_GMO, "last_day": None}] if _gmo(strains) else []


def request_due(request: DistributionRequest) -> list[dict[str, object]]:
    """The notices of crossing the border a request owes now: to the ministry while a GMO
    request bound abroad is not shipped and no notice is recorded, to SÚJB after a VRAT or RAT
    left until its notice is recorded. Reads the prefetched `border_notice_list` when present."""
    if not abroad(request.destination_country):
        return []
    notices = vars(request).get("border_notice_list")
    if notices is None:
        notices = list(request.border_notices.all())
    kinds = {n.kind for n in notices}
    if request.status == RequestStatus.SHIPPED:
        return _export_due(request, kinds)
    return _ministry_due(request, kinds)


def deposit_due(deposit: Deposit) -> date | None:
    """The last day of the notice to SÚJB a deposit from abroad owes now, else None."""
    if not abroad(deposit.sent_from) or not imports_owed().filter(pk=deposit.pk).exists():
        return None
    return sujb_last_day(deposit.received_on)
