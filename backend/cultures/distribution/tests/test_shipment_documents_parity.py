"""The documents a shipment needs are decided twice (ADR 0010, R-SHIP-07, #418): by needs() and
REGISTERED in documents.py, and by two triggers, distribution_shipmentdocument_guard (a document
is written only for a line that needs it) and distribution_shipment_documented (at commit,
nothing needed is missing). The cases come from the Python enums, and each asks both sides the
same question, so a change on one side that the other does not follow fails here, in either
direction."""

import hashlib
from collections.abc import Iterable, Sequence
from functools import partial
from itertools import combinations
from typing import Any
from unittest import mock

import pytest
from django.db import connection, transaction

from cultures.biosafety.models import RestrictionKind
from cultures.biosafety.policy import permit_today
from cultures.deposits import services as deposits
from cultures.deposits.models import AbsScope, Deposit
from cultures.deposits.tests.support import terms
from cultures.distribution import documents, policy
from cultures.distribution.models import (
    PER_LINE,
    DistributionRequest,
    RequestLine,
    Shipment,
    ShipmentDocument,
    ShipmentDocumentKind,
)
from cultures.distribution.services.shipment import _write_documents
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.strains.models import Strain
from cultures.strains.tests.conftest import end_restriction
from cultures.users.models import User

from .support import Supply, accept_mtas, approve, as_actor, ship, submit
from .test_documents import in_scope
from .test_shipment_guard_parity import one_step_shipment, refused_by_the_table, restrict

pytestmark = pytest.mark.django_db

K = ShipmentDocumentKind
Needed = tuple[ShipmentDocumentKind, RequestLine | None]

NOT_NEEDED = "is written only for a line that needs one"
MISSING = "a shipment leaves with every document it needs"

# Every set of active restrictions a strain may hold, from none to one of each kind.
ACTIVE = [
    kinds for n in range(len(RestrictionKind) + 1) for kinds in combinations(RestrictionKind, n)
]


def terms_of(scope: AbsScope) -> dict[str, Any]:
    return in_scope() if scope == AbsScope.IN_SCOPE else {"abs_scope": scope}


def approved(
    curator: User, manager: User, lab: Lab, requester: Any, lines: Sequence[Strain]
) -> DistributionRequest:
    """Approved while unrestricted. The gate on the terms is another rule (R-DIST-13, an unknown
    scope blocks) and is held open, so every scope reaches the documents."""
    request = submit(curator, lab, requester, [(strain, 1) for strain in lines])
    accept_mtas(curator, request)
    with mock.patch.object(policy._LineCheck, "terms", lambda self: None):
        return approve(manager, request, "Approved for the parity test.")


def write(shipment: Shipment, wanted: Iterable[Needed]) -> None:
    for kind, line in wanted:
        text = f"{kind.label}\n"
        ShipmentDocument.objects.create(
            lab_id=shipment.lab_id,
            shipment=shipment,
            kind=kind,
            line=line,
            text=text,
            text_sha256=hashlib.sha256(text.encode()).hexdigest(),
        )


def check_at_commit() -> None:
    """The deferred check, run now as a commit runs it."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS distribution_shipment_documented IMMEDIATE")


def needed_by_python(request: DistributionRequest, shipment: Shipment) -> list[Needed]:
    return documents.needs(documents.gather(request, shipment, permit_today()))


def disagreements(request: DistributionRequest, shipment: Shipment, shipper: User) -> list[str]:
    """Where the tables answer otherwise than needs() for this shipment, as it stands now."""
    needed = needed_by_python(request, shipment)
    found = []
    # The guard takes a document of a line exactly when needs() asks for it.
    for line in request.lines.order_by("pk"):
        for kind in sorted(PER_LINE):
            refused = refused_by_the_table(NOT_NEEDED, partial(write, shipment, [(kind, line)]))
            if refused == ((kind, line) in needed):
                found.append(f"{kind}: Python needs it={refused}, the guard refuses it={refused}")

    # The commit takes what the service writes.
    def service_writes() -> None:
        _write_documents(request, shipment, permit_today())
        check_at_commit()

    with as_actor(shipper):
        if refused_by_the_table((NOT_NEEDED, MISSING), service_writes):
            found.append("the table refuses the documents the service writes")

    # And nothing less: each document left out alone is missed.
    def all_but(left_out: Needed) -> None:
        write(shipment, [one for one in needed if one != left_out])
        check_at_commit()

    for one in needed:
        if not refused_by_the_table((NOT_NEEDED, MISSING), partial(all_but, one)):
            found.append(f"the commit takes a shipment without its {one[0]}")
    return found


@pytest.mark.rule("R-SHIP-07")
@pytest.mark.parametrize("scope", AbsScope)
def test_the_table_asks_for_a_document_exactly_when_python_does(
    *,
    scope: AbsScope,
    curator: User,
    manager: User,
    lab: Lab,
    requester: Any,
    supply: Supply,
) -> None:
    strain = supply(**terms_of(scope))
    request = approved(curator, manager, lab, requester, [strain])
    found: dict[str, list[str]] = {}
    with transaction.atomic():
        # Written before any restriction: the shipment guard wants a preparation of a regulated
        # strain (R-SHIP-01), and both sides read the restrictions only after this row.
        shipment = one_step_shipment(request, manager)
        for kinds in ACTIVE:
            with transaction.atomic():
                for kind in kinds:
                    restrict(strain, kind)
                found[f"active: {', '.join(kinds) or 'none'}"] = disagreements(
                    request, shipment, manager
                )
                transaction.set_rollback(True)
        for kind in RestrictionKind:
            with transaction.atomic():
                end_restriction(restrict(strain, kind), proposer=curator, confirmer=manager)
                found[f"ended: {kind}"] = disagreements(request, shipment, manager)
                transaction.set_rollback(True)
        transaction.set_rollback(True)
    assert len(found) == 2 ** len(RestrictionKind) + len(RestrictionKind)
    assert {case: wrong for case, wrong in found.items() if wrong} == {}


@pytest.mark.rule("R-SHIP-07")
def test_each_line_needs_its_own_documents_on_both_sides(
    *, curator: User, manager: User, lab: Lab, requester: Any, supply: Supply
) -> None:
    """Two lines that need everything and one that needs nothing, beside another shipment with
    its note: no document stands in for another line's or another shipment's."""
    with transaction.atomic():
        ship(manager, approved(curator, manager, lab, requester, [supply()]))
        strains = [supply(**in_scope()), supply(**in_scope()), supply()]
        request = approved(curator, manager, lab, requester, strains)
        shipment = one_step_shipment(request, manager)
        for strain in strains[:2]:
            for kind in documents.REGISTERED:
                restrict(strain, kind)
        first, second, _ = request.lines.order_by("pk")
        assert needed_by_python(request, shipment) == [
            (K.DELIVERY_NOTE, None),
            (K.ABS_SHEET, first),
            (K.REGISTER_ENTRY, first),
            (K.ABS_SHEET, second),
            (K.REGISTER_ENTRY, second),
        ]
        found = disagreements(request, shipment, manager)
        transaction.set_rollback(True)
    assert found == []


@pytest.mark.rule("R-SHIP-07")
@pytest.mark.parametrize(
    ("pinned", "replaced_by"),
    [
        (AbsScope.IN_SCOPE, AbsScope.NOT_IN_SCOPE),
        (AbsScope.NOT_IN_SCOPE, AbsScope.IN_SCOPE),
    ],
)
def test_both_sides_read_the_terms_the_line_was_pinned_to(
    *,
    pinned: AbsScope,
    replaced_by: AbsScope,
    curator: User,
    manager: User,
    lab: Lab,
    requester: Any,
    supply: Supply,
) -> None:
    strain = supply(**terms_of(pinned))
    request = approved(curator, manager, lab, requester, [strain])
    with as_actor(curator):
        deposits.deposit_terms_replace(
            access=access_for(curator),
            deposit=Deposit.objects.get(strain=strain),
            terms=terms(**terms_of(replaced_by)),
            reason="The depositor corrected the scope (invented example).",
        )
    with transaction.atomic():
        shipment = one_step_shipment(request, manager)
        sheets = [kind for kind, _ in needed_by_python(request, shipment) if kind == K.ABS_SHEET]
        found = disagreements(request, shipment, manager)
        transaction.set_rollback(True)
    assert (sheets, found) == ([K.ABS_SHEET] if pinned == AbsScope.IN_SCOPE else [], [])
