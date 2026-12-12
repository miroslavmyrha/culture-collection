"""Replay the erasure list after a restore (#356, GDPR Art. 17).

    python manage.py erasures_replay [--list PATH]

A restore from a backup taken before an erasure brings the person's values back. This erases,
again, every user and contact the list (settings.ERASURE_LIST, kept outside the database
backup) names and the database does not hold erased. An erasure already in the database is
left as it is, with no event, so the command can run after every restore. deploy/backup.sh runs
it after a restore has verified; the runbook says so. Exit 1 when an erasure cannot be replayed
(a user who is the last manager of a lab, ADR 0006): it names each one.
"""

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from cultures.audit.context import audit_context
from cultures.audit.models import ActorKind, Channel
from cultures.core.exceptions import DomainError
from cultures.deposits import services as deposits
from cultures.deposits.models import Contact
from cultures.users import services
from cultures.users.erasures import USER, read_erasures
from cultures.users.models import User

REASON = "Replayed from the erasure list after a restore (#356)."


class Command(BaseCommand):
    help = "Erase again every user and contact the erasure list names (after a restore)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--list", help="The erasure list; default settings.ERASURE_LIST.")

    def handle(self, *args: Any, **options: Any) -> None:
        path = Path(options["list"]) if options["list"] else None
        try:
            erasures = read_erasures(path)
        except ValueError as error:
            raise CommandError(str(error)) from error
        replayed, failed = 0, []
        with audit_context(
            channel=Channel.COMMAND,
            actor_kind=ActorKind.SYSTEM,
            actor_label="command:erasures_replay",
            reason=REASON,
        ):
            for erasure in erasures:
                try:
                    replayed += _replay(erasure.kind, erasure.public_id)
                except DomainError as error:
                    failed.append(f"{erasure.kind} {erasure.public_id}: {error.detail}")
        self.stdout.write(f"{len(erasures)} erasures listed, {replayed} replayed")
        if failed:
            raise CommandError("not replayed:\n" + "\n".join(failed))


def _replay(kind: str, public_id: Any) -> int:
    """1 when the erasure had to be made again, 0 when the database holds it already or has no
    such row (read_erasures admits only the two kinds)."""
    if kind == USER:
        user = User.objects.filter(public_id=public_id, erased_at__isnull=True).first()
        if user is not None:
            services.user_erase(user=user, reason=REASON)
        return int(user is not None)
    contact = Contact.objects.filter(public_id=public_id, erased_at__isnull=True).first()
    if contact is not None:
        deposits.contact_erase(contact=contact, reason=REASON)
    return int(contact is not None)
