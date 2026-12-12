"""Every erasure in the database is on the erasure list (#356).

    python manage.py erasures_check [--list PATH]

The list (settings.ERASURE_LIST) is written after an erasure commits; a line lost on the way
would let a restore bring the person back. This compares the erasure events with the list and
exits 1 naming each erased user or contact the list lacks. deploy/backup.sh runs it with every
scheduled backup. --add-missing appends them instead (once, when the list is first set up on a
database with earlier erasures; the runbook says when).
"""

from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError, CommandParser

from cultures.audit.models import AuditEvent
from cultures.audit.registry import CONTACT_ERASED, USER_ERASED
from cultures.users.erasures import CONTACT, PRAGUE, USER, append_line, read_erasures


class Command(BaseCommand):
    help = "Check that the erasure list holds every erasure the database records."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--list", help="The erasure list; default settings.ERASURE_LIST.")
        parser.add_argument(
            "--add-missing", action="store_true", help="Append the missing erasures to the list."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        path = Path(options["list"]) if options["list"] else None
        try:
            listed = {(e.kind, e.public_id) for e in read_erasures(path)}
        except ValueError as error:
            raise CommandError(str(error)) from error
        days = _recorded_days()
        recorded = set(days)
        missing = sorted(recorded - listed, key=str)
        if missing and options["add_missing"]:
            for kind, public_id in missing:
                append_line(kind, public_id, days[(kind, public_id)], path)
            self.stdout.write(f"{len(missing)} erasures added to the list")
            return
        if missing:
            names = "\n".join(f"{kind} {public_id}" for kind, public_id in missing)
            raise CommandError(f"{len(missing)} erasures are not on the erasure list:\n{names}")
        self.stdout.write(f"{len(recorded)} erasures recorded, every one on the list")


def _recorded_days() -> dict[tuple[str, UUID], date]:
    """Each erasure the audit trail records, with the Czech day of its first event."""
    days: dict[tuple[str, UUID], date] = {}
    for event_type, subject_id, occurred_at in AuditEvent.objects.filter(
        event_type__in=[USER_ERASED.code, CONTACT_ERASED.code]
    ).values_list("event_type", "subject_id", "occurred_at"):
        kind = USER if event_type == USER_ERASED.code else CONTACT
        days.setdefault((kind, subject_id), occurred_at.astimezone(PRAGUE).date())
    return days
