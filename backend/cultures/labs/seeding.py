"""What seed_dev and seed_e2e make of labs, through the services: labs, memberships, location
grants, workplaces, register keepers and trainings.

Found again by natural keys, so a second run creates nothing twice: a lab by its code, a
membership by its lab and user (its role set back to the seed's), an open location grant by its
lab and user.
"""

from cultures.biosafety.policy import permit_today
from cultures.users.models import User

from . import services
from .access import access_for
from .models import (
    Lab,
    LocationGrant,
    Membership,
    RegisterKeeper,
    TrainingKind,
    VratAccess,
    Workplace,
)
from .permissions import Role
from .selectors import is_trained


def lab(name: str, code: str) -> Lab:
    """The lab with this code, as found, or a new one."""
    return Lab.objects.filter(code=code).first() or services.lab_create(name=name, code=code)


def member(lab: Lab, user: User, role: Role) -> None:
    """The user is a member of the lab in this role."""
    membership = Membership.objects.filter(lab=lab, user=user).first()
    if membership is None:
        services.membership_create(lab=lab, user=user, role=role)
    elif membership.role != role:
        services.membership_set_role(membership=membership, role=role)


def no_member(lab: Lab, user: User) -> None:
    """The user is not a member of the lab."""
    for membership in Membership.objects.filter(lab=lab, user=user):
        services.membership_delete(membership=membership)


def only_member(lab: Lab, user: User) -> None:
    """The user is the lab's one member: every other membership ends."""
    for membership in Membership.objects.filter(lab=lab).exclude(user=user):
        services.membership_delete(membership=membership)


def location_grant(
    lab: Lab, user: User, *, granted_by: User, confirmed_by: User, reason: str
) -> None:
    """ADR 0009: the member may see where the lab's regulated strains are, proposed by one
    manager and confirmed by another who is not the member (#267). An open grant is kept as
    found, and confirmed when it was only proposed."""
    grant = LocationGrant.objects.filter(lab=lab, user=user, revoked_at__isnull=True).first()
    if grant is None:
        grant = services.location_grant_add(
            access=access_for(granted_by),
            lab=lab,
            membership=Membership.objects.get(lab=lab, user=user),
            reason=reason,
        )
    if grant.confirmed_at is None:
        services.location_grant_confirm(access=access_for(confirmed_by), grant=grant, reason=reason)


def workplace(lab: Lab, name: str, location: str) -> Workplace:
    """The lab's workplace of this name (#171), recorded once."""
    found = Workplace.objects.filter(lab=lab, name=name).first()
    return found or services.workplace_create(lab=lab, name=name, location=location)


def register_keeper(lab: Lab, user: User, *, by: User, reason: str) -> None:
    """The member keeps the lab's VRAT and RAT register (#171); an open designation is kept."""
    if not RegisterKeeper.objects.filter(lab=lab, user=user, ended_at__isnull=True).exists():
        services.register_keeper_designate(lab=lab, user=user, by=by, reason=reason)


def vrat_training(lab: Lab, user: User, *, by: User, topic: str, trainer: str) -> None:
    """The member has a VRAT security training that counts today (#330)."""
    _training(lab, user, TrainingKind.VRAT_SECURITY, by=by, topic=topic, trainer=trainer)


def gmo_training(lab: Lab, user: User, *, by: User, topic: str, trainer: str) -> None:
    """The member has a GMO training that counts today (#354): moves the lab's GMO."""
    _training(lab, user, TrainingKind.GMO, by=by, topic=topic, trainer=trainer)


def rat_training(lab: Lab, user: User, *, by: User, topic: str, trainer: str) -> None:
    """The member has a RAT security training that counts today (#397): handles the lab's RAT."""
    _training(lab, user, TrainingKind.RAT_SECURITY, by=by, topic=topic, trainer=trainer)


def _training(lab: Lab, user: User, kind: str, *, by: User, topic: str, trainer: str) -> None:
    """One is recorded for today when none of `kind` counts, so a seed run a year later trains
    again."""
    today = permit_today()
    if not is_trained(user=user, lab_id=lab.pk, day=today, kind=kind):
        services.training_record(
            access=access_for(by),
            lab=lab,
            user=user,
            data=services.NewTraining(kind=kind, trained_on=today, topic=topic, trainer=trainer),
        )


def vrat_access(lab: Lab, user: User, place: Workplace, *, by: User, reason: str) -> None:
    """The member is on the VRAT access list of the workplace (#167, #329); an open entry is kept.
    The member needs a training that counts (vrat_training)."""
    if not VratAccess.objects.filter(
        lab=lab, user=user, workplace=place, ended_at__isnull=True
    ).exists():
        services.vrat_access_grant(
            access=access_for(by), lab=lab, user=user, reason=reason, workplace=place
        )
