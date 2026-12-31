"""The sign-in and a confirmed factor reset of the same person (#435).

The last step of a sign-in checks the account again under the user's row lock, the lock the
reset takes, and writes the session before it lets go: a reset confirmed first refuses the
sign-in, a reset confirmed after it ends the new session. Either way no session of the person
is left after the reset. A password step begun before a confirmed reset ends with it.
"""

import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pyotp
import pytest
import time_machine
from django.contrib import auth
from django.db import connection
from django.test import Client
from django.utils import timezone

from cultures.audit.context import audit_context
from cultures.audit.models import Channel
from cultures.core.testing import assert_problem, run_before
from cultures.labs.models import Lab
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import make_lab, member_of
from cultures.users import factors, signin
from cultures.users.models import FactorReset, RecoveryCode, TotpDevice, User

WORDS = "correct horse battery"
LOGIN, ME, CODE = "/api/v1/auth/login/", "/api/v1/auth/me/", "/api/v1/auth/second-factor/"
USE, SETUP, TOTP = (
    "/api/v1/auth/enrolment-code/",
    "/api/v1/auth/factors/totp/setup/",
    "/api/v1/auth/factors/totp/",
)
INSIDE_WAIT = 1.5  # seconds the sign-in waits, inside its lock, for the reset to finish


def post(client: Client, url: str, body: dict[str, Any]) -> Any:
    return client.post(url, body, content_type="application/json")


def setting_up(lab: Lab) -> tuple[User, User, User]:
    """A technician with a password, and the two managers of the lab."""
    person = member_of(lab, Role.TECHNICIAN, "returning")
    person.set_password(WORDS)
    person.save()
    return person, member_of(lab, Role.MANAGER, "first"), member_of(lab, Role.MANAGER, "second")


def with_app(person: User) -> str:
    """An authenticator app enrolled a minute ago, so the current code is still unused."""
    secret = pyotp.random_base32()
    with (
        time_machine.travel(timezone.now() - timedelta(minutes=1)),
        audit_context(channel=Channel.COMMAND, actor=person),
    ):
        factors.totp_enrol(user=person, secret=secret, code=pyotp.TOTP(secret).now())
    return secret


def proposed(lab: Lab, person: User, first: User) -> FactorReset:
    with audit_context(channel=Channel.COMMAND, actor=first):
        return factors.factor_reset_propose(actor=first, user=person, lab=lab, reason="Lost.")


def confirming(reset: FactorReset, second: User) -> Callable[[], None]:
    def confirm() -> None:
        with audit_context(channel=Channel.COMMAND, actor=second):
            factors.factor_reset_confirm(actor=second, reset=reset, reason="Checked.")

    return confirm


def password_step(client: Client) -> None:
    assert post(client, LOGIN, {"username": "returning", "password": WORDS}).status_code == 200


@pytest.mark.django_db
@pytest.mark.rule("R-ACCESS-04")
@pytest.mark.parametrize("reset_first", [True, False])
def test_a_reset_and_a_sign_in_leave_no_session(reset_first: bool) -> None:
    lab = make_lab(name="Mycology", code="MYC")
    person, first, second = setting_up(lab)
    secret = with_app(person)
    confirm = confirming(proposed(lab, person, first), second)
    client = Client()
    password_step(client)
    code = {"method": "totp", "code": pyotp.TOTP(secret).now()}
    if reset_first:
        # Confirmed after the code was accepted and before the session is created.
        with run_before(signin, "finish", confirm):
            assert_problem(post(client, CODE, code), 401, "not_authenticated")
        assert signin.PENDING not in client.session
    else:
        assert post(client, CODE, code).status_code == 200
        assert client.get(ME).status_code == 200
        confirm()
    assert_problem(client.get(ME), 401, "not_authenticated")
    assert not TotpDevice.objects.filter(user=person).exists()


@pytest.mark.django_db
@pytest.mark.rule("R-ACCESS-04")
def test_a_reset_confirmed_during_the_first_enrolment_ends_it() -> None:
    lab = make_lab(name="Mycology", code="MYC")
    person, first, second = setting_up(lab)
    with audit_context(channel=Channel.COMMAND, actor=first):
        enrolment = factors.enrolment_code_issue(actor=first, user=person, lab=lab, reason="New.")
    confirm = confirming(proposed(lab, person, first), second)
    client = Client()
    password_step(client)
    assert post(client, USE, {"code": enrolment}).status_code == 204
    secret = post(client, SETUP, {}).json()["secret"]
    with run_before(signin, "finish", confirm):
        enrolled = post(client, TOTP, {"code": pyotp.TOTP(secret).now()})
    assert_problem(enrolled, 401, "not_authenticated")
    assert_problem(client.get(ME), 401, "not_authenticated")
    # The refused step leaves nothing of itself in the session.
    assert signin.PENDING not in client.session
    assert signin.ENROLMENT not in client.session
    assert not TotpDevice.objects.filter(user=person).exists()
    assert not RecoveryCode.objects.filter(user=person).exists()


@pytest.mark.django_db
@pytest.mark.rule("R-ACCESS-04")
def test_a_password_step_from_before_a_reset_enrols_nothing() -> None:
    lab = make_lab(name="Mycology", code="MYC")
    person, first, second = setting_up(lab)
    with_app(person)
    reset = proposed(lab, person, first)
    client = Client()
    password_step(client)
    with audit_context(channel=Channel.COMMAND, actor=second):
        _, enrolment = factors.factor_reset_confirm(actor=second, reset=reset, reason="Checked.")
    assert_problem(post(client, USE, {"code": enrolment}), 401, "not_authenticated")
    assert_problem(post(client, SETUP, {}), 401, "not_authenticated")
    assert not TotpDevice.objects.filter(user=person).exists()
    # A new password step takes the same code, and the person signs in: the reset confirmed
    # before this step does not end it.
    again = Client()
    password_step(again)
    assert post(again, USE, {"code": enrolment}).status_code == 204
    secret = post(again, SETUP, {}).json()["secret"]
    assert post(again, TOTP, {"code": pyotp.TOTP(secret).now()}).status_code == 201
    assert again.get(ME).status_code == 200


@pytest.mark.django_db
@pytest.mark.rule("R-ACCESS-04")
def test_a_reset_only_proposed_leaves_the_password_step() -> None:
    """Only a confirmed reset takes the factors away: a proposal waits, and so does the step."""
    lab = make_lab(name="Mycology", code="MYC")
    person, first, _ = setting_up(lab)
    secret = with_app(person)
    client = Client()
    password_step(client)
    proposed(lab, person, first)
    code = {"method": "totp", "code": pyotp.TOTP(secret).now()}
    assert post(client, CODE, code).status_code == 200
    assert client.get(ME).status_code == 200


@pytest.mark.django_db
@pytest.mark.rule("R-ACCESS-04")
def test_a_reset_of_another_person_leaves_the_password_step() -> None:
    lab = make_lab(name="Mycology", code="MYC")
    person, first, second = setting_up(lab)
    secret = with_app(person)
    colleague = member_of(lab, Role.TECHNICIAN, "colleague")
    client = Client()
    password_step(client)
    confirming(proposed(lab, colleague, first), second)()
    code = {"method": "totp", "code": pyotp.TOTP(secret).now()}
    assert post(client, CODE, code).status_code == 200
    assert client.get(ME).status_code == 200


@pytest.mark.django_db(transaction=True)
@pytest.mark.slow
@pytest.mark.rule("R-ACCESS-04")
def test_a_reset_waits_for_the_session_being_created(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real threads and transactions. The sign-in stops after its check, right before
    login(), and waits up to INSIDE_WAIT for the reset to finish. While the sign-in holds the
    user's row the reset cannot: it runs after the commit and finds the new session. Without
    that lock it would finish first and the session created after it would stay."""
    lab = make_lab(name="Mycology", code="MYC")
    person, first, second = setting_up(lab)
    secret = with_app(person)
    confirm = confirming(proposed(lab, person, first), second)
    client = Client()
    password_step(client)
    inside, reset_done = threading.Event(), threading.Event()
    login = auth.login  # what signin.finish calls

    def wait_then_login(*args: Any, **kwargs: Any) -> None:
        inside.set()
        reset_done.wait(INSIDE_WAIT)
        login(*args, **kwargs)

    monkeypatch.setattr(signin, "login", wait_then_login)
    statuses: list[int] = []

    def sign_in() -> None:
        try:
            code = {"method": "totp", "code": pyotp.TOTP(secret).now()}
            statuses.append(post(client, CODE, code).status_code)
        finally:
            connection.close()

    def reset() -> None:
        try:
            assert inside.wait(5)
            confirm()
            reset_done.set()
        finally:
            connection.close()

    threads = [threading.Thread(target=sign_in), threading.Thread(target=reset)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    # The sign-in's own response may come after the reset deleted the session (400).
    assert statuses in ([200], [400])
    assert FactorReset.objects.get().confirmed_at is not None
    assert_problem(client.get(ME), 401, "not_authenticated")
