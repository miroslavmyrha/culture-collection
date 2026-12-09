"""#356: every erasure goes to a list outside the database backup, and a restore replays it
(GDPR Art. 17; Mirek's decision of 2026-12-08). A backup taken before an erasure brings the
person back; erasures_replay erases them again; erasures_check finds an erasure the list lacks.
"""

import io
import json
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from model_bakery import baker

from cultures.audit.context import audit_context
from cultures.audit.models import AuditEvent, Channel
from cultures.deposits import services as deposits
from cultures.deposits.models import Contact
from cultures.labs.models import Lab, Membership
from cultures.labs.permissions import Role
from cultures.users import services
from cultures.users.erasures import CONTACT, USER, append_line, read_erasures
from cultures.users.models import User

pytestmark = pytest.mark.django_db

REASON = "erasure request 2026-120"


@pytest.fixture
def erasure_list(settings: Any, tmp_path: Path) -> Path:
    path = tmp_path / "erasures.jsonl"
    settings.ERASURE_LIST = str(path)
    return path


def erase(user: User, captured: Any) -> None:
    staff: User = baker.make(User, username="staff-erasing", is_staff=True, is_superuser=True)
    with captured(execute=True), audit_context(channel=Channel.WEB, actor=staff, reason=REASON):
        services.user_erase(user=user, reason=REASON)


def restore_from_before(user: User, values: dict[str, Any]) -> None:
    """The user row as a backup taken before the erasure holds it."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL session_replication_role = replica")
        cursor.execute(
            "UPDATE users_user SET username = %s, first_name = %s, last_name = %s, email = %s,"
            " erased_at = NULL, is_active = true WHERE id = %s",
            [
                values["username"],
                values["first_name"],
                values["last_name"],
                values["email"],
                user.pk,
            ],
        )
        cursor.execute("SET LOCAL session_replication_role = origin")


@pytest.mark.rule("R-RET-03")
def test_an_erasure_is_listed_once_it_commits_and_a_restore_replays_it(
    erasure_list: Path, django_capture_on_commit_callbacks: Any
) -> None:
    before = {"username": "jana", "first_name": "Jana", "last_name": "Vzorová", "email": "j@x.cz"}
    user: User = baker.make(
        User, username="jana", first_name="Jana", last_name="Vzorová", email="j@x.cz"
    )
    erase(user, django_capture_on_commit_callbacks)
    lines = [json.loads(t) for t in erasure_list.read_text(encoding="utf-8").splitlines()]
    assert [(e["kind"], e["id"]) for e in lines] == [("user", str(user.public_id))]
    assert set(lines[0]) == {"kind", "id", "day"}  # no name, ever
    assert "Jana" not in erasure_list.read_text(encoding="utf-8")

    restore_from_before(user, before)
    assert not User.objects.get(pk=user.pk).is_erased
    out = io.StringIO()
    call_command("erasures_replay", stdout=out)
    again = User.objects.get(pk=user.pk)
    assert again.is_erased
    assert (again.first_name, again.last_name, again.email) == ("", "", "")
    assert "1 erasures listed, 1 replayed" in out.getvalue()
    replayed = AuditEvent.objects.filter(event_type="user_erased").order_by("-pk").first()
    assert replayed is not None
    assert replayed.reason == "Replayed from the erasure list after a restore (#356)."
    # Run after every restore: what the database holds erased already is left as it is.
    call_command("erasures_replay", stdout=out)
    assert "1 erasures listed, 0 replayed" in out.getvalue()


@pytest.mark.rule("R-RET-03")
def test_a_rolled_back_erasure_leaves_no_line(
    erasure_list: Path, django_capture_on_commit_callbacks: Any
) -> None:
    user: User = baker.make(User, username="kept")
    staff: User = baker.make(User, username="staff-2", is_staff=True, is_superuser=True)
    with (
        django_capture_on_commit_callbacks(execute=True) as callbacks,
        transaction.atomic(),
        audit_context(channel=Channel.WEB, actor=staff, reason=REASON),
    ):
        services.user_erase(user=user, reason=REASON)
        transaction.set_rollback(True)
    assert callbacks == []
    assert read_erasures() == []


def test_a_contact_erasure_is_listed(
    erasure_list: Path, django_capture_on_commit_callbacks: Any
) -> None:
    lab: Lab = baker.make(Lab, code="ERL")
    contact: Contact = baker.make(Contact, lab=lab, name="Jana", email="j@x.cz")
    staff: User = baker.make(User, username="staff-3", is_staff=True)
    with (
        django_capture_on_commit_callbacks(execute=True),
        audit_context(channel=Channel.COMMAND, actor=staff),
    ):
        deposits.contact_erase(contact=contact, reason=REASON)
    assert [(e.kind, e.public_id) for e in read_erasures()] == [("contact", contact.public_id)]


@pytest.mark.rule("R-RET-03")
def test_the_check_names_an_erasure_the_list_lacks_and_adds_it_on_request(
    erasure_list: Path, django_capture_on_commit_callbacks: Any, settings: Any
) -> None:
    user: User = baker.make(User, username="earlier")
    settings.ERASURE_LIST = ""  # erased before the list existed
    erase(user, django_capture_on_commit_callbacks)
    settings.ERASURE_LIST = str(erasure_list)
    with pytest.raises(
        CommandError, match=f"1 erasures are not on the erasure list:\nuser {user.public_id}"
    ):
        call_command("erasures_check", stdout=io.StringIO())
    call_command("erasures_check", "--add-missing", stdout=io.StringIO())
    out = io.StringIO()
    call_command("erasures_check", stdout=out)
    assert "1 erasures recorded, every one on the list" in out.getvalue()


def test_a_malformed_list_is_refused(erasure_list: Path) -> None:
    erasure_list.write_text('{"kind": "user", "id": "not a uuid", "day": "2026-12-08"}\n')
    with pytest.raises(CommandError, match="line 1 of the erasure list is not an erasure"):
        call_command("erasures_replay", stdout=io.StringIO())


@pytest.mark.rule("R-RET-03")
def test_a_replay_erases_a_contact_again_skips_a_missing_row_and_names_a_failure(
    erasure_list: Path,
) -> None:
    lab: Lab = baker.make(Lab, code="ERR")
    contact: Contact = baker.make(Contact, lab=lab, name="Jana", email="j@x.cz")
    append_line(CONTACT, contact.public_id, date(2026, 12, 8))
    append_line(USER, uuid4(), date(2026, 12, 8))  # not in this database: nothing to do
    out = io.StringIO()
    call_command("erasures_replay", stdout=out)
    assert "2 erasures listed, 1 replayed" in out.getvalue()
    assert Contact.objects.get(pk=contact.pk).erased_at is not None

    # The last manager of a lab cannot be erased (ADR 0006): the replay names them and fails.
    manager: User = baker.make(User, username="last-manager")
    baker.make(Membership, lab=lab, user=manager, role=Role.MANAGER)
    append_line(USER, manager.public_id, date(2026, 12, 8))
    with pytest.raises(CommandError, match=f"not replayed:\nuser {manager.public_id}: "):
        call_command("erasures_replay", stdout=io.StringIO())
    assert not User.objects.get(pk=manager.pk).is_erased


def test_an_empty_list_replays_nothing(erasure_list: Path) -> None:
    out = io.StringIO()
    call_command("erasures_replay", stdout=out)
    assert "0 erasures listed, 0 replayed" in out.getvalue()
