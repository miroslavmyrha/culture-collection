"""What seed_dev makes of biosafety, through the services: the permits a lab holds.

A permit is found again by its lab, kind and reference, so a second run adds none twice. One the
data ends is ended once, by the run that finds it still open. Its agents (#170) are recorded once,
by the run that finds a permit in force without them.
"""

from dataclasses import dataclass
from datetime import date

from cultures.labs.models import Lab, Workplace

from . import services
from .models import (
    AuthorisationKind,
    DestructionMethod,
    GmoAuthorisation,
    HealthNotice,
    LabAuthorisation,
    PermitAgent,
    RatNotice,
)
from .services import NewAgent

__all__ = ["NewAgent", "SeedAuthorisation", "authorisation"]


@dataclass(frozen=True)
class SeedAuthorisation:
    kind: AuthorisationKind
    permit_reference: str  # contains /DEV/ or "(invented example)"
    valid_from: date
    expires_on: date | None = None  # the last valid day
    ended_on: date | None = None  # the first invalid day
    end_reason: str = ""
    destruction_method: DestructionMethod | None = None  # a quarantine pest's permit (#160)
    agents: tuple[NewAgent, ...] = ()  # what it covers (#170)


def authorisation(lab: Lab, data: SeedAuthorisation) -> LabAuthorisation:
    found = LabAuthorisation.objects.filter(
        lab=lab, kind=data.kind, permit_reference=data.permit_reference
    ).first()
    if found is None:
        found = services.authorisation_create(
            lab=lab,
            kind=data.kind,
            permit_reference=data.permit_reference,
            valid_from=data.valid_from,
            expires_on=data.expires_on,
            destruction_method=data.destruction_method,
        )
    if (
        data.agents
        and found.ended_on is None
        and not PermitAgent.objects.filter(authorisation=found).exists()
    ):
        services.authorisation_agents_record(authorisation=found, agents=data.agents)
    if data.ended_on is not None and found.ended_on is None:
        services.authorisation_end(
            authorisation=found, ended_on=data.ended_on, reason=data.end_reason
        )
    return found


def rat_notice(
    lab: Lab, place: Workplace, *, reference: str, notified_on: date, agents: tuple[str, ...]
) -> RatNotice:
    """The lab's notice to SÚJB for `place` (#181), recorded once, with its event."""
    found = RatNotice.objects.filter(lab=lab, reference=reference).first()
    return found or services.rat_notice_create(
        lab=lab, workplace=place, notified_on=notified_on, reference=reference, agents=agents
    )


def health_notice(
    lab: Lab,
    place: Workplace,
    *,
    reference: str,
    notified_on: date,
    authority: str,
    highest_group: int,
) -> HealthNotice:
    """The lab's notice to the public health authority for `place` (#184), recorded once, with
    its event."""
    found = HealthNotice.objects.filter(lab=lab, reference=reference).first()
    return found or services.health_notice_create(
        lab=lab,
        workplace=place,
        notified_on=notified_on,
        reference=reference,
        authority=authority,
        highest_group=highest_group,
    )


def gmo_authorisation(
    lab: Lab,
    place: Workplace,
    *,
    reference: str,
    kind: str,
    category: int,
    filed_on: date,
    organisms: tuple[tuple[str, int], ...],
    effective_on: date | None = None,
    expires_on: date | None = None,
) -> GmoAuthorisation:
    """The lab's authorisation for contained use of GMOs at `place` (#182), recorded once, with
    its event."""
    found = GmoAuthorisation.objects.filter(lab=lab, reference=reference).first()
    return found or services.gmo_authorisation_create(
        lab=lab,
        workplace=place,
        data=services.NewGmoAuthorisation(
            kind=kind,
            category=category,
            reference=reference,
            filed_on=filed_on,
            organisms=[services.NewGmo(name, c) for name, c in organisms],
            effective_on=effective_on,
            expires_on=expires_on,
        ),
    )
