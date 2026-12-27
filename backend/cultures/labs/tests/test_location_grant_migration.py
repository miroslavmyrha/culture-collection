"""labs 0018 (#508): a location grant still open for an account that is inactive ends, with its
event, so audit_reconcile reads the change as the migration's; a grant of an active account stays
open."""

from collections.abc import Iterator

import pytest
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor

from cultures.audit.models import AuditEvent, Channel
from cultures.audit.reconcile import reconcile
from cultures.audit.tests.test_reconcile import db_now
from cultures.labs.models import LocationGrant
from cultures.labs.permissions import Role

from .conftest import confirmed_grant, make_lab, member_of

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("labs", "0017_training_rat_security_kind")]


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()  # later tests need the current schema, whatever happened here


@pytest.mark.rule("R-MASK-03")
@pytest.mark.usefixtures("back_to_the_leaf")
def test_a_grant_of_an_inactive_account_ends_with_its_event_and_others_stay() -> None:
    lab = make_lab(name="Grants", code="GRA")
    manager = member_of(lab, Role.MANAGER, "grant-manager")
    gone = member_of(lab, Role.VIEWER, "gone")
    staying = member_of(lab, Role.VIEWER, "staying")
    ended = confirmed_grant(lab, manager, gone)
    kept = confirmed_grant(lab, manager, staying)
    migrate(BEFORE)
    # A deactivation from before #508, which left the grant open. Written past the triggers.
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL session_replication_role = replica")
        cursor.execute("UPDATE users_user SET is_active = false WHERE id = %s", [gone.pk])
    since = db_now()
    migrate()

    ended.refresh_from_db()
    kept.refresh_from_db()
    assert (ended.revoke_reason, ended.revoked_by, ended.revoked_at is not None) == (
        "The account was deactivated.",
        None,
        True,
    )
    assert kept.revoked_at is None
    events = AuditEvent.objects.filter(event_type="location_grant_revoked")
    assert [(e.subject_id, e.lab_id, e.channel, e.actor_label, e.reason) for e in events] == [
        (
            ended.public_id,
            lab.pk,
            Channel.MIGRATION,
            "migration:labs_0018_locationgrant_holder_deactivated",
            "The account was deactivated.",
        )
    ]
    assert events.get().changes == {
        "user": [str(gone.public_id), str(gone.public_id)],
        "revoked": [False, True],
    }
    assert [f for f in reconcile(since) if f.alarm] == []
    assert LocationGrant.objects.filter(user=gone, revoked_at__isnull=True).count() == 0
