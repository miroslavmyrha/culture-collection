"""Sign-in and sign-out are events of the person (#461).

Every path that signs a person in or out writes one event in the transaction that writes or
ends the session, with the channel and the request id and nothing secret. A wrong password or
code writes none: that is the login_failed log line of the login limits (ADR 0007).
"""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pyotp
import pytest
import time_machine
from django.conf import settings
from django.test import Client
from django.utils import timezone
from model_bakery import baker

from cultures.audit.models import AuditEvent
from cultures.core.request_id import HEADER
from cultures.core.testing import assert_problem, logged_in
from cultures.users.models import User
from cultures.users.signin import NEW_SIGN_IN, NO_SECOND_FACTOR, SESSION_LABEL

from .soft_key import SoftKey
from .test_second_factor import (
    CODE,
    KEY,
    KEY_OPTIONS,
    ME,
    PASSWORD,
    TOTP,
    TOTP_SETUP,
    enrol_key,
    enrol_totp,
    give_code,
    password_step,
    post,
    user,
)

__all__ = ["user"]

pytestmark = pytest.mark.django_db
LOGOUT = "/api/v1/auth/logout/"
SESSION_EVENTS = ("user_signed_in", "user_signed_out", "user_session_ended")
SignIn = Callable[[User], tuple[Client, Any]]


def session_events(event_type: str | None = None) -> list[AuditEvent]:
    found = AuditEvent.objects.filter(event_type__in=SESSION_EVENTS)
    if event_type is not None:
        found = found.filter(event_type=event_type)
    return list(found.order_by("pk"))


def stored_text(event: AuditEvent) -> str:
    """Every column of the event as the database holds it."""
    return str(list(AuditEvent.objects.filter(pk=event.pk).values().get().values()))


def holds_no_secret(event: AuditEvent, client: Client) -> bool:
    stored = stored_text(event)
    secrets = [PASSWORD, *(cookie.value for cookie in client.cookies.values() if cookie.value)]
    return not any(secret in stored for secret in secrets)


def of_the_person(event: AuditEvent, person: User, channel: str, response: Any) -> None:
    assert (event.actor_id, event.actor_kind, event.actor_label) == (
        person.pk,
        "user",
        f"user:{person.public_id}",
    )
    assert (event.subject_type, event.subject_id, event.lab_id) == ("user", person.public_id, None)
    assert event.channel == channel
    assert event.request_id == response.headers[HEADER]


# --- signing in ---------------------------------------------------------------------------------


def with_app(person: User) -> tuple[str, list[str]]:
    """An authenticator app enrolled at an earlier sign-in. Returns its secret and codes."""
    client = Client()
    password_step(client, person.username)
    return enrol_totp(client, person.username)


def by_enrolment(person: User) -> tuple[Client, Any]:
    client = Client()
    password_step(client, person.username)
    give_code(client, person.username)
    secret = post(client, TOTP_SETUP).json()["secret"]
    return client, post(client, TOTP, {"code": pyotp.TOTP(secret).now()})


def by_totp(person: User) -> tuple[Client, Any]:
    secret, _ = with_app(person)
    client = Client()
    password_step(client, person.username)
    with time_machine.travel(timezone.now() + timedelta(seconds=30)):
        code = pyotp.TOTP(secret).now()
        return client, post(client, CODE, {"method": "totp", "code": code})


def by_recovery_code(person: User) -> tuple[Client, Any]:
    _, codes = with_app(person)
    client = Client()
    password_step(client, person.username)
    return client, post(client, CODE, {"method": "recovery_code", "code": codes[0]})


def by_security_key(person: User) -> tuple[Client, Any]:
    key = SoftKey()
    first = Client()
    password_step(first, person.username)
    assert enrol_key(first, key, person.username).status_code == 201
    client = Client()
    password_step(client, person.username)
    options = post(client, KEY_OPTIONS).json()["options"]
    return client, post(client, KEY, {"credential": key.sign(options)})


SIGN_INS: list[SignIn] = [by_enrolment, by_totp, by_recovery_code, by_security_key]


@pytest.mark.rule("R-AUDIT-06")
@pytest.mark.parametrize("sign_in", SIGN_INS, ids=lambda way: way.__name__)
def test_each_sign_in_path_records_the_sign_in(user: User, sign_in: SignIn) -> None:
    client, response = sign_in(user)
    assert response.status_code in (200, 201), response.content
    assert client.get(ME).status_code == 200
    # The enrolment of an earlier sign-in recorded its own sign-in first.
    event = session_events("user_signed_in")[-1]
    of_the_person(event, user, "api", response)
    assert event.changes == {"signed_in": [False, True]}
    assert holds_no_secret(event, client)


@pytest.mark.rule("R-AUDIT-06")
def test_a_wrong_password_or_code_records_no_event(user: User) -> None:
    secret, _ = with_app(user)
    before = session_events()
    assert_problem(password_step(Client(), password="wrong"), 400, "invalid_credentials")
    client = Client()
    password_step(client)
    wrong = "000000" if pyotp.TOTP(secret).now() != "000000" else "111111"
    assert_problem(post(client, CODE, {"method": "totp", "code": wrong}), 422, "wrong_code")
    assert session_events() == before


# --- signing out --------------------------------------------------------------------------------


@pytest.mark.rule("R-AUDIT-06")
def test_signing_out_records_it(user: User) -> None:
    client = logged_in(user)
    response = client.post(LOGOUT)
    assert response.status_code == 204
    assert_problem(client.get(ME), 401, "not_authenticated")
    (event,) = session_events()
    assert event.event_type == "user_signed_out"
    of_the_person(event, user, "api", response)
    assert event.changes == {"signed_in": [True, False]}


@pytest.mark.rule("R-AUDIT-06")
def test_signing_out_of_the_admin_records_it() -> None:
    staff: User = baker.make(User, username="staff", is_staff=True)
    client = logged_in(staff)
    response = client.post(f"/{settings.ADMIN_PATH}logout/")
    assert response.status_code == 200
    assert "_auth_user_id" not in client.session
    (event,) = session_events()
    assert event.event_type == "user_signed_out"
    of_the_person(event, staff, "web", response)


# --- the app ends a session ---------------------------------------------------------------------


@pytest.mark.rule("R-AUDIT-06")
@pytest.mark.parametrize(
    ("path", "channel"), [(ME, "api"), (f"/{settings.ADMIN_PATH}", "web")], ids=["api", "admin"]
)
def test_a_session_ended_for_want_of_a_second_factor_is_recorded(
    user: User, path: str, channel: str
) -> None:
    user.is_staff = True
    user.save()
    client = Client()
    client.force_login(user)  # login() without the steps, as a session from before #176
    response = client.get(path)
    assert response.status_code in (302, 401)
    assert "_auth_user_id" not in client.session
    (event,) = session_events()
    assert event.event_type == "user_session_ended"
    assert (event.actor_id, event.actor_kind, event.actor_label) == (None, "system", SESSION_LABEL)
    assert (event.subject_type, event.subject_id) == ("user", user.public_id)
    assert event.channel == channel
    assert event.request_id == response.headers[HEADER]
    assert event.changes == {"signed_in": [True, False], "cause": [None, NO_SECOND_FACTOR]}


@pytest.mark.rule("R-AUDIT-06")
def test_a_new_password_step_records_the_end_of_the_session_before_it(user: User) -> None:
    client = logged_in(user)
    response = password_step(client)
    assert response.status_code == 200
    assert_problem(client.get(ME), 401, "not_authenticated")
    (event,) = session_events()
    assert event.event_type == "user_session_ended"
    assert (event.actor_kind, event.subject_id) == ("system", user.public_id)
    assert event.changes == {"signed_in": [True, False], "cause": [None, NEW_SIGN_IN]}
    assert event.request_id == response.headers[HEADER]
