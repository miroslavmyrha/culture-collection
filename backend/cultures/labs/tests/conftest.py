"""People and labs for the role matrix, named after what they are.

- lab: the lab under test, with one member of every role (viewer, technician,
  curator, manager). Its public_id is fixed, so URL constants can name it.
- other_lab: another lab, managed by `outsider`. The outsider has the highest
  role, only elsewhere: a 404 for them comes from the scope, never from the role.
"""

import itertools
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
import time_machine
from django.contrib.auth.models import update_last_login
from django.contrib.auth.signals import user_logged_in
from model_bakery import baker

from cultures.audit.context import AuditContext, audit_context
from cultures.audit.models import ActorKind, Channel

# The production roles inside the test transaction, the same fixtures the audit tests use.
from cultures.audit.tests.conftest import database_roles, runtime_role  # noqa: F401
from cultures.biosafety.models import (
    AuthorisationKind,
    GmoAuthorisation,
    GmoAuthorisationKind,
    GmoOrganism,
    HealthNotice,
    LabAuthorisation,
    LabGmo,
    RatNotice,
    RatNoticeAgent,
    RegulatoryListEntry,
    RestrictionKind,
)
from cultures.biosafety.policy import permit_today
from cultures.labs import services
from cultures.labs.access import Access, access_for
from cultures.labs.models import (
    Lab,
    LocationGrant,
    Membership,
    Training,
    TrainingKind,
    VratAccess,
    Workplace,
)
from cultures.labs.permissions import Role
from cultures.users.models import User

LAB_ID = UUID("00000000-0000-4000-8000-00000000000a")
LABS_URL = "/api/v1/labs/"
LAB_URL = f"{LABS_URL}{LAB_ID}/"
MEMBERS_URL = f"{LAB_URL}members/"

_seq = itertools.count(1)


# The one workplace every test lab has (#171): a VRAT or RAT vial counts in a workplace, and in a
# lab with one a vial outside a box counts there.
WORKPLACE = "Main workplace"


# The notice every test lab made to SÚJB long ago for its workplace (#181), covering every RAT
# of annex 2 of decree 474/2002 Sb., so a RAT strain is handled as before the notice existed. A
# test of the notice itself makes its lab with rat_notice=False.
NOTICE_REFERENCE = "SÚJB notice of the test lab"
NOTICE_DAY = date(2020, 1, 1)


# The notice every test lab made to its public health authority long ago for its workplace
# (#184), covering risk groups up to 4, so a strain of group 2 to 4 is used as before the notice
# existed. A test of the notice itself makes its lab with health_notice=False.
HEALTH_NOTICE_REFERENCE = "KHS notice of the test lab"
HEALTH_AUTHORITY = "KHS of the test region"


# The GMO permit every test lab holds for its workplace (#182), naming the GMOs the tests use, of
# category 4 so any category of them is covered. A test of the GMO authorisations themselves makes
# its lab with gmo_authorisation=False.
TEST_GMOS = ("E. coli K-12 pUC19 (test GMO)", "S. cerevisiae BY4741 (test GMO)")
GMO_PERMIT_REFERENCE = "MŽP permit of the test lab"


def make_lab(
    *,
    workplace: bool = True,
    rat_notice: bool = True,
    gmo_authorisation: bool = True,
    health_notice: bool = True,
    **fields: Any,
) -> Lab:
    n = next(_seq)
    lab: Lab = baker.make(Lab, **{"name": f"Lab {n}", "code": f"L{n:03}", **fields})
    if workplace:
        place = baker.make(Workplace, lab=lab, name=WORKPLACE, location="Test building, room 1")
        if rat_notice:
            notify_all_rat(lab, place)
        if gmo_authorisation:
            authorise_test_gmos(lab, place)
        if health_notice:
            notify_health(lab, place)
    return lab


def authorise_test_gmos(lab: Lab, place: Workplace, names: tuple[str, ...] = TEST_GMOS) -> None:
    """A category 4 permit of `place`, in effect since 2020 and to 2099, naming `names`."""
    permit = GmoAuthorisation.objects.create(
        lab=lab,
        workplace=place,
        kind=GmoAuthorisationKind.PERMIT,
        category=4,
        reference=f"{GMO_PERMIT_REFERENCE} {place.pk}",
        filed_on=NOTICE_DAY,
        effective_on=NOTICE_DAY,
        expires_on=date(2099, 12, 31),
    )
    GmoOrganism.objects.bulk_create(
        GmoOrganism(
            authorisation=permit,
            gmo=LabGmo.objects.create(lab=lab, name=name),
            category=4,
            added_on=NOTICE_DAY,
        )
        for name in names
    )


def notify_all_rat(lab: Lab, place: Workplace, day: date = NOTICE_DAY) -> RatNotice:
    """A notice of `place` naming every RAT of the current list, made on `day`."""
    notice = RatNotice.objects.create(
        lab=lab, workplace=place, notified_on=day, reference=f"{NOTICE_REFERENCE} {place.pk}"
    )
    RatNoticeAgent.objects.bulk_create(
        RatNoticeAgent(notice=notice, list_entry=entry)
        for entry in RegulatoryListEntry.objects.filter(
            list__is_current=True, restriction_kind=RestrictionKind.CZ_RAT
        ).order_by("pk")
    )
    return notice


def notify_health(
    lab: Lab, place: Workplace, day: date = NOTICE_DAY, highest_group: int = 4
) -> HealthNotice:
    """A notice of `place` to the public health authority up to `highest_group`, made on `day`."""
    return HealthNotice.objects.create(
        lab=lab,
        workplace=place,
        notified_on=day,
        reference=f"{HEALTH_NOTICE_REFERENCE} {place.pk}",
        authority=HEALTH_AUTHORITY,
        highest_group=highest_group,
    )


def train(
    lab: Lab,
    user: User,
    day: date | None = None,
    kind: str = TrainingKind.VRAT_SECURITY,
    recorded_by: User | None = None,
) -> Training:
    """A training of `user` in `lab` on `day` (30 days before today, the Czech day, when None:
    a test of a recent past day still finds it), written directly: a test that is not about
    trainings gets a person who holds one (#330). Recorded by the test's training officer unless
    `recorded_by` is given: a record of one's own waits for a second manager (#518)."""
    return Training.objects.create(
        lab=lab,
        user=user,
        kind=kind,
        trained_on=day or permit_today() - timedelta(days=30),
        topic=TRAINING_TOPICS.get(kind, "Other training (test)"),
        trainer="Test trainer",
        recorded_by=recorded_by or officer(),
    )


OFFICER = "training-officer"


def officer() -> User:
    """Who records the trainings and VRAT access entries the helpers write (#518): a person in no
    lab, so a helper's row is never one of a manager's own, which waits for a second manager."""
    found = User.objects.filter(username=OFFICER).first()
    return found or make_user(OFFICER, first_name="Test", last_name="Officer")


TRAINING_TOPICS: dict[str, str] = {
    TrainingKind.VRAT_SECURITY: (
        "Security of highly risky agents against misuse, loss and theft (test)"
    ),
    TrainingKind.GMO: "Contained use of GMOs and the workplace's operating rules (test)",
    TrainingKind.RAT_SECURITY: "Security of risky agents against misuse, theft and loss (test)",
}


def vrat_handlers(lab: Lab) -> None:
    """Every active technician, curator and manager of the lab on the VRAT access list of each of
    its workplaces, with a training: a test that makes a strain VRAT but is not about the list
    (#329). Call it again after a test adds a workplace; a member added later is on the test
    workplace's list only (member_of)."""
    handlers = Membership.objects.filter(
        lab=lab, role__in=HANDLER_ROLES, user__is_active=True
    ).select_related("user")
    for workplace in Workplace.objects.filter(lab=lab).order_by("pk"):
        for member in handlers:
            if not VratAccess.objects.filter(
                workplace=workplace, user=member.user, ended_at__isnull=True
            ).exists():
                give_vrat_access(lab, member.user, workplace)


def give_vrat_access(
    lab: Lab,
    user: User,
    place: Workplace | None = None,
    granted_by: User | None = None,
    *,
    trained: bool = True,
) -> VratAccess:
    """`user` on the VRAT access list of `place` (the lab's test workplace when None) with a
    training of today, written directly: a test that handles a VRAT but is not about the list
    (#329, #330). Put on by the test's training officer unless `granted_by` is given (#518)."""
    workplace = place or Workplace.objects.get(lab=lab, name=WORKPLACE)
    if trained:
        train(lab, user)
    open_entry = VratAccess.objects.filter(
        workplace=workplace, user=user, ended_at__isnull=True
    ).first()
    if open_entry is not None:
        return open_entry
    # Put on long ago, so a test that travels to a past day still finds it there.
    with time_machine.travel(LONG_AGO, tick=False):
        return VratAccess.objects.create(
            lab=lab,
            workplace=workplace,
            user=user,
            granted_by=granted_by or officer(),
            reason="handles the VRAT strains (test)",
        )


LONG_AGO = datetime(2020, 1, 1, 8, tzinfo=UTC)


def make_user(username: str, **fields: Any) -> User:
    user: User = baker.make(User, username=username, **fields)
    return user


def member_of(
    lab: Lab,
    role: Role,
    username: str,
    *,
    vrat_access: bool = True,
    gmo_trained: bool = True,
    rat_trained: bool = True,
    **fields: Any,
) -> User:
    """A member of the lab with a first and last name: the GMO diary keeps the names of who moves
    a GMO (#183), and the test labs hold a GMO permit. Pass empty names to test a member without.
    A handler gets a GMO training (#354) unless `gmo_trained` is False: a test not about trainings
    gets a person who may move the lab's GMO. The same for the RAT security training (#397)
    unless `rat_trained` is False."""
    fields.setdefault("first_name", "Test")
    fields.setdefault("last_name", username)
    user = make_user(username, **fields)
    baker.make(Membership, user=user, lab=lab, role=role)
    if vrat_access and user.is_active and role in HANDLER_ROLES and _holds_vrat_permit(lab):
        for place in Workplace.objects.filter(lab=lab).order_by("pk"):
            give_vrat_access(lab, user, place)
    if gmo_trained and user.is_active and role in HANDLER_ROLES:
        train(lab, user, kind=TrainingKind.GMO)
    if rat_trained and user.is_active and role in HANDLER_ROLES:
        train(lab, user, kind=TrainingKind.RAT_SECURITY)
    return user


HANDLER_ROLES = (Role.TECHNICIAN, Role.CURATOR, Role.MANAGER)


def _holds_vrat_permit(lab: Lab) -> bool:
    return LabAuthorisation.objects.filter(lab=lab, kind=AuthorisationKind.CZ_VRAT).exists()


def membership(user: User, lab: Lab) -> Membership:
    return Membership.objects.get(user=user, lab=lab)


DEPUTY = "grant-deputy"


def confirmed_grant(lab: Lab, manager: User, user: User, reason: str = "register") -> LocationGrant:
    """A location grant that reveals (#267): proposed by `manager`, confirmed by the lab's
    second manager `grant-deputy`, made here when the lab has none. Each step in its own
    request, as the two managers make them."""
    deputy = User.objects.filter(username=DEPUTY).first() or member_of(lab, Role.MANAGER, DEPUTY)
    with audit_context(channel=Channel.API, actor=manager, request_id="req-grant"):
        grant = services.location_grant_add(
            access=access_for(manager), lab=lab, membership=membership(user, lab), reason=reason
        )
    with audit_context(channel=Channel.API, actor=deputy, request_id="req-confirm"):
        return services.location_grant_confirm(
            access=access_for(deputy), grant=grant, reason="second manager"
        )


def snapshot() -> list[tuple[int, int, int, str]]:
    """Every membership as (pk, user, lab, role): a refused write must leave this as it was."""
    return list(Membership.objects.order_by("pk").values_list("pk", "user_id", "lab_id", "role"))


@pytest.fixture(autouse=True)
def _no_last_login_update() -> Iterator[None]:
    """Logging in writes users.last_login: keep the row trigger's history about our writes."""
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
def stranger() -> User:
    """Active, in no lab: the user a manager adds."""
    return make_user("stranger", first_name="Sam", last_name="Stranger")


@pytest.fixture
def team(viewer: User, technician: User, curator: User, manager: User) -> dict[Role, User]:
    return {
        Role.VIEWER: viewer,
        Role.TECHNICIAN: technician,
        Role.CURATOR: curator,
        Role.MANAGER: manager,
    }


@pytest.fixture
def manager_access(manager: User) -> Access:
    return access_for(manager)


@pytest.fixture
def as_manager(manager: User) -> Iterator[AuditContext]:
    """Service tests run outside a request: the manager acting through the API channel."""
    with audit_context(channel=Channel.API, actor=manager, request_id="req-1") as context:
        yield context


@pytest.fixture
def as_system() -> Iterator[AuditContext]:
    """The trusted layer outside a request: a command."""
    with audit_context(
        channel=Channel.COMMAND, actor_kind=ActorKind.SYSTEM, actor_label="command:test"
    ) as context:
        yield context
