"""Two changes that would each leave the last active manager run at the same moment.

Real threads and real transactions (core.testing.race). The first call stops past the manager
check (_keep_a_manager), with nothing written yet. The second one then stands at the lab lock,
and after the first has committed it finds the last manager and is refused. Without the lab
lock the second passes the same check and both commit: the lab is left without an active
manager, on every run.
"""

from collections.abc import Callable

import pytest

from cultures.audit.models import AuditEvent
from cultures.core.testing import Raced, acting_as, race
from cultures.labs import services
from cultures.labs.access import access_for
from cultures.labs.models import Lab, Membership
from cultures.labs.permissions import Role
from cultures.users.models import User
from cultures.users.services import user_deactivate

from .conftest import member_of, membership

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow]
REASON = "left the institute"
REFUSED = Raced(("done", "last_manager"), waited_on="labs_lab")

Call = Callable[[], object]


def race_past_the_check(first: Call, second: Call) -> Raced:
    return race(first, second, pause=(services, "_keep_a_manager"))


def active_managers(lab: Lab) -> int:
    return Membership.objects.filter(lab=lab, role=Role.MANAGER, user__is_active=True).count()


@pytest.fixture
def pair(lab: Lab) -> tuple[User, User]:
    """The lab's only two managers."""
    return member_of(lab, Role.MANAGER, "first"), member_of(lab, Role.MANAGER, "second")


def test_two_managers_stepping_down_through_the_api_leave_one_manager(
    lab: Lab, pair: tuple[User, User]
) -> None:
    def step_down(actor: User) -> Call:
        return acting_as(
            actor,
            lambda: services.member_change_role(
                access=access_for(actor), membership=membership(actor, lab), role=Role.VIEWER
            ),
        )

    assert race_past_the_check(step_down(pair[0]), step_down(pair[1])) == REFUSED
    assert active_managers(lab) == 1
    assert AuditEvent.objects.filter(event_type="member_role_changed").count() == 1


def test_two_demotions_by_staff_leave_one_manager(lab: Lab, pair: tuple[User, User]) -> None:
    def demote(user: User) -> Call:
        return acting_as(
            None,
            lambda: services.membership_set_role(
                membership=membership(user, lab), role=Role.VIEWER
            ),
        )

    assert race_past_the_check(demote(pair[0]), demote(pair[1])) == REFUSED
    assert active_managers(lab) == 1
    assert AuditEvent.objects.filter(event_type="member_role_changed").count() == 1


def test_two_removals_by_staff_leave_one_manager(lab: Lab, pair: tuple[User, User]) -> None:
    def remove(user: User) -> Call:
        return acting_as(None, lambda: services.membership_delete(membership=membership(user, lab)))

    assert race_past_the_check(remove(pair[0]), remove(pair[1])) == REFUSED
    assert active_managers(lab) == 1
    assert AuditEvent.objects.filter(event_type="member_removed").count() == 1


def test_a_deactivation_and_a_demotion_leave_one_active_manager(
    lab: Lab, pair: tuple[User, User]
) -> None:
    leaving, stepping_down = pair
    deactivate = acting_as(None, lambda: user_deactivate(user=leaving, reason=REASON))
    demote = acting_as(
        None,
        lambda: services.membership_set_role(
            membership=membership(stepping_down, lab), role=Role.VIEWER
        ),
    )
    assert race_past_the_check(deactivate, demote) == REFUSED
    assert active_managers(lab) == 1
    events = AuditEvent.objects.filter(event_type__in=["user_deactivated", "member_role_changed"])
    assert events.count() == 1
