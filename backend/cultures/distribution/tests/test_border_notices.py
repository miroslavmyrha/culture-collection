"""Notices when regulated material crosses the Czech border (#172): a GMO leaves only after its
notice to the ministry, made at the latest 5 days before (act 78/2004 Sb., § 25(5)); SÚJB is told
within 5 days after a VRAT or RAT left or entered (act 281/2002 Sb., § 14(5), § 17b(1)), a late
notice recorded and marked; the carrier of a VRAT is informed and that is documented (§ 13 i)).
Every foreign recipient or sender counts, EU states included (Mirek's decision of 2026-12-08)."""

from datetime import date, timedelta
from typing import Any

import pytest
import time_machine
from django.db import IntegrityError, transaction
from django.utils import timezone

from cultures.audit.models import AuditEvent
from cultures.biosafety.policy import PERMIT_TIME_ZONE, period_end, permit_today
from cultures.core.testing import logged_in
from cultures.deposits import services as deposits
from cultures.deposits.models import Deposit
from cultures.deposits.tests.support import GMO, MakeDeposit, facts
from cultures.distribution import services
from cultures.distribution.models import (
    BorderNotice,
    BorderNoticeKind,
    ClassificationBasis,
    DistributionRequest,
    PackingInstruction,
    PermitKind,
    Requester,
    TransportClass,
)
from cultures.distribution.services import border
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.overview.selectors import Kind, waiting
from cultures.strains.models import Strain
from cultures.strains.tests.conftest import VRAT
from cultures.taxonomy.models import Taxon
from cultures.users.models import User
from cultures.users.names import full_name

from .support import (
    REQUESTS_URL,
    MakeRequester,
    Supply,
    accept_mtas,
    add_permit,
    approve,
    as_actor,
    confirm,
    prepare,
    submit,
)
from .test_services import refused
from .test_shipment import RAT

pytestmark = pytest.mark.django_db

GMO_SHIPMENT: dict[str, Any] = {
    "transport_class": TransportClass.UN3245,
    "classification_basis": ClassificationBasis.GMO_NOT_INFECTIOUS,
    "packing_instruction": PackingInstruction.P904,
}
CARRIER: dict[str, Any] = {
    "carrier_informed_on": date(2026, 10, 2),
    "carrier_information": "The courier signed the VRAT handling sheet (invented example).",
}
GMO_CONTENT = "1 vial of E. coli K-12 pUC19 (test GMO), leaving at Rozvadov (invented example)."


@pytest.fixture
def abroad(make_requester: MakeRequester) -> Requester:
    """A recipient in Germany: inside the EU, still across the Czech border."""
    return make_requester(country="DE", registration_number="DE123456789")


def approved_for(
    strain: Strain,
    kind: PermitKind,
    *,
    curator: User,
    approver: User,
    lab: Lab,
    requester: Requester,
) -> DistributionRequest:
    add_permit(curator, requester, kind)
    request = submit(curator, lab, requester, [(strain, 1)])
    accept_mtas(curator, request)
    return approve(approver, request, "The recipient holds its permit (invented example).")


def notice(
    actor: User, request: DistributionRequest, kind: str, notified_on: date, **changes: Any
) -> BorderNotice:
    values: dict[str, Any] = {
        "reference": f"REF-{kind}-{notified_on.isoformat()}",
        "content": GMO_CONTENT if kind == BorderNoticeKind.MINISTRY_GMO else "",
        **changes,
    }
    with as_actor(actor):
        return border.request_border_notice(
            access=access_for(actor), request=request, kind=kind, notified_on=notified_on, **values
        )


# A GMO leaving: the notice to the ministry, at the latest 5 days before.


@pytest.mark.rule("R-BORDER-01")
def test_a_gmo_leaves_only_5_days_after_its_notice_to_the_ministry(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = approved_for(
        supply(mockia, restrictions=[GMO], vials=6),
        PermitKind.GMO_CONTAINED_USE,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=abroad,
    )
    prepare(curator, request, **GMO_SHIPMENT)
    error = refused(
        border.GmoNoticeRequired, "gmo_border_notice_required", lambda: confirm(manager, request)
    )
    assert "record the notice to the ministry, made at the latest 5 days before" in error.detail
    today = permit_today()
    notice(manager, request, BorderNoticeKind.MINISTRY_GMO, today - timedelta(days=4))
    error = refused(
        border.GmoNoticeRequired, "gmo_border_notice_required", lambda: confirm(manager, request)
    )
    assert error.detail.startswith(
        f"The ministry was told on {(today - timedelta(days=4)).isoformat()}:"
    )
    assert f"may leave from {(today + timedelta(days=1)).isoformat()}" in error.detail


@pytest.mark.rule("R-BORDER-01")
def test_a_notice_5_days_before_lets_the_gmo_leave(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = approved_for(
        supply(mockia, restrictions=[GMO], vials=6),
        PermitKind.GMO_CONTAINED_USE,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=abroad,
    )
    prepare(curator, request, **GMO_SHIPMENT)
    notice(manager, request, BorderNoticeKind.MINISTRY_GMO, permit_today() - timedelta(days=5))
    assert confirm(manager, request).status == "shipped"
    assert border.request_due(DistributionRequest.objects.get(pk=request.pk)) == []


def test_the_five_days_count_from_the_day_after_the_notice() -> None:
    """The administrative code: the notice's day is not counted (policy.period_end)."""
    assert border.gmo_leaves_from(date(2026, 12, 1)) == date(2026, 12, 6)
    assert border.sujb_last_day(date(2026, 12, 1)) == date(2026, 12, 6)


@pytest.mark.rule("R-BORDER-01")
def test_a_gmo_staying_in_the_czech_republic_needs_no_notice(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = approved_for(
        supply(mockia, restrictions=[GMO], vials=6),
        PermitKind.GMO_CONTAINED_USE,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=requester,
    )
    prepare(curator, request, **GMO_SHIPMENT)
    assert border.request_due(request) == []
    assert confirm(manager, request).status == "shipped"


@pytest.mark.rule("R-BORDER-01")
def test_the_notice_to_the_ministry_says_what_and_is_owed_only_for_a_gmo_abroad(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    gmo = approved_for(
        supply(mockia, restrictions=[GMO], vials=6),
        PermitKind.GMO_CONTAINED_USE,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=abroad,
    )
    assert border.request_due(gmo) == [{"kind": BorderNoticeKind.MINISTRY_GMO, "last_day": None}]
    error = refused(
        services.InvalidDistribution,
        "required",
        lambda: notice(manager, gmo, BorderNoticeKind.MINISTRY_GMO, permit_today(), content=""),
        attr="content",
    )
    assert error.detail.startswith("Say what the notice told the ministry")
    refused(
        services.InvalidDistribution,
        "invalid",
        lambda: notice(
            manager, gmo, BorderNoticeKind.MINISTRY_GMO, permit_today() + timedelta(days=1)
        ),
        attr="notified_on",
    )
    plain = approved_for(
        supply(vials=6),
        PermitKind.SUJB_RAT_NOTICE,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=abroad,
    )
    refused(
        border.BorderNoticeNotDue,
        "border_notice_not_due",
        lambda: notice(manager, plain, BorderNoticeKind.MINISTRY_GMO, permit_today()),
    )
    made = notice(manager, gmo, BorderNoticeKind.MINISTRY_GMO, permit_today())
    assert (made.recorded_by_name, made.content, made.last_day, made.late) == (
        full_name(manager),
        GMO_CONTENT,
        None,
        False,
    )
    refused(
        border.BorderNoticed,
        "border_notice_recorded",
        lambda: notice(manager, gmo, BorderNoticeKind.MINISTRY_GMO, permit_today()),
    )
    event = AuditEvent.objects.get(event_type="border_notice_recorded")
    assert event.changes["kind"] == [None, BorderNoticeKind.MINISTRY_GMO]


# The carrier of a VRAT.


@pytest.mark.rule("R-BORDER-03")
def test_a_vrat_shipment_records_how_its_carrier_was_informed(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = approved_for(
        supply(mockia, restrictions=[VRAT], vials=6),
        PermitKind.SUJB_VRAT,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=requester,
    )
    error = refused(
        services.InvalidDistribution,
        "required",
        lambda: prepare(curator, request, carrier_informed_on=None, carrier_information=""),
        attr="carrier_informed_on",
    )
    assert "§ 13 i)" in error.detail
    refused(
        services.InvalidDistribution,
        "required",
        lambda: prepare(
            curator, request, carrier_informed_on=date(2026, 10, 2), carrier_information=""
        ),
        attr="carrier_information",
    )
    refused(
        services.InvalidDistribution,
        "invalid",
        lambda: prepare(
            curator,
            request,
            **{**CARRIER, "carrier_informed_on": permit_today() + timedelta(days=1)},
        ),
        attr="carrier_informed_on",
    )
    prepare(
        curator,
        request,
        **{**CARRIER, "carrier_information": f"  {CARRIER['carrier_information']}  "},
    )
    preparation = request.preparations.get()
    assert (preparation.carrier_informed_on, preparation.carrier_information) == (
        CARRIER["carrier_informed_on"],
        CARRIER["carrier_information"],
    )
    # The step's event says when and how the carrier was told (#391).
    prepared = AuditEvent.objects.get(event_type="request_shipment_prepared")
    assert prepared.changes["carrier_informed_on"] == [None, "2026-10-02"]
    assert prepared.changes["carrier_information"] == [None, CARRIER["carrier_information"]]
    assert confirm(manager, request).status == "shipped"


def test_a_shipment_without_a_vrat_keeps_no_carrier_information(
    *,
    curator: User,
    approver: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = approved_for(
        supply(mockia, restrictions=[RAT], vials=6),
        PermitKind.SUJB_RAT_NOTICE,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=requester,
    )
    prepare(curator, request, **CARRIER)
    preparation = request.preparations.get()
    assert (preparation.carrier_informed_on, preparation.carrier_information) == (None, "")
    changes = AuditEvent.objects.get(event_type="request_shipment_prepared").changes
    assert not {"carrier_informed_on", "carrier_information"} & set(changes)


@pytest.mark.rule("R-BORDER-03")
def test_a_vrat_preparation_without_carrier_information_is_not_confirmed(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    """One prepared before #172 holds none: it is withdrawn and prepared again."""
    request = approved_for(
        supply(mockia, restrictions=[VRAT], vials=6),
        PermitKind.SUJB_VRAT,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=requester,
    )
    prepare(curator, request, **CARRIER)
    preparation = request.preparations.get()
    preparation.carrier_informed_on = None
    error = border.CarrierNotInformed
    strains = list(Strain.objects.filter(request_lines__request=request))
    with pytest.raises(error) as raised:
        border.check_carrier_informed(preparation, strains)
    assert raised.value.code == "carrier_not_informed"


# SÚJB, within 5 days after a VRAT or RAT left or entered.


def shipped_rat_abroad(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> DistributionRequest:
    request = approved_for(
        supply(mockia, restrictions=[RAT], vials=6),
        PermitKind.SUJB_RAT_NOTICE,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=abroad,
    )
    prepare(curator, request)
    return confirm(manager, request)


@pytest.mark.rule("R-BORDER-02")
def test_a_rat_shipped_abroad_owes_its_notice_to_sujb_and_home_shows_it(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = shipped_rat_abroad(
        curator=curator,
        approver=approver,
        manager=manager,
        lab=lab,
        abroad=abroad,
        supply=supply,
        mockia=mockia,
    )
    shipped = request.shipment.shipped_at.astimezone(PERMIT_TIME_ZONE).date()
    last = shipped + timedelta(days=5)
    assert border.request_due(DistributionRequest.objects.get(pk=request.pk)) == [
        {"kind": BorderNoticeKind.SUJB_EXPORT, "last_day": last}
    ]
    groups = {g.kind: g for g in waiting(access=access_for(manager))}
    item = groups[Kind.BORDER_NOTICE_OWED].items[0]
    assert (item.subject, item.due, item.target_id) == (
        f"Request {request.label}",
        last,
        request.public_id,
    )
    assert item.reason == (
        f"Left for DE on {shipped.isoformat()}: notify SÚJB by {last.isoformat()} (act 281/2002"
        " Sb., § 14(5), § 17b(1)), then record the day and the reference"
    )
    made = notice(manager, request, BorderNoticeKind.SUJB_EXPORT, shipped)
    assert (made.last_day, made.late) == (last, False)
    assert Kind.BORDER_NOTICE_OWED not in {g.kind for g in waiting(access=access_for(manager))}


@pytest.mark.rule("R-BORDER-02")
def test_a_late_notice_to_sujb_is_recorded_and_marked_late(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = shipped_rat_abroad(
        curator=curator,
        approver=approver,
        manager=manager,
        lab=lab,
        abroad=abroad,
        supply=supply,
        mockia=mockia,
    )
    with time_machine.travel(timezone.now() + timedelta(days=7), tick=False):
        made = notice(manager, request, BorderNoticeKind.SUJB_EXPORT, permit_today())
    assert made.late is True
    assert made.notified_on > made.last_day  # type: ignore[operator]


@pytest.mark.rule("R-BORDER-02")
def test_a_notice_to_sujb_is_not_dated_before_the_shipment_and_is_owed_only_once_shipped(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = approved_for(
        supply(mockia, restrictions=[RAT], vials=6),
        PermitKind.SUJB_RAT_NOTICE,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=abroad,
    )
    refused(
        border.BorderNoticeNotDue,
        "border_notice_not_due",
        lambda: notice(manager, request, BorderNoticeKind.SUJB_EXPORT, permit_today()),
    )
    prepare(curator, request)
    confirm(manager, request)
    refused(
        services.InvalidDistribution,
        "invalid",
        lambda: notice(
            manager, request, BorderNoticeKind.SUJB_EXPORT, permit_today() - timedelta(days=1)
        ),
        attr="notified_on",
    )


@pytest.mark.rule("R-BORDER-02")
def test_a_rat_shipped_within_the_czech_republic_owes_nothing(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    requester: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = approved_for(
        supply(mockia, restrictions=[RAT], vials=6),
        PermitKind.SUJB_RAT_NOTICE,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=requester,
    )
    prepare(curator, request)
    confirm(manager, request)
    assert not border.exports_owed().filter(pk=request.pk).exists()


@pytest.mark.rule("R-BORDER-02")
def test_a_rat_deposited_from_abroad_owes_its_notice_to_sujb(
    *, manager: User, supply: Supply, mockia: Taxon
) -> None:
    strain = supply(mockia, restrictions=[RAT], sent_from="AT", received_on=date(2026, 10, 1))
    deposit = Deposit.objects.get(strain=strain)
    assert border.deposit_due(deposit) == date(2026, 10, 6)
    groups = {g.kind: g for g in waiting(access=access_for(manager))}
    item = groups[Kind.BORDER_NOTICE_OWED].items[0]
    assert (item.target_id, item.due) == (deposit.public_id, date(2026, 10, 6))
    assert item.reason.startswith("Came from AT on 2026-10-01: notify SÚJB by 2026-10-06")
    with as_actor(manager):
        made = border.deposit_border_notice(
            access=access_for(manager),
            deposit=deposit,
            notified_on=date(2026, 10, 9),
            reference="SÚJB/2026/IMP/1 (invented example)",
        )
    assert (made.kind, made.last_day, made.late, made.recorded_by_name) == (
        BorderNoticeKind.SUJB_IMPORT,
        date(2026, 10, 6),
        True,
        full_name(manager),
    )
    assert border.deposit_due(deposit) is None


@pytest.mark.rule("R-BORDER-02")
def test_a_deposit_from_home_or_of_unrecorded_origin_owes_nothing(
    *, supply: Supply, mockia: Taxon
) -> None:
    home = Deposit.objects.get(strain=supply(mockia, restrictions=[RAT], sent_from="CZ"))
    unknown = Deposit.objects.get(strain=supply(mockia, restrictions=[RAT]))
    plain = Deposit.objects.get(strain=supply(mockia, sent_from="DE"))
    assert not border.imports_owed().filter(pk__in=[home.pk, unknown.pk, plain.pk]).exists()


def test_a_border_notice_never_changes(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = shipped_rat_abroad(
        curator=curator,
        approver=approver,
        manager=manager,
        lab=lab,
        abroad=abroad,
        supply=supply,
        mockia=mockia,
    )
    made = notice(manager, request, BorderNoticeKind.SUJB_EXPORT, permit_today())
    with pytest.raises(IntegrityError), transaction.atomic():
        BorderNotice.objects.filter(pk=made.pk).update(reference="Changed")
    with pytest.raises(IntegrityError), transaction.atomic():
        BorderNotice.objects.filter(pk=made.pk).delete()


def test_a_person_without_a_name_records_no_notice(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = shipped_rat_abroad(
        curator=curator,
        approver=approver,
        manager=manager,
        lab=lab,
        abroad=abroad,
        supply=supply,
        mockia=mockia,
    )
    User.objects.filter(pk=manager.pk).update(first_name="", last_name="")
    manager.refresh_from_db()
    with pytest.raises(Exception) as raised:
        notice(manager, request, BorderNoticeKind.SUJB_EXPORT, permit_today())
    assert getattr(raised.value, "code", None) == "name_missing"


def test_the_api_records_a_notice_and_shows_what_is_owed(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = shipped_rat_abroad(
        curator=curator,
        approver=approver,
        manager=manager,
        lab=lab,
        abroad=abroad,
        supply=supply,
        mockia=mockia,
    )
    client = logged_in(manager)
    url = f"{REQUESTS_URL}{request.public_id}/"
    detail = client.get(url).json()
    assert [d["kind"] for d in detail["border_due"]] == [BorderNoticeKind.SUJB_EXPORT]
    response = client.post(
        f"{url}border-notice/",
        {
            "kind": BorderNoticeKind.SUJB_EXPORT,
            "notified_on": permit_today().isoformat(),
            "reference": "SÚJB/2026/EXP/7 (invented example)",
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["border_due"] == []
    assert [(n["kind"], n["late"], n["recorded_by_name"]) for n in body["border_notices"]] == [
        (BorderNoticeKind.SUJB_EXPORT, False, full_name(manager))
    ]


@pytest.mark.parametrize(
    ("changes", "code", "attr", "text"),
    [
        ({"reference": "  "}, "required", "reference", "Give the reference the authority gave"),
        ({"reference": "R" * 101}, "max_length", "reference", "At most 100 characters."),
        ({"content": "1 vial (invented)."}, "invalid", "content", "A notice to SÚJB records no"),
    ],
)
def test_the_text_of_a_notice_to_sujb_is_checked(
    *,
    changes: dict[str, Any],
    code: str,
    attr: str,
    text: str,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    request = shipped_rat_abroad(
        curator=curator,
        approver=approver,
        manager=manager,
        lab=lab,
        abroad=abroad,
        supply=supply,
        mockia=mockia,
    )
    error = refused(
        services.InvalidDistribution,
        code,
        lambda: notice(manager, request, BorderNoticeKind.SUJB_EXPORT, permit_today(), **changes),
        attr=attr,
    )
    assert error.detail.startswith(text)
    assert not BorderNotice.objects.exists()


def test_what_the_notice_to_the_ministry_said_has_a_limit(
    *,
    curator: User,
    approver: User,
    manager: User,
    lab: Lab,
    abroad: Requester,
    supply: Supply,
    mockia: Taxon,
) -> None:
    gmo = approved_for(
        supply(mockia, restrictions=[GMO], vials=6),
        PermitKind.GMO_CONTAINED_USE,
        curator=curator,
        approver=approver,
        lab=lab,
        requester=abroad,
    )
    error = refused(
        services.InvalidDistribution,
        "max_length",
        lambda: notice(
            manager, gmo, BorderNoticeKind.MINISTRY_GMO, permit_today(), content="x" * 2001
        ),
        attr="content",
    )
    assert error.detail == "At most 2000 characters."
    made = notice(manager, gmo, BorderNoticeKind.MINISTRY_GMO, permit_today(), content="x" * 2000)
    assert len(made.content) == 2000


# A GMO deposited from abroad: an import, the notice to the ministry at the latest 5 days before
# it came (Mirek's decision of 2026-12-09).

GMO_IMPORT = "1 vial of E. coli K-12 pUC19 (test GMO), entering at Rozvadov (invented example)."


def import_notice(actor: User, deposit: Deposit, notified_on: date, **changes: Any) -> BorderNotice:
    values: dict[str, Any] = {
        "reference": f"MZP/IMP/{notified_on.isoformat()}",
        "content": GMO_IMPORT,
        **changes,
    }
    with as_actor(actor):
        return border.deposit_border_notice(
            access=access_for(actor),
            deposit=deposit,
            kind=BorderNoticeKind.MINISTRY_GMO_IMPORT,
            notified_on=notified_on,
            **values,
        )


def accept_gmo(actor: User, deposit: Deposit, mockia: Taxon) -> Deposit:
    with as_actor(actor):
        return deposits.deposit_accept(
            access=access_for(actor), deposit=deposit, facts=facts(mockia, restrictions=[GMO])
        )


@pytest.mark.rule("R-BORDER-04")
def test_a_gmo_from_abroad_is_not_accepted_before_its_notice_to_the_ministry(
    *, curator: User, manager: User, make_deposit: MakeDeposit, mockia: Taxon
) -> None:
    deposit = make_deposit("checking", sent_from="AT", received_on=date(2026, 10, 6))
    assert border.gmo_import_open(deposit)
    error = refused(
        border.GmoImportNoticeRequired,
        "gmo_import_notice_required",
        lambda: accept_gmo(curator, deposit, mockia),
    )
    assert error.detail == (
        "Testella exempli D1 came from AT and is a GMO: record the notice to the ministry of its"
        " import, made at the latest 5 days before it came (act 78/2004 Sb., § 25(5)), before"
        " the deposit is accepted."
    )
    made = import_notice(manager, deposit, date(2026, 10, 1))
    assert (made.last_day, made.late, made.content) == (date(2026, 10, 1), False, GMO_IMPORT)
    assert not border.gmo_import_open(deposit)
    assert accept_gmo(curator, deposit, mockia).status == "accepted"


@pytest.mark.rule("R-BORDER-04")
def test_a_notice_fewer_than_5_days_before_the_receipt_is_recorded_late(
    *, curator: User, manager: User, make_deposit: MakeDeposit, mockia: Taxon
) -> None:
    deposit = make_deposit("checking", sent_from="AT", received_on=date(2026, 10, 6))
    made = import_notice(manager, deposit, date(2026, 10, 2))
    assert (made.last_day, made.late) == (date(2026, 10, 1), True)
    assert accept_gmo(curator, deposit, mockia).status == "accepted"
    event = AuditEvent.objects.get(event_type="deposit_border_notice_recorded")
    assert event.changes["late"] == [None, True]


def test_the_last_day_of_an_import_notice_is_counted_back_by_the_administrative_code() -> None:
    last = border.gmo_import_last_day(date(2026, 12, 6))
    assert (last, period_end(last, 5)) == (date(2026, 12, 1), date(2026, 12, 6))


@pytest.mark.rule("R-BORDER-04")
def test_a_gmo_from_home_needs_no_notice_and_a_decided_deposit_takes_none(
    *, curator: User, manager: User, make_deposit: MakeDeposit, mockia: Taxon
) -> None:
    home = make_deposit("checking", sent_from="CZ")
    assert not border.gmo_import_open(home)
    assert accept_gmo(curator, home, mockia).status == "accepted"
    refused(
        border.BorderNoticeNotDue,
        "border_notice_not_due",
        lambda: import_notice(manager, home, date(2026, 10, 1)),
    )
    decided = make_deposit("rejected", sent_from="AT")
    assert not border.gmo_import_open(decided)
    refused(
        border.BorderNoticeNotDue,
        "border_notice_not_due",
        lambda: import_notice(manager, decided, date(2026, 10, 1)),
    )


def test_the_notice_of_a_gmo_import_says_what_came_and_only_once(
    *, manager: User, make_deposit: MakeDeposit
) -> None:
    deposit = make_deposit(sent_from="AT")
    error = refused(
        services.InvalidDistribution,
        "required",
        lambda: import_notice(manager, deposit, date(2026, 10, 1), content=""),
        attr="content",
    )
    assert "exit or entry point" in error.detail
    import_notice(manager, deposit, date(2026, 10, 1))
    refused(
        border.BorderNoticed,
        "border_notice_recorded",
        lambda: import_notice(manager, deposit, date(2026, 10, 1)),
    )


def test_the_trigger_takes_no_import_notice_for_a_decided_deposit(
    *, manager: User, make_deposit: MakeDeposit, mockia: Taxon
) -> None:
    decided = make_deposit("accepted", sent_from="AT", taxon=mockia)
    with pytest.raises(IntegrityError), transaction.atomic():
        BorderNotice.objects.create(
            lab_id=decided.lab_id,
            kind=BorderNoticeKind.MINISTRY_GMO_IMPORT,
            deposit=decided,
            notified_on=date(2026, 9, 1),
            reference="MZP/1",
            content=GMO_IMPORT,
            last_day=date(2026, 9, 26),
            late=False,
            recorded_by=manager,
            recorded_by_name="Martin Ukázkový",
            recorded_at=timezone.now(),
        )


def test_the_api_records_the_notice_of_a_gmo_import(
    *, manager: User, make_deposit: MakeDeposit
) -> None:
    deposit = make_deposit(sent_from="AT", received_on=date(2026, 10, 6))
    url = f"/api/v1/labs/{deposit.lab.public_id}/deposits/{deposit.public_id}/"
    client = logged_in(manager)
    assert client.get(url).json()["gmo_import_open"] is True
    response = client.post(
        f"{url}border-notice/",
        {
            "kind": BorderNoticeKind.MINISTRY_GMO_IMPORT,
            "notified_on": "2026-10-01",
            "reference": "MZP/IMP/9 (invented example)",
            "content": GMO_IMPORT,
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["gmo_import_open"] is False
    assert [(n["kind"], n["late"], n["last_day"]) for n in body["border_notices"]] == [
        (BorderNoticeKind.MINISTRY_GMO_IMPORT, False, "2026-10-01")
    ]


@pytest.mark.rule("R-BORDER-02")
def test_a_notice_to_sujb_of_a_deposit_is_owed_only_after_it_came_and_not_dated_before(
    *, manager: User, supply: Supply, mockia: Taxon
) -> None:
    def sujb(deposit: Deposit, day: date) -> BorderNotice:
        with as_actor(manager):
            return border.deposit_border_notice(
                access=access_for(manager), deposit=deposit, notified_on=day, reference="SUJB/9"
            )

    home = Deposit.objects.get(strain=supply(mockia, restrictions=[RAT], sent_from="CZ"))
    refused(
        border.BorderNoticeNotDue, "border_notice_not_due", lambda: sujb(home, date(2026, 10, 2))
    )
    came = Deposit.objects.get(
        strain=supply(mockia, restrictions=[RAT], sent_from="AT", received_on=date(2026, 10, 5))
    )
    error = refused(
        services.InvalidDistribution,
        "invalid",
        lambda: sujb(came, date(2026, 10, 4)),
        attr="notified_on",
    )
    assert error.detail == "The notice is not dated before the deposit arrived."
    assert sujb(came, date(2026, 10, 5)).late is False
