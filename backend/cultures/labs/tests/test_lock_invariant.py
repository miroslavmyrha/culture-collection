"""Every service that changes memberships or deactivates users takes the lab lock first.

The walk covers every public function of cultures.labs.services and
cultures.users.services. Each one either has a scenario here, run with the
SQL captured, or a reviewed exemption with its reason. A new service fails
until someone puts it on one side. For each scenario the captured SQL must show:
- a lock on the lab row (SELECT ... FROM "labs_lab" ... FOR UPDATE).
- every read of the lab's managers (a membership query on role 'manager')
  after that lock, so it reads committed data.
- the first lock on a user row before the first lab lock (lock order: users,
  then labs, then memberships), and such a lock in every service that adds a
  member or deactivates users (LOCKS_USER): a membership cannot appear for a
  user while the user is being deactivated.
- a lock on a location grant only after the lab lock (#508: deactivation ends
  the person's grants).
- a lock on an entry of the VRAT access list after the lab lock, in every
  service that ends one (ENDS_VRAT_ACCESS: leaving the lab, deactivation and
  erasure end the leaving person's entry, set up by the scenario) or confirms
  one (#518).
SQL is text, so this proves the order of statements, not what PostgreSQL
does with them: the thread races in test_concurrency.py prove that part.
"""

import importlib
import inspect
import pkgutil
from collections.abc import Callable
from types import ModuleType

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cultures.audit.context import AuditContext
from cultures.biosafety.policy import permit_today
from cultures.labs import services as labs
from cultures.labs.access import access_for
from cultures.labs.models import Lab, VratAccess, Workplace
from cultures.labs.permissions import Role
from cultures.users import services as users
from cultures.users.models import User

from .conftest import WORKPLACE, make_user, member_of, membership, train

pytestmark = pytest.mark.django_db
REASON = "invariant scenario"

Scenario = Callable[[Lab], Callable[[], object]]


def _two_managers(lab: Lab) -> tuple[User, User]:
    return member_of(lab, Role.MANAGER, "first"), member_of(lab, Role.MANAGER, "second")


def membership_create(lab: Lab) -> Callable[[], object]:
    user = make_user("new")
    return lambda: labs.membership_create(lab=lab, user=user, role=Role.VIEWER)


def membership_set_role(lab: Lab) -> Callable[[], object]:
    first, _ = _two_managers(lab)
    return lambda: labs.membership_set_role(membership=membership(first, lab), role=Role.VIEWER)


def _grant(manager: User, lab: Lab, person: User) -> VratAccess:
    """On the list of the lab's test workplace, with a training (#329, #330)."""
    train(lab, person)
    return labs.vrat_access_grant(
        access=access_for(manager),
        lab=lab,
        user=person,
        reason=REASON,
        workplace=Workplace.objects.get(lab=lab, name=WORKPLACE),
    )


def _on_vrat_list(lab: Lab, *people: User) -> None:
    """Puts them on the lab's VRAT access list, so the scenario also ends an entry."""
    manager = next(m.user for m in lab.memberships.filter(role=Role.MANAGER).select_related("user"))
    for person in people:
        _grant(manager, lab, person)


def membership_delete(lab: Lab) -> Callable[[], object]:
    first, _ = _two_managers(lab)
    _on_vrat_list(lab, first)
    return lambda: labs.membership_delete(membership=membership(first, lab))


def member_add(lab: Lab) -> Callable[[], object]:
    first, _ = _two_managers(lab)
    user = make_user("new")
    return lambda: labs.member_add(access=access_for(first), lab=lab, user=user, role=Role.VIEWER)


def member_change_role(lab: Lab) -> Callable[[], object]:
    first, second = _two_managers(lab)
    return lambda: labs.member_change_role(
        access=access_for(first), membership=membership(second, lab), role=Role.VIEWER
    )


def member_remove(lab: Lab) -> Callable[[], object]:
    first, second = _two_managers(lab)
    _on_vrat_list(lab, second)
    return lambda: labs.member_remove(access=access_for(first), membership=membership(second, lab))


def _proposed_grant(lab: Lab, person: User, by: User) -> None:
    """A location grant of the person, so the scenario also ends one (#508)."""
    labs.location_grant_add(
        access=access_for(by), lab=lab, membership=membership(person, lab), reason=REASON
    )


def user_deactivate(lab: Lab) -> Callable[[], object]:
    first, second = _two_managers(lab)
    _on_vrat_list(lab, first)
    _proposed_grant(lab, first, second)
    return lambda: users.user_deactivate(user=first, reason=REASON)


def users_deactivate(lab: Lab) -> Callable[[], object]:
    first, _ = _two_managers(lab)
    viewer = member_of(lab, Role.VIEWER, "viewer")
    _on_vrat_list(lab, first, viewer)
    return lambda: users.users_deactivate(users=[first, viewer], reason=REASON)


def user_erase(lab: Lab) -> Callable[[], object]:
    first, _ = _two_managers(lab)
    _on_vrat_list(lab, first)
    return lambda: users.user_erase(user=first, reason=REASON)


def location_grant_add(lab: Lab) -> Callable[[], object]:
    first, second = _two_managers(lab)
    return lambda: labs.location_grant_add(
        access=access_for(first), lab=lab, membership=membership(second, lab), reason=REASON
    )


def location_grant_revoke(lab: Lab) -> Callable[[], object]:
    first, second = _two_managers(lab)
    grant = labs.location_grant_add(
        access=access_for(first), lab=lab, membership=membership(second, lab), reason=REASON
    )
    return lambda: labs.location_grant_revoke(access=access_for(first), grant=grant, reason=REASON)


def location_grant_confirm(lab: Lab) -> Callable[[], object]:
    first, second = _two_managers(lab)
    third = member_of(lab, Role.MANAGER, "third")
    grant = labs.location_grant_add(
        access=access_for(first), lab=lab, membership=membership(second, lab), reason=REASON
    )
    return lambda: labs.location_grant_confirm(access=access_for(third), grant=grant, reason=REASON)


def vrat_access_grant(lab: Lab) -> Callable[[], object]:
    first, second = _two_managers(lab)
    train(lab, second)
    place = Workplace.objects.get(lab=lab, name=WORKPLACE)
    return lambda: labs.vrat_access_grant(
        access=access_for(first), lab=lab, user=second, reason=REASON, workplace=place
    )


def vrat_access_confirm(lab: Lab) -> Callable[[], object]:
    """#518: a second manager confirms a manager's own entry: the lab, then the entry."""
    first, second = _two_managers(lab)
    entry = _grant(first, lab, first)
    return lambda: labs.vrat_access_confirm(access=access_for(second), entry=entry, reason=REASON)


def vrat_access_end(lab: Lab) -> Callable[[], object]:
    first, second = _two_managers(lab)
    entry = _grant(first, lab, second)
    return lambda: labs.vrat_access_end(access=access_for(first), entry=entry, reason=REASON)


def vrat_access_end_for_users(lab: Lab) -> Callable[[], object]:
    """Its callers lock the users first (user_deactivate, users_deactivate, user_erase)."""
    _, second = _two_managers(lab)
    _on_vrat_list(lab, second)
    return lambda: labs.vrat_access_end_for_users(users=[second], reason=REASON)


def location_grants_end_for_users(lab: Lab) -> Callable[[], object]:
    """#508: its callers lock the users first (user_deactivate, users_deactivate)."""
    first, second = _two_managers(lab)
    _proposed_grant(lab, second, first)
    return lambda: labs.location_grants_end_for_users(users=[second], reason=REASON)


def register_keepers_end_for_users(lab: Lab) -> Callable[[], object]:
    """#353: its callers lock the users first (user_deactivate, users_deactivate)."""
    first, second = _two_managers(lab)
    labs.register_keeper_designate(lab=lab, user=second, by=first, reason=REASON)
    return lambda: labs.register_keepers_end_for_users(users=[second], reason=REASON)


def training_record(lab: Lab) -> Callable[[], object]:
    """#330: locks the user, then the lab, like putting a member on the VRAT access list."""
    first, second = _two_managers(lab)
    data = labs.NewTraining(kind="vrat_security", trained_on=permit_today(), topic="t", trainer="t")
    return lambda: labs.training_record(access=access_for(first), lab=lab, user=second, data=data)


def training_withdraw(lab: Lab) -> Callable[[], object]:
    first, second = _two_managers(lab)
    data = labs.NewTraining(kind="vrat_security", trained_on=permit_today(), topic="t", trainer="t")
    training = labs.training_record(access=access_for(first), lab=lab, user=second, data=data)
    return lambda: labs.training_withdraw(
        access=access_for(first), training=training, reason=REASON
    )


def training_confirm(lab: Lab) -> Callable[[], object]:
    """#518: locks the person, then the lab, then the record, like recording it."""
    first, second = _two_managers(lab)
    data = labs.NewTraining(kind="vrat_security", trained_on=permit_today(), topic="t", trainer="t")
    training = labs.training_record(access=access_for(first), lab=lab, user=first, data=data)
    return lambda: labs.training_confirm(
        access=access_for(second), training=training, reason=REASON
    )


def users_deactivation_check(lab: Lab) -> Callable[[], object]:
    first, _ = _two_managers(lab)
    return lambda: labs.users_deactivation_check(users=[first])


SCENARIOS: dict[str, Scenario] = {
    scenario.__name__: scenario
    for scenario in (
        membership_create,
        membership_set_role,
        membership_delete,
        member_add,
        member_change_role,
        member_remove,
        user_deactivate,
        users_deactivate,
        user_erase,
        users_deactivation_check,
        location_grant_add,
        location_grant_confirm,
        location_grant_revoke,
        vrat_access_grant,
        vrat_access_confirm,
        vrat_access_end,
        vrat_access_end_for_users,
        location_grants_end_for_users,
        register_keepers_end_for_users,
        training_record,
        training_confirm,
        training_withdraw,
    )
}

# Services that lock a user row: the new member's, or the users being deactivated or erased.
LOCKS_USER = {
    "membership_create",
    "member_add",
    "user_deactivate",
    "users_deactivate",
    "user_erase",
    "vrat_access_grant",
    "training_record",
    "training_confirm",
}

# Scenarios that end an entry of the VRAT access list: they lock it after the lab.
ENDS_VRAT_ACCESS = {
    "membership_delete",
    "member_remove",
    "user_deactivate",
    "users_deactivate",
    "user_erase",
    "vrat_access_end",
    "vrat_access_end_for_users",
}
# And the one that locks an entry to confirm it (#518), after the lab as well.
LOCKS_VRAT_ACCESS = ENDS_VRAT_ACCESS | {"vrat_access_confirm"}

# Public services that neither change memberships nor make a user inactive.
EXEMPT: dict[str, str] = {
    "lab_create": "a new lab has no members yet",
    "workplace_create": "staff record a workplace (#171): no lab role, and it locks the lab",
    "register_keeper_designate": (
        "staff designate a keeper (#171): no lab role; locks the user, then the lab"
    ),
    "register_keeper_end": "staff end a designation (#171): no lab role; locks the lab",
    "lab_update": "changes the name and code only (and locks the lab anyway)",
    "labs_left_without_manager": "a read for forms, the services decide under the locks",
    "user_create": "a new user is in no lab",
    "user_update": "profile fields only",
    "user_activate": "activating can add an active manager, never remove one",
    "user_set_staff": "admin access, not a lab role",
    "user_set_superuser": "Django permissions, not a lab role",
    "user_set_password": "the password only",
    "user_login_limits_clear": "deletes login counters, no lab role and no user row",
    "superuser_create": "a new user is in no lab",
    "holds_location_grant": "a read; the services that decide on it hold the lab lock",
}


def public_services(module: ModuleType) -> set[str]:
    """The public functions defined in the module, or for a package in any of its modules."""
    modules = [module]
    if hasattr(module, "__path__"):
        modules += [
            importlib.import_module(info.name)
            for info in pkgutil.iter_modules(module.__path__, f"{module.__name__}.")
        ]
    return {
        name
        for each in modules
        for name, function in inspect.getmembers(each, inspect.isfunction)
        if function.__module__ == each.__name__ and not name.startswith("_")
    }


def test_every_public_service_has_a_scenario_or_a_reviewed_exemption() -> None:
    found = public_services(labs) | public_services(users)
    assert len(found) > 10  # the walk found the services, it did not pass on an empty set
    assert sorted(found - set(SCENARIOS) - set(EXEMPT)) == []
    assert sorted((set(SCENARIOS) | set(EXEMPT)) - found) == []  # no stale entries


def first(statements: list[str], match: Callable[[str], bool]) -> int | None:
    return next((i for i, sql in enumerate(statements) if match(sql)), None)


def locks(table: str) -> Callable[[str], bool]:
    return lambda sql: sql.startswith("SELECT") and f'FROM "{table}"' in sql and " FOR " in sql


def reads_managers(sql: str) -> bool:
    return 'FROM "labs_membership"' in sql and '"labs_membership"."role" = \'manager\'' in sql


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_the_lab_lock_comes_before_the_managers_are_read(
    name: str, lab: Lab, as_system: AuditContext
) -> None:
    call = SCENARIOS[name](lab)
    with CaptureQueriesContext(connection) as captured:
        call()
    statements = [query["sql"] for query in captured.captured_queries]
    lab_lock = first(statements, locks("labs_lab"))
    assert lab_lock is not None, f"{name} never locks the lab:\n" + "\n".join(statements)
    early = [sql for sql in statements[:lab_lock] if reads_managers(sql)]
    assert early == [], f"{name} reads the managers before the lab lock"
    user_lock = first(statements, locks("users_user"))
    assert (user_lock is not None) == (name in LOCKS_USER), f"{name}: user lock {user_lock}"
    assert user_lock is None or user_lock < lab_lock, f"{name} locks a user after a lab"
    grant_lock = first(statements, locks("labs_locationgrant"))
    assert grant_lock is None or grant_lock > lab_lock, f"{name} locks a grant before the lab"
    keeper_lock = first(statements, locks("labs_registerkeeper"))
    assert keeper_lock is None or keeper_lock > lab_lock, f"{name} locks a keeper before the lab"
    entry_lock = first(statements, locks("labs_vrataccess"))
    assert (entry_lock is not None) == (name in LOCKS_VRAT_ACCESS), f"{name}: entry {entry_lock}"
    assert entry_lock is None or entry_lock > lab_lock, f"{name} locks an entry before the lab"
