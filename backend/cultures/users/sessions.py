"""The session store (SESSION_ENGINE): Django's database store with the signed-in user beside
each session (#460), and ending a user's sessions for an erasure (services) and a second factor
reset (factors)."""

from typing import Any, cast

from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.backends.db import SessionStore as DatabaseStore
from django.contrib.sessions.base_session import AbstractBaseSession

from .models import Session, User


class SessionStore(DatabaseStore):
    """Writes the user of SESSION_KEY on every save. login() cycles the key before it sets
    SESSION_KEY, so the save after it (signin.finish) is the one that names the user."""

    @classmethod
    def get_model_class(cls) -> type[Session]:
        return Session

    def create_model_instance(self, data: dict[str, Any]) -> Session:
        return _with_user(super().create_model_instance(data), data)

    async def acreate_model_instance(self, data: dict[str, Any]) -> Session:
        return _with_user(await super().acreate_model_instance(data), data)


def _with_user(row: AbstractBaseSession, data: dict[str, Any]) -> Session:
    session = cast(Session, row)
    signed_in = data.get(SESSION_KEY)  # the pk as text, as login() stores it
    session.user_id = None if signed_in is None else int(signed_in)
    return session


def end_sessions(user: User) -> int:
    """Delete the user's sessions: one delete through the index on the session's user.

    For an erasure the unusable password alone would end them at the next request (the session
    hash no longer matches), but the rows would stay.
    """
    deleted, _ = Session.objects.filter(user=user).delete()
    return deleted
