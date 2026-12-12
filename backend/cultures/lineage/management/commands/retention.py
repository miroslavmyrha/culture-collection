"""Retention per record class (#356): what the law keeps, and the anonymisation after it.

    python manage.py retention list
    python manage.py retention anonymise <class> <public id> --by <staff username> --reason "..."

`list` prints each record class with its source and period, how many records it holds and each
record whose keeping period is over, with its keep-until day. `anonymise` replaces the names and
addresses of one such record (and of the rows that go with it) with the marker, by an active
staff user who is the event's actor, with a reason; the record and its trail stay (ADR 0005).
Refused while the law keeps the record.
"""

from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError, CommandParser

from cultures.audit.context import audit_context
from cultures.audit.models import Channel
from cultures.core.exceptions import DomainError
from cultures.lineage.services.retention import CLASSES, record_anonymise, retention_overview
from cultures.users.models import User


class Command(BaseCommand):
    help = "List records past their keeping period, or anonymise one of them."

    def add_arguments(self, parser: CommandParser) -> None:
        sub = parser.add_subparsers(dest="action", required=True)
        sub.add_parser("list", help="Each record class and its records past the period.")
        anonymise = sub.add_parser("anonymise", help="Anonymise one record past its period.")
        anonymise.add_argument("record_class", choices=sorted(CLASSES))
        anonymise.add_argument("public_id")
        anonymise.add_argument("--by", required=True, help="The username of the staff member.")
        anonymise.add_argument(
            "--reason", required=True, help="Why, in a sentence. Stored for good: name no person."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if options["action"] == "list":
            for row in retention_overview():
                self.stdout.write(
                    f"{row['label']} ({row['source']}): {row['records']} records,"
                    f" {len(row['expired'])} past the period"
                )
                for record in row["expired"]:
                    state = "anonymised" if record["anonymised"] else "may be anonymised"
                    self.stdout.write(
                        f"  {record['public_id']} kept until {record['keep_until']}: {state}"
                    )
            return
        staff = User.objects.filter(username=options["by"], is_staff=True, is_active=True).first()
        if staff is None:
            raise CommandError("--by must name an active staff user.")
        try:
            public_id = UUID(options["public_id"])
        except ValueError as error:
            raise CommandError("The public id is not a UUID.") from error
        try:
            with audit_context(channel=Channel.COMMAND, actor=staff):
                rows = record_anonymise(
                    record_class=options["record_class"],
                    public_id=public_id,
                    reason=options["reason"],
                )
        except DomainError as error:
            raise CommandError(str(error.detail)) from error
        self.stdout.write(f"{options['record_class']} {public_id}: {rows} rows anonymised")
