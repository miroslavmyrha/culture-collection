"""Reservations, request numbers, shipments and their confirmations under concurrency.

The thread races run real transactions (core.testing.race): the first call stops past its checks,
the second stands at the lab lock and then decides on what the first committed. Behind the lab
lock stand the rows of the request, its strains and the counter, so without it `waited_on` names
the next lock. Two approvals of requests for the same few vials: the second is blocked, never
given a vial twice. A vial another transaction holds is skipped, not waited for
(select_for_update(skip_locked=True)). The injected races put a competing write right before
the service's own, past every lock, so the partial unique index and the counter's unique
constraint alone decide, and the service turns their violation into a conflict.
"""

import threading
from collections.abc import Callable
from typing import Any

import pytest
from django.db import connection, transaction
from django.utils import timezone

from cultures.audit.context import audit_context
from cultures.audit.models import AuditEvent, Channel
from cultures.biosafety.policy import permit_today
from cultures.core.testing import Raced, acting_as, race, run_before
from cultures.distribution import services
from cultures.distribution.models import (
    DistributionRequest,
    RequestCounter,
    Shipment,
    ShipmentVial,
    VialReservation,
)
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.lineage.models import Vial
from cultures.users.models import User

from .support import (
    Regulated,
    Supply,
    accept_mtas,
    approve,
    new_request,
    reserved,
    shipment_input,
    submit,
)

pytestmark = pytest.mark.django_db

Call = Callable[[], object]


@pytest.fixture
def two_requests(
    curator: User, lab: Lab, requester: Any, supply: Supply
) -> list[DistributionRequest]:
    strain = supply(vials=3)
    with audit_context(channel=Channel.API, actor=curator, request_id="req-setup"):
        requests = [submit(curator, lab, requester, [(strain, 2)]) for _ in range(2)]
        for request in requests:
            accept_mtas(curator, request)
    return requests


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_two_approvals_of_the_same_vials_one_wins(
    curator: User, manager: User, two_requests: list[DistributionRequest]
) -> None:
    def approval(actor: User, request: DistributionRequest) -> Call:
        return acting_as(
            actor, lambda: services.request_approve(access=access_for(actor), request=request)
        )

    raced = race(
        approval(curator, two_requests[0]),
        approval(manager, two_requests[1]),
        pause=(services.decisions, "_chosen_vials"),
    )
    assert raced == Raced(("done", "request_blocked"), waited_on="labs_lab")
    assert VialReservation.objects.count() == 2
    assert Vial.objects.filter(status="reserved").count() == 2
    assert AuditEvent.objects.filter(event_type="request_approved").count() == 1


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_a_vial_held_elsewhere_is_skipped_not_waited_for(
    curator: User, lab: Lab, requester: Any, supply: Supply
) -> None:
    strain = supply(vials=3)
    with audit_context(channel=Channel.API, actor=curator, request_id="req-setup"):
        request = submit(curator, lab, requester, [(strain, 2)])
        accept_mtas(curator, request)
    held = Vial.objects.filter(batch__strain=strain).order_by("pk").first()
    assert held is not None
    locked, release = threading.Event(), threading.Event()

    def hold() -> None:
        try:
            with transaction.atomic():
                list(Vial.objects.select_for_update().filter(pk=held.pk))
                locked.set()
                release.wait(timeout=20)
        finally:
            connection.close()

    holder = threading.Thread(target=hold)
    holder.start()
    assert locked.wait(timeout=10)
    try:
        approve(curator, request)
    finally:
        release.set()
        holder.join(timeout=30)
    assert held.pk not in [v.pk for v in reserved(request)]
    assert len(reserved(request)) == 2


def test_the_open_reservation_index_decides_when_a_writer_skipped_the_locks(
    as_curator: Any, curator: User, lab: Lab, requester: Any, supply: Supply
) -> None:
    strain = supply(vials=3)
    request = submit(curator, lab, requester, [(strain, 1)])
    accept_mtas(curator, request)
    rival = submit(curator, lab, requester, [(strain, 1)])
    target = Vial.objects.filter(batch__strain=strain).order_by("pk").first()
    assert target is not None

    def competitor() -> None:
        VialReservation.objects.create(
            lab_id=lab.pk,
            line=rival.lines.get(),
            vial=target,
            reserved_at=timezone.now(),
            reserved_by=curator,
        )

    events = AuditEvent.objects.count()
    with (
        run_before(services.decisions, "save_arbitrated", competitor),
        pytest.raises(services.ReservedMeanwhile),
    ):
        approve(curator, request)
    request.refresh_from_db()
    assert request.status == "submitted"
    assert AuditEvent.objects.count() == events


def test_a_number_taken_at_the_same_moment_is_a_conflict(
    as_curator: Any, curator: User, lab: Lab, requester: Any, supply: Supply
) -> None:
    strain = supply()
    year = permit_today().year

    def competitor() -> None:
        RequestCounter.objects.create(lab=lab, year=year, last_number=0)

    with (
        run_before(services.requests, "save_arbitrated", competitor),
        pytest.raises(services.NumberTaken),
    ):
        services.request_submit(
            access=access_for(curator), lab=lab, data=new_request(requester, [(strain, 1)])
        )
    assert not DistributionRequest.objects.exists()


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_two_requests_entered_at_once_get_two_numbers(
    curator: User, manager: User, lab: Lab, make_requester: Any, supply: Supply
) -> None:
    """The second has another strain and another requester, so the lab is all they share."""
    strains = supply(), supply()
    requesters = make_requester(), make_requester()

    def entry(actor: User, i: int) -> Call:
        return acting_as(
            actor,
            lambda: services.request_submit(
                access=access_for(actor),
                lab=lab,
                data=new_request(requesters[i], [(strains[i], 1)]),
            ),
        )

    raced = race(entry(curator, 0), entry(manager, 1), pause=(services.requests, "_next_number"))
    assert raced == Raced(("done", "done"), waited_on="labs_lab")
    assert sorted(DistributionRequest.objects.values_list("number", flat=True)) == [1, 2]


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_two_shipments_of_one_request_one_ships(
    curator: User, manager: User, lab: Lab, requester: Any, supply: Supply
) -> None:
    """Both read an approved request; the lab lock makes the second wait, and it then finds
    the request shipped: one shipment, each vial distributed once."""
    strain = supply(vials=4)
    with audit_context(channel=Channel.API, actor=curator, request_id="req-setup"):
        request = submit(curator, lab, requester, [(strain, 2)])
        accept_mtas(curator, request)
        approve(curator, request)

    def shipping(actor: User) -> Call:
        return acting_as(
            actor,
            lambda: services.request_ship(
                access=access_for(actor), request=request, data=shipment_input()
            ),
        )

    raced = race(shipping(curator), shipping(manager), pause=(services.shipment, "_gates_today"))
    assert raced == Raced(("done", "request_state"), waited_on="labs_lab")
    assert Shipment.objects.count() == 1
    assert ShipmentVial.objects.count() == 2
    assert Vial.objects.filter(status="distributed").count() == 2
    assert AuditEvent.objects.filter(event_type="request_shipped").count() == 1


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_two_confirmations_of_one_preparation_one_ships(
    curator: User, manager: User, approver: User, regulated: Regulated
) -> None:
    """Two people, neither the approver nor the preparer, confirm the same prepared shipment at
    once: the lab lock makes the second wait, and it then finds the request shipped. One
    shipment, each vial distributed once, one event."""
    request = regulated(2, prepared_by=approver)
    preparation = request.preparations.get().public_id

    def confirmation(actor: User) -> Call:
        return acting_as(
            actor,
            lambda: services.request_confirm_shipment(
                access=access_for(actor), request=request, preparation=preparation
            ),
        )

    raced = race(
        confirmation(curator), confirmation(manager), pause=(services.two_person, "_gates_today")
    )
    assert raced == Raced(("done", "request_state"), waited_on="labs_lab")
    assert Shipment.objects.filter(request=request).count() == 1
    assert ShipmentVial.objects.filter(shipment__request=request).count() == 2
    assert Vial.objects.filter(status="distributed").count() == 2
    assert AuditEvent.objects.filter(event_type="request_shipped").count() == 1


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_a_cancellation_locks_only_its_own_reservations(
    curator: User, lab: Lab, requester: Any, supply: Supply
) -> None:
    """The reservations another request holds stay out of a cancellation's locks (#308): with
    them locked elsewhere, the cancellation still ends at once."""
    strain = supply(vials=4)
    with audit_context(channel=Channel.API, actor=curator, request_id="req-setup"):
        mine, rival = (submit(curator, lab, requester, [(strain, 2)]) for _ in range(2))
        for request in (mine, rival):
            accept_mtas(curator, request)
            approve(curator, request)
    locked, release = threading.Event(), threading.Event()

    def hold() -> None:
        try:
            with transaction.atomic():
                list(VialReservation.objects.select_for_update().filter(line__request=rival))
                locked.set()
                release.wait(timeout=5)
        finally:
            connection.close()

    holder = threading.Thread(target=hold)
    holder.start()
    assert locked.wait(timeout=10)
    try:
        with audit_context(channel=Channel.API, actor=curator, request_id="req-cancel"):
            services.request_cancel(access=access_for(curator), request=mine, reason="Withdrawn.")
        assert holder.is_alive()  # the rival's rows were never waited for
    finally:
        release.set()
        holder.join(timeout=30)
    assert reserved(mine) == []
    assert len(reserved(rival)) == 2
