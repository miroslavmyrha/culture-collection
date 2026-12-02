"""Lab authorisations: staff record a permit and end it, in Django admin or a command.

Both take the lab lock first (labs.locks), the same lock the strain accession
holds while it checks the permits (policy.require_authorisation). Rows are
never deleted and never edited: a wrong row is ended with its reason and a
new one recorded.

A permit covers the agents recorded with it, each with the most of it the lab may hold at one
time (#170). A permit recorded before #170 covers none until staff record its agents, once
(authorisation_agents_record).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from cultures.audit.context import audited_atomic
from cultures.audit.events import Change, record_event
from cultures.audit.registry import (
    DIAGNOSTIC_DESIGNATION_ADDED,
    DIAGNOSTIC_DESIGNATION_ENDED,
    LAB_AUTHORISATION_ADDED,
    LAB_AUTHORISATION_AGENTS_RECORDED,
    LAB_AUTHORISATION_ENDED,
    RAT_NOTICE_ADDED,
    RAT_NOTICE_ENDED,
)
from cultures.core.constraints import save_arbitrated
from cultures.core.exceptions import Conflict, DomainError, NotFound
from cultures.labs.locks import lock_lab
from cultures.labs.models import Lab, Workplace

from .models import (
    AUTHORISATION_UNIQUE,
    COUNTED_UNITS,
    ISSUER_OF,
    RAT_NOTICE_UNIQUE,
    AuthorisationKind,
    DestructionMethod,
    DiagnosticDesignation,
    LabAuthorisation,
    PermitAgent,
    QuantityUnit,
    RatNotice,
    RatNoticeAgent,
    RegulatoryListEntry,
    RestrictionKind,
)
from .policy import permit_today, written
from .selectors import list_entry

AUTHORISATION = "lab_authorisation"
# The most a quantity may be, and its decimals: the column (models.PermitAgent.quantity).
MAX_QUANTITY = Decimal("999999999.999")
QUANTITY_PLACES = 3


@dataclass(frozen=True)
class NewAgent:
    """One agent of a permit as the permit states it: the entry code of the list of the permit's
    kind ("annex-1 I.II 2", "B.2.2"), the most the lab may hold at one time, and its unit."""

    entry_code: str
    quantity: Decimal
    unit: QuantityUnit


class InvalidAuthorisation(DomainError):
    default_code = "invalid_authorisation"


class AlreadyEnded(Conflict):
    default_code = "already_ended"
    default_detail = "This authorisation has ended already."


def authorisation_create(
    *,
    lab: Lab,
    kind: AuthorisationKind,
    permit_reference: str,
    valid_from: date,
    expires_on: date | None,
    destruction_method: DestructionMethod | None = None,
    agents: Sequence[NewAgent] = (),
) -> LabAuthorisation:
    """A quarantine pest's permit states the destruction method its application declared
    (Regulation (EU) 2019/829, Annex I (i)): destruction records of the lab's quarantine pests
    must use it (#160). A VRAT permit states none. The agents it covers come with it (#170), or
    later through authorisation_agents_record; without them it covers none."""
    reference = " ".join(permit_reference.split())
    _check_authorisation(kind, reference, valid_from, expires_on, destruction_method)
    resolved = _agents(kind, agents)
    with audited_atomic():
        lock_lab(lab.pk)
        authorisation = LabAuthorisation(
            lab=lab,
            kind=kind,
            issuer=ISSUER_OF[kind],
            permit_reference=reference,
            valid_from=valid_from,
            expires_on=expires_on,
            destruction_method=destruction_method or "",
        )
        _save_authorisation(authorisation)
        record_event(
            LAB_AUTHORISATION_ADDED,
            Change(
                AUTHORISATION,
                authorisation.public_id,
                {
                    "kind": [None, kind],
                    "issuer": [None, authorisation.issuer],
                    "permit_reference": [None, reference],
                    "valid_from": [None, valid_from.isoformat()],
                    "expires_on": [None, expires_on.isoformat() if expires_on else None],
                    "destruction_method": [None, destruction_method or None],
                },
                lab_id=lab.pk,
            ),
        )
        if resolved:
            _write_agents(authorisation, resolved)
    return authorisation


def authorisation_agents_record(
    *, authorisation: LabAuthorisation, agents: Sequence[NewAgent]
) -> list[PermitAgent]:
    """The agents of a permit recorded before #170, once: until then it covers none. A permit
    whose agents are recorded takes no more, and an ended one none at all: a permit with another
    scope is a new permit (ADR 0009, Lab authorisation)."""
    if not agents:
        raise InvalidAuthorisation("Enter the agents the permit covers.", attr="agents")
    with audited_atomic():
        lock_lab(authorisation.lab_id)
        locked = LabAuthorisation.objects.select_for_update().filter(pk=authorisation.pk).first()
        if locked is None:
            raise NotFound
        if locked.ended_on is not None:
            raise AlreadyEnded
        if PermitAgent.objects.filter(authorisation=locked).exists():
            raise AgentsRecorded
        return _write_agents(locked, _agents(AuthorisationKind(locked.kind), agents))


def agents_check(kind: AuthorisationKind, agents: Sequence[NewAgent]) -> None:
    """The agents as authorisation_create and authorisation_agents_record take them, checked
    without a write: the admin form asks it to show the error on its field."""
    _agents(kind, agents)


class AgentsRecorded(Conflict):
    default_code = "agents_recorded"
    default_detail = "The agents of this permit are recorded already: a new scope is a new permit."


def _agents(
    kind: AuthorisationKind, agents: Sequence[NewAgent]
) -> list[tuple[RegulatoryListEntry, Decimal, QuantityUnit]]:
    """Each agent's entry resolved in the current reading of the list of the permit's kind, its
    quantity checked against its unit. One entry once."""
    resolved: list[tuple[RegulatoryListEntry, Decimal, QuantityUnit]] = []
    for index, agent in enumerate(agents):
        attr = f"agents.{index}"
        code = " ".join(agent.entry_code.split())
        entry = list_entry(kind, code) if code else None
        if entry is None or entry.restriction_kind != kind:
            raise InvalidAuthorisation(
                f"{code or 'An empty code'} is no entry of the list this permit is of.",
                attr=f"{attr}.entry_code",
            )
        if any(seen.pk == entry.pk for seen, _, _ in resolved):
            raise InvalidAuthorisation(
                "This entry is listed twice.", code="unique", attr=f"{attr}.entry_code"
            )
        resolved.append((entry, _quantity(agent, attr), QuantityUnit(agent.unit)))
    return resolved


def _quantity(agent: NewAgent, attr: str) -> Decimal:
    quantity = agent.quantity
    if not quantity.is_finite() or quantity <= 0 or quantity > MAX_QUANTITY:
        raise InvalidAuthorisation(
            "Enter a quantity above 0 and below a billion.", attr=f"{attr}.quantity"
        )
    exponent = quantity.normalize().as_tuple().exponent
    if isinstance(exponent, int) and exponent < -QUANTITY_PLACES:
        raise InvalidAuthorisation(
            "Enter the quantity with at most three decimals.", attr=f"{attr}.quantity"
        )
    if agent.unit in COUNTED_UNITS and quantity != quantity.to_integral_value():
        raise InvalidAuthorisation(
            "This unit counts pieces: enter a whole number.", attr=f"{attr}.quantity"
        )
    return quantity


def _write_agents(
    authorisation: LabAuthorisation,
    agents: list[tuple[RegulatoryListEntry, Decimal, QuantityUnit]],
) -> list[PermitAgent]:
    """The agents written and their one event. Caller holds the lab lock and the permit."""
    rows = [
        PermitAgent.objects.create(
            authorisation=authorisation, list_entry=entry, quantity=quantity, unit=unit
        )
        for entry, quantity, unit in agents
    ]
    record_event(
        LAB_AUTHORISATION_AGENTS_RECORDED,
        Change(
            AUTHORISATION,
            authorisation.public_id,
            {
                "agents": [
                    None,
                    [
                        {"entry": entry.code, "quantity": written(quantity), "unit": unit.value}
                        for entry, quantity, unit in agents
                    ],
                ]
            },
            lab_id=authorisation.lab_id,
        ),
    )
    return rows


def _check_authorisation(
    kind: AuthorisationKind,
    reference: str,
    valid_from: date,
    expires_on: date | None,
    destruction_method: DestructionMethod | None,
) -> None:
    if not reference:
        raise InvalidAuthorisation("Enter the permit reference.", attr="permit_reference")
    if kind == AuthorisationKind.QUARANTINE_PEST and not destruction_method:
        raise InvalidAuthorisation(
            "Enter the destruction method the permit declares.", attr="destruction_method"
        )
    if kind != AuthorisationKind.QUARANTINE_PEST and destruction_method:
        raise InvalidAuthorisation(
            "Only a permit for quarantine pests declares a destruction method.",
            attr="destruction_method",
        )
    if expires_on is not None and expires_on < valid_from:
        raise InvalidAuthorisation("The expiry comes before the start.", attr="expires_on")


def _save_authorisation(authorisation: LabAuthorisation) -> None:
    """The unique constraint is the final arbiter: a second record of a permit is refused."""
    save_arbitrated(
        authorisation,
        {
            AUTHORISATION_UNIQUE: InvalidAuthorisation(
                "The lab has this permit recorded already.", code="unique", attr="permit_reference"
            )
        },
    )


def authorisation_end(
    *, authorisation: LabAuthorisation, ended_on: date, reason: str
) -> LabAuthorisation:
    """The permit stops being valid on `ended_on`. The reason says why, never who."""
    with audited_atomic():
        lock_lab(authorisation.lab_id)
        locked = LabAuthorisation.objects.select_for_update().filter(pk=authorisation.pk).first()
        if locked is None:
            raise NotFound
        if locked.ended_on is not None:
            raise AlreadyEnded
        if ended_on < locked.valid_from:
            raise InvalidAuthorisation("The end comes before the start.", attr="ended_on")
        locked.ended_on, locked.end_reason = ended_on, reason.strip()
        record_event(
            LAB_AUTHORISATION_ENDED,
            Change(
                AUTHORISATION,
                locked.public_id,
                {"ended_on": [None, ended_on.isoformat()]},
                lab_id=locked.lab_id,
            ),
            reason=reason,
        )
        locked.save(update_fields=["ended_on", "end_reason", "updated_at"])
    return locked


# RAT notices (#181): a lab's notice to SÚJB that it will first handle a RAT, for one workplace
# (act 281/2002 Sb., § 17a(1), (3)). Recorded with its agents, never changed; ended with its
# reason when entered in error. Staff record them in the admin until #320 brings a form.

RAT_NOTICE = "rat_notice"
DIAGNOSTIC_DESIGNATION = "diagnostic_designation"


class InvalidNotice(DomainError):
    default_code = "invalid_rat_notice"


def _notice_entries(codes: Sequence[str]) -> list[RegulatoryListEntry]:
    """Each code resolved to its RAT entry of annex 2 of decree 474/2002 Sb., once each."""
    if not codes:
        raise InvalidNotice("Enter the agents the notice covers.", attr="agents")
    resolved: list[RegulatoryListEntry] = []
    for index, raw in enumerate(codes):
        code = " ".join(raw.split())
        entry = list_entry(RestrictionKind.CZ_RAT, code) if code else None
        if entry is None or entry.restriction_kind != RestrictionKind.CZ_RAT:
            raise InvalidNotice(
                f"{code or 'An empty code'} is no RAT of annex 2 of decree 474/2002 Sb.",
                attr=f"agents.{index}",
            )
        if any(seen.pk == entry.pk for seen in resolved):
            raise InvalidNotice(
                "This entry is listed twice.", code="unique", attr=f"agents.{index}"
            )
        resolved.append(entry)
    return resolved


def rat_notice_check(codes: Sequence[str]) -> None:
    """The agents as rat_notice_create takes them, checked without a write (the admin form)."""
    _notice_entries(codes)


def rat_notice_create(
    *, lab: Lab, workplace: Workplace, notified_on: date, reference: str, agents: Sequence[str]
) -> RatNotice:
    """The notice the lab made to SÚJB on `notified_on` for `workplace` and the RAT it names, by
    their entry codes ("annex-2 I.II 3"). Its agents are handled there from the 14th day after
    it (policy.require_notified)."""
    reference = " ".join(reference.split())
    if not reference:
        raise InvalidNotice("Enter SÚJB's reference of the notice.", attr="reference")
    if workplace.lab_id != lab.pk:
        raise InvalidNotice("Choose a workplace of this lab.", attr="workplace")
    if notified_on > permit_today():
        raise InvalidNotice("This date is in the future.", attr="notified_on")
    entries = _notice_entries(agents)
    with audited_atomic():
        lock_lab(lab.pk)
        notice = RatNotice(
            lab=lab, workplace=workplace, notified_on=notified_on, reference=reference
        )
        save_arbitrated(
            notice,
            {
                RAT_NOTICE_UNIQUE: InvalidNotice(
                    "The lab has this notice recorded already.", code="unique", attr="reference"
                )
            },
        )
        for entry in entries:
            RatNoticeAgent.objects.create(notice=notice, list_entry=entry)
        record_event(
            RAT_NOTICE_ADDED,
            Change(
                RAT_NOTICE,
                notice.public_id,
                {
                    "workplace": [None, workplace.name],
                    "notified_on": [None, notified_on.isoformat()],
                    "reference": [None, reference],
                    "agents": [None, [entry.code for entry in entries]],
                },
                lab_id=lab.pk,
            ),
        )
    return notice


def rat_notice_end(*, notice: RatNotice, ended_on: date, reason: str) -> RatNotice:
    """The notice stops covering its agents on `ended_on`: entered in error, or the workplace
    stopped handling them. The reason says why, never who."""
    reason = reason.strip()
    if not reason:
        raise InvalidNotice("Say why the notice ended.", attr="end_reason")
    with audited_atomic():
        lock_lab(notice.lab_id)
        locked = RatNotice.objects.select_for_update().filter(pk=notice.pk).first()
        if locked is None:
            raise NotFound
        if locked.ended_on is not None:
            raise AlreadyEnded("This notice has ended already.")
        if ended_on < locked.notified_on:
            raise InvalidNotice("The end comes before the notice.", attr="ended_on")
        locked.ended_on, locked.end_reason = ended_on, reason
        locked.save(update_fields=["ended_on", "end_reason", "updated_at"])
        record_event(
            RAT_NOTICE_ENDED,
            Change(
                RAT_NOTICE,
                locked.public_id,
                {"ended_on": [None, ended_on.isoformat()]},
                lab_id=locked.lab_id,
            ),
            reason=reason,
        )
    return locked


def diagnostic_designation_create(
    *, lab: Lab, workplace: Workplace, basis: str, valid_from: date
) -> DiagnosticDesignation:
    """A workplace of the lab is a reference or diagnostic laboratory from `valid_from` on the
    basis written (act 281/2002 Sb., § 17a(4) b); decision of 2026-12-02; open question
    Q-SUJB-9)."""
    basis = " ".join(basis.split())
    if not basis:
        raise InvalidNotice("Enter what the designation rests on.", attr="basis")
    if workplace.lab_id != lab.pk:
        raise InvalidNotice("Choose a workplace of this lab.", attr="workplace")
    with audited_atomic():
        lock_lab(lab.pk)
        designation = DiagnosticDesignation.objects.create(
            lab=lab, workplace=workplace, basis=basis, valid_from=valid_from
        )
        record_event(
            DIAGNOSTIC_DESIGNATION_ADDED,
            Change(
                DIAGNOSTIC_DESIGNATION,
                designation.public_id,
                {
                    "workplace": [None, workplace.name],
                    "basis": [None, basis],
                    "valid_from": [None, valid_from.isoformat()],
                },
                lab_id=lab.pk,
            ),
        )
    return designation


def diagnostic_designation_end(
    *, designation: DiagnosticDesignation, ended_on: date, reason: str
) -> DiagnosticDesignation:
    reason = reason.strip()
    if not reason:
        raise InvalidNotice("Say why the designation ended.", attr="end_reason")
    with audited_atomic():
        lock_lab(designation.lab_id)
        locked = DiagnosticDesignation.objects.select_for_update().filter(pk=designation.pk).first()
        if locked is None:
            raise NotFound
        if locked.ended_on is not None:
            raise AlreadyEnded("This designation has ended already.")
        if ended_on < locked.valid_from:
            raise InvalidNotice("The end comes before the start.", attr="ended_on")
        locked.ended_on, locked.end_reason = ended_on, reason
        locked.save(update_fields=["ended_on", "end_reason", "updated_at"])
        record_event(
            DIAGNOSTIC_DESIGNATION_ENDED,
            Change(
                DIAGNOSTIC_DESIGNATION,
                locked.public_id,
                {"ended_on": [None, ended_on.isoformat()]},
                lab_id=locked.lab_id,
            ),
            reason=reason,
        )
    return locked
