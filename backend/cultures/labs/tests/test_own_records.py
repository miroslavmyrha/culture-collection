"""A manager's own entry on the VRAT access list and a manager's own training record are confirmed
by another manager of the lab (#518, Mirek's decision of 2026-12-26, ADR 0009 addendum of
2026-12-27), as a location grant is (#267). Until then they count for nothing. An entry or a
record for another person counts from when it is made, as before. The service and the table
decide the confirmation alike (ADR 0010)."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import pytest
from django.db import IntegrityError, InternalError, transaction
from django.db.backends.utils import CursorWrapper
from django.utils import timezone

from cultures.audit.context import AuditContext, audit_context
from cultures.audit.models import AuditEvent, Channel
from cultures.audit.tests.conftest import TEST_ROLES
from cultures.biosafety.policy import permit_today
from cultures.core.exceptions import DomainError, Forbidden, RuleViolation
from cultures.core.testing import assert_problem, logged_in
from cultures.labs import services
from cultures.labs.access import access_for
from cultures.labs.models import Lab, Training, TrainingKind, VratAccess, Workplace
from cultures.labs.permissions import Role
from cultures.labs.selectors import has_vrat_access, is_trained
from cultures.overview.selectors import NOT_CONFIRMED, Kind, waiting
from cultures.users import services as users
from cultures.users.models import User

from .conftest import LAB_URL, WORKPLACE, member_of, membership, train

pytestmark = pytest.mark.django_db
VRAT_URL = f"{LAB_URL}vrat-access/"
TRAININGS_URL = f"{LAB_URL}trainings/"
REASON = "works with the VRAT strains"
CHECKED = "Checked the certificate."
DB_ERRORS = (IntegrityError, InternalError)


@contextmanager
def acting(user: User) -> Iterator[None]:
    """Each step in its own request, as two managers make them."""
    with audit_context(channel=Channel.API, actor=user):
        yield


def place_of(lab: Lab) -> Workplace:
    return Workplace.objects.get(lab=lab, name=WORKPLACE)


def put_on(by: User, lab: Lab, user: User) -> VratAccess:
    with acting(by):
        return services.vrat_access_grant(
            access=access_for(by), lab=lab, user=user, reason=REASON, workplace=place_of(lab)
        )


def confirm_entry(by: User, entry: VratAccess, reason: str = CHECKED) -> VratAccess:
    with acting(by):
        return services.vrat_access_confirm(access=access_for(by), entry=entry, reason=reason)


def record(by: User, lab: Lab, user: User) -> Training:
    data = services.NewTraining(
        kind=TrainingKind.VRAT_SECURITY,
        trained_on=permit_today(),
        topic="Security against misuse, loss and theft",
        trainer="Jana Školitelová",
    )
    with acting(by):
        return services.training_record(access=access_for(by), lab=lab, user=user, data=data)


def confirm_training(by: User, training: Training, reason: str = CHECKED) -> Training:
    with acting(by):
        return services.training_confirm(access=access_for(by), training=training, reason=reason)


def refused(error: type[DomainError], code: str, call: Any) -> DomainError:
    before = (
        list(VratAccess.objects.order_by("pk").values()),
        list(Training.objects.order_by("pk").values()),
        AuditEvent.objects.count(),
    )
    with pytest.raises(error) as raised:
        call()
    assert raised.value.code == code
    after = (
        list(VratAccess.objects.order_by("pk").values()),
        list(Training.objects.order_by("pk").values()),
        AuditEvent.objects.count(),
    )
    assert after == before
    return raised.value


def last_event() -> AuditEvent:
    event = AuditEvent.objects.order_by("-pk").first()
    assert event is not None
    return event


@pytest.fixture
def deputy(lab: Lab) -> User:
    """The lab's second manager."""
    return member_of(lab, Role.MANAGER, "deputy")


# The VRAT access list.


@pytest.mark.rule("R-ACCESS-01")
def test_a_managers_own_entry_counts_once_a_second_manager_confirms_it(
    lab: Lab, manager: User, deputy: User
) -> None:
    train(lab, manager)
    entry = put_on(manager, lab, manager)
    assert entry.awaits_confirmation
    granted = last_event()
    assert granted.event_type == "vrat_access_granted"
    assert granted.changes["awaits_confirmation"] == [None, True]
    now = timezone.now()
    place = place_of(lab).pk
    assert not has_vrat_access(user=manager, lab=lab, at=now, workplace_id=place)

    confirmed = confirm_entry(deputy, entry)
    assert (confirmed.confirmed_by, confirmed.awaits_confirmation) == (deputy, False)
    confirmed_at = confirmed.confirmed_at
    assert confirmed_at is not None
    event = last_event()
    assert (event.event_type, event.actor, event.reason, event.subject_id, event.lab_id) == (
        "vrat_access_confirmed",
        deputy,
        CHECKED,
        entry.public_id,
        lab.pk,
    )
    assert event.changes == {
        "user": [str(manager.public_id)] * 2,
        "confirmed_by": [None, str(deputy.public_id)],
    }
    assert has_vrat_access(user=manager, lab=lab, at=timezone.now(), workplace_id=place)
    # The list's history: before its confirmation the entry counted for nothing.
    before = confirmed_at - timedelta(microseconds=1)
    assert not has_vrat_access(user=manager, lab=lab, at=before, workplace_id=place)


@pytest.mark.rule("R-ACCESS-01")
def test_an_entry_for_another_person_counts_at_once_and_waits_for_nobody(
    lab: Lab, manager: User, deputy: User, viewer: User
) -> None:
    train(lab, viewer)
    entry = put_on(manager, lab, viewer)
    assert not entry.awaits_confirmation
    assert "awaits_confirmation" not in last_event().changes
    assert has_vrat_access(user=viewer, lab=lab, at=timezone.now())
    refused(services.NothingToConfirm, "nothing_to_confirm", lambda: confirm_entry(deputy, entry))
    # A second manager's entry of the first is for another person too.
    train(lab, manager)
    assert not put_on(deputy, lab, manager).awaits_confirmation


@pytest.mark.rule("R-ACCESS-01")
def test_nobody_confirms_their_own_entry_and_only_a_manager_of_the_lab_confirms(
    lab: Lab, manager: User, curator: User, outsider: User
) -> None:
    train(lab, manager)
    entry = put_on(manager, lab, manager)
    refused(services.ConfirmOwnEntry, "confirm_own_entry", lambda: confirm_entry(manager, entry))
    for who in (curator, outsider):
        refused(Forbidden, "permission_denied", lambda who=who: confirm_entry(who, entry))
    assert entry.awaits_confirmation


@pytest.mark.rule("R-ACCESS-01")
def test_an_entry_is_confirmed_once_while_open_with_a_reason(
    lab: Lab, manager: User, deputy: User
) -> None:
    train(lab, manager)
    entry = put_on(manager, lab, manager)
    refused(RuleViolation, "reason_required", lambda: confirm_entry(deputy, entry, " "))
    confirm_entry(deputy, entry)
    refused(services.NothingToConfirm, "nothing_to_confirm", lambda: confirm_entry(deputy, entry))
    with acting(deputy):
        services.vrat_access_end(access=access_for(deputy), entry=entry, reason="moved on")
    again = put_on(manager, lab, manager)
    with acting(deputy):
        services.vrat_access_end(access=access_for(deputy), entry=again, reason="withdrawn")
    refused(services.VratAccessEnded, "vrat_access_ended", lambda: confirm_entry(deputy, again))


@pytest.mark.rule("R-ACCESS-01")
def test_the_confirmation_asks_for_the_training_of_the_year(
    lab: Lab, manager: User, deputy: User
) -> None:
    training = train(lab, manager)
    entry = put_on(manager, lab, manager)
    with acting(deputy):
        services.training_withdraw(access=access_for(deputy), training=training, reason="error")
    refused(services.TrainingRequired, "training_required", lambda: confirm_entry(deputy, entry))
    train(lab, manager)
    assert not confirm_entry(deputy, entry).awaits_confirmation


@pytest.mark.rule("R-ACCESS-01")
def test_home_tells_the_managers_an_own_entry_counts_for_nothing_yet(
    lab: Lab, manager: User, deputy: User
) -> None:
    train(lab, manager)
    entry = put_on(manager, lab, manager)

    def stopped() -> list[tuple[str, str]]:
        return [
            (item.subject, item.reason)
            for group in waiting(access=access_for(deputy))
            if group.kind == Kind.VRAT_ACCESS_STOPPED
            for item in group.items
        ]

    assert stopped() == [(f"{manager.first_name} {manager.last_name} ({WORKPLACE})", NOT_CONFIRMED)]
    confirm_entry(deputy, entry)
    assert stopped() == []


# The trainings.


@pytest.mark.rule("R-ACCESS-07")
def test_a_managers_own_training_counts_once_a_second_manager_confirms_it(
    lab: Lab, manager: User, deputy: User
) -> None:
    training = record(manager, lab, manager)
    assert training.awaits_confirmation
    assert last_event().changes["awaits_confirmation"] == [None, True]
    assert not is_trained(user=manager, lab_id=lab.pk, day=permit_today())
    # Not trained yet: the manager does not go on the VRAT access list either.
    refused(services.TrainingRequired, "training_required", lambda: put_on(manager, lab, manager))

    confirmed = confirm_training(deputy, training)
    assert (confirmed.confirmed_by, confirmed.awaits_confirmation) == (deputy, False)
    event = last_event()
    assert (event.event_type, event.actor, event.reason, event.subject_id) == (
        "training_confirmed",
        deputy,
        CHECKED,
        training.public_id,
    )
    assert event.changes == {
        "user": [str(manager.public_id)] * 2,
        "confirmed_by": [None, str(deputy.public_id)],
    }
    assert is_trained(user=manager, lab_id=lab.pk, day=permit_today())
    assert put_on(manager, lab, manager).awaits_confirmation


@pytest.mark.rule("R-ACCESS-07")
@pytest.mark.parametrize("kind", [TrainingKind.GMO, TrainingKind.RAT_SECURITY])
def test_every_kind_of_own_training_waits_for_the_second_manager(
    lab: Lab, deputy: User, kind: str
) -> None:
    """A GMO or RAT security training lets its holder work alone as the VRAT one does."""
    manager = member_of(lab, Role.MANAGER, "untrained", gmo_trained=False, rat_trained=False)
    data = services.NewTraining(kind=kind, trained_on=permit_today(), topic="t", trainer="t")
    with acting(manager):
        training = services.training_record(
            access=access_for(manager), lab=lab, user=manager, data=data
        )
    assert not is_trained(user=manager, lab_id=lab.pk, day=permit_today(), kind=kind)
    confirm_training(deputy, training)
    assert is_trained(user=manager, lab_id=lab.pk, day=permit_today(), kind=kind)


@pytest.mark.rule("R-ACCESS-07")
def test_a_training_of_another_person_counts_at_once_and_waits_for_nobody(
    lab: Lab, manager: User, deputy: User, viewer: User
) -> None:
    training = record(manager, lab, viewer)
    assert not training.awaits_confirmation
    assert "awaits_confirmation" not in last_event().changes
    assert is_trained(user=viewer, lab_id=lab.pk, day=permit_today())
    refused(
        services.NothingToConfirm,
        "nothing_to_confirm",
        lambda: confirm_training(deputy, training),
    )


@pytest.mark.rule("R-ACCESS-07")
def test_nobody_confirms_their_own_training_and_only_a_manager_of_the_lab_confirms(
    lab: Lab, manager: User, deputy: User, curator: User, outsider: User
) -> None:
    training = record(manager, lab, manager)
    refused(
        services.ConfirmOwnTraining,
        "confirm_own_training",
        lambda: confirm_training(manager, training),
    )
    for who in (curator, outsider):
        refused(Forbidden, "permission_denied", lambda who=who: confirm_training(who, training))
    refused(RuleViolation, "reason_required", lambda: confirm_training(deputy, training, ""))
    confirm_training(deputy, training)
    refused(
        services.NothingToConfirm,
        "nothing_to_confirm",
        lambda: confirm_training(deputy, training),
    )


@pytest.mark.rule("R-ACCESS-07")
def test_a_withdrawn_training_or_one_of_a_person_who_left_is_not_confirmed(
    lab: Lab, manager: User, deputy: User
) -> None:
    withdrawn = record(manager, lab, manager)
    with acting(deputy):
        services.training_withdraw(access=access_for(deputy), training=withdrawn, reason="error")
    refused(
        services.TrainingWithdrawn,
        "training_withdrawn",
        lambda: confirm_training(deputy, withdrawn),
    )
    left = record(manager, lab, manager)
    with acting(deputy):
        services.member_remove(access=access_for(deputy), membership=membership(manager, lab))
    refused(services.NotAMember, "invalid_user", lambda: confirm_training(deputy, left))


# The table decides the confirmation as the service does (ADR 0010).

CONFIRMERS = [
    "a second manager",
    "an inactive manager",
    "a curator",
    "a manager of another lab",
    "the person",
]


def _confirmer(which: str, lab: Lab, person: User, deputy: User, outsider: User) -> User:
    if which == "a second manager":
        return deputy
    if which == "an inactive manager":
        return member_of(lab, Role.MANAGER, "inactive-manager", is_active=False)
    if which == "a curator":
        return member_of(lab, Role.CURATOR, "a-curator")
    if which == "a manager of another lab":
        return outsider
    return person


def _service_says(call: Any) -> bool:
    """Whether the service confirms; rolled back either way."""
    try:
        with transaction.atomic():
            call()
            transaction.set_rollback(True)
    except DomainError:
        return False
    return True


def _table_says(model: type[VratAccess] | type[Training], pk: int, confirmer: User) -> bool:
    """Whether the table takes the UPDATE the service writes, past every service; rolled back
    either way."""
    try:
        with transaction.atomic():
            model.objects.filter(pk=pk).update(confirmed_by=confirmer, confirmed_at=timezone.now())
            transaction.set_rollback(True)
    except DB_ERRORS:
        return False
    return True


ENTRIES = ["own, waiting", "own, confirmed", "for another person", "own, ended"]


@pytest.mark.rule("R-ACCESS-01")
@pytest.mark.parametrize("confirmer", CONFIRMERS)
@pytest.mark.parametrize("state", ENTRIES)
def test_the_table_confirms_an_entry_exactly_when_the_service_does(
    *, state: str, confirmer: str, lab: Lab, deputy: User, outsider: User
) -> None:
    person = member_of(lab, Role.MANAGER, "person")
    train(lab, person)
    entry = put_on(deputy if state == "for another person" else person, lab, person)
    if state == "own, confirmed":
        confirm_entry(deputy, entry)
    if state == "own, ended":
        with acting(deputy):
            services.vrat_access_end(access=access_for(deputy), entry=entry, reason="moved on")
    who = _confirmer(confirmer, lab, person, deputy, outsider)
    service = _service_says(lambda: confirm_entry(who, entry))
    table = _table_says(VratAccess, entry.pk, who)
    assert table == service, (state, confirmer, "service", service, "table", table)
    assert service is (state == "own, waiting" and confirmer == "a second manager")


TRAININGS = [
    "own, waiting",
    "own, confirmed",
    "of another person",
    "own, withdrawn",
    "own, the person left the lab",
    "own, the person was deactivated",
]


@pytest.mark.rule("R-ACCESS-07")
@pytest.mark.parametrize("confirmer", CONFIRMERS)
@pytest.mark.parametrize("state", TRAININGS)
def test_the_table_confirms_a_training_exactly_when_the_service_does(
    *, state: str, confirmer: str, lab: Lab, deputy: User, outsider: User
) -> None:
    person = member_of(lab, Role.MANAGER, "person")
    training = record(deputy if state == "of another person" else person, lab, person)
    if state == "own, confirmed":
        confirm_training(deputy, training)
    if state == "own, withdrawn":
        with acting(deputy):
            services.training_withdraw(access=access_for(deputy), training=training, reason="e")
    if state == "own, the person left the lab":
        with acting(deputy):
            services.member_remove(access=access_for(deputy), membership=membership(person, lab))
    if state == "own, the person was deactivated":
        with acting(deputy):
            users.user_deactivate(user=person, reason="left the institute")
    who = _confirmer(confirmer, lab, person, deputy, outsider)
    service = _service_says(lambda: confirm_training(who, training))
    table = _table_says(Training, training.pk, who)
    assert table == service, (state, confirmer, "service", service, "table", table)
    assert service is (state == "own, waiting" and confirmer == "a second manager")


def test_the_table_takes_an_entry_and_a_training_only_unconfirmed(
    as_manager: AuditContext, lab: Lab, manager: User, deputy: User
) -> None:
    now = timezone.now()
    with pytest.raises(IntegrityError, match="starts unconfirmed"), transaction.atomic():
        VratAccess.objects.create(
            lab=lab,
            workplace=place_of(lab),
            user=manager,
            granted_by=manager,
            reason="r",
            confirmed_by=deputy,
            confirmed_at=now,
        )
    with pytest.raises(IntegrityError, match="starts unconfirmed"), transaction.atomic():
        Training.objects.create(
            lab=lab,
            user=manager,
            kind=TrainingKind.VRAT_SECURITY,
            trained_on=permit_today(),
            topic="t",
            trainer="t",
            recorded_by=manager,
            confirmed_by=deputy,
            confirmed_at=now,
        )


@pytest.mark.rule("R-ACCESS-01", "R-ACCESS-07")
def test_the_runtime_role_confirms_an_own_training_and_an_own_entry(
    lab: Lab, manager: User, deputy: User, runtime_role: CursorWrapper
) -> None:
    """The guards run with the rights of whoever writes: the API's role (ADR 0005)."""
    runtime_role.execute("SELECT current_user")
    assert runtime_role.fetchone() == (TEST_ROLES.runtime,)
    training = confirm_training(deputy, record(manager, lab, manager))
    assert training.confirmed_by_id == deputy.pk
    entry = confirm_entry(deputy, put_on(manager, lab, manager))
    assert entry.confirmed_by_id == deputy.pk
    assert has_vrat_access(user=manager, lab=lab, at=timezone.now())


# The API.


@pytest.mark.rule("R-ACCESS-01")
def test_the_list_shows_an_own_entry_waiting_and_a_second_manager_confirms_it(
    lab: Lab, manager: User, deputy: User
) -> None:
    train(lab, manager)
    body = {"username": manager.username, "workplace": str(place_of(lab).public_id), "reason": "r"}
    created = logged_in(manager).post(VRAT_URL, body, content_type="application/json")
    assert created.status_code == 201
    row = created.json()
    assert (row["awaits_confirmation"], row["may_confirm"], row["confirmed_by"]) == (
        True,
        False,
        None,
    )
    url = f"{VRAT_URL}{row['public_id']}/confirm/"
    own = logged_in(manager).post(url, {"reason": "mine"}, content_type="application/json")
    assert_problem(own, 422, "confirm_own_entry")
    listed = {e["public_id"]: e for e in logged_in(deputy).get(VRAT_URL).json()}
    assert listed[row["public_id"]]["may_confirm"] is True
    response = logged_in(deputy).post(url, {"reason": CHECKED}, content_type="application/json")
    assert response.status_code == 200
    answer = response.json()
    assert (answer["awaits_confirmation"], answer["may_confirm"], answer["confirmed_by"]) == (
        False,
        False,
        deputy.username,
    )
    assert_problem(
        logged_in(deputy).post(url, {"reason": CHECKED}, content_type="application/json"),
        409,
        "nothing_to_confirm",
    )


@pytest.mark.rule("R-ACCESS-07")
def test_the_trainings_show_an_own_record_waiting_and_a_second_manager_confirms_it(
    lab: Lab, manager: User, deputy: User
) -> None:
    body = {
        "username": manager.username,
        "kind": TrainingKind.VRAT_SECURITY,
        "trained_on": permit_today().isoformat(),
        "topic": "Security",
        "trainer": "Jana Školitelová",
    }
    created = logged_in(manager).post(TRAININGS_URL, body, content_type="application/json")
    assert created.status_code == 201
    row = created.json()
    assert (row["awaits_confirmation"], row["may_confirm"]) == (True, False)
    url = f"{TRAININGS_URL}{row['public_id']}/confirm/"
    own = logged_in(manager).post(url, {"reason": "mine"}, content_type="application/json")
    assert_problem(own, 422, "confirm_own_training")
    listed = {t["public_id"]: t for t in logged_in(deputy).get(TRAININGS_URL).json()}
    assert listed[row["public_id"]]["may_confirm"] is True
    response = logged_in(deputy).post(url, {"reason": CHECKED}, content_type="application/json")
    assert response.status_code == 200
    assert (response.json()["awaits_confirmation"], response.json()["confirmed_by"]) == (
        False,
        deputy.username,
    )


@pytest.mark.parametrize("role", [Role.VIEWER, Role.TECHNICIAN, Role.CURATOR])
def test_only_managers_confirm_through_the_api(
    role: Role, team: dict[Role, User], lab: Lab, manager: User
) -> None:
    train(lab, manager)
    entry = put_on(manager, lab, manager)
    training = record(manager, lab, manager)
    client = logged_in(team[role])
    for url in (
        f"{VRAT_URL}{entry.public_id}/confirm/",
        f"{TRAININGS_URL}{training.public_id}/confirm/",
    ):
        response = client.post(url, {"reason": "r"}, content_type="application/json")
        assert_problem(response, 404, "not_found")
    entry.refresh_from_db()
    training.refresh_from_db()
    assert (entry.awaits_confirmation, training.awaits_confirmation) == (True, True)
