"""The notice to ÚKZÚZ of the end of the activity with quarantine material (#162; the ÚKZÚZ guide
for confinement facilities, 2022: "oznámit ukončení činnosti alespoň 1 měsíc před plánovaným
termínem ukončení"). Home asks a manager from 45 days before a quarantine pest permit's last
valid day unless another permit carries the activity on, and once the last material of a
quarantine pest strain was destroyed; a recorded notice settles it, once."""

from datetime import date, datetime, time, timedelta
from typing import Any

import pytest
import time_machine
from django.db import IntegrityError, InternalError, connection, transaction

from cultures.audit.context import audit_context
from cultures.audit.models import ActorKind, AuditEvent, Channel
from cultures.biosafety.models import AuthorisationKind, LabAuthorisation
from cultures.biosafety.policy import PERMIT_TIME_ZONE, permit_today
from cultures.biosafety.tests.support import make_permit, with_agent
from cultures.core.exceptions import Forbidden
from cultures.core.testing import assert_problem, logged_in
from cultures.core.testing.contract import ViewsetContract
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import member_of
from cultures.lineage import services
from cultures.lineage.api.views import QuarantineEndNoticeViewSet
from cultures.lineage.models import (
    Passage,
    QuarantineEndNotice,
    QuarantineEndOccasion,
    QuarantineEndWatch,
)
from cultures.lineage.quarantine_end import end_notices_due, month_before
from cultures.overview.selectors import Kind, waiting
from cultures.strains.models import Strain
from cultures.users.models import User
from cultures.users.names import NameMissing
from cultures.users.services import user_erase

from .support import LAB_URL, MakeBatch, destroy, mark_to_destroy, vials_of

pytestmark = pytest.mark.django_db

URL = f"{LAB_URL}/quarantine-end-notices/"


def czech_noon(day: date) -> datetime:
    return datetime.combine(day, time(12), tzinfo=PERMIT_TIME_ZONE)


def quarantine_permit(lab: Lab, **fields: Any) -> LabAuthorisation:
    values: dict[str, Any] = {
        "permit_reference": "ÚKZÚZ/2026/31",
        "valid_from": date(2025, 1, 1),
        "expires_on": permit_today() + timedelta(days=200),
        "destruction_method": "autoclave",
        **fields,
    }
    return make_permit(lab, AuthorisationKind.QUARANTINE_PEST, **values)


def record(actor: User, permit: LabAuthorisation, **changes: Any) -> QuarantineEndNotice:
    values: dict[str, Any] = {
        "strain": None,
        "notified_on": permit_today(),
        "reference": "ÚKZÚZ-KAR-2026/44",
        "reason": "Notified by the data box.",
        **changes,
    }
    with audit_context(channel=Channel.API, actor=actor, request_id="req-end"):
        return services.quarantine_end_notice_record(
            access=access_for(actor), authorisation=permit, **values
        )


def due_kinds(lab: Lab) -> list[tuple[str, str | None]]:
    return [
        (d.occasion.value, d.strain.name_as_received if d.strain else None)
        for d in end_notices_due([lab.pk], permit_today())
    ]


# --- when it is owed ---------------------------------------------------------------------------


def test_a_month_before_counts_back_by_the_calendar() -> None:
    assert month_before(date(2027, 3, 31)) == date(2027, 2, 28)
    assert month_before(date(2028, 3, 31)) == date(2028, 2, 29)
    assert month_before(date(2027, 1, 15)) == date(2026, 12, 15)
    assert month_before(date(2027, 5, 31)) == date(2027, 4, 30)


@pytest.mark.rule("R-QEND-01")
def test_a_permit_ending_is_owed_its_notice_from_45_days_before(lab: Lab) -> None:
    last = date(2027, 3, 31)
    permit = quarantine_permit(lab, expires_on=last)
    QuarantineEndWatch.objects.update(since=date(2026, 12, 1))  # fixed days, run on any day
    with time_machine.travel(czech_noon(last - timedelta(days=46)), tick=False):
        assert end_notices_due([lab.pk], permit_today()) == []
    with time_machine.travel(czech_noon(last - timedelta(days=45)), tick=False):
        [due] = end_notices_due([lab.pk], permit_today())
    assert (due.occasion, due.authorisation, due.ends_on, due.notify_by) == (
        QuarantineEndOccasion.AUTHORISATION_ENDS,
        permit,
        last,
        date(2027, 2, 28),
    )


@pytest.mark.rule("R-QEND-01")
def test_an_early_end_counts_from_its_day_before(lab: Lab) -> None:
    """ended_on is the first day the permit no longer holds (biosafety.selectors.permit_list)."""
    permit = quarantine_permit(lab)
    LabAuthorisation.objects.filter(pk=permit.pk).update(
        ended_on=permit_today() + timedelta(days=11), end_reason="Surrendered."
    )
    [due] = end_notices_due([lab.pk], permit_today())
    assert due.ends_on == permit_today() + timedelta(days=10)


@pytest.mark.rule("R-QEND-01")
def test_a_permit_is_carried_on_only_by_one_that_covers_its_pests(lab: Lab) -> None:
    """#394, reversing what #162 asserted: another quarantine pest permit carries the activity
    on only when it covers every pest of the ending one, by list and code."""
    ending = with_agent(
        quarantine_permit(lab, expires_on=permit_today() + timedelta(days=10)), "B.2.2"
    ).authorisation
    with_agent(
        quarantine_permit(
            lab, permit_reference="ÚKZÚZ/2026/32", expires_on=permit_today() + timedelta(days=900)
        ),
        "B.2.3",
    )
    # Other pests: the activity with B.2.2 ends.
    assert [d.authorisation for d in end_notices_due([lab.pk], permit_today())] == [ending]
    # The renewal covers the same pest and more, from the day after the last day: it goes on.
    renewal = with_agent(
        quarantine_permit(
            lab,
            permit_reference="ÚKZÚZ/2026/33",
            valid_from=ending.expires_on + timedelta(days=1),  # type: ignore[operator]
            expires_on=permit_today() + timedelta(days=900),
        ),
        "B.2.2",
    ).authorisation
    with_agent(renewal, "B.2.3")
    assert end_notices_due([lab.pk], permit_today()) == []
    # It starts two days after: a day without a permit ends the activity.
    LabAuthorisation.objects.filter(pk=renewal.pk).update(
        valid_from=ending.expires_on + timedelta(days=2)  # type: ignore[operator]
    )
    assert [d.authorisation for d in end_notices_due([lab.pk], permit_today())] == [ending]


@pytest.mark.rule("R-QEND-01")
def test_a_permit_without_an_end_carries_nothing_on(lab: Lab) -> None:
    """#394, reversing #162's test_a_permit_without_an_end_or_carried_on_owes_nothing: a permit
    recorded before #394 without its last day covers the same pest and still carries the ending
    one not on. It owes nothing itself (biosafety.W001 lists it)."""
    ending = with_agent(
        quarantine_permit(lab, expires_on=permit_today() + timedelta(days=10)), "B.2.2"
    ).authorisation
    # The row as biosafety 0017 leaves an older one: written past the triggers.
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL session_replication_role = replica")
        open_ended = quarantine_permit(lab, permit_reference="ÚKZÚZ/2020/1", expires_on=None)
    with_agent(open_ended, "B.2.2")
    assert [d.authorisation for d in end_notices_due([lab.pk], permit_today())] == [ending]


@pytest.mark.rule("R-QEND-01")
def test_a_permit_without_its_agents_is_carried_on_by_none(lab: Lab) -> None:
    """What a permit recorded before #170 covered is unknown: its end is asked."""
    ending = quarantine_permit(lab, expires_on=permit_today() + timedelta(days=10))
    with_agent(
        quarantine_permit(
            lab, permit_reference="ÚKZÚZ/2026/32", expires_on=permit_today() + timedelta(days=900)
        ),
        "B.2.2",
    )
    assert [d.authorisation for d in end_notices_due([lab.pk], permit_today())] == [ending]


@pytest.mark.rule("R-QEND-04")
def test_an_end_before_the_day_the_reminders_start_raises_nothing(lab: Lab) -> None:
    """Mirek's decision of 2026-12-09: old ends raise nothing. The day is the one the migration
    ran; an end on that day counts, one the day before does not."""
    [since] = QuarantineEndWatch.objects.values_list("since", flat=True)
    assert since <= permit_today()
    last = permit_today() + timedelta(days=10)
    permit = quarantine_permit(lab, expires_on=last)
    QuarantineEndWatch.objects.update(since=last)
    assert [d.authorisation for d in end_notices_due([lab.pk], permit_today())] == [permit]
    QuarantineEndWatch.objects.update(since=last + timedelta(days=1))
    assert end_notices_due([lab.pk], permit_today()) == []
    QuarantineEndWatch.objects.all().delete()  # no day recorded: nothing is asked
    assert end_notices_due([lab.pk], permit_today()) == []


@pytest.mark.rule("R-QEND-02", "R-QEND-04")
def test_the_last_material_destroyed_owes_a_notice(
    quarantine_pest: Strain,
    make_batch: MakeBatch,
    technician: User,
    curator: User,
    manager: User,
) -> None:
    lab = quarantine_pest.lab
    # No permit of the lab ends within the lead: only the strain owes a notice.
    LabAuthorisation.objects.filter(lab=lab).update(expires_on=permit_today() + timedelta(days=900))
    passage = Passage.objects.get(strain=quarantine_pest, number=0)
    vials = vials_of(make_batch(passage, vial_count=2))
    destroy(curator, mark_to_destroy(technician, vials[:1]), confirmer=manager)
    assert due_kinds(lab) == []  # one vial still held
    destroy(curator, mark_to_destroy(technician, vials[1:]), confirmer=manager)
    # R-QEND-04: a destruction before the day the reminders start raises nothing.
    QuarantineEndWatch.objects.update(since=permit_today() + timedelta(days=1))
    assert due_kinds(lab) == []
    QuarantineEndWatch.objects.update(since=permit_today())
    [due] = end_notices_due([lab.pk], permit_today())
    assert (due.occasion, due.strain, due.ends_on, due.notify_by) == (
        QuarantineEndOccasion.LAST_MATERIAL,
        quarantine_pest,
        permit_today(),
        permit_today(),
    )
    assert due.authorisation == LabAuthorisation.objects.get(
        lab=lab, kind=AuthorisationKind.QUARANTINE_PEST
    )
    record(manager, due.authorisation, strain=quarantine_pest)
    assert end_notices_due([lab.pk], permit_today()) == []
    with pytest.raises(services.EndNoticeRecorded):
        record(manager, due.authorisation, strain=quarantine_pest, reference="KAR-2026/45")


def test_what_is_owed_costs_one_query_and_a_second_only_for_a_gone_strain(
    *,
    quarantine_pest: Strain,
    make_batch: MakeBatch,
    technician: User,
    curator: User,
    manager: User,
    django_assert_num_queries: Any,
) -> None:
    lab = quarantine_pest.lab
    with django_assert_num_queries(0):
        end_notices_due([], permit_today())
    with django_assert_num_queries(1):  # the permits, each knowing whether a strain is gone
        assert end_notices_due([lab.pk], permit_today()) == []
    passage = Passage.objects.get(strain=quarantine_pest, number=0)
    vials = vials_of(make_batch(passage, vial_count=1))
    destroy(curator, mark_to_destroy(technician, vials), confirmer=manager)
    with django_assert_num_queries(2):  # and the gone strains of that lab
        assert len(end_notices_due([lab.pk], permit_today())) == 1


# --- recording it --------------------------------------------------------------------------


@pytest.mark.rule("R-QEND-03")
def test_a_notice_is_recorded_once_with_its_event_and_settles_it(lab: Lab, manager: User) -> None:
    permit = quarantine_permit(lab, expires_on=permit_today() + timedelta(days=30))
    notice = record(manager, permit)
    assert (notice.occasion, notice.recorded_by_name, notice.strain) == (
        QuarantineEndOccasion.AUTHORISATION_ENDS,
        f"{manager.first_name} {manager.last_name}",
        None,
    )
    event = AuditEvent.objects.get(event_type="quarantine_end_notified")
    assert (event.reason, event.lab_id) == ("Notified by the data box.", lab.pk)
    assert event.changes["reference"] == [None, "ÚKZÚZ-KAR-2026/44"]
    assert end_notices_due([lab.pk], permit_today()) == []
    with pytest.raises(services.EndNoticeRecorded):  # not "not due": it was recorded
        record(manager, permit)


@pytest.mark.rule("R-QEND-03")
def test_a_wrong_notice_is_refused_on_its_field(lab: Lab, manager: User) -> None:
    permit = quarantine_permit(lab, expires_on=permit_today() + timedelta(days=30))
    for changes, attr, detail in (
        ({"reference": "  "}, "reference", "Give the reference ÚKZÚZ gave the notice."),
        (
            {"reference": "Jana Nováková"},
            "reference",
            "Give ÚKZÚZ's reference of the notice: it carries a number and names no person.",
        ),
        (
            {"notified_on": permit_today() + timedelta(days=1)},
            "notified_on",
            "This date is in the future.",
        ),
        ({"reason": " "}, "reason", None),
    ):
        with pytest.raises(Exception) as refused:
            record(manager, permit, **changes)
        assert getattr(refused.value, "attr", None) == attr, changes
        if detail is not None:
            assert refused.value.detail == detail  # type: ignore[attr-defined]
    assert not QuarantineEndNotice.objects.exists()


@pytest.mark.rule("R-QEND-03")
def test_only_a_named_manager_records_it(lab: Lab, curator: User, manager: User) -> None:
    permit = quarantine_permit(lab, expires_on=permit_today() + timedelta(days=30))
    with pytest.raises(Forbidden):
        record(curator, permit)
    User.objects.filter(pk=manager.pk).update(first_name="")
    with pytest.raises(NameMissing):
        record(User.objects.get(pk=manager.pk), permit)
    assert not QuarantineEndNotice.objects.exists()


@pytest.mark.rule("R-QEND-03")
def test_the_recorder_s_name_stays_after_an_erasure(lab: Lab, manager: User) -> None:
    permit = quarantine_permit(lab, expires_on=permit_today() + timedelta(days=30))
    notice = record(manager, permit)
    name = notice.recorded_by_name
    member_of(lab, Role.MANAGER, "second-manager")  # the lab keeps a manager
    with audit_context(
        channel=Channel.COMMAND, actor_kind=ActorKind.SYSTEM, actor_label="command:test"
    ):
        user_erase(user=manager, reason="Asked to be forgotten.")
    notice.refresh_from_db()
    assert notice.recorded_by_name == name


def test_the_database_keeps_the_notice(lab: Lab, manager: User) -> None:
    permit = quarantine_permit(lab, expires_on=permit_today() + timedelta(days=30))
    notice = record(manager, permit)
    for sql in (
        "UPDATE lineage_quarantineendnotice SET reference = 'X 1' WHERE id = %s",
        "DELETE FROM lineage_quarantineendnotice WHERE id = %s",
    ):
        with (
            pytest.raises((IntegrityError, InternalError)),
            transaction.atomic(),
            connection.cursor() as cur,
        ):
            cur.execute(sql, [notice.pk])


# --- Home and the API --------------------------------------------------------------------------


@pytest.mark.rule("R-QEND-01")
def test_home_asks_the_managers(lab: Lab, manager: User, curator: User) -> None:
    quarantine_permit(lab, expires_on=permit_today() + timedelta(days=40))

    def items(user: User) -> list[Any]:
        groups = waiting(access=access_for(user))
        return [i for g in groups if g.kind == Kind.QUARANTINE_END_TO_NOTIFY for i in g.items]

    [item] = items(manager)
    assert item.subject == "ÚKZÚZ ÚKZÚZ/2026/31"
    assert item.due == month_before(permit_today() + timedelta(days=40))
    assert items(curator) == []


def test_the_api_lists_what_is_due_and_records_it(lab: Lab, manager: User) -> None:
    permit = quarantine_permit(lab, expires_on=permit_today() + timedelta(days=30))
    client = logged_in(manager)
    [due] = client.get(f"{URL}due/").json()
    assert (due["occasion"], due["authorisation"], due["strain"]) == (
        "authorisation_ends",
        str(permit.public_id),
        None,
    )
    body = {
        "authorisation": str(permit.public_id),
        "notified_on": permit_today().isoformat(),
        "reference": "ÚKZÚZ-KAR-2026/45",
        "reason": "Sent by the data box.",
    }
    response = client.post(f"{URL}record/", body, content_type="application/json")
    assert response.status_code == 201, response.content
    assert response.json()["reference"] == "ÚKZÚZ-KAR-2026/45"
    assert client.get(f"{URL}due/").json() == []
    again = client.post(f"{URL}record/", body, content_type="application/json")
    assert_problem(again, 409, "quarantine_end_notified")
    far = quarantine_permit(lab, permit_reference="ÚKZÚZ/2026/77")  # ends in 200 days
    early = client.post(
        f"{URL}record/",
        {**body, "authorisation": str(far.public_id)},
        content_type="application/json",
    )
    assert_problem(early, 409, "quarantine_end_not_due")


class TestQuarantineEndNoticeContract(ViewsetContract):
    """#162: read by managers like the permits; recording is a list action (tested above)."""

    viewset = QuarantineEndNoticeViewSet
    url = URL
    writes = ()

    @pytest.fixture
    def obj(self, lab: Lab, manager: User) -> QuarantineEndNotice:
        return record(manager, quarantine_permit(lab, expires_on=permit_today()))

    @pytest.fixture
    def reader(self, manager: User) -> User:
        return manager

    @pytest.fixture
    def writer(self, manager: User) -> User:
        return manager

    def test_list_is_scoped(self, obj: QuarantineEndNotice, reader: User, outsider: User) -> None:
        assert str(obj.public_id) in [r["public_id"] for r in logged_in(reader).get(URL).json()]
        assert_problem(logged_in(outsider).get(URL), 404, "not_found")
