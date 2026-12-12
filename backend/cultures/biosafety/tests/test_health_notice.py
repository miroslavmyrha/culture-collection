"""A strain of risk group 2 to 4 is used only after the lab's notice to the public health
authority, made at least 30 days before, at its workplace, up to the group it names (#184; act
258/2000 Sb., § 41(1))."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
import time_machine
from django.db import IntegrityError, InternalError, ProgrammingError, connection, transaction

from cultures.audit.context import AuditContext
from cultures.audit.models import AuditEvent
from cultures.biosafety import services
from cultures.biosafety.models import HealthNotice
from cultures.biosafety.policy import (
    HealthNoticeRequired,
    health_from,
    period_end,
    require_health_notice,
)
from cultures.labs.models import Lab, Workplace
from cultures.labs.tests.conftest import make_lab, notify_health

pytestmark = pytest.mark.django_db
TODAY = date(2026, 6, 15)


@pytest.fixture(autouse=True)
def midsummer() -> Iterator[object]:
    with time_machine.travel(datetime(2026, 6, 15, 10, tzinfo=UTC), tick=False) as traveller:
        yield traveller


@pytest.fixture
def bare() -> Lab:
    """A lab with one workplace and no notice to the public health authority."""
    return make_lab(health_notice=False)


def place(lab: Lab, name: str = "Main workplace") -> Workplace:
    found: Workplace = Workplace.objects.get(lab=lab, name=name)
    return found


def passes(lab: Lab, group: int, workplace_id: int | None = None) -> bool:
    try:
        require_health_notice(lab_id=lab.pk, risk_group=group, workplace_id=workplace_id)
    except HealthNoticeRequired:
        return False
    return True


@pytest.mark.rule("R-KHS-01")
def test_no_notice_refuses_a_group_2_strain_with_its_text(bare: Lab) -> None:
    with pytest.raises(HealthNoticeRequired) as refused:
        require_health_notice(lab_id=bare.pk, risk_group=2, attr="risk_group")
    assert (refused.value.code, refused.value.attr, refused.value.status_code) == (
        "health_notice_required",
        "risk_group",
        422,
    )
    assert refused.value.detail == (
        "No notice of the lab to the public health authority covers risk group 2 at any workplace."
    )


def test_group_1_needs_no_notice(bare: Lab) -> None:
    assert passes(bare, 1)


@pytest.mark.rule("R-KHS-01")
def test_a_notice_covers_from_30_days_after_its_delivery(bare: Lab) -> None:
    """Delivered on day D, used from D + 30 (the 31st day counting D as the first): the count of
    the Administrative Procedure Code, as the RAT notice (#352)."""
    notify_health(bare, place(bare), TODAY - timedelta(days=29), highest_group=2)
    with pytest.raises(HealthNoticeRequired) as refused:
        require_health_notice(lab_id=bare.pk, risk_group=2)
    assert refused.value.detail == (
        "The lab notified KHS of the test region of risk group 2 on 2026-05-17: it may use it"
        " from 2026-06-16."
    )
    other = make_lab(health_notice=False)
    notify_health(other, place(other), TODAY - timedelta(days=30), highest_group=2)
    assert passes(other, 2)


def test_health_from_is_period_end_of_30_days() -> None:
    assert health_from(date(2026, 12, 1)) == date(2026, 12, 31) == period_end(date(2026, 12, 1), 30)


@pytest.mark.rule("R-KHS-01")
def test_the_30_days_count_in_czech_days(bare: Lab) -> None:
    notify_health(bare, place(bare), date(2026, 5, 15), highest_group=2)
    # Used from 14 June. 22:30 UTC on the 13th is 00:30 on the 14th in Prague.
    with time_machine.travel(datetime(2026, 6, 13, 22, 30, tzinfo=UTC), tick=False):
        assert passes(bare, 2)
    with time_machine.travel(datetime(2026, 6, 13, 21, 30, tzinfo=UTC), tick=False):
        assert not passes(bare, 2)


@pytest.mark.rule("R-KHS-01")
def test_a_notice_covers_its_group_and_those_below(bare: Lab) -> None:
    notify_health(bare, place(bare), date(2020, 1, 1), highest_group=2)
    assert passes(bare, 2)
    with pytest.raises(HealthNoticeRequired) as refused:
        require_health_notice(lab_id=bare.pk, risk_group=3)
    assert refused.value.detail == (
        "No notice of the lab to the public health authority covers risk group 3 at any workplace."
    )


@pytest.mark.rule("R-KHS-02")
def test_with_a_place_only_the_notice_of_that_workplace_counts(bare: Lab) -> None:
    other = Workplace.objects.create(lab=bare, name="Second suite", location="Room 2")
    notify_health(bare, other, date(2020, 1, 1))
    assert passes(bare, 3)
    assert passes(bare, 3, other.pk)
    assert not passes(bare, 3, place(bare).pk)


def test_an_ended_notice_covers_nothing_from_its_end(bare: Lab) -> None:
    notice = notify_health(bare, place(bare), date(2020, 1, 1))
    HealthNotice.objects.filter(pk=notice.pk).update(ended_on=TODAY, end_reason="Work stopped.")
    assert not passes(bare, 2)


def test_another_labs_notice_covers_nothing(bare: Lab) -> None:
    other = make_lab()
    assert passes(other, 4)
    assert not passes(bare, 2)


# The services.


@pytest.mark.rule("R-KHS-03")
def test_a_notice_is_recorded_with_one_event(bare: Lab, as_staff: AuditContext) -> None:
    made = services.health_notice_create(
        lab=bare,
        workplace=place(bare),
        notified_on=date(2026, 6, 1),
        reference="  KHS/2026/77  ",
        authority=" KHS  Jihomoravského kraje ",
        highest_group=3,
    )
    assert (made.reference, made.authority, made.highest_group) == (
        "KHS/2026/77",
        "KHS Jihomoravského kraje",
        3,
    )
    event = AuditEvent.objects.get(event_type="health_notice_added")
    assert event.lab_id == bare.pk
    assert event.changes == {
        "workplace": [None, "Main workplace"],
        "notified_on": [None, "2026-06-01"],
        "reference": [None, "KHS/2026/77"],
        "authority": [None, "KHS Jihomoravského kraje"],
        "highest_group": [None, 3],
    }


@pytest.mark.parametrize(
    ("changes", "attr", "detail"),
    [
        ({"reference": " "}, "reference", "Enter the authority's reference of the notice."),
        ({"reference": "x" * 101}, "reference", "At most 100 characters."),
        ({"authority": ""}, "authority", "Name the public health authority."),
        ({"authority": "x" * 201}, "authority", "At most 200 characters."),
        ({"highest_group": 1}, "highest_group", "Choose the highest risk group, 2 to 4."),
        ({"highest_group": 5}, "highest_group", "Choose the highest risk group, 2 to 4."),
        ({"notified_on": date(2026, 6, 16)}, "notified_on", "This date is in the future."),
    ],
)
def test_a_wrong_notice_is_refused_on_its_field(
    bare: Lab, as_staff: AuditContext, changes: dict[str, object], attr: str, detail: str
) -> None:
    values: dict[str, object] = {
        "lab": bare,
        "workplace": place(bare),
        "notified_on": date(2026, 6, 1),
        "reference": "KHS/1",
        "authority": "KHS",
        "highest_group": 2,
        **changes,
    }
    with pytest.raises(services.InvalidHealthNotice) as refused:
        services.health_notice_create(**values)  # type: ignore[arg-type]
    assert (refused.value.attr, refused.value.detail) == (attr, detail)
    assert not HealthNotice.objects.filter(lab=bare).exists()


def test_a_notice_names_a_workplace_of_its_own_lab(bare: Lab, as_staff: AuditContext) -> None:
    other = make_lab()
    with pytest.raises(services.InvalidHealthNotice) as refused:
        services.health_notice_create(
            lab=bare,
            workplace=place(other),
            notified_on=date(2026, 6, 1),
            reference="KHS/1",
            authority="KHS",
            highest_group=2,
        )
    assert (refused.value.attr, refused.value.detail) == (
        "workplace",
        "Choose a workplace of this lab.",
    )


def test_the_same_reference_is_recorded_once(bare: Lab, as_staff: AuditContext) -> None:
    values = {
        "lab": bare,
        "workplace": place(bare),
        "notified_on": date(2026, 6, 1),
        "reference": "KHS/1",
        "authority": "KHS",
        "highest_group": 2,
    }
    services.health_notice_create(**values)  # type: ignore[arg-type]
    with pytest.raises(services.InvalidHealthNotice) as refused:
        services.health_notice_create(**values)  # type: ignore[arg-type]
    assert (refused.value.code, refused.value.detail) == (
        "unique",
        "The lab has this notice recorded already.",
    )


@pytest.mark.rule("R-KHS-03")
def test_a_notice_ends_once_with_its_reason(bare: Lab, as_staff: AuditContext) -> None:
    notice = notify_health(bare, place(bare), date(2026, 1, 1))
    with pytest.raises(services.InvalidHealthNotice) as refused:
        services.health_notice_end(notice=notice, ended_on=TODAY, reason=" ")
    assert refused.value.detail == "Say why the notice ended."
    with pytest.raises(services.InvalidHealthNotice) as early:
        services.health_notice_end(notice=notice, ended_on=date(2025, 12, 31), reason="Error.")
    assert early.value.detail == "The end comes before the notice."
    ended = services.health_notice_end(notice=notice, ended_on=TODAY, reason="Work stopped.")
    assert (ended.ended_on, ended.end_reason) == (TODAY, "Work stopped.")
    event = AuditEvent.objects.get(event_type="health_notice_ended")
    assert (event.reason, event.changes) == ("Work stopped.", {"ended_on": [None, "2026-06-15"]})
    with pytest.raises(services.AlreadyEnded):
        services.health_notice_end(notice=notice, ended_on=TODAY, reason="Again.")


# The database.


@pytest.mark.rule("R-KHS-03")
def test_the_database_keeps_a_notice(bare: Lab) -> None:
    notice = notify_health(bare, place(bare), date(2026, 1, 1))
    for statement in (
        "DELETE FROM biosafety_healthnotice WHERE id = %s",
        "UPDATE biosafety_healthnotice SET highest_group = 2 WHERE id = %s",
        "UPDATE biosafety_healthnotice SET authority = 'Other' WHERE id = %s",
    ):
        with (
            pytest.raises((IntegrityError, InternalError, ProgrammingError)),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(statement, [notice.pk])
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE biosafety_healthnotice SET ended_on = %s, end_reason = 'Stopped.'"
            " WHERE id = %s",
            [TODAY, notice.pk],
        )
    with (
        pytest.raises((IntegrityError, InternalError)),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE biosafety_healthnotice SET end_reason = 'Other.' WHERE id = %s", [notice.pk]
        )


def test_the_database_keeps_the_workplace_in_its_lab(bare: Lab) -> None:
    other = make_lab()
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        HealthNotice.objects.create(
            lab=bare,
            workplace=place(other),
            notified_on=TODAY,
            reference="KHS/x",
            authority="KHS",
            highest_group=2,
        )
