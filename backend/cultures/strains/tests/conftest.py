"""People, labs, taxa and strains for the strains tests, named after what they are.

- lab: Mycology (MYC), fixed public id, one member of every role.
- other_lab: Bacteriology (BAC), managed by `outsider`: the highest role, elsewhere.
- Taxa, invented on purpose: Testella > Testella exempli > subsp. alpha, Fictivibrio
  exempli a synonym of Testella exempli, Mockia > Mockia vulgaris on another branch. The
  tests pair them with restrictions and risk groups to exercise the gates, so no real
  organism gets a legal status it does not have.
"""

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from django.contrib.auth.models import update_last_login
from django.contrib.auth.signals import user_logged_in
from django.db import IntegrityError, connection, transaction

from cultures.audit.context import AuditContext, audit_context
from cultures.audit.models import Channel

# The production roles inside the test transaction, the same fixtures the audit tests use.
from cultures.audit.tests.conftest import database_roles, runtime_role  # noqa: F401
from cultures.biosafety.models import (
    ISSUER_OF,
    AuthorisationKind,
    DestructionMethod,
    LabAuthorisation,
    PermitAgent,
    QuantityUnit,
    RegulatoryListEntry,
    RestrictionKind,
)
from cultures.labs.access import Access, access_for
from cultures.labs.models import Lab
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import make_lab, member_of, vrat_handlers
from cultures.strains import services
from cultures.strains.models import Strain, StrainRestriction
from cultures.strains.services import NewStrain, RestrictionInput
from cultures.taxonomy.models import Rank, Taxon
from cultures.taxonomy.tests.conftest import make_synonym, make_taxon
from cultures.users.models import User

LAB_ID = UUID("00000000-0000-4000-8000-00000000000a")
# #169: what the risk group of a strain made here rests on. The taxa are invented, so the
# basis is a sentence about the isolate and no claim about any official list.
ACCESSION_BASIS = "The lab's own assessment of this invented isolate."
STRAINS_URL = f"/api/v1/labs/{LAB_ID}/strains/"


@pytest.fixture(autouse=True)
def _no_last_login_update() -> Iterator[None]:
    """Logging in writes users.last_login: keep the history about our writes."""
    user_logged_in.disconnect(dispatch_uid="update_last_login")
    yield
    user_logged_in.connect(update_last_login, dispatch_uid="update_last_login")


@pytest.fixture
def lab() -> Lab:
    return make_lab(public_id=LAB_ID, name="Mycology", code="MYC")


@pytest.fixture
def other_lab() -> Lab:
    return make_lab(name="Bacteriology", code="BAC")


@pytest.fixture
def viewer(lab: Lab) -> User:
    return member_of(lab, Role.VIEWER, "viewer")


@pytest.fixture
def technician(lab: Lab) -> User:
    return member_of(lab, Role.TECHNICIAN, "technician")


@pytest.fixture
def curator(lab: Lab) -> User:
    return member_of(lab, Role.CURATOR, "curator")


@pytest.fixture
def manager(lab: Lab) -> User:
    return member_of(lab, Role.MANAGER, "manager")


@pytest.fixture
def outsider(other_lab: Lab) -> User:
    return member_of(other_lab, Role.MANAGER, "outsider")


@pytest.fixture
def team(viewer: User, technician: User, curator: User, manager: User) -> dict[Role, User]:
    return {
        Role.VIEWER: viewer,
        Role.TECHNICIAN: technician,
        Role.CURATOR: curator,
        Role.MANAGER: manager,
    }


@pytest.fixture
def testella() -> Taxon:
    return make_taxon("Testella", Rank.GENUS, authority="Roe 1999")


@pytest.fixture
def exempli(testella: Taxon) -> Taxon:
    return make_taxon("Testella exempli", Rank.SPECIES, testella, authority="Doe 2001")


@pytest.fixture
def alpha(exempli: Taxon) -> Taxon:
    return make_taxon("Testella exempli subsp. alpha", Rank.SUBSPECIES, exempli)


@pytest.fixture
def fictivibrio(exempli: Taxon) -> Taxon:
    return make_synonym("Fictivibrio exempli", Rank.SPECIES, exempli)


@pytest.fixture
def mockia() -> Taxon:
    return make_taxon("Mockia vulgaris", Rank.SPECIES, make_taxon("Mockia", Rank.GENUS))


def new_strain(taxon: Taxon, **changes: Any) -> NewStrain:
    values: dict[str, Any] = {
        "name_as_received": "Testella exempli T1",
        "taxon": taxon,
        "identified_on": date(2026, 1, 10),
        "identification_method": "16S rRNA gene sequence",
        "risk_group": 1,
        # #169: every group states what it rests on, the accession's included.
        "risk_group_basis": ACCESSION_BASIS,
        **changes,
    }
    return NewStrain(**values)


# #170: a permit covers agents by their entry of the list, so these name entries the lists hold.
VRAT = RestrictionInput(RestrictionKind.CZ_VRAT, "annex-1 I.II 2")
QUARANTINE = RestrictionInput(RestrictionKind.QUARANTINE_PEST, "B.2.2")
DUAL_USE = RestrictionInput(RestrictionKind.DUAL_USE, "1C351.c", act="(EU) 2025/2003")
GMO = RestrictionInput(RestrictionKind.GMO, "E. coli K-12 pUC19 (test GMO)", gmo_category=1)


@pytest.fixture
def curator_access(curator: User) -> Access:
    return access_for(curator)


@pytest.fixture
def as_curator(curator: User) -> Iterator[AuditContext]:
    """Services run outside a request: the curator acting through the API channel."""
    with audit_context(channel=Channel.API, actor=curator, request_id="req-1") as context:
        yield context


MakeStrain = Callable[..., Strain]


@pytest.fixture
def make_strain(lab: Lab, curator: User, exempli: Taxon) -> MakeStrain:
    """A strain accessioned by the curator through the service, in its own audit context."""

    def make(lab: Lab = lab, actor: User = curator, **changes: Any) -> Strain:
        data = new_strain(changes.pop("taxon", exempli), **changes)
        with audit_context(channel=Channel.API, actor=actor, request_id="req-setup"):
            return services.strain_create(access=access_for(actor), lab=lab, data=data)

    return make


def make_permit(
    lab: Lab, kind: AuthorisationKind, *, covers: Iterable[str] | None = None, **fields: Any
) -> LabAuthorisation:
    """A permit of the lab, valid from 2020. It covers (#170) the entries `covers` names, or by
    default every entry of the list of its kind, each up to a thousand ampoules: a test that is
    not about the agents or the quantity needs only a permit that holds."""
    values: dict[str, Any] = {
        "issuer": ISSUER_OF[kind],
        "permit_reference": f"{kind}-permit",
        "valid_from": date(2020, 1, 1),
        # A quarantine pest's permit states its last day (#394); a VRAT permit here none.
        "expires_on": (date(2099, 12, 31) if kind == AuthorisationKind.QUARANTINE_PEST else None),
        # A quarantine pest's permit declares its destruction method (#160).
        "destruction_method": (
            DestructionMethod.AUTOCLAVE if kind == AuthorisationKind.QUARANTINE_PEST else ""
        ),
        **fields,
    }
    permit = LabAuthorisation.objects.create(lab=lab, kind=kind, **values)
    cover(permit, covers)
    if kind == AuthorisationKind.CZ_VRAT:
        # A lab that holds a VRAT permit for a test not about the access list: its technicians,
        # curators and managers handle the VRAT, now and when added later (#329, #330).
        vrat_handlers(lab)
    return permit


def cover(
    permit: LabAuthorisation,
    codes: Iterable[str] | None = None,
    quantity: Decimal = Decimal(1000),
    unit: QuantityUnit = QuantityUnit.AMPOULE,
) -> list[PermitAgent]:
    """The permit's agents: the entries of the current list of its kind with these codes, or
    all of them."""
    entries = RegulatoryListEntry.objects.filter(
        list__is_current=True, restriction_kind=permit.kind
    )
    if codes is not None:
        entries = entries.filter(code__in=list(codes))
    return [
        PermitAgent.objects.create(
            authorisation=permit, list_entry=entry, quantity=quantity, unit=unit
        )
        for entry in entries.order_by("pk")
    ]


def end_restriction(
    restriction: StrainRestriction, *, proposer: User, confirmer: User, reason: str = "Delisted."
) -> StrainRestriction:
    """Ends a restriction the only way there is (#105): one person proposes, a manager other
    than the proposer confirms. Each in an audit context of their own."""
    with audit_context(channel=Channel.API, actor=proposer, request_id="req-propose-end"):
        proposal = services.strain_restriction_end_propose(
            access=access_for(proposer), restriction=restriction, reason=reason
        )
    with audit_context(channel=Channel.API, actor=confirmer, request_id="req-confirm-end"):
        return services.strain_restriction_end_confirm(
            access=access_for(confirmer), restriction=restriction, proposal=proposal.public_id
        )


def _constraints(mode: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(f"SET CONSTRAINTS ALL {mode}")


@contextmanager
def at_commit() -> Iterator[None]:
    """The block's writes in a transaction of their own, with the deferred checks run at its end
    as a commit runs them."""
    with transaction.atomic():
        _constraints("DEFERRED")
        yield
        _constraints("IMMEDIATE")


@contextmanager
def refused_at_commit(match: str) -> Iterator[None]:
    """Like at_commit, but each write of the block passes and the deferred check at the end
    refuses them with `match`. Nothing of the block stays."""
    with transaction.atomic():
        _constraints("DEFERRED")
        yield
        with pytest.raises(IntegrityError, match=match), transaction.atomic():
            _constraints("IMMEDIATE")
        transaction.set_rollback(True)
