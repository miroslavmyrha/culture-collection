"""The session store (#460): Django's database store with the signed-in user on each row, so a
user's sessions are found by their user and end in one delete."""

from datetime import timedelta
from typing import Any

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import SESSION_KEY
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from cultures.core.testing import logged_in
from cultures.users.models import Session, User
from cultures.users.sessions import SessionStore, end_sessions

from .conftest import make_user

pytestmark = pytest.mark.django_db


def anonymous_session(*, expired: bool = False) -> str:
    """A session of nobody signed in, as the password step leaves it."""
    store = SessionStore()
    store["planted"] = True
    if expired:
        store.set_expiry(timezone.now() - timedelta(minutes=1))
    store.save()
    assert store.session_key is not None
    return store.session_key


def test_a_signed_in_session_names_its_user(member: User) -> None:
    client = logged_in(member)
    row = Session.objects.get(pk=client.session.session_key)
    assert row.user == member
    assert row.get_decoded()[SESSION_KEY] == str(member.pk)
    assert str(row) == "Session"  # never the key, which is the session's secret
    assert Session.objects.get(pk=anonymous_session()).user is None


def test_an_async_save_names_the_user_too(member: User) -> None:
    store = SessionStore()
    store[SESSION_KEY] = str(member.pk)
    async_to_sync(store.asave)()
    assert Session.objects.get(pk=store.session_key).user == member


def test_the_users_sessions_end_in_one_delete_and_the_others_stay(
    member: User, django_assert_num_queries: Any
) -> None:
    other = make_user("other")
    logged_in(member)
    logged_in(member)
    theirs = logged_in(other)
    nobody = anonymous_session()

    with django_assert_num_queries(1):
        assert end_sessions(member) == 2

    assert not Session.objects.filter(user=member).exists()
    assert set(Session.objects.values_list("pk", flat=True)) == {
        theirs.session.session_key,
        nobody,
    }


def test_sessions_are_found_through_an_index_on_their_user() -> None:
    with connection.cursor() as cursor:
        constraints = connection.introspection.get_constraints(cursor, "users_session")
    assert any(c["index"] and c["columns"] == ["user_id"] for c in constraints.values())


def test_clearsessions_removes_the_expired_sessions_of_this_store(member: User) -> None:
    live = logged_in(member).session.session_key
    anonymous_session(expired=True)

    call_command("clearsessions")

    assert list(Session.objects.values_list("pk", flat=True)) == [live]
