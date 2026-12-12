"""What waits on Home (#69), per role: each kind appears for exactly the people who may handle it,
in their labs, and disappears once handled. Everything is made through the services."""

from datetime import timedelta

import pytest
import time_machine
from django.utils import timezone

from cultures.biosafety import services as biosafety
from cultures.biosafety.models import (
    AuthorisationKind,
    GmoAuthorisation,
    GmoOrganism,
    GmoPermitRenewal,
    LabGmo,
    RatNotice,
    RestrictionKind,
)
from cultures.biosafety.policy import permit_today
from cultures.core.testing import logged_in
from cultures.deposits import services as deposits
from cultures.deposits.models import Condition
from cultures.deposits.tests.support import DUAL_USE, MakeDeposit, facts
from cultures.distribution import services as distribution
from cultures.distribution.models import DistributionRequest, PermitKind, Requester
from cultures.distribution.tests.support import (
    Regulated,
    Supply,
    accept_mtas,
    add_permit,
    approve,
    as_actor,
    confirm,
    ship,
    submit,
    withdraw,
)
from cultures.labs.access import access_for
from cultures.labs.models import Lab, Membership, Workplace
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import make_user, member_of
from cultures.lineage import services as lineage
from cultures.lineage.models import Batch, CheckKind, CheckResult, Vial, VialStatus
from cultures.lineage.tests.support import destroy, mark_to_destroy, record, vials_of
from cultures.overview import selectors
from cultures.strains.models import Strain
from cultures.strains.services import RestrictionInput
from cultures.strains.tests.conftest import cover, make_permit
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .support import OVERVIEW_URL, overview, subjects, waiting

pytestmark = pytest.mark.django_db


def batch_of(strain: Strain) -> Batch:
    return Batch.objects.get(strain=strain)


# Deposits: curators and managers check them.


def test_a_received_deposit_waits_for_curators_and_managers_until_it_is_accepted(
    make_deposit: MakeDeposit, team: dict[Role, User], exempli: Taxon, curator: User
) -> None:
    deposit = make_deposit(
        name_as_received="Testella exempli W1",
        condition=Condition.DAMAGED,
        condition_note="Cracked.",
    )
    for role, user in team.items():
        expected = ["Testella exempli W1"] if role in (Role.CURATOR, Role.MANAGER) else []
        assert subjects(user, "deposit_received") == expected, role
    [item] = waiting(curator)["deposit_received"]
    assert item["target"] == "deposit"
    assert item["target_id"] == str(deposit.public_id)
    assert item["reason"] == "Received, not checked yet. Arrived: container or packaging damaged"
    assert item["since"] == "2026-10-01"

    with as_actor(curator):
        deposit = deposits.deposit_start_check(access=access_for(curator), deposit=deposit)
    assert subjects(curator, "deposit_received") == []
    assert subjects(curator, "deposit_checking") == ["Testella exempli W1"]

    with as_actor(curator):
        deposits.deposit_accept(access=access_for(curator), deposit=deposit, facts=facts(exempli))
    assert "deposit_checking" not in waiting(curator)


# Batches: technicians record checks, curators release and hold.


def test_a_batch_without_its_checks_waits_for_the_bench_then_for_a_release(
    supply: Supply, team: dict[Role, User], curator: User, technician: User
) -> None:
    batch = batch_of(supply(release=False))
    for role, user in team.items():
        expected = [] if role == Role.VIEWER else [f"{batch.strain.accession_number} batch 1"]
        assert subjects(user, "batch_checks_missing") == expected, role
    [item] = waiting(technician)["batch_checks_missing"]
    assert item["reason"] == "No passed identity, purity or viability check yet"
    assert item["target"] == "strain"
    assert item["target_id"] == str(batch.strain.public_id)

    with as_actor(technician):
        record(technician, batch, CheckKind.IDENTITY)
    [item] = waiting(technician)["batch_checks_missing"]
    assert item["reason"] == "No passed purity or viability check yet"

    with as_actor(technician):
        record(technician, batch, CheckKind.PURITY)
        record(technician, batch, CheckKind.VIABILITY, result=CheckResult.REDUCED)
    # Reduced counts as passed (lineage.models.PASSING): the batch waits for a curator now.
    assert waiting(technician) == {}
    for role, user in team.items():
        expected = (
            [f"{batch.strain.accession_number} batch 1"]
            if role in (Role.CURATOR, Role.MANAGER)
            else []
        )
        assert subjects(user, "batch_to_release") == expected, role

    with as_actor(curator):
        lineage.batch_release(access=access_for(curator), batch=batch, reason="All passed.")
    assert waiting(curator).get("batch_to_release") is None


def test_a_held_batch_waits_for_curators_with_its_reason(
    supply: Supply, team: dict[Role, User], curator: User
) -> None:
    batch = batch_of(supply())
    with as_actor(curator):
        lineage.batch_hold(
            access=access_for(curator), batch=batch, reason="Mould on the\nplates of purity."
        )
    for role, user in team.items():
        expected = (
            [f"{batch.strain.accession_number} batch 1"]
            if role in (Role.CURATOR, Role.MANAGER)
            else []
        )
        assert subjects(user, "batch_on_hold") == expected, role
    assert waiting(curator)["batch_on_hold"][0]["reason"] == "Mould on the plates of purity."

    with as_actor(curator):
        lineage.batch_release(access=access_for(curator), batch=batch, reason="Plates read again.")
    assert "batch_on_hold" not in waiting(curator)


# Requests: curators decide and ship; a regulated line is a manager's; two people ship it.


def test_a_request_waits_for_a_decision_then_for_its_shipment(
    supply: Supply, lab: Lab, requester: Requester, team: dict[Role, User], curator: User
) -> None:
    request = submit(curator, lab, requester, [(supply(), 1)])
    label = f"Request {request.label}, Example Institute of Microbiology"
    for role, user in team.items():
        expected = [label] if role in (Role.CURATOR, Role.MANAGER) else []
        assert subjects(user, "request_to_decide") == expected, role
    [item] = waiting(curator)["request_to_decide"]
    assert (item["needs_manager"], item["reason"]) == (False, "Entered: approve it or reject it")
    assert (item["target"], item["target_id"]) == ("request", str(request.public_id))

    accept_mtas(curator, request)
    approve(curator, request)
    assert "request_to_decide" not in waiting(curator)
    [item] = waiting(curator)["request_to_ship"]
    assert item["reason"] == "Approved: ship the reserved vials"

    ship(curator, DistributionRequest.objects.get(pk=request.pk))
    assert waiting(curator) == {}


def test_a_request_for_a_regulated_strain_is_flagged_for_a_manager(
    *, supply: Supply, lab: Lab, requester: Requester, mockia: Taxon, curator: User, manager: User
) -> None:
    strain = supply(mockia, restrictions=[DUAL_USE])
    plain = submit(curator, lab, requester, [(supply(), 1)])
    flagged = submit(curator, lab, requester, [(strain, 1)])
    for user in (curator, manager):
        items = {i["target_id"]: i for i in waiting(user)["request_to_decide"]}
        assert items[str(flagged.public_id)]["needs_manager"] is True
        assert (
            items[str(flagged.public_id)]["reason"] == "A regulated strain: a manager approves it"
        )
        assert items[str(plain.public_id)]["needs_manager"] is False


def test_a_prepared_shipment_waits_only_for_a_person_who_may_confirm_it(
    regulated: Regulated, team: dict[Role, User], approver: User, curator: User, manager: User
) -> None:
    """Never for the one who approved it (`approver`), nor for the one who prepared it
    (`curator`): the service refuses both (ADR 0009). A technician may not ship at all."""
    request = regulated(prepared_by=curator)
    label = f"Request {request.label}, Example Institute of Microbiology"
    assert subjects(manager, "shipment_to_confirm") == [label]
    for user in (approver, curator, team[Role.TECHNICIAN], team[Role.VIEWER]):
        assert subjects(user, "shipment_to_confirm") == [], user.username
    [item] = waiting(manager)["shipment_to_confirm"]
    assert item["reason"] == "Prepared: a second person confirms the shipment"

    withdraw(curator, request)
    assert subjects(manager, "shipment_to_confirm") == []
    shippable = {i["target_id"]: i["reason"] for i in waiting(curator)["request_to_ship"]}
    assert (
        shippable[str(request.public_id)]
        == "Approved: prepare the shipment, a second person confirms it"
    )


def test_a_confirmed_shipment_waits_for_nobody(
    regulated: Regulated, team: dict[Role, User], approver: User, curator: User, manager: User
) -> None:
    request = regulated(prepared_by=curator)
    confirm(manager, request)
    for user in (*team.values(), approver):
        assert waiting(user) == {}, user.username


def test_the_approver_who_did_not_prepare_still_may_not_confirm(
    regulated: Regulated, approver: User, curator: User, manager: User
) -> None:
    request = regulated(prepared_by=manager)
    assert subjects(approver, "shipment_to_confirm") == []
    assert subjects(manager, "shipment_to_confirm") == []
    assert subjects(curator, "shipment_to_confirm") == [
        f"Request {request.label}, Example Institute of Microbiology"
    ]


# Permits: managers renew them.


@pytest.mark.parametrize(("days", "shown"), [(-1, False), (0, True), (30, True), (31, False)])
def test_a_recipient_permit_waits_for_managers_within_thirty_days_of_its_expiry(
    days: int, shown: bool, requester: Requester, team: dict[Role, User], curator: User
) -> None:
    today = permit_today()
    add_permit(
        curator,
        requester,
        PermitKind.SUJB_RAT_NOTICE,
        valid_from=today - timedelta(days=60),
        expires_on=today + timedelta(days=days),
    )
    for role, user in team.items():
        found = waiting(user).get("recipient_permit_expiring", [])
        assert len(found) == (1 if shown and role == Role.MANAGER else 0), role
    if shown:
        [item] = waiting(team[Role.MANAGER])["recipient_permit_expiring"]
        assert item["due"] == (today + timedelta(days=days)).isoformat()
        assert (
            item["subject"]
            == "DEV/sujb_rat_notice/1 (invented example), Example Institute of Microbiology"
        )
        assert item["target"] == "requesters"


def test_an_ended_recipient_permit_does_not_wait(
    requester: Requester, curator: User, manager: User
) -> None:
    today = permit_today()
    permit = add_permit(
        curator,
        requester,
        PermitKind.SUJB_RAT_NOTICE,
        valid_from=today - timedelta(days=60),
        expires_on=today + timedelta(days=5),
    )
    with as_actor(curator):
        distribution.permit_end(
            access=access_for(curator), permit=permit, ended_on=today, reason="Replaced."
        )
    assert "recipient_permit_expiring" not in waiting(manager)


@pytest.mark.parametrize(("days", "shown"), [(-1, False), (0, True), (30, True), (31, False)])
@pytest.mark.rule("R-PERMIT-07")
def test_a_lab_permit_waits_for_managers_within_thirty_days_of_its_expiry(
    days: int, shown: bool, lab: Lab, team: dict[Role, User]
) -> None:
    make_permit(
        lab,
        AuthorisationKind.CZ_VRAT,
        permit_reference="DEV/VRAT/7",
        expires_on=permit_today() + timedelta(days=days),
    )
    for role, user in team.items():
        found = subjects(user, "lab_permit_expiring")
        assert found == (["SÚJB DEV/VRAT/7"] if shown and role == Role.MANAGER else []), role
    if shown:
        [item] = waiting(team[Role.MANAGER])["lab_permit_expiring"]
        assert (item["target"], item["target_id"]) == ("permits", None)


def test_an_ended_lab_permit_does_not_wait(lab: Lab, manager: User) -> None:
    today = permit_today()
    make_permit(
        lab,
        AuthorisationKind.CZ_VRAT,
        expires_on=today + timedelta(days=3),
        ended_on=today,
        end_reason="Revoked.",
    )
    assert waiting(manager) == {}


# Vials marked to destroy: curators decide on them.


def test_vials_marked_to_destroy_wait_for_curators_one_line_per_batch(
    supply: Supply, team: dict[Role, User], curator: User
) -> None:
    batch = batch_of(supply(vials=4))
    first, second, *_ = vials_of(batch)
    with as_actor(curator):
        for vial in (first, second):
            lineage.vial_transition(
                access=access_for(curator),
                vial=vial,
                status=VialStatus.TO_DESTROY,
                reason="Cracked tube.",
            )
    for role, user in team.items():
        expected = (
            [f"{batch.strain.accession_number} batch 1"]
            if role in (Role.CURATOR, Role.MANAGER)
            else []
        )
        assert subjects(user, "vials_to_destroy") == expected, role
    [item] = waiting(curator)["vials_to_destroy"]
    assert item["reason"] == "2 vials marked to destroy"
    assert (item["target"], item["target_id"]) == ("strain", str(batch.strain.public_id))

    destroy(curator, [first, second])  # a strain without restrictions: destroyed at once
    assert "vials_to_destroy" not in waiting(curator)


def test_a_destruction_that_waits_for_its_confirmation_waits_for_managers_instead(
    supply: Supply, mockia: Taxon, team: dict[Role, User], curator: User, manager: User
) -> None:
    """#160: the recorded vial leaves the vials to destroy; the record waits for the managers,
    and is gone from Home once confirmed."""
    strain = supply(mockia, restrictions=[RAT], release=False, vials=3)
    batch = batch_of(strain)
    first, second, third = vials_of(batch)
    mark_to_destroy(curator, [first, second, third])
    record = destroy(curator, [first, second])
    [item] = waiting(curator)["vials_to_destroy"]
    assert item["reason"] == "1 vial marked to destroy"  # the third, in no record
    for role, user in team.items():
        expected = (
            [f"{strain.accession_number} destruction {record.label}"]
            if role == Role.MANAGER
            else []
        )
        assert subjects(user, "destruction_to_confirm") == expected, role
    [waits] = waiting(manager)["destruction_to_confirm"]
    assert waits["reason"] == "2 vials: a manager other than the recorder confirms"
    assert (waits["target"], waits["target_id"]) == ("strain", str(strain.public_id))
    with as_actor(manager):
        lineage.destruction_confirm(access=access_for(manager), record=record)
    assert "destruction_to_confirm" not in waiting(manager)


# Losses of VRAT and RAT vials: managers record that the police were told (#159).

RAT = RestrictionInput(RestrictionKind.CZ_RAT, "annex-2 I.II 1")


def lose(vial: Vial, actor: User, status: VialStatus = VialStatus.LOST) -> Vial:
    with as_actor(actor):
        return lineage.vial_transition(
            access=access_for(actor), vial=vial, status=status, reason="Not in its box."
        )


def test_a_lost_rat_vial_waits_for_managers_until_the_report_is_recorded(
    supply: Supply, mockia: Taxon, team: dict[Role, User], curator: User, manager: User
) -> None:
    strain = supply(mockia, restrictions=[RAT], vials=3, release=False)
    first, second, _ = vials_of(batch_of(strain))
    lose(second, curator)
    lose(first, curator)
    plain = supply(release=False)  # no restriction: its loss owes no report
    lose(vials_of(batch_of(plain))[0], curator)
    number = strain.accession_number
    for role, user in team.items():
        expected = [f"{number} / 1 / 2", f"{number} / 1 / 1"] if role == Role.MANAGER else []
        assert subjects(user, "loss_to_report") == expected, role
    oldest = waiting(manager)["loss_to_report"][0]
    assert (oldest["target"], oldest["target_id"]) == ("strain", str(strain.public_id))
    assert oldest["vial"] == str(second.public_id)
    assert "act 281/2002 Sb., § 5(5)" in oldest["reason"]
    # The group is the first on Home: the act asks the report without undue delay.
    assert overview(manager)["waiting"][0]["kind"] == "loss_to_report"

    fresh = Vial.objects.get(pk=second.pk)
    assert fresh.status_changed_at is not None
    with as_actor(manager):
        lineage.vial_loss_report(
            access=access_for(manager),
            vial=fresh,
            lost_at=fresh.status_changed_at,
            reported_on=permit_today(),
            reference="KRPB-1234-1/TČ-2026-060000",
            reason="Reported at the police station.",
        )
    assert subjects(manager, "loss_to_report") == [f"{number} / 1 / 1"]
    # Found before anyone reported it: nothing to report, the item goes.
    lose(first, curator, VialStatus.AVAILABLE)
    assert "loss_to_report" not in waiting(manager)
    # Lost again after a report: a new loss, a new item.
    lose(second, curator, VialStatus.AVAILABLE)
    lose(second, curator)
    assert subjects(manager, "loss_to_report") == [f"{number} / 1 / 2"]


# Scope: memberships decide, never anything else.


def test_items_of_another_lab_never_show(
    make_deposit: MakeDeposit, other_lab: Lab, outsider: User, curator: User
) -> None:
    make_deposit(name_as_received="Testella exempli W2")
    assert waiting(outsider) == {}
    elsewhere = member_of(other_lab, Role.CURATOR, "elsewhere")
    assert waiting(elsewhere) == {}
    assert subjects(curator, "deposit_received") == ["Testella exempli W2"]


def test_a_person_in_two_labs_sees_each_lab_by_its_own_role(
    *,
    make_deposit: MakeDeposit,
    supply: Supply,
    requester: Requester,
    lab: Lab,
    other_lab: Lab,
    curator: User,
) -> None:
    """Manager in one lab, viewer in the other: nothing of every kind in the other lab shows,
    though the person may act on each kind in their own lab."""
    person = member_of(other_lab, Role.MANAGER, "two-labs")
    Membership.objects.create(user=person, lab=lab, role=Role.VIEWER)
    today = permit_today()
    make_deposit(name_as_received="Testella exempli W3")
    pending = batch_of(supply(release=False))
    submit(curator, lab, requester, [(supply(), 1)])
    with as_actor(curator):
        vial = vials_of(pending)[0]
        lineage.vial_transition(
            access=access_for(curator),
            vial=vial,
            status=VialStatus.TO_DESTROY,
            reason="Cracked tube.",
        )
    soon = today + timedelta(days=5)
    add_permit(
        curator,
        requester,
        PermitKind.SUJB_RAT_NOTICE,
        valid_from=today - timedelta(days=9),
        expires_on=soon,
    )
    make_permit(lab, AuthorisationKind.CZ_VRAT, expires_on=soon)
    assert set(waiting(team_manager(lab))) >= {
        "deposit_received",
        "batch_checks_missing",
        "request_to_decide",
        "vials_to_destroy",
        "recipient_permit_expiring",
        "lab_permit_expiring",
    }
    data = overview(person)
    assert data["waiting"] == []
    assert [(entry["code"], entry["role"]) for entry in data["labs"]] == [
        ("BAC", "manager"),
        ("MYC", "viewer"),
    ]


def test_a_curator_who_manages_another_lab_renews_no_permit_of_this_one(
    requester: Requester, lab: Lab, other_lab: Lab, curator: User
) -> None:
    """Permits wait for the lab's managers: a curator here sees none, whatever else they are."""
    person = member_of(other_lab, Role.MANAGER, "two-labs")
    Membership.objects.create(user=person, lab=lab, role=Role.CURATOR)
    soon = permit_today() + timedelta(days=5)
    add_permit(
        curator,
        requester,
        PermitKind.SUJB_RAT_NOTICE,
        valid_from=soon - timedelta(days=30),
        expires_on=soon,
    )
    make_permit(lab, AuthorisationKind.CZ_VRAT, expires_on=soon)
    found = waiting(person)
    assert "recipient_permit_expiring" not in found
    assert "lab_permit_expiring" not in found


def team_manager(lab: Lab) -> User:
    """A manager of the lab, to show that each kind is there to be seen."""
    return member_of(lab, Role.MANAGER, "lab-manager")


def test_a_person_in_no_lab_sees_nothing() -> None:
    data = overview(make_user("lonely"))
    assert data == {"waiting": [], "labs": []}


def test_an_inactive_person_gets_401_and_their_access_reads_nothing(
    make_deposit: MakeDeposit, curator: User
) -> None:
    make_deposit()
    curator.is_active = False
    curator.save(update_fields=["is_active"])
    client = logged_in(curator)
    assert client.get(OVERVIEW_URL).status_code == 401
    access = access_for(curator)
    assert (selectors.waiting(access=access), selectors.my_labs(access=access)) == ([], [])


def test_each_kind_keeps_twenty_items_and_says_how_many_wait(
    make_deposit: MakeDeposit, curator: User
) -> None:
    for i in range(selectors.WAITING_LIMIT + 1):
        make_deposit(name_as_received=f"Testella exempli N{i:02}")
    [group] = overview(curator)["waiting"]
    assert (group["kind"], group["total"], len(group["items"])) == ("deposit_received", 21, 20)
    # Oldest first, then in the order received: the 21st waits on the next page of the list.
    assert group["items"][0]["subject"] == "Testella exempli N00"
    assert group["items"][-1]["subject"] == "Testella exempli N19"


# #170: what a lab permit covers, and the material held after it ended.

PEST = RestrictionInput(RestrictionKind.QUARANTINE_PEST, "B.2.2")


@pytest.mark.rule("R-PERMIT-08")
def test_a_permit_without_its_agents_waits_for_managers_until_they_are_recorded(
    lab: Lab, team: dict[Role, User], manager: User
) -> None:
    """It covers none: staff record what it covers from the paper permit."""
    permit = make_permit(lab, AuthorisationKind.CZ_VRAT, covers=[], permit_reference="DEV/VRAT/8")
    make_permit(
        lab,
        AuthorisationKind.CZ_VRAT,
        covers=[],
        permit_reference="DEV/VRAT/9",
        ended_on=permit_today(),
        end_reason="Revoked.",
    )
    for role, user in team.items():
        expected = ["SÚJB DEV/VRAT/8"] if role == Role.MANAGER else []
        assert subjects(user, "lab_permit_agents_missing") == expected, role
    [item] = waiting(manager)["lab_permit_agents_missing"]
    assert item["reason"] == (
        "Permit to handle highly risky agents (VRAT): staff record the agents and quantities it"
        " covers; until then it covers none"
    )
    assert (item["target"], item["target_id"]) == ("permits", None)
    cover(permit, ["annex-1 I.II 2"])
    assert "lab_permit_agents_missing" not in waiting(manager)


@pytest.mark.rule("R-PERMIT-07", "R-PERMIT-10")
def test_an_expiring_permit_says_how_many_vials_of_its_agents_the_lab_holds(
    supply: Supply, mockia: Taxon, lab: Lab, manager: User
) -> None:
    make_permit(
        lab,
        AuthorisationKind.QUARANTINE_PEST,
        covers=["B.2.2"],
        expires_on=permit_today() + timedelta(days=5),
    )
    supply(mockia, restrictions=[PEST], vials=3, release=False)
    supply(release=False)  # no restriction: not of the permit's agents
    [item] = waiting(manager)["lab_permit_expiring"]
    assert item["reason"] == (
        "Permit to hold quarantine pests: staff record the renewal; it covers 3 vials the lab holds"
    )


@pytest.mark.rule("R-PERMIT-10")
def test_vials_held_after_their_permit_ended_wait_for_managers_until_they_are_gone(
    *, supply: Supply, mockia: Taxon, lab: Lab, team: dict[Role, User], manager: User, curator: User
) -> None:
    """Act 281/2002 Sb., § 13 k): handed over to another holder or destroyed without undue
    delay. A new permit that covers the agent takes them over."""
    permit = make_permit(lab, AuthorisationKind.QUARANTINE_PEST, covers=["B.2.2"])
    strain = supply(mockia, restrictions=[PEST], vials=3, release=False)
    supply(release=False)
    assert "vials_under_ended_permit" not in waiting(manager)
    today = permit_today()
    with as_actor(manager):
        biosafety.authorisation_end(authorisation=permit, ended_on=today, reason="Surrendered.")
    for role, user in team.items():
        expected = [strain.accession_number] if role == Role.MANAGER else []
        assert subjects(user, "vials_under_ended_permit") == expected, role
    [item] = waiting(manager)["vials_under_ended_permit"]
    assert item["reason"] == (
        "3 vials held after the permit ended: hand them over to another holder or destroy them"
        " without undue delay (act 281/2002 Sb., § 13 k))"
    )
    assert (item["target"], item["target_id"], item["since"]) == (
        "strain",
        str(strain.public_id),
        today.isoformat(),
    )
    # Marked to destroy, a vial waits as one to destroy, not as one held.
    first, *_ = vials_of(batch_of(strain))
    with as_actor(curator):
        lineage.vial_transition(
            access=access_for(curator), vial=first, status=VialStatus.TO_DESTROY, reason="Ended."
        )
    [item] = waiting(manager)["vials_under_ended_permit"]
    assert item["reason"].startswith("2 vials held after the permit ended")
    make_permit(lab, AuthorisationKind.QUARANTINE_PEST, covers=["B.2.2"], permit_reference="new")
    assert "vials_under_ended_permit" not in waiting(manager)


# #181: RAT held without a notice to SÚJB, and diagnostic cultures at the end of their 30 days.


@pytest.mark.rule("R-RAT-01")
def test_a_rat_held_without_a_notice_in_force_waits_for_managers(
    *, supply: Supply, mockia: Taxon, lab: Lab, team: dict[Role, User], manager: User
) -> None:
    strain = supply(mockia, restrictions=[RAT], vials=2, release=False)
    assert "rat_without_notice" not in waiting(manager)
    with as_actor(manager):
        for notice in RatNotice.objects.filter(lab=lab):
            biosafety.rat_notice_end(notice=notice, ended_on=permit_today(), reason="Wrong.")
    for role, user in team.items():
        expected = [strain.accession_number] if role == Role.MANAGER else []
        assert subjects(user, "rat_without_notice") == expected, role
    [item] = waiting(manager)["rat_without_notice"]
    assert item["reason"] == (
        "2 vials of a RAT no notice to SÚJB covers: staff record the notice; until then nothing"
        " new is done with it (act 281/2002 Sb., § 17a(1))"
    )
    assert (item["target"], item["target_id"]) == ("strain", str(strain.public_id))


@pytest.mark.rule("R-RAT-03")
def test_a_diagnostic_culture_waits_for_managers_14_days_before_its_30_days_end(
    *, supply: Supply, mockia: Taxon, lab: Lab, manager: User
) -> None:
    with as_actor(manager):
        for notice in RatNotice.objects.filter(lab=lab):
            biosafety.rat_notice_end(notice=notice, ended_on=permit_today(), reason="Wrong.")
        biosafety.diagnostic_designation_create(
            lab=lab,
            workplace=Workplace.objects.get(lab=lab),
            basis="Reference laboratory (invented example)",
            valid_from=permit_today() - timedelta(days=30),
        )
    diagnostic = RestrictionInput(RestrictionKind.CZ_RAT, "annex-2 I.II 1", diagnostic_culture=True)
    # Received 15 days ago: its last day without a notice, day 29, is 14 days ahead, so not yet.
    received = permit_today() - timedelta(days=15)
    strain = supply(mockia, restrictions=[diagnostic], vials=1, release=False, received_on=received)
    assert "diagnostic_culture_due" not in waiting(manager)
    assert "rat_without_notice" not in waiting(manager)
    with time_machine.travel(timezone.now() + timedelta(days=1), tick=False):
        [item] = waiting(manager)["diagnostic_culture_due"]
    last = (received + timedelta(days=29)).isoformat()
    assert item["reason"] == (
        "1 vial of a culture from a diagnostic sample: its time without a notice runs out on"
        f" {last}; destroy it, ship it or notify SÚJB (act 281/2002 Sb., § 17a(4) b))"
    )
    assert item["subject"] == strain.accession_number
    with time_machine.travel(timezone.now() + timedelta(days=16), tick=False):
        [item] = waiting(manager)["diagnostic_culture_due"]
    assert f"ran out on {last}" in item["reason"]


# #182: a GMO held without an authorisation for its contained use, and a GMO permit near its last
# day.
GMO = RestrictionInput(RestrictionKind.GMO, "E. coli K-12 pUC19 (test GMO)", gmo_category=1)


@pytest.mark.rule("R-GMO-07")
def test_a_gmo_held_without_an_authorisation_in_force_waits_for_managers(
    *, supply: Supply, mockia: Taxon, lab: Lab, team: dict[Role, User], manager: User
) -> None:
    strain = supply(mockia, restrictions=[GMO], vials=2, release=False)
    assert "gmo_without_authorisation" not in waiting(manager)
    with as_actor(manager):
        for made in GmoAuthorisation.objects.filter(lab=lab):
            biosafety.gmo_authorisation_end(
                authorisation=made, ended_on=permit_today(), reason="Wrong."
            )
    for role, user in team.items():
        expected = [strain.accession_number] if role == Role.MANAGER else []
        assert subjects(user, "gmo_without_authorisation") == expected, role
    [item] = waiting(manager)["gmo_without_authorisation"]
    assert item["reason"] == (
        "2 vials of a GMO no authorisation for its contained use covers: staff record it; until"
        " then nothing new is done with it (act 78/2004 Sb., § 4(2))"
    )
    assert (item["target"], item["target_id"]) == ("strain", str(strain.public_id))


@pytest.mark.rule("R-GMO-04")
def test_a_gmo_permit_waits_for_managers_90_days_before_its_last_day(
    *, lab: Lab, manager: User
) -> None:
    """Decision of 2026-12-02: 90 days, so the renewal is asked at least 60 days before."""
    today = permit_today()
    permit = GmoAuthorisation.objects.create(
        lab=lab,
        workplace=Workplace.objects.get(lab=lab),
        kind="permit",
        category=3,
        reference="MŽP/expiring",
        filed_on=today - timedelta(days=400),
        effective_on=today - timedelta(days=300),
        expires_on=today + timedelta(days=91),
    )
    GmoOrganism.objects.create(
        authorisation=permit,
        gmo=LabGmo.objects.create(lab=lab, name="Expiring GMO"),
        category=3,
        added_on=permit.filed_on,
    )
    assert "gmo_permit_expiring" not in waiting(manager)
    with time_machine.travel(timezone.now() + timedelta(days=1), tick=False):
        [item] = waiting(manager)["gmo_permit_expiring"]
    assert (item["subject"], item["due"]) == (
        "MŽP MŽP/expiring",
        (today + timedelta(days=91)).isoformat(),
    )
    assert item["reason"] == (
        "GMO permit: ask the ministry to renew it at least 60 days before its last day (act"
        " 78/2004 Sb., § 16c(4)), then staff record the request"
    )
    GmoPermitRenewal.objects.create(authorisation=permit, requested_on=today)
    with time_machine.travel(timezone.now() + timedelta(days=1), tick=False):
        assert "gmo_permit_expiring" not in waiting(manager)
