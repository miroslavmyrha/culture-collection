"""Every loss of a VRAT, RAT or quarantine pest vial is an escape its authority is told of (#184,
#397): SÚJB without undue delay (act 281/2002 Sb., § 13 l), § 17c(1) c)), ÚKZÚZ immediately
(Regulation (EU) 2019/829, Art. 8(b)); Mirek's decision of 2026-12-06, RAT as VRAT since #397.
A manager records the notice once per loss and authority, the vial list and Home show what is
owed, and the trigger (lineage 0020, 0029 for RAT) agrees with selectors.escape_due for every
restriction kind."""

from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest
import time_machine
from django.db import IntegrityError, InternalError, connection, transaction

from cultures.audit.context import audit_context
from cultures.audit.models import AuditEvent, Channel
from cultures.biosafety.models import HealthNotice, RestrictionKind
from cultures.biosafety.policy import HealthNoticeRequired, permit_today
from cultures.core.exceptions import Forbidden
from cultures.core.testing import logged_in
from cultures.labs.access import access_for
from cultures.lineage import services
from cultures.lineage.models import Passage, Vial, VialEscapeNotice, VialStatus
from cultures.lineage.selectors import escape_due
from cultures.lineage.services._shared import require_permit_scope
from cultures.strains.models import Strain
from cultures.strains.services import RestrictionInput
from cultures.strains.tests.conftest import QUARANTINE, VRAT
from cultures.users.models import User

from .support import MakeBatch, vials_of
from .test_loss_reports import RAT, RESTRICTIONS, move, restrict, vial_row

pytestmark = pytest.mark.django_db


def notify(vial: Vial, actor: User, authority: str, **changes: Any) -> VialEscapeNotice:
    fresh = Vial.objects.get(pk=vial.pk)
    values: dict[str, Any] = {
        "lost_at": fresh.status_changed_at,
        "authority": authority,
        "notified_on": permit_today(),
        "reference": "SÚJB-ESC-2026-7",
        "reason": "Notified by the data box.",
        **changes,
    }
    with audit_context(channel=Channel.API, actor=actor, request_id="req-escape"):
        return services.vial_escape_notice(access=access_for(actor), vial=fresh, **values)


def lose(
    restriction: RestrictionInput,
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
) -> Vial:
    restrict(strain, curator, restriction)
    vial = vials_of(make_batch(passage0, vial_count=2))[0]
    return move(vial, VialStatus.LOST, technician)


@pytest.fixture
def lost_vrat(
    strain: Strain, passage0: Passage, make_batch: MakeBatch, curator: User, technician: User
) -> Vial:
    return lose(
        VRAT,
        strain=strain,
        passage0=passage0,
        make_batch=make_batch,
        curator=curator,
        technician=technician,
    )


@pytest.fixture
def lost_pest(
    strain: Strain, passage0: Passage, make_batch: MakeBatch, curator: User, technician: User
) -> Vial:
    return lose(
        QUARANTINE,
        strain=strain,
        passage0=passage0,
        make_batch=make_batch,
        curator=curator,
        technician=technician,
    )


@pytest.mark.rule("R-ESC-01")
def test_a_lost_vrat_vial_is_notified_to_sujb_once_with_its_event(
    lost_vrat: Vial, manager: User
) -> None:
    made = notify(lost_vrat, manager, "sujb")
    assert (made.authority, made.recorded_by_id) == ("sujb", manager.pk)
    event = AuditEvent.objects.get(event_type="vial_escape_notified")
    assert (event.subject_type, event.subject_id, event.lab_id, event.strain_id) == (
        "vial",
        lost_vrat.public_id,
        lost_vrat.lab_id,
        lost_vrat.batch.strain.public_id,
    )
    assert event.reason == "Notified by the data box."
    assert event.changes == {
        "escape_notice": [None, str(made.public_id)],
        "authority": [None, "sujb"],
        "lost_at": [None, made.lost_at.isoformat()],
        "notified_on": [None, permit_today().isoformat()],
        "reference": [None, "SÚJB-ESC-2026-7"],
    }
    with pytest.raises(services.EscapeNotified):
        notify(lost_vrat, manager, "sujb")


@pytest.mark.rule("R-ESC-01")
def test_a_lost_quarantine_vial_is_notified_to_ukzuz_not_sujb(
    lost_pest: Vial, manager: User
) -> None:
    with pytest.raises(services.EscapeNotDue):
        notify(lost_pest, manager, "sujb")
    assert notify(lost_pest, manager, "ukzuz").authority == "ukzuz"


@pytest.mark.rule("R-ESC-01")
def test_a_lost_rat_vial_is_notified_to_sujb_not_ukzuz(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    manager: User,
) -> None:
    """#397: act 281/2002 Sb., § 17c(1) c) asks a RAT escape be notified to SÚJB, and a lost RAT
    vial is an escape as #184 decided for VRAT. Home lists it until the notice is recorded, and
    the police report stays owed."""
    vial = lose(
        RAT,
        strain=strain,
        passage0=passage0,
        make_batch=make_batch,
        curator=curator,
        technician=technician,
    )
    assert [item["vial"] for item in _items(manager, "escape_to_notify")] == [str(vial.public_id)]
    # The police report of § 5(5) is still owed beside it (R-END-04).
    assert vial_row(manager, vial)["police_report"] == {"reported_on": None, "reference": None}
    with pytest.raises(services.EscapeNotDue):
        notify(vial, manager, "ukzuz")
    assert notify(vial, manager, "sujb").authority == "sujb"
    assert _items(manager, "escape_to_notify") == []


@pytest.mark.parametrize(
    ("changes", "attr", "code", "detail"),
    [
        ({"reference": " "}, "reference", "invalid", "Give the reference SÚJB gave the notice."),
        ({"reference": "x" * 101}, "reference", "max_length", "At most 100 characters."),
        ({"authority": "police"}, "authority", "invalid", "Choose SÚJB or ÚKZÚZ."),
    ],
)
def test_a_wrong_notice_is_refused_on_its_field(
    *, lost_vrat: Vial, manager: User, changes: dict[str, Any], attr: str, code: str, detail: str
) -> None:
    fields = dict(changes)  # a copy: parametrize hands the same dict to every run (#391)
    with pytest.raises(services.InvalidVial) as refused:
        notify(lost_vrat, manager, fields.pop("authority", "sujb"), **fields)
    assert (refused.value.attr, refused.value.code, refused.value.detail) == (attr, code, detail)


def test_a_reference_of_100_characters_is_taken(lost_vrat: Vial, manager: User) -> None:
    assert notify(lost_vrat, manager, "sujb", reference="x" * 100).reference == "x" * 100


def test_a_notice_is_not_dated_in_the_future_or_before_the_loss(
    lost_vrat: Vial, manager: User
) -> None:
    with pytest.raises(services.InvalidVial) as future:
        notify(lost_vrat, manager, "sujb", notified_on=permit_today() + timedelta(days=1))
    assert (future.value.attr, future.value.detail) == (
        "notified_on",
        "This date is in the future.",
    )
    with pytest.raises(services.InvalidVial) as early:
        notify(lost_vrat, manager, "sujb", notified_on=permit_today() - timedelta(days=1))
    assert (early.value.attr, early.value.detail) == (
        "notified_on",
        "The notice is not dated before the loss.",
    )


@pytest.mark.rule("R-ESC-01")
def test_the_day_of_the_loss_a_notice_follows_is_the_czech_day(
    *,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    manager: User,
) -> None:
    """Lost at 23:30 UTC, which is already the next day in Prague: a notice dated the UTC day is
    dated before the loss, the Prague day is not."""
    restrict(strain, curator, VRAT)
    vial = vials_of(make_batch(passage0, vial_count=1))[0]
    utc_day = (datetime.now(UTC) + timedelta(days=30)).date()
    with time_machine.travel(datetime.combine(utc_day, time(23, 30), UTC), tick=False):
        move(vial, VialStatus.LOST, technician)
        with pytest.raises(services.InvalidVial) as refused:
            notify(vial, manager, "sujb", notified_on=utc_day)
        assert (refused.value.attr, refused.value.detail) == (
            "notified_on",
            "The notice is not dated before the loss.",
        )
        next_day = utc_day + timedelta(days=1)
        assert notify(vial, manager, "sujb", notified_on=next_day).notified_on == next_day


def test_a_technician_records_no_notice(lost_vrat: Vial, technician: User) -> None:
    with pytest.raises(Forbidden):
        notify(lost_vrat, technician, "sujb")


def test_a_found_vial_owes_no_notice(lost_vrat: Vial, manager: User, technician: User) -> None:
    move(lost_vrat, VialStatus.AVAILABLE, technician)
    with pytest.raises(services.VialNotLost):
        notify(lost_vrat, manager, "sujb")


@pytest.mark.rule("R-ESC-02")
def test_the_vial_list_and_home_show_the_notice_owed(lost_vrat: Vial, manager: User) -> None:
    assert vial_row(manager, lost_vrat)["escape_notices"] == [
        {"authority": "sujb", "notified_on": None, "reference": None}
    ]
    subjects = [item["vial"] for item in _items(manager, "escape_to_notify")]
    assert subjects == [str(lost_vrat.public_id)]
    fresh = Vial.objects.get(pk=lost_vrat.pk)
    assert fresh.status_changed_at is not None
    response = logged_in(manager).post(
        f"/api/v1/labs/{fresh.lab.public_id}/vials/{fresh.public_id}/escape-notice/",
        {
            "lost_at": fresh.status_changed_at.isoformat(),
            "authority": "sujb",
            "notified_on": permit_today().isoformat(),
            "reference": "SÚJB-ESC-1",
            "reason": "Notified.",
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["escape_notices"] == [
        {"authority": "sujb", "notified_on": permit_today().isoformat(), "reference": "SÚJB-ESC-1"}
    ]
    assert _items(manager, "escape_to_notify") == []


def _items(user: User, kind: str) -> list[dict[str, Any]]:
    response = logged_in(user).get("/api/v1/me/overview/")
    assert response.status_code == 200, response.content
    for group in response.json()["waiting"]:
        if group["kind"] == kind:
            items: list[dict[str, Any]] = group["items"]
            return items
    return []


@pytest.mark.rule("R-ESC-01")
@pytest.mark.parametrize("kind", sorted(RestrictionKind))
def test_the_trigger_agrees_with_escape_due(
    *,
    kind: str,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
    manager: User,
) -> None:
    assert set(RESTRICTIONS) == set(RestrictionKind)  # a new kind needs a case here
    vial = lose(
        RESTRICTIONS[RestrictionKind(kind)],
        strain=strain,
        passage0=passage0,
        make_batch=make_batch,
        curator=curator,
        technician=technician,
    )
    fresh = Vial.objects.get(pk=vial.pk)
    for authority in ("sujb", "ukzuz"):
        due = Vial.objects.filter(pk=fresh.pk).filter(escape_due(authority)).exists()
        expected = (kind, authority) in (
            ("cz_vrat", "sujb"),
            ("cz_rat", "sujb"),
            ("quarantine_pest", "ukzuz"),
        )
        assert due == expected, (kind, authority)
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO lineage_vialescapenotice (public_id, created_at, updated_at,"
                    " lab_id, vial_id, lost_at, authority, notified_on, reference,"
                    " recorded_by_id, recorded_at) VALUES (gen_random_uuid(), now(), now(), %s,"
                    " %s, %s, %s, %s, 'ESC-1', %s, now())",
                    [
                        fresh.lab_id,
                        fresh.pk,
                        fresh.status_changed_at,
                        authority,
                        permit_today(),
                        manager.pk,
                    ],
                )
            stored = True
        except (IntegrityError, InternalError):
            stored = False
        assert stored == expected, (kind, authority)


# #184: a passage, revival or preservation of a group 2 to 4 strain needs the lab's notice to the
# public health authority (act 258/2000 Sb., § 41(1)), at the vials' workplace when they have one.


@pytest.mark.rule("R-KHS-02")
def test_a_new_use_of_a_group_2_strain_needs_the_health_notice(strain: Strain) -> None:
    strain.risk_group = 2
    assert require_permit_scope(strain) == []
    HealthNotice.objects.filter(lab_id=strain.lab_id).update(
        ended_on=permit_today(), end_reason="Ended in a test."
    )
    with pytest.raises(HealthNoticeRequired):
        require_permit_scope(strain)
    strain.risk_group = 1
    assert require_permit_scope(strain) == []
