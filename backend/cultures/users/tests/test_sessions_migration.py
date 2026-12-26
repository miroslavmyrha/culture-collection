"""users 0014 (#460) ends the sessions of Django's own table, which nothing reads any more, and
leaves the sessions of the new store alone."""

from collections.abc import Iterator

import pytest
from django.contrib.sessions.backends.db import SessionStore as OldStore
from django.contrib.sessions.models import Session as OldSession
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from cultures.users.models import Session
from cultures.users.sessions import SessionStore

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("users", "0013_session")]


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()


def saved(store: OldStore) -> str:
    store["planted"] = True
    store.save()
    assert store.session_key is not None
    return store.session_key


@pytest.mark.usefixtures("back_to_the_leaf")
def test_the_old_sessions_end_and_the_new_ones_stay() -> None:
    migrate(BEFORE)
    saved(OldStore())
    kept = saved(SessionStore())

    migrate()

    assert not OldSession.objects.exists()
    assert list(Session.objects.values_list("pk", flat=True)) == [kept]
