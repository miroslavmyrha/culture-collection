"""Helpers of the biosafety tests: permits built with only the fields that matter."""

from datetime import date
from decimal import Decimal
from typing import Any

from model_bakery import baker

from cultures.biosafety.models import (
    ISSUER_OF,
    AuthorisationKind,
    LabAuthorisation,
    PermitAgent,
    RegulatoryListEntry,
)
from cultures.labs.models import Lab


def make_permit(
    lab: Lab, kind: AuthorisationKind = AuthorisationKind.CZ_VRAT, **fields: Any
) -> LabAuthorisation:
    values: dict[str, Any] = {
        "lab": lab,
        "kind": kind,
        "issuer": ISSUER_OF[kind],
        "permit_reference": "SÚJB/2026/001",
        "valid_from": date(2026, 1, 1),
        "expires_on": date(2026, 12, 31),
        **fields,
    }
    permit: LabAuthorisation = baker.make(LabAuthorisation, **values)
    return permit


def entry(code: str) -> RegulatoryListEntry:
    """The entry with this code in the current reading of its list."""
    found: RegulatoryListEntry = RegulatoryListEntry.objects.select_related("list").get(
        list__is_current=True, code=code
    )
    return found


def with_agent(
    permit: LabAuthorisation, code: str, quantity: str = "10", unit: str = "ampoule"
) -> PermitAgent:
    """An agent the permit covers (#170), written as a test needs it."""
    agent: PermitAgent = PermitAgent.objects.create(
        authorisation=permit, list_entry=entry(code), quantity=Decimal(quantity), unit=unit
    )
    return agent
