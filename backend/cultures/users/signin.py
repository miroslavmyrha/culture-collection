"""The two steps of a sign-in (ADR 0009, #176), kept in the session.

The password step does not sign anyone in: it rotates the session key and stores who passed
it, with that user's session hash and the time (PENDING). Django's login() runs only after a
second factor, or after the first one is enrolled, and marks the session with the time of
that second factor (VERIFIED_AT). SecondFactorMiddleware ends every signed-in session without
the mark, so no other path to login() (an old session from before #176, a view that calls
login() itself) yields a session without a second factor.

A pending step expires after MFA_PENDING_SECONDS, and ends when the user's password, active
flag or session hash changes, or a factor reset of the user is confirmed. finish() checks the
step again under the user's row lock, the lock a factor reset takes, and writes the signed-in
session before that lock is released: a reset confirmed before it refuses the sign-in, one
confirmed after it ends the new session. Removing a factor, adding one to a signed-in account
and new recovery codes need a second factor of the last MFA_STEP_UP_SECONDS (fresh()).

WebAuthn challenges and the TOTP secret being set up wait in the session too, the secret
sealed with MFA_SECRET_KEY, each with its time.
"""

import base64
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import login, logout
from django.http import HttpRequest, HttpResponseBase
from rest_framework.exceptions import NotAuthenticated
from rest_framework.request import Request

from cultures.audit.context import audit_context, audited_atomic
from cultures.audit.events import Change, record_event
from cultures.audit.models import ActorKind, Channel
from cultures.audit.registry import USER_SESSION_ENDED, USER_SIGNED_IN, USER_SIGNED_OUT

from .factors import KeyRefused, seal, unseal
from .login_limits import CHANNELS, Attempt, Surface
from .models import FactorReset, User

PENDING = "cultures.signin.pending"
VERIFIED_AT = "cultures.signin.second_factor_at"
CHALLENGE = "cultures.signin.webauthn_challenge"
TOTP_SETUP = "cultures.signin.totp_setup"
ENROLMENT = "cultures.signin.enrolment_code"
CEREMONY_SECONDS = 5 * 60
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})
# The system actor of a session the app ends itself (#461).
SESSION_LABEL = "sign-in"
# Why the app ended a session: the `cause` of a user_session_ended event.
NO_SECOND_FACTOR = "no_second_factor"
NEW_SIGN_IN = "new_sign_in"


@dataclass(frozen=True)
class Pending:
    user: User
    username: str  # as typed: the login limits count by it
    surface: Surface
    last_reset: int | None = None  # the user's last confirmed factor reset when it was read


def _last_reset(user: User) -> int | None:
    confirmed = FactorReset.objects.filter(user=user, confirmed_at__isnull=False)
    pk: int | None = confirmed.order_by("-pk").values_list("pk", flat=True).first()
    return pk


def begin(request: HttpRequest, user: User, username: str, surface: Surface) -> None:
    """The password was right: remember who, in a new session key (no fixation). Whoever was
    signed in in this browser is signed out first: the next person starts from nothing."""
    end_session(request, CHANNELS[surface], NEW_SIGN_IN)
    request.session.cycle_key()
    request.session[PENDING] = {
        "user": user.pk,
        "hash": user.get_session_auth_hash(),
        "username": username,
        "surface": surface.value,
        "at": time.time(),
        "reset": _last_reset(user),
    }
    request.session.pop(VERIFIED_AT, None)
    request.session.pop(ENROLMENT, None)


def pending(request: HttpRequest) -> Pending | None:
    """Who passed the password step and has not given the second factor yet, if still valid."""
    data = request.session.get(PENDING)
    if not isinstance(data, dict) or time.time() - data.get("at", 0) > settings.MFA_PENDING_SECONDS:
        return None
    user_id = data.get("user")
    if not isinstance(user_id, int):
        return None
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None or user.get_session_auth_hash() != data.get("hash"):
        return None
    last_reset = _last_reset(user)
    if last_reset != data.get("reset"):
        return None
    return Pending(
        user, str(data.get("username", "")), Surface(data.get("surface", "api")), last_reset
    )


def attempt_for(request: HttpRequest | Request, step: Pending) -> Attempt:
    return Attempt.of(request, step.username, step.surface)


def finish(request: HttpRequest, step: Pending, response: HttpResponseBase) -> None:
    """The second factor was right: sign in (Django rotates the key again) and mark it.

    Under the user's row lock the step must still hold: the account active, the same session
    hash, no factor reset confirmed since the step was read. The session is saved before the
    lock is released, so a reset waiting for the lock finds it and ends it. The sign-in is an
    event of the person, in the transaction that writes the session (#461)."""
    with (
        audit_context(channel=CHANNELS[step.surface], actor=step.user),
        audited_atomic(),
    ):
        user = User.objects.select_for_update().get(pk=step.user.pk)
        if not _still_valid(step, user):
            request.session.pop(PENDING, None)
            request.session.pop(ENROLMENT, None)
            raise NotAuthenticated
        login(request, user)
        request.session.pop(PENDING, None)
        request.session.pop(ENROLMENT, None)
        mark_verified(request)
        request.session.save()
        record_event(USER_SIGNED_IN, _session_change(user, signed_in=True))
    attempt_for(request, step).succeeded(user, response)


def _session_change(user: User, *, signed_in: bool, cause: str = "") -> Change:
    """The user's sign-in state before and after, and why the app ended it. No session key."""
    changes: dict[str, Any] = {"signed_in": [not signed_in, signed_in]}
    if cause:
        changes["cause"] = [None, cause]
    return Change("user", user.public_id, changes)


def sign_out(request: HttpRequest, channel: Channel) -> None:
    """The signed-in user ends their session: the event, then logout(), in one transaction.
    With nobody signed in there is nothing to record and logout() only clears the session."""
    user = getattr(request, "user", None)
    if not isinstance(user, User):
        logout(request)
        return
    with audit_context(channel=channel, actor=user), audited_atomic():
        record_event(USER_SIGNED_OUT, _session_change(user, signed_in=False))
        logout(request)


def end_session(request: HttpRequest, channel: Channel, cause: str) -> None:
    """The app ends the signed-in session itself (a session without a second factor, a new
    password step in the same browser): recorded with a system actor and the cause."""
    user = getattr(request, "user", None)
    if not isinstance(user, User):
        return
    with (
        audit_context(channel=channel, actor_kind=ActorKind.SYSTEM, actor_label=SESSION_LABEL),
        audited_atomic(),
    ):
        record_event(USER_SESSION_ENDED, _session_change(user, signed_in=False, cause=cause))
        logout(request)


def _still_valid(step: Pending, user: User) -> bool:
    """The step as read at the start of the request, against the locked row."""
    return (
        user.is_active
        and user.get_session_auth_hash() == step.user.get_session_auth_hash()
        and _last_reset(user) == step.last_reset
    )


def mark_verified(request: HttpRequest) -> None:
    request.session[VERIFIED_AT] = time.time()


def is_verified(request: HttpRequest) -> bool:
    return isinstance(request.session.get(VERIFIED_AT), float)


def fresh(request: HttpRequest) -> bool:
    """A second factor within MFA_STEP_UP_SECONDS in this session."""
    return fresh_at(request.session.get(VERIFIED_AT))


def fresh_at(at: object) -> bool:
    """`at`, the session's VERIFIED_AT, is a second factor within MFA_STEP_UP_SECONDS. For a
    service that is a signature and checks the factor itself (#353)."""
    return isinstance(at, float) and time.time() - at <= settings.MFA_STEP_UP_SECONDS


def allow_enrolment(request: HttpRequest, step: Pending) -> None:
    """The enrolment code was right: this password step may enrol a first factor (#176)."""
    request.session[ENROLMENT] = step.user.pk


def enrolment_allowed(request: HttpRequest, step: Pending) -> bool:
    return request.session.get(ENROLMENT) == step.user.pk


# --- WebAuthn ceremonies ----------------------------------------------------------------------


def site(request: HttpRequest) -> tuple[str, list[str]]:
    """The relying party id and the origins a key operation may come from. From settings in
    production; local and test settings accept the request's own localhost origin."""
    if settings.WEBAUTHN_ORIGINS:
        origins = list(settings.WEBAUTHN_ORIGINS)
        return settings.WEBAUTHN_RP_ID or urlsplit(origins[0]).hostname or "", origins
    if settings.WEBAUTHN_ALLOW_LOCALHOST:
        origin = request.headers.get("Origin") or f"{request.scheme}://{request.get_host()}"
        host = urlsplit(origin).hostname or ""
        if host in LOCAL_HOSTS:
            return host, [origin]
    raise KeyRefused("Security keys are not set up on this server (WEBAUTHN_ORIGINS).")


def keep_challenge(request: HttpRequest, purpose: str, challenge: bytes) -> None:
    request.session[CHALLENGE] = {
        "purpose": purpose,
        "value": base64.b64encode(challenge).decode(),
        "at": time.time(),
    }


def take_challenge(request: HttpRequest, purpose: str) -> bytes | None:
    """The challenge of the ceremony that runs, once: a second answer gets none."""
    data: Any = request.session.pop(CHALLENGE, None)
    if not isinstance(data, dict) or data.get("purpose") != purpose:
        return None
    if time.time() - data.get("at", 0) > CEREMONY_SECONDS:
        return None
    return base64.b64decode(data["value"])


def keep_totp_setup(request: HttpRequest, secret: str) -> None:
    request.session[TOTP_SETUP] = {"secret": seal(secret), "at": time.time()}


def totp_setup(request: HttpRequest) -> str | None:
    data: Any = request.session.get(TOTP_SETUP)
    if not isinstance(data, dict) or time.time() - data.get("at", 0) > settings.MFA_PENDING_SECONDS:
        return None
    return unseal(data["secret"]) or None


def end_totp_setup(request: HttpRequest) -> None:
    request.session.pop(TOTP_SETUP, None)
