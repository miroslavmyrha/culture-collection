"""Permits recorded before a rule that holds only new rows, listed for staff.

biosafety.W001 (#394): a quarantine pest's permit in force with no last day of validity. ÚKZÚZ
grants it for a limited period (Regulation (EU) 2016/2031, Art. 8(3); Delegated Regulation (EU)
2019/829, Art. 5), so new permits state it (migration 0017); one recorded before keeps its row.
Until staff record its end, Home asks no notice of its end and it carries no other permit on
(lineage.quarantine_end). A database check: it runs at every migrate and with `manage.py check
--database default`, and warns, it never stops a deploy.
"""

from collections.abc import Sequence
from typing import Any

from django.core.checks import CheckMessage, Tags, Warning, register
from django.db import DatabaseError

from .models import AuthorisationKind, LabAuthorisation

OPEN_ENDED_QUARANTINE_PERMIT = "biosafety.W001"


@register(Tags.database)
def open_ended_quarantine_permits(
    app_configs: Any = None, databases: Sequence[str] | None = None, **kwargs: Any
) -> list[CheckMessage]:
    messages: list[CheckMessage] = []
    for alias in databases or ():
        try:
            rows = list(
                LabAuthorisation.objects.using(alias)
                .filter(
                    kind=AuthorisationKind.QUARANTINE_PEST,
                    expires_on__isnull=True,
                    ended_on__isnull=True,
                )
                .order_by("lab__code", "permit_reference")
                .values_list("lab__code", "permit_reference")
            )
        except DatabaseError:  # a database not migrated yet has no permits
            continue
        messages.extend(
            Warning(
                f"Lab {lab}: the quarantine pest permit {reference} has no last day of validity.",
                hint=(
                    "ÚKZÚZ grants it for a limited period. Record its end in admin: the day after"
                    " the last day the permit states, with the reason 'last day of validity"
                    " stated by the permit, recorded after #394'. Until then Home asks no notice"
                    " of its end."
                ),
                obj=f"{alias}: {lab} {reference}",
                id=OPEN_ENDED_QUARANTINE_PERMIT,
            )
            for lab, reference in rows
        )
    return messages
