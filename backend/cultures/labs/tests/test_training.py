"""Trainings (#330) and the VRAT access list per workplace (#329).

Act 281/2002 Sb., § 14a(4) to (6): a list of the people with access to a highly risky agent and
to each workplace that handles one, and everyone with access trained every year. Mirek's decisions
of 2026-12-06: the list is kept per workplace; without a VRAT security training from the last year
nobody goes on it and an existing access stops counting from the day after the year; a year is
counted by the calendar on the Czech day."""

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
import time_machine
from django.db import IntegrityError, connection, transaction

from cultures.audit.context import AuditContext
from cultures.audit.models import AuditEvent
from cultures.biosafety.policy import PERMIT_TIME_ZONE as PRAGUE
from cultures.biosafety.policy import permit_today
from cultures.core.exceptions import DomainError, Forbidden, RuleViolation
from cultures.core.testing import ViewsetContract, assert_problem, logged_in
from cultures.labs import selectors, services
from cultures.labs.access import access_for
from cultures.labs.api.views import TrainingViewSet
from cultures.labs.models import Lab, Training, TrainingKind, VratAccess, Workplace
from cultures.labs.permissions import Role
from cultures.overview.selectors import Kind, waiting
from cultures.users import services as users
from cultures.users.models import User
from cultures.users.names import NameMissing

from .conftest import LAB_URL, WORKPLACE, give_vrat_access, member_of, train

pytestmark = pytest.mark.django_db
TRAININGS_URL = f"{LAB_URL}trainings/"
VRAT_URL = f"{LAB_URL}vrat-access/"
REASON = "works with the VRAT strains"


def place_of(lab: Lab) -> Workplace:
    return Workplace.objects.get(lab=lab, name=WORKPLACE)


def second_place(lab: Lab) -> Workplace:
    return Workplace.objects.create(lab=lab, name="Second workplace", location="Room 2")


def grant(manager: User, lab: Lab, user: User, place: Workplace | None = None) -> VratAccess:
    return services.vrat_access_grant(
        access=access_for(manager),
        lab=lab,
        user=user,
        reason=REASON,
        workplace=place or place_of(lab),
    )


def record(manager: User, lab: Lab, user: User, **changes: Any) -> Training:
    values: dict[str, Any] = {
        "kind": TrainingKind.VRAT_SECURITY,
        "trained_on": permit_today(),
        "topic": "Security against misuse, loss and theft",
        "trainer": "Jana Školitelová",
        **changes,
    }
    return services.training_record(
        access=access_for(manager), lab=lab, user=user, data=services.NewTraining(**values)
    )


def refused(
    error: type[DomainError], code: str, call: Callable[[], object], attr: str | None
) -> None:
    before = (VratAccess.objects.count(), Training.objects.count(), AuditEvent.objects.count())
    with pytest.raises(error) as raised:
        call()
    assert (raised.value.code, raised.value.attr) == (code, attr)
    assert (
        VratAccess.objects.count(),
        Training.objects.count(),
        AuditEvent.objects.count(),
    ) == before


# The year of a training.


@pytest.mark.rule("R-ACCESS-07")
@pytest.mark.parametrize(
    ("trained_on", "last_day"),
    [
        (date(2026, 12, 7), date(2027, 12, 7)),
        (date(2028, 2, 29), date(2029, 2, 28)),
        (date(2027, 3, 1), date(2028, 3, 1)),
    ],
)
def test_a_training_counts_a_year_by_the_calendar(trained_on: date, last_day: date) -> None:
    """Trained on 7 December 2026, it counts through 7 December 2027. On 29 February the stricter
    reading: through 28 February."""
    assert selectors.training_valid_until(trained_on) == last_day


@pytest.mark.rule("R-ACCESS-07")
def test_access_stops_counting_the_day_after_the_training_year_by_the_czech_day(
    as_manager: AuditContext, manager: User, lab: Lab, viewer: User
) -> None:
    with time_machine.travel(datetime(2026, 12, 7, 10, tzinfo=UTC), tick=False):
        train(lab, viewer, date(2026, 12, 7))
        grant(manager, lab, viewer)
    # 7 December 2027 ends in Prague at 23:00 UTC (winter).
    last = datetime(2027, 12, 7, 22, 59, tzinfo=UTC)
    after = datetime(2027, 12, 7, 23, 1, tzinfo=UTC)
    assert selectors.has_vrat_access(user=viewer, lab=lab, at=last) is True
    assert selectors.has_vrat_access(user=viewer, lab=lab, at=after) is False
    # A new training brings it back without a new entry.
    with time_machine.travel(after, tick=False):
        train(lab, viewer, date(2027, 12, 8))
    assert selectors.has_vrat_access(user=viewer, lab=lab, at=after) is True


@pytest.mark.rule("R-ACCESS-07")
def test_nobody_goes_on_the_list_without_a_training_from_the_last_year(
    as_manager: AuditContext, manager: User, lab: Lab, viewer: User
) -> None:
    refused(
        services.TrainingRequired,
        "training_required",
        lambda: grant(manager, lab, viewer),
        "username",
    )
    train(lab, viewer, permit_today() - timedelta(days=400))
    refused(
        services.TrainingRequired,
        "training_required",
        lambda: grant(manager, lab, viewer),
        "username",
    )
    train(lab, viewer, kind=TrainingKind.GMO)  # another kind counts for nothing here
    refused(
        services.TrainingRequired,
        "training_required",
        lambda: grant(manager, lab, viewer),
        "username",
    )
    train(lab, viewer)
    assert grant(manager, lab, viewer).workplace == place_of(lab)


@pytest.mark.rule("R-ACCESS-07")
def test_a_withdrawn_training_never_counts(
    as_manager: AuditContext, manager: User, lab: Lab, viewer: User
) -> None:
    training = record(manager, lab, viewer)
    grant(manager, lab, viewer)
    now = datetime.now(UTC)
    assert selectors.has_vrat_access(user=viewer, lab=lab, at=now) is True
    services.training_withdraw(
        access=access_for(manager), training=training, reason="recorded for the wrong person"
    )
    assert selectors.has_vrat_access(user=viewer, lab=lab, at=now) is False
    refused(
        services.TrainingWithdrawn,
        "training_withdrawn",
        lambda: services.training_withdraw(
            access=access_for(manager), training=training, reason="again"
        ),
        None,
    )
    refused(
        RuleViolation,
        "reason_required",
        lambda: services.training_withdraw(
            access=access_for(manager), training=Training.objects.get(pk=training.pk), reason=" "
        ),
        "reason",
    )


# The list per workplace.


@pytest.mark.rule("R-ACCESS-06")
def test_an_entry_counts_for_its_own_workplace_only(
    as_manager: AuditContext, manager: User, lab: Lab, viewer: User
) -> None:
    other = second_place(lab)
    train(lab, viewer)
    grant(manager, lab, viewer)
    now = datetime.now(UTC)
    here = place_of(lab).pk
    assert selectors.has_vrat_access(user=viewer, lab=lab, at=now, workplace_id=here) is True
    assert selectors.has_vrat_access(user=viewer, lab=lab, at=now, workplace_id=other.pk) is False
    # A use without a place takes the list of any workplace of the lab.
    assert selectors.has_vrat_access(user=viewer, lab=lab, at=now) is True
    # One open entry per person and workplace: both lists may name the same person.
    grant(manager, lab, viewer, other)
    refused(
        services.AlreadyOnList,
        "already_on_list",
        lambda: grant(manager, lab, viewer, other),
        "username",
    )


@pytest.mark.rule("R-ACCESS-06")
def test_a_workplace_of_another_lab_is_refused(
    as_manager: AuditContext, manager: User, lab: Lab, viewer: User, other_lab: Lab
) -> None:
    train(lab, viewer)
    refused(
        services.UnknownWorkplace,
        "invalid_workplace",
        lambda: grant(manager, lab, viewer, place_of(other_lab)),
        "workplace",
    )


@pytest.mark.rule("R-ACCESS-06")
def test_an_entry_without_a_workplace_never_counts(manager: User, lab: Lab, viewer: User) -> None:
    """An entry made before #329 in a lab with no workplace or several keeps none."""
    train(lab, viewer)
    # The row as labs 0016 leaves it: written past the triggers, as the migration did.
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL session_replication_role = replica")
        VratAccess.objects.create(lab=lab, user=viewer, granted_by=manager, reason="before #329")
    assert selectors.has_vrat_access(user=viewer, lab=lab, at=datetime.now(UTC)) is False


# Recording a training.


@pytest.mark.rule("R-ACCESS-07")
def test_a_manager_records_a_training_with_the_names_and_an_event(
    as_manager: AuditContext, manager: User, lab: Lab, viewer: User
) -> None:
    training = record(manager, lab, viewer, topic="  Security drill ", trainer=" Jana ")
    assert (training.topic, training.trainer, training.person_name, training.recorded_by_name) == (
        "Security drill",
        "Jana",
        "Test viewer",
        "Test manager",
    )
    event = AuditEvent.objects.order_by("-pk").first()
    assert event is not None
    assert (event.event_type, event.lab_id, event.subject_id) == (
        "training_recorded",
        lab.pk,
        training.public_id,
    )
    assert event.changes == {
        "user": [None, str(viewer.public_id)],
        "kind": [None, "vrat_security"],
        "trained_on": [None, permit_today().isoformat()],
    }
    users.user_erase(user=viewer, reason="left long ago")
    training.refresh_from_db()
    assert training.person_name == "Test viewer"


@pytest.mark.rule("R-ACCESS-07")
@pytest.mark.parametrize(
    ("changes", "attr", "detail"),
    [
        (
            {"trained_on": date(2099, 1, 1)},
            "trained_on",
            "A training is recorded once it took place.",
        ),
        ({"topic": " "}, "topic", "Say what the training covered."),
        ({"trainer": " "}, "trainer", "Name who trained."),
        ({"trainer": "x" * 301}, "trainer", "Use at most 300 characters."),
        ({"kind": "cooking"}, "kind", "Choose what the training was about."),
    ],
)
def test_a_wrong_training_is_refused_on_its_field(
    *,
    as_manager: AuditContext,
    manager: User,
    lab: Lab,
    viewer: User,
    changes: dict[str, Any],
    attr: str,
    detail: str,
) -> None:
    before = Training.objects.count()
    with pytest.raises(services.InvalidTraining) as raised:
        record(manager, lab, viewer, **changes)
    assert (raised.value.attr, raised.value.detail) == (attr, detail)
    assert Training.objects.count() == before


@pytest.mark.rule("R-ACCESS-07")
def test_only_a_manager_records_and_only_for_a_member_with_a_name(
    as_manager: AuditContext, manager: User, lab: Lab, viewer: User, outsider: User
) -> None:
    curator = member_of(lab, Role.CURATOR, "a-curator")
    refused(Forbidden, "permission_denied", lambda: record(curator, lab, viewer), None)
    refused(services.NotAMember, "invalid_user", lambda: record(manager, lab, outsider), "username")
    nameless = member_of(lab, Role.TECHNICIAN, "nameless", first_name="", last_name="")
    with pytest.raises(NameMissing):
        record(manager, lab, nameless)


# The database on its own.


def test_the_database_keeps_a_training_and_changes_it_only_when_withdrawn(
    as_manager: AuditContext, manager: User, lab: Lab, viewer: User
) -> None:
    training = record(manager, lab, viewer)
    with pytest.raises(IntegrityError, match="never deleted"), transaction.atomic():
        Training.objects.filter(pk=training.pk).delete()
    with pytest.raises(IntegrityError, match="changes only once"), transaction.atomic():
        Training.objects.filter(pk=training.pk).update(topic="rewritten")
    with pytest.raises(IntegrityError, match="active member"), transaction.atomic():
        Training.objects.create(
            lab=lab,
            user=member_of(lab, Role.VIEWER, "gone", is_active=False),
            kind=TrainingKind.VRAT_SECURITY,
            trained_on=permit_today(),
            topic="t",
            trainer="t",
            recorded_by=manager,
        )


def test_the_database_wants_a_workplace_of_the_entrys_lab(
    manager: User, lab: Lab, viewer: User, other_lab: Lab
) -> None:
    for place in (None, place_of(other_lab)):
        with pytest.raises(IntegrityError, match="names a workplace"), transaction.atomic():
            VratAccess.objects.create(
                lab=lab, workplace=place, user=viewer, granted_by=manager, reason="r"
            )


# The API.


@pytest.mark.rule("R-ACCESS-07")
def test_a_manager_records_lists_and_withdraws_trainings_through_the_api(
    manager: User, lab: Lab, viewer: User
) -> None:
    client = logged_in(manager)
    created = client.post(
        TRAININGS_URL,
        {
            "username": "viewer",
            "kind": "vrat_security",
            "trained_on": "2026-12-07",
            "topic": "Security drill",
            "trainer": "Jana",
        },
        content_type="application/json",
    )
    assert created.status_code == 201, created.content
    body = created.json()
    assert (body["valid_until"], body["person_name"], body["recorded_by_name"]) == (
        "2027-12-07",
        "Test viewer",
        "Test manager",
    )
    listed = client.get(TRAININGS_URL).json()
    # The manager's GMO training of the fixtures (#354) is listed beside it.
    assert [row["public_id"] for row in listed if row["kind"] == "vrat_security"] == [
        body["public_id"]
    ]
    url = f"{TRAININGS_URL}{body['public_id']}/withdraw/"
    assert_problem(
        client.post(url, {"reason": " "}, content_type="application/json"), 400, "invalid", "reason"
    )
    assert client.post(url, {"reason": "error"}, content_type="application/json").status_code == 204
    assert_problem(
        client.post(url, {"reason": "again"}, content_type="application/json"),
        409,
        "training_withdrawn",
    )
    assert_problem(logged_in(viewer).get(TRAININGS_URL), 403, "permission_denied")


@pytest.mark.rule("R-ACCESS-06")
def test_the_list_of_one_workplace_through_the_api(manager: User, lab: Lab, viewer: User) -> None:
    other = second_place(lab)
    train(lab, viewer)
    client = logged_in(manager)
    for place in (place_of(lab), other):
        response = client.post(
            VRAT_URL,
            {"username": "viewer", "workplace": str(place.public_id), "reason": REASON},
            content_type="application/json",
        )
        assert response.status_code == 201, response.content
    rows = client.get(VRAT_URL, {"workplace": str(other.public_id)}).json()
    assert [(r["username"], r["workplace_name"]) for r in rows] == [("viewer", "Second workplace")]
    assert client.get(VRAT_URL, {"workplace": "not-a-uuid"}).json() == []
    untrained = member_of(lab, Role.CURATOR, "untrained")
    refused_response = client.post(
        VRAT_URL,
        {"username": untrained.username, "workplace": str(other.public_id), "reason": REASON},
        content_type="application/json",
    )
    assert_problem(refused_response, 422, "training_required", "username")


@pytest.mark.rule("R-ACCESS-07")
def test_home_warns_30_days_ahead_and_lists_the_access_that_stopped(
    manager: User, lab: Lab
) -> None:
    """Mirek's decision of 2026-12-06 (#330): Home warns the managers 30 days before a training
    runs out and lists the entries whose access stopped, since the day it stopped."""
    warned = member_of(lab, Role.TECHNICIAN, "warned", vrat_access=False)
    train(lab, warned, date(2026, 1, 10))  # counts through 2027-01-10
    give_vrat_access(lab, warned, trained=False)
    never = member_of(lab, Role.TECHNICIAN, "never", vrat_access=False)
    give_vrat_access(lab, never, trained=False)
    # An entry #329 could not place (its lab had several workplaces), written past the triggers.
    unplaced = member_of(lab, Role.TECHNICIAN, "unplaced", vrat_access=False)
    give_vrat_access(lab, unplaced)
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL session_replication_role = replica")
        cursor.execute(
            "UPDATE labs_vrataccess SET workplace_id = NULL WHERE user_id = %s", [unplaced.pk]
        )
    kinds = {Kind.VRAT_TRAINING_RUNS_OUT, Kind.VRAT_ACCESS_STOPPED}

    def home(day: date) -> list[tuple[str, str, date, date | None]]:
        moment = datetime.combine(day, time(9), PRAGUE)
        with time_machine.travel(moment, tick=False):
            groups = waiting(access=access_for(manager))
        return [
            (i.kind, i.subject, i.since, i.due) for g in groups if g.kind in kinds for i in g.items
        ]

    stopped_never = (Kind.VRAT_ACCESS_STOPPED, f"never ({WORKPLACE})", date(2020, 1, 1), None)
    unplaced_stays = (Kind.VRAT_ACCESS_STOPPED, "unplaced (no workplace)", date(2020, 1, 1), None)
    assert home(date(2026, 12, 10)) == [
        stopped_never,
        unplaced_stays,
    ]  # 31 days ahead: no warning yet
    runs_out = (
        Kind.VRAT_TRAINING_RUNS_OUT,
        f"warned ({WORKPLACE})",
        date(2026, 1, 10),
        date(2027, 1, 10),
    )
    assert home(date(2026, 12, 11)) == [runs_out, stopped_never, unplaced_stays]
    assert home(date(2027, 1, 10)) == [
        runs_out,
        stopped_never,
        unplaced_stays,
    ]  # its last day still counts
    stopped_warned = (Kind.VRAT_ACCESS_STOPPED, f"warned ({WORKPLACE})", date(2027, 1, 11), None)
    assert home(date(2027, 1, 11)) == [stopped_never, unplaced_stays, stopped_warned]


class TestTrainingContract(ViewsetContract):
    """Only managers read and record trainings, so no role reads without writing: the refused
    writes per role are in test_only_a_manager_records_and_only_for_a_member_with_a_name."""

    viewset = TrainingViewSet
    url = TRAININGS_URL
    writes = ()

    @pytest.fixture
    def obj(self, manager: User, lab: Lab, viewer: User, as_manager: AuditContext) -> Training:
        return train(lab, viewer, recorded_by=manager)

    @pytest.fixture
    def reader(self, manager: User) -> User:
        return manager

    @pytest.fixture
    def writer(self, manager: User) -> User:
        return manager

    # Not paged, and nested under a lab the outsider is not a member of: a 404 for all of it.
    def test_list_is_scoped(self, obj: Training, reader: User, outsider: User) -> None:
        listed = logged_in(reader).get(self.url).json()
        assert str(obj.public_id) in [row["public_id"] for row in listed]
        assert_problem(logged_in(outsider).get(self.url), 404, "not_found")
