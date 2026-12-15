"""Exact, flat query counts of Home's reads (#69): one row of every kind and twenty cost the same,
and the lab scope is in the SQL (a count cannot see a lost scope)."""

from collections.abc import Callable
from datetime import timedelta

import pytest

from cultures.biosafety.models import AuthorisationKind, RestrictionKind
from cultures.biosafety.policy import permit_today
from cultures.core.testing import QueryBaseline, logged_in
from cultures.deposits.tests.support import MakeDeposit
from cultures.distribution.models import PermitKind, Requester
from cultures.distribution.tests.support import Supply, add_permit, as_actor, submit
from cultures.labs.access import access_for
from cultures.labs.models import Lab, Membership
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import make_lab
from cultures.lineage import services as lineage
from cultures.lineage.models import Batch, VialStatus
from cultures.lineage.tests.support import destroy, mark_to_destroy, vials_of
from cultures.strains.services import RestrictionInput
from cultures.strains.tests.conftest import make_permit
from cultures.users.models import User

from .support import ACTIVITY_URL, OVERVIEW_URL

pytestmark = pytest.mark.django_db

RAT = RestrictionInput(RestrictionKind.CZ_RAT, "annex-2 I.II 1")


def scoped(queries: list[dict[str, str]], table: str) -> list[str]:
    return [q["sql"] for q in queries if f'"{table}"."lab_id" IN (' in q["sql"]]


@pytest.fixture
def every_kind(
    *, make_deposit: MakeDeposit, supply: Supply, lab: Lab, requester: Requester, curator: User
) -> Callable[[int], None]:
    """`rows` of each kind a manager sees on Home, and the lab's figures."""

    def make(rows: int) -> None:
        today = permit_today()
        for i in range(rows):
            make_deposit(name_as_received=f"Testella exempli Q{i}")
            # A RAT (invented Testella exempli): one vial to destroy, one lost (#159), one in a
            # destruction record that waits for its confirmation (#160).
            strain = supply(release=False, vials=3, restrictions=[RAT])
            vial, gone, recorded = vials_of(Batch.objects.get(strain=strain))
            mark_to_destroy(curator, [recorded])
            destroy(curator, [recorded])
            with as_actor(curator):
                lineage.vial_transition(
                    access=access_for(curator),
                    vial=vial,
                    status=VialStatus.TO_DESTROY,
                    reason="Cracked.",
                )
                lineage.vial_transition(
                    access=access_for(curator),
                    vial=gone,
                    status=VialStatus.LOST,
                    reason="Not in its box.",
                )
            submit(curator, lab, requester, [(strain, 1)])
            add_permit(
                curator,
                requester,
                PermitKind.SUJB_RAT_NOTICE,
                reference=f"DEV/RAT/{i}",
                valid_from=today - timedelta(days=9),
                expires_on=today + timedelta(days=9),
            )
            make_permit(
                lab,
                AuthorisationKind.CZ_VRAT,
                permit_reference=f"DEV/VRAT/{i}",
                expires_on=today + timedelta(days=9),
            )

    return make


@pytest.mark.parametrize("rows", [1, 20])  # one key for both sizes: the count must not grow
def test_the_overview_query_count_is_exact_and_flat(
    rows: int, every_kind: Callable[[int], None], manager: User, query_baseline: QueryBaseline
) -> None:
    every_kind(rows)
    client = logged_in(manager)
    # Session, user, memberships; labs, strains, batches, vials, vials by state, free positions,
    # requests and deposits counted per lab; then deposits, batches, requests, recipient
    # permits, lab permits, vials to destroy, destructions to confirm, losses to report and
    # escapes to notify, each one query for all its rows.
    with query_baseline("overview_manager") as captured:
        response = client.get(OVERVIEW_URL)
    kinds = {group["kind"]: group["total"] for group in response.json()["waiting"]}
    assert kinds == {
        "deposit_received": rows,
        "batch_checks_missing": rows,
        "request_to_decide": rows,
        "recipient_permit_expiring": rows,
        "lab_permit_expiring": rows,
        "vials_to_destroy": rows,
        "destruction_to_confirm": rows,
        "loss_to_report": rows,
        # #397: the lost vial is a RAT's, so SÚJB is owed the notice of its escape.
        "escape_to_notify": rows,
    }
    for table in (
        "deposits_deposit",
        "lineage_batch",
        "distribution_distributionrequest",
        "lineage_vial",
    ):
        assert scoped(captured.captured_queries, table), table


@pytest.mark.parametrize("labs", [1, 3])  # one key for both: a lab adds no query (#81)
def test_the_lab_figures_cost_the_same_for_one_lab_and_three(
    labs: int, supply: Supply, manager: User, query_baseline: QueryBaseline
) -> None:
    supply(vials=3)
    for i in range(labs - 1):
        other = make_lab(name=f"Extra {i}", code=f"X{i}")
        Membership.objects.create(user=manager, lab=other, role=Role.MANAGER)
    client = logged_in(manager)
    # Session, user, memberships, the labs, then one grouped query each for strains, batches,
    # vials available, vials by state, free positions, requests and deposits, for all the labs;
    # no waiting kind has a row, but each is asked once.
    with query_baseline("overview_manager_labs") as captured:
        response = client.get(OVERVIEW_URL)
    figures = response.json()["labs"]
    assert len(figures) == labs
    assert all(entry["vials"] is not None for entry in figures)
    assert scoped(captured.captured_queries, "lineage_vial")


@pytest.mark.parametrize("rows", [1, 20])
def test_the_activity_query_count_is_exact_and_flat(
    rows: int, every_kind: Callable[[int], None], viewer: User, query_baseline: QueryBaseline
) -> None:
    every_kind(rows)
    client = logged_in(viewer)
    # Session, user, memberships, and the events with every label in one query.
    with query_baseline("activity") as captured:
        response = client.get(ACTIVITY_URL)
    assert 0 < len(response.json()["results"]) <= 20
    assert scoped(captured.captured_queries, "audit_auditevent")
