"""#356: a record past its keeping period is anonymised, never deleted (decree 474/2002 Sb.,
§ 6a; GDPR Art. 5(1)(e); Mirek's decisions of 2026-12-08). The SÚJB register book: its names and
addresses, its keepers' and its lines' names become the marker by one service call with a reason
and one event; the guards let exactly that through, and nothing before the period ends.
"""

import io
from datetime import date
from typing import Any

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction

from cultures.audit.context import AuditContext, audit_context
from cultures.audit.models import AuditEvent, Channel
from cultures.core.exceptions import RuleViolation
from cultures.lineage.models import RegisterBook, RegisterBookKeeper, RegisterLine
from cultures.lineage.services.retention import (
    ANONYMISED,
    RetentionNotOver,
    record_anonymise,
    retention_overview,
    years_after,
)
from cultures.strains.models import Strain
from cultures.users.models import User

from .test_register import (  # noqa: F401
    _RegisterReaders,
    box,
    passage0,
    register_keeper,
    vrat,
    workplace,
)
from .test_register_book import (  # noqa: F401
    admin,
    book_of,
    close,
    held,
    opening,
    sign_all,
    sign_book,
    sign_statutory,
    statutory,
)

pytestmark = pytest.mark.django_db

PAST = date(2020, 1, 31)


def age(table: str, pk: int, **columns: Any) -> None:
    """Set columns as an old record has them, past the guards, as a restore of old data would."""
    assignments = ", ".join(f"{column} = %s" for column in columns)
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL session_replication_role = replica")
        cursor.execute(f"UPDATE {table} SET {assignments} WHERE id = %s", [*columns.values(), pk])  # noqa: S608
        # The test runs in one transaction: SET LOCAL would outlast the savepoint.
        cursor.execute("SET LOCAL session_replication_role = origin")


def anonymise(by: User, public_id: Any, record_class: str = "register_book") -> int:
    with audit_context(channel=Channel.COMMAND, actor=by, reason="Past its period."):
        return record_anonymise(
            record_class=record_class, public_id=public_id, reason="The ten years are over."
        )


@pytest.fixture
def closed_book(
    held: Strain,  # noqa: F811
    register_keeper: User,  # noqa: F811
    admin: User,  # noqa: F811
    manager: User,
    as_technician: AuditContext,
) -> RegisterBook:
    book = book_of(held)
    opening(register_keeper, book)
    statutory(manager, held.lab_id, admin)
    sign_statutory(manager, book)
    sign_book(register_keeper, book)
    sign_all(register_keeper, book)
    return close(register_keeper, book)


@pytest.mark.rule("R-RET-01")
def test_a_book_past_ten_years_is_anonymised_with_its_keepers_and_lines(
    closed_book: RegisterBook,
    admin: User,  # noqa: F811
) -> None:
    age("lineage_registerbook", closed_book.pk, keep_until=PAST)
    rows = anonymise(admin, closed_book.public_id)
    book = RegisterBook.objects.get(pk=closed_book.pk)
    assert (book.statutory_name, book.statutory_address, book.closed_by_name) == (
        ANONYMISED,
        ANONYMISED,
        ANONYMISED,
    )
    assert book.holder_name == "Example Institute (invented)"  # the holder is no person
    keepers = RegisterBookKeeper.objects.filter(register_book=book)
    assert {(k.name, k.address) for k in keepers} == {(ANONYMISED, ANONYMISED)}
    lines = RegisterLine.objects.filter(sheet__register_book=book)
    assert {line.signed_by_name for line in lines} == {ANONYMISED}
    assert rows == 1 + keepers.count() + lines.count()
    event = AuditEvent.objects.get(event_type="record_anonymised")
    assert (event.subject_type, event.subject_id, event.reason) == (
        "register_book",
        book.public_id,
        "The ten years are over.",
    )
    assert event.changes["rows"] == [0, rows]
    assert event.changes["kept_until"] == [None, PAST.isoformat()]
    # A second call finds nothing left to change: no row, no event.
    assert anonymise(admin, closed_book.public_id) == 0
    assert AuditEvent.objects.filter(event_type="record_anonymised").count() == 1


@pytest.mark.rule("R-RET-01")
def test_a_book_the_law_still_keeps_is_not_anonymised(
    closed_book: RegisterBook,
    admin: User,  # noqa: F811
) -> None:
    with pytest.raises(RetentionNotOver) as refused:
        anonymise(admin, closed_book.public_id)
    assert refused.value.code == "retention_not_over"
    assert refused.value.detail == (
        f"The law keeps this record until {closed_book.keep_until.isoformat()}"  # type: ignore[union-attr]
        " (decree 474/2002 Sb., § 6a: ten years from the close): nothing is anonymised before."
    )
    assert RegisterBook.objects.get(pk=closed_book.pk).statutory_name != ANONYMISED
    assert not AuditEvent.objects.filter(event_type="record_anonymised").exists()


def test_an_open_book_and_a_missing_reason_are_refused(
    held: Strain,  # noqa: F811
    admin: User,  # noqa: F811
) -> None:
    book = book_of(held)
    with pytest.raises(RetentionNotOver):
        anonymise(admin, book.public_id)
    with (
        audit_context(channel=Channel.COMMAND, actor=admin),
        pytest.raises(RuleViolation, match="A reason is required"),
    ):
        record_anonymise(record_class="register_book", public_id=book.public_id, reason=" ")


@pytest.mark.rule("R-RET-02")
def test_the_guards_let_through_only_the_marker_on_a_record_past_its_period(
    closed_book: RegisterBook,
) -> None:
    def update(**columns: Any) -> None:
        with transaction.atomic():
            RegisterBook.objects.filter(pk=closed_book.pk).update(**columns)

    # Before the period ends, not even the marker.
    with pytest.raises(IntegrityError, match="a register book"):
        update(statutory_name=ANONYMISED)
    age("lineage_registerbook", closed_book.pk, keep_until=PAST)
    # Past it: another name, or anything else changed with the marker, is still refused.
    with pytest.raises(IntegrityError, match="a register book"):
        update(statutory_name="Somebody else")
    with pytest.raises(IntegrityError, match="a register book"):
        update(statutory_name=ANONYMISED, holder_name="Another holder")
    update(statutory_name=ANONYMISED)
    assert RegisterBook.objects.get(pk=closed_book.pk).statutory_name == ANONYMISED
    keeper = RegisterBookKeeper.objects.filter(register_book=closed_book).first()
    assert keeper is not None
    with pytest.raises(IntegrityError), transaction.atomic():
        RegisterBookKeeper.objects.filter(pk=keeper.pk).update(address="Elsewhere 1")
    RegisterBookKeeper.objects.filter(pk=keeper.pk).update(address=ANONYMISED)


def test_the_overview_lists_each_class_and_the_records_past_their_period(
    closed_book: RegisterBook,
) -> None:
    def book_row() -> dict[str, Any]:
        return next(r for r in retention_overview() if r["class"] == "register_book")

    assert book_row()["expired"] == []
    age("lineage_registerbook", closed_book.pk, keep_until=PAST)
    row = book_row()
    assert (row["records"], row["expired"]) == (
        1,
        [{"public_id": closed_book.public_id, "keep_until": PAST, "anonymised": False}],
    )
    assert {r["class"] for r in retention_overview()} == {
        "register_book",
        "gmo_diary",
        "destruction_record",
        "vrat_access",
    }


def test_the_command_lists_and_anonymises_by_a_staff_member(
    closed_book: RegisterBook,
    admin: User,  # noqa: F811
) -> None:
    age("lineage_registerbook", closed_book.pk, keep_until=PAST)
    out = io.StringIO()
    call_command("retention", "list", stdout=out)
    assert (
        f"{closed_book.public_id} kept until {PAST.isoformat()}: may be anonymised"
        in out.getvalue()
    )
    with pytest.raises(CommandError, match="--by must name an active staff user"):
        call_command(
            "retention", "anonymise", "register_book", str(closed_book.public_id),
            "--by", "nobody", "--reason", "Ten years.",
        )  # fmt: skip
    call_command(
        "retention", "anonymise", "register_book", str(closed_book.public_id),
        "--by", admin.username, "--reason", "Ten years.", stdout=out,
    )  # fmt: skip
    assert RegisterBook.objects.get(pk=closed_book.pk).statutory_name == ANONYMISED


def test_ten_years_from_29_february_end_on_1_march() -> None:
    assert years_after(date(2028, 2, 29), 10) == date(2038, 3, 1)
    assert years_after(date(2026, 12, 8), 10) == date(2036, 12, 8)
