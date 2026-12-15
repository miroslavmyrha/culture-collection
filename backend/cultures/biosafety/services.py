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
    GMO_AUTHORISATION_ADDED,
    GMO_AUTHORISATION_ENDED,
    GMO_FINAL_REPORT_SENT,
    GMO_ORGANISM_ADDED,
    GMO_PERMIT_RENEWAL_DECIDED,
    GMO_PERMIT_RENEWAL_REQUESTED,
    HEALTH_NOTICE_ADDED,
    HEALTH_NOTICE_ENDED,
    LAB_AUTHORISATION_ADDED,
    LAB_AUTHORISATION_AGENTS_RECORDED,
    LAB_AUTHORISATION_ENDED,
    RAT_NOTICE_ADDED,
    RAT_NOTICE_ENDED,
)
from cultures.core.constraints import save_arbitrated
from cultures.core.exceptions import Conflict, DomainError, NotFound
from cultures.labs.access import Access
from cultures.labs.locks import lock_lab, require_committed
from cultures.labs.models import Lab, Workplace
from cultures.labs.permissions import Perm
from cultures.users.names import signing_name

from .models import (
    AUTHORISATION_UNIQUE,
    COUNTED_UNITS,
    GMO_AUTHORISATION_UNIQUE,
    GMO_FINAL_REPORT_UNIQUE,
    GMO_ORGANISM_UNIQUE,
    GMO_RENEWAL_UNIQUE,
    HEALTH_NOTICE_UNIQUE,
    ISSUER_OF,
    RAT_NOTICE_UNIQUE,
    AuthorisationKind,
    DestructionMethod,
    DiagnosticDesignation,
    GmoAuthorisation,
    GmoAuthorisationKind,
    GmoFinalReport,
    GmoOrganism,
    GmoPermitRenewal,
    HealthNotice,
    LabAuthorisation,
    LabGmo,
    PermitAgent,
    QuantityUnit,
    RatNotice,
    RatNoticeAgent,
    RegulatoryListEntry,
    RestrictionKind,
)
from .policy import gmo_end_day, gmo_name, permit_today, written
from .selectors import list_entry

AUTHORISATION = "lab_authorisation"
# The most a quantity may be, and its decimals: the column (models.PermitAgent.quantity).
MAX_QUANTITY = Decimal("999999999.999")
QUANTITY_PLACES = 3
# ÚKZÚZ grants a quarantine pest's permit for a limited period (Regulation (EU) 2016/2031,
# Art. 8(3); Delegated Regulation (EU) 2019/829, Art. 5), so it states its last day (#394).
QUARANTINE_EXPIRY_REQUIRED = (
    "A permit to hold quarantine pests is granted for a limited period: enter its last day of"
    " validity."
)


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


def authorisation_check(
    *,
    kind: AuthorisationKind,
    permit_reference: str,
    valid_from: date,
    expires_on: date | None,
    destruction_method: DestructionMethod | None,
) -> None:
    """The permit as authorisation_create takes it, checked without a write: the admin form asks
    it to show the error on its field."""
    reference = " ".join(permit_reference.split())
    _check_authorisation(kind, reference, valid_from, expires_on, destruction_method)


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
    if kind == AuthorisationKind.QUARANTINE_PEST and expires_on is None:
        raise InvalidAuthorisation(QUARANTINE_EXPIRY_REQUIRED, attr="expires_on")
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


# --- #182: authorisations for contained use of GMOs (act 78/2004 Sb.) -------------------------

GMO_AUTHORISATION = "gmo_authorisation"
# § 16a(3): only a category 2 notification waits, so only it takes the ministry's consent.
CONSENT_CATEGORY = 2
CATEGORIES_OF: dict[str, tuple[int, ...]] = {
    GmoAuthorisationKind.NOTIFICATION: (1, 2),
    GmoAuthorisationKind.PERMIT: (3, 4),
}


class InvalidGmoAuthorisation(DomainError):
    default_code = "invalid_gmo_authorisation"


class RenewalRecorded(Conflict):
    """One renewal request per permit (#182, Mirek's decision of 2026-12-03)."""

    default_code = "gmo_renewal_recorded"


@dataclass(frozen=True)
class NewGmo:
    """A GMO an authorisation names: as the notification or permit names it, and its risk
    category from the risk assessment (§ 16(4) b), § 7)."""

    name: str
    category: int


@dataclass(frozen=True)
class NewGmoAuthorisation:
    kind: str
    category: int
    reference: str
    filed_on: date
    organisms: Sequence[NewGmo]
    consent_on: date | None = None
    effective_on: date | None = None
    expires_on: date | None = None


def _gmo_organisms(data: NewGmoAuthorisation) -> list[NewGmo]:
    """The GMOs it names, each once, none above its category (§ 15(2))."""
    if not data.organisms:
        raise InvalidGmoAuthorisation("Enter the GMOs the authorisation covers.", attr="organisms")
    found: list[NewGmo] = []
    for index, organism in enumerate(data.organisms):
        name = gmo_name(organism.name)
        attr = f"organisms.{index}"
        if not name:
            raise InvalidGmoAuthorisation("Enter the GMO's name.", attr=f"{attr}.name")
        if organism.category not in (1, 2, 3, 4):
            raise InvalidGmoAuthorisation("Choose the category, 1 to 4.", attr=f"{attr}.category")
        if organism.category > data.category:
            raise InvalidGmoAuthorisation(
                f"A GMO of category {organism.category} is above this authorisation's category"
                f" {data.category}.",
                attr=f"{attr}.category",
            )
        if any(seen.name.casefold() == name.casefold() for seen in found):
            raise InvalidGmoAuthorisation(
                "This GMO is listed twice.", code="unique", attr=f"{attr}.name"
            )
        found.append(NewGmo(name, organism.category))
    return found


def _check_gmo_dates(data: NewGmoAuthorisation) -> None:
    """The dates a kind takes, in order (§ 16a(3), § 16c(4))."""
    if data.filed_on > permit_today():
        raise InvalidGmoAuthorisation("This date is in the future.", attr="filed_on")
    if data.kind == GmoAuthorisationKind.PERMIT:
        _check_permit_dates(data)
        return
    if data.effective_on is not None or data.expires_on is not None:
        raise InvalidGmoAuthorisation(
            "A notification has no permit dates.",
            attr="effective_on" if data.effective_on is not None else "expires_on",
        )
    if data.consent_on is not None:
        _check_consent(data.category, data.filed_on, data.consent_on)


def _check_permit_dates(data: NewGmoAuthorisation) -> None:
    """A permit took legal effect after its application and is limited in time (§ 16c(4))."""
    if data.effective_on is None:
        raise InvalidGmoAuthorisation(
            "Enter the day the permit took legal effect.", attr="effective_on"
        )
    if data.expires_on is None:
        raise InvalidGmoAuthorisation(
            "Enter the permit's last day: a permit is always limited in time.", attr="expires_on"
        )
    if data.effective_on < data.filed_on:
        raise InvalidGmoAuthorisation(
            "The permit takes effect after its application.", attr="effective_on"
        )
    if data.expires_on < data.effective_on:
        raise InvalidGmoAuthorisation("The permit ends after it takes effect.", attr="expires_on")
    if data.consent_on is not None:
        raise InvalidGmoAuthorisation(
            "Only a category 2 notification takes the ministry's consent.", attr="consent_on"
        )


def _check_consent(category: int, filed_on: date, consent_on: date) -> None:
    if category != CONSENT_CATEGORY:
        raise InvalidGmoAuthorisation(
            "Only a category 2 notification takes the ministry's consent.", attr="consent_on"
        )
    if consent_on < filed_on:
        raise InvalidGmoAuthorisation(
            "The consent comes after the notification.", attr="consent_on"
        )
    if consent_on > permit_today():
        raise InvalidGmoAuthorisation("This date is in the future.", attr="consent_on")


def gmo_authorisation_check(data: NewGmoAuthorisation) -> list[NewGmo]:
    """What gmo_authorisation_create checks before it writes (the admin form)."""
    if data.kind not in CATEGORIES_OF:
        raise InvalidGmoAuthorisation("Choose a notification or a permit.", attr="kind")
    if data.category not in CATEGORIES_OF[data.kind]:
        allowed = " or ".join(str(c) for c in CATEGORIES_OF[data.kind])
        raise InvalidGmoAuthorisation(
            f"A {data.kind} is of category {allowed} (act 78/2004 Sb., § 16(2)).",
            attr="category",
        )
    if not " ".join(data.reference.split()):
        raise InvalidGmoAuthorisation("Enter the ministry's reference.", attr="reference")
    _check_gmo_dates(data)
    return _gmo_organisms(data)


def _lab_gmo(lab: Lab, name: str) -> LabGmo:
    """The GMO of the lab's list with this name (any case), written when the lab has none yet
    (#182, decision of 2026-12-03). Caller holds the lab lock."""
    found = LabGmo.objects.filter(lab=lab, name__iexact=name).first()
    return found or LabGmo.objects.create(lab=lab, name=name)


def gmo_authorisation_create(
    *, lab: Lab, workplace: Workplace, data: NewGmoAuthorisation
) -> GmoAuthorisation:
    """The lab's authorisation for contained use of the GMOs it names at `workplace` (#182)."""
    organisms = gmo_authorisation_check(data)
    if workplace.lab_id != lab.pk:
        raise InvalidGmoAuthorisation("Choose a workplace of this lab.", attr="workplace")
    reference = " ".join(data.reference.split())
    with audited_atomic():
        lock_lab(lab.pk)
        authorisation = GmoAuthorisation(
            lab=lab,
            workplace=workplace,
            kind=data.kind,
            category=data.category,
            reference=reference,
            filed_on=data.filed_on,
            consent_on=data.consent_on,
            effective_on=data.effective_on,
            expires_on=data.expires_on,
        )
        save_arbitrated(
            authorisation,
            {
                GMO_AUTHORISATION_UNIQUE: InvalidGmoAuthorisation(
                    "The lab has this authorisation recorded already.",
                    code="unique",
                    attr="reference",
                )
            },
        )
        GmoOrganism.objects.bulk_create(
            GmoOrganism(
                authorisation=authorisation,
                gmo=_lab_gmo(lab, o.name),
                category=o.category,
                added_on=data.filed_on,
            )
            for o in organisms
        )
        dates = {
            key: [None, value.isoformat()]
            for key, value in (
                ("filed_on", data.filed_on),
                ("consent_on", data.consent_on),
                ("effective_on", data.effective_on),
                ("expires_on", data.expires_on),
            )
            if value is not None
        }
        record_event(
            GMO_AUTHORISATION_ADDED,
            Change(
                GMO_AUTHORISATION,
                authorisation.public_id,
                {
                    "workplace": [None, workplace.name],
                    "kind": [None, data.kind],
                    "category": [None, data.category],
                    "reference": [None, reference],
                    **dates,
                    "organisms": [None, [[o.name, o.category] for o in organisms]],
                },
                lab_id=lab.pk,
            ),
        )
    return authorisation


def _locked_gmo(authorisation: GmoAuthorisation) -> GmoAuthorisation:
    locked = GmoAuthorisation.objects.select_for_update().filter(pk=authorisation.pk).first()
    if locked is None:
        raise NotFound
    if locked.ended_on is not None:
        raise AlreadyEnded("This authorisation has ended already.")
    return locked


def gmo_authorisation_end(
    *, authorisation: GmoAuthorisation, ended_on: date, reason: str
) -> GmoAuthorisation:
    """The authorisation stops covering its GMOs on `ended_on`: entered in error, the ministry
    ended it (§ 16b(1)), or the lab gave the contained use up. The reason says why, never who."""
    reason = reason.strip()
    if not reason:
        raise InvalidGmoAuthorisation("Say why the authorisation ended.", attr="end_reason")
    with audited_atomic():
        lock_lab(authorisation.lab_id)
        locked = _locked_gmo(authorisation)
        if ended_on < locked.filed_on:
            raise InvalidGmoAuthorisation("The end comes before the filing.", attr="ended_on")
        locked.ended_on, locked.end_reason = ended_on, reason
        locked.save(update_fields=["ended_on", "end_reason", "updated_at"])
        record_event(
            GMO_AUTHORISATION_ENDED,
            Change(
                GMO_AUTHORISATION,
                locked.public_id,
                {"ended_on": [None, ended_on.isoformat()]},
                lab_id=locked.lab_id,
            ),
            reason=reason,
        )
    return locked


def gmo_organism_add(
    *, authorisation: GmoAuthorisation, name: str, risk_assessment: str, added_on: date
) -> GmoOrganism:
    """A new GMO of category 1 at a notified workplace, by the risk assessment the lab submitted
    referring to the notification, usable from that day (§ 16a(4)). A new GMO of category 2
    needs a new notification (§ 16a(5)), a new one of a permit a new permit."""
    name = gmo_name(name)
    risk_assessment = " ".join(risk_assessment.split())
    if not name:
        raise InvalidGmoAuthorisation("Enter the GMO's name.", attr="name")
    if not risk_assessment:
        raise InvalidGmoAuthorisation(
            "Enter the reference of the risk assessment submitted.", attr="risk_assessment"
        )
    if added_on > permit_today():
        raise InvalidGmoAuthorisation("This date is in the future.", attr="added_on")
    with audited_atomic():
        lock_lab(authorisation.lab_id)
        locked = _locked_gmo(authorisation)
        if locked.kind != GmoAuthorisationKind.NOTIFICATION:
            raise InvalidGmoAuthorisation(
                "A permit covers only the GMOs it names: a new GMO needs a new permit.",
                attr="name",
            )
        if added_on < locked.filed_on:
            raise InvalidGmoAuthorisation(
                "The risk assessment comes after the notification.", attr="added_on"
            )
        organism = GmoOrganism(
            authorisation=locked,
            gmo=_lab_gmo(locked.lab, name),
            category=1,
            added_on=added_on,
            risk_assessment=risk_assessment,
        )
        save_arbitrated(
            organism,
            {
                GMO_ORGANISM_UNIQUE: InvalidGmoAuthorisation(
                    "The authorisation names this GMO already.", code="unique", attr="name"
                )
            },
        )
        record_event(
            GMO_ORGANISM_ADDED,
            Change(
                GMO_AUTHORISATION,
                locked.public_id,
                {
                    "organism": [None, name],
                    "category": [None, 1],
                    "risk_assessment": [None, risk_assessment],
                    "added_on": [None, added_on.isoformat()],
                },
                lab_id=locked.lab_id,
            ),
        )
    return organism


def gmo_permit_renewal_request(
    *, authorisation: GmoAuthorisation, requested_on: date
) -> GmoPermitRenewal:
    """The lab asked the ministry to renew its permit (§ 16c(4)). Asked at least 60 days before
    the last day, the permit covers after it until the decision is recorded."""
    if requested_on > permit_today():
        raise InvalidGmoAuthorisation("This date is in the future.", attr="requested_on")
    with audited_atomic():
        lock_lab(authorisation.lab_id)
        locked = _locked_gmo(authorisation)
        if locked.kind != GmoAuthorisationKind.PERMIT:
            raise InvalidGmoAuthorisation("Only a permit is renewed.", attr="requested_on")
        assert locked.effective_on is not None  # noqa: S101 (a permit has it, a CHECK)
        if requested_on < locked.effective_on:
            raise InvalidGmoAuthorisation(
                "The request comes after the permit took effect.", attr="requested_on"
            )
        renewal = GmoPermitRenewal(authorisation=locked, requested_on=requested_on)
        save_arbitrated(
            renewal,
            {
                GMO_RENEWAL_UNIQUE: RenewalRecorded(
                    "This permit's renewal request is recorded already, one a permit: a new scope"
                    " or term is a new permit."
                )
            },
        )
        last = locked.expires_on
        assert last is not None  # noqa: S101 (a permit has it, a CHECK)
        record_event(
            GMO_PERMIT_RENEWAL_REQUESTED,
            Change(
                GMO_AUTHORISATION,
                locked.public_id,
                {
                    "renewal_requested_on": [None, requested_on.isoformat()],
                    "last_day": [None, last.isoformat()],
                },
                lab_id=locked.lab_id,
            ),
        )
    return renewal


def gmo_permit_renewal_decide(
    *, renewal: GmoPermitRenewal, decided_on: date, renewed_until: date | None
) -> GmoPermitRenewal:
    """The ministry's decision on a renewal: granted to `renewed_until`, or refused (None)."""
    if decided_on > permit_today():
        raise InvalidGmoAuthorisation("This date is in the future.", attr="decided_on")
    with audited_atomic():
        authorisation = GmoAuthorisation.objects.get(pk=renewal.authorisation_id)
        lock_lab(authorisation.lab_id)
        locked = GmoPermitRenewal.objects.select_for_update().filter(pk=renewal.pk).first()
        if locked is None:
            raise NotFound
        if locked.decided_on is not None:
            raise Conflict("This renewal is decided already.")
        if decided_on < locked.requested_on:
            raise InvalidGmoAuthorisation(
                "The decision comes after the request.", attr="decided_on"
            )
        assert authorisation.expires_on is not None  # noqa: S101 (a permit has it, a CHECK)
        if renewed_until is not None and renewed_until <= authorisation.expires_on:
            raise InvalidGmoAuthorisation(
                "A renewal moves the last day later.", attr="renewed_until"
            )
        locked.decided_on, locked.renewed_until = decided_on, renewed_until
        locked.save(update_fields=["decided_on", "renewed_until", "updated_at"])
        record_event(
            GMO_PERMIT_RENEWAL_DECIDED,
            Change(
                GMO_AUTHORISATION,
                authorisation.public_id,
                {
                    "renewal_decided_on": [None, decided_on.isoformat()],
                    "renewed_until": [
                        None,
                        None if renewed_until is None else renewed_until.isoformat(),
                    ],
                },
                lab_id=authorisation.lab_id,
            ),
        )
    return locked


# --- the public health notice (#184) ---------------------------------------------------------

HEALTH_NOTICE = "health_notice"
HEALTH_NOTICE_TEXT = 100
HEALTH_AUTHORITY_TEXT = 200


class InvalidHealthNotice(DomainError):
    default_code = "invalid_health_notice"


def _health_text(value: str, attr: str, empty: str, limit: int) -> str:
    text = " ".join(value.split())
    if not text:
        raise InvalidHealthNotice(empty, attr=attr)
    if len(text) > limit:
        raise InvalidHealthNotice(f"At most {limit} characters.", code="max_length", attr=attr)
    return text


def health_notice_create(
    *,
    lab: Lab,
    workplace: Workplace,
    notified_on: date,
    reference: str,
    authority: str,
    highest_group: int,
) -> HealthNotice:
    """The lab's notice to the public health authority, delivered on `notified_on`, that
    `workplace` will first use agents up to risk group `highest_group` (act 258/2000 Sb.,
    § 41(1)). Strains of those groups are used there from its 30th day (policy.health_from)."""
    reference = _health_text(
        reference, "reference", "Enter the authority's reference of the notice.", HEALTH_NOTICE_TEXT
    )
    authority = _health_text(
        authority, "authority", "Name the public health authority.", HEALTH_AUTHORITY_TEXT
    )
    if highest_group not in (2, 3, 4):
        raise InvalidHealthNotice("Choose the highest risk group, 2 to 4.", attr="highest_group")
    if workplace.lab_id != lab.pk:
        raise InvalidHealthNotice("Choose a workplace of this lab.", attr="workplace")
    if notified_on > permit_today():
        raise InvalidHealthNotice("This date is in the future.", attr="notified_on")
    with audited_atomic():
        lock_lab(lab.pk)
        notice = HealthNotice(
            lab=lab,
            workplace=workplace,
            notified_on=notified_on,
            reference=reference,
            authority=authority,
            highest_group=highest_group,
        )
        save_arbitrated(
            notice,
            {
                HEALTH_NOTICE_UNIQUE: InvalidHealthNotice(
                    "The lab has this notice recorded already.", code="unique", attr="reference"
                )
            },
        )
        record_event(
            HEALTH_NOTICE_ADDED,
            Change(
                HEALTH_NOTICE,
                notice.public_id,
                {
                    "workplace": [None, workplace.name],
                    "notified_on": [None, notified_on.isoformat()],
                    "reference": [None, reference],
                    "authority": [None, authority],
                    "highest_group": [None, highest_group],
                },
                lab_id=lab.pk,
            ),
        )
    return notice


def health_notice_end(*, notice: HealthNotice, ended_on: date, reason: str) -> HealthNotice:
    """The notice stops covering its groups on `ended_on`: entered in error, or the workplace
    stopped the work. The reason says why, never who."""
    reason = reason.strip()
    if not reason:
        raise InvalidHealthNotice("Say why the notice ended.", attr="end_reason")
    with audited_atomic():
        lock_lab(notice.lab_id)
        locked = HealthNotice.objects.select_for_update().filter(pk=notice.pk).first()
        if locked is None:
            raise NotFound
        if locked.ended_on is not None:
            raise AlreadyEnded("This notice has ended already.")
        if ended_on < locked.notified_on:
            raise InvalidHealthNotice("The end comes before the notice.", attr="ended_on")
        locked.ended_on, locked.end_reason = ended_on, reason
        locked.save(update_fields=["ended_on", "end_reason", "updated_at"])
        record_event(
            HEALTH_NOTICE_ENDED,
            Change(
                HEALTH_NOTICE,
                locked.public_id,
                {"ended_on": [None, ended_on.isoformat()]},
                lab_id=locked.lab_id,
            ),
            reason=reason,
        )
    return locked


# --- the final report on a contained use (#354) ----------------------------------------------


class FinalReportRecorded(Conflict):
    """One final report per authorisation (act 78/2004 Sb., § 19 d))."""

    default_code = "gmo_final_report_recorded"
    default_detail = "The final report on this authorisation is recorded already."


class FinalReportNotDue(Conflict):
    default_code = "gmo_final_report_not_due"
    default_detail = (
        "Contained use under this authorisation has not ended: the final report follows its end."
    )


def gmo_final_report_record(
    *, access: Access, authorisation: GmoAuthorisation, sent_on: date, reference: str
) -> GmoFinalReport:
    """A manager records the day the final report on the contained use reached the ministry and
    its reference (#354; act 78/2004 Sb., § 19 d): "zaslat ministerstvu do 60 dnů od ukončení
    nakládání ... závěrečnou zprávu"). Only after the use ended (policy.gmo_end_day); when the
    authorisation has a GMO diary, after the diary closed with its final report (decree
    209/2004 Sb., § 8 odst. 8, #183): the report sent is that one. Nothing else waits for it;
    Home lists the report until it is recorded. The recorder's name stays on the row (#351)."""
    reference = reference.strip()
    if not reference:
        raise InvalidGmoAuthorisation("Give the reference of the report.", attr="reference")
    today = permit_today()
    if sent_on > today:
        raise InvalidGmoAuthorisation("This date is in the future.", attr="sent_on")
    with audited_atomic():
        lock_lab(authorisation.lab_id)
        require_committed(access, authorisation.lab_id, Perm.APPROVE_REGULATED)
        locked = GmoAuthorisation.objects.select_for_update().filter(pk=authorisation.pk).first()
        if locked is None:
            raise NotFound
        end = gmo_end_day(locked, locked.renewals.all(), today)
        if end is None:
            raise FinalReportNotDue
        if sent_on < end:
            raise InvalidGmoAuthorisation(
                f"The report follows the end of the use on {end.isoformat()}.", attr="sent_on"
            )
        diary = getattr(locked, "diary", None)
        if diary is not None and diary.closed_on is None:
            raise InvalidGmoAuthorisation(
                "Close the GMO diary of this authorisation with its final report first: that"
                " report is the one sent (decree 209/2004 Sb., § 8 odst. 8).",
                attr="sent_on",
            )
        name = signing_name(access.user)
        report = GmoFinalReport(
            lab_id=locked.lab_id,
            authorisation=locked,
            sent_on=sent_on,
            reference=reference,
            recorded_by=access.user,
            recorded_by_name=name,
        )
        save_arbitrated(report, {GMO_FINAL_REPORT_UNIQUE: FinalReportRecorded()})
        record_event(
            GMO_FINAL_REPORT_SENT,
            Change(
                GMO_AUTHORISATION,
                locked.public_id,
                {
                    "final_report": [None, str(report.public_id)],
                    "sent_on": [None, sent_on.isoformat()],
                    "reference": [None, reference],
                },
                lab_id=locked.lab_id,
            ),
        )
    return report
