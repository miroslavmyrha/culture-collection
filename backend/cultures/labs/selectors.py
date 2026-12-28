"""Reads. Every one takes the access object, so the lab scope is part of the signature, except
has_vrat_access: a rule that services ask after they checked their caller."""

from datetime import date, datetime, timedelta
from uuid import UUID

from django.db.models import F, OuterRef, Q, QuerySet, Subquery

from cultures.biosafety.policy import PERMIT_TIME_ZONE
from cultures.core.exceptions import NotFound
from cultures.users.models import User

from .access import Access
from .models import Lab, LocationGrant, Membership, Training, TrainingKind, VratAccess
from .permissions import Perm


def lab_list(*, access: Access) -> QuerySet[Lab]:
    """The labs the user is a member of, with their role as `my_role`, by name."""
    my_role = Membership.objects.filter(lab=OuterRef("pk"), user=access.user).values("role")[:1]
    return (
        Lab.objects.for_access(access, Perm.VIEW_LAB)
        .annotate(my_role=Subquery(my_role))
        .order_by("name")
    )


def lab_get(*, access: Access, public_id: str) -> Lab:
    """One lab the user may view. Not a member, missing and malformed ids all raise NotFound."""
    lab = lab_list(access=access).filter(public_id=public_id).first() if _uuid(public_id) else None
    if lab is None:
        raise NotFound
    return lab


def member_list(*, access: Access, lab: Lab) -> QuerySet[Membership]:
    """The members of one lab, by username. Empty unless the user may view its members."""
    return (
        Membership.objects.for_access(access, Perm.VIEW_MEMBERS)
        .filter(lab=lab)
        .select_related("user")
        .order_by("user__username")
    )


def _uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def location_grant_list(*, access: Access, lab: Lab) -> QuerySet[LocationGrant]:
    """The open location grants of one lab, proposed or confirmed, for its managers, by
    username, each with the holder's membership public id (`membership_public_id`)."""
    membership = Membership.objects.filter(lab=OuterRef("lab"), user=OuterRef("user"))
    return (
        LocationGrant.objects.for_access(access, Perm.MANAGE_MEMBERS)
        .filter(lab=lab, revoked_at__isnull=True)
        .select_related("user", "granted_by", "confirmed_by")
        .annotate(membership_public_id=Subquery(membership.values("public_id")[:1]))
        .order_by("user__username", "pk")
    )


def vrat_access_list(
    *, access: Access, lab: Lab, workplace_id: int | None = None
) -> QuerySet[VratAccess]:
    """The lab's VRAT access lists with their history (act 281/2002 Sb., § 14a(4), (5)), for its
    managers, of one workplace when `workplace_id` is given (#329): the open entries by workplace
    and username, then the ended ones, the latest end first. Names come from the entry (#351)."""
    rows = (
        VratAccess.objects.for_access(access, Perm.MANAGE_MEMBERS)
        .filter(lab=lab)
        .select_related("user", "granted_by", "ended_by", "confirmed_by", "workplace")
    )
    if workplace_id is not None:
        rows = rows.filter(workplace_id=workplace_id)
    return rows.order_by(
        F("ended_at").desc(nulls_first=True), "workplace__name", "user__username", "pk"
    )


def training_list(*, access: Access, lab: Lab) -> QuerySet[Training]:
    """The trainings of the lab's people (#330), for its managers: the latest first."""
    return (
        Training.objects.for_access(access, Perm.MANAGE_MEMBERS)
        .filter(lab=lab)
        .select_related("user", "recorded_by", "confirmed_by")
        .order_by("-trained_on", "-pk")
    )


def training_valid_until(trained_on: date) -> date:
    """The last Czech day a training counts (#330): act 281/2002 Sb., § 14a(6) "každoročně", a
    year by the calendar, so a training of 7 December 2026 counts through 7 December 2027 and
    stops counting on the 8th. A training of 29 February counts through 28 February: the stricter
    of the two readings. Not policy.period_end: that counts days, this a year."""
    try:
        return trained_on.replace(year=trained_on.year + 1)
    except ValueError:
        return trained_on.replace(year=trained_on.year + 1, day=28)


def czech_day(at: datetime) -> date:
    """The Czech day (Europe/Prague) of a moment, the day every rule of the project counts in."""
    return at.astimezone(PERMIT_TIME_ZONE).date()


# A training record counts when it is not withdrawn and, for a manager's own record, once a
# second manager confirmed it (#518). A withdrawn record never counted.
COUNTED_TRAINING = Q(withdrawn_at__isnull=True) & (
    ~Q(user=F("recorded_by")) | Q(confirmed_at__isnull=False)
)


def entry_counts_at(at: datetime) -> Q:
    """An entry of the VRAT access list counts at `at` from the moment it was made, a manager's
    own entry from its confirmation by a second manager (#518), until it ends."""
    return (
        Q(created_at__lte=at)
        & (~Q(user=F("granted_by")) | Q(confirmed_at__lte=at))
        & (Q(ended_at__isnull=True) | Q(ended_at__gt=at))
    )


def valid_trainings(*, lab_id: int | OuterRef, kind: str, day: date) -> QuerySet[Training]:
    """The trainings of `kind` in the lab that count on `day`: taken on or before it, within a
    year (training_valid_until), not withdrawn, and confirmed when a manager recorded their own
    (COUNTED_TRAINING)."""
    return Training.objects.filter(
        COUNTED_TRAINING,
        lab_id=lab_id,
        kind=kind,
        trained_on__lte=day,
        trained_on__gte=_year_before(day),
    )


def _year_before(day: date) -> date:
    """The earliest training day that still counts on `day`: training_valid_until(t) >= day."""
    earliest = day - timedelta(days=366)
    while training_valid_until(earliest) < day:
        earliest += timedelta(days=1)
    return earliest


def is_trained(
    *, user: User, lab_id: int, day: date, kind: str = TrainingKind.VRAT_SECURITY
) -> bool:
    """Whether the user holds a training of `kind` of the lab that counts on `day`: VRAT security
    (#330) by default, GMO for the work the GMO diary records (#354)."""
    return valid_trainings(lab_id=lab_id, kind=kind, day=day).filter(user=user).exists()


def has_vrat_access(*, user: User, lab: Lab, at: datetime, workplace_id: int | None = None) -> bool:
    """Whether the user's access to the lab's VRAT counted at the moment `at` (#329, #330): an
    entry on the list of `workplace_id` (of any workplace of the lab when None: a use without a
    place) that counted at `at` (entry_counts_at: put on, and confirmed when a manager put
    themselves on, #518, at or before `at`, and not ended by then), AND a VRAT security training
    of the lab that counts on the Czech day of `at` (training_valid_until). An entry made before
    #329 without a workplace never counts. The list's own history, so it answers for a past
    moment too. An entry ends when its holder leaves the lab or is deactivated or erased; a
    service that decides on the present holds the lab lock, so an ending at the same moment is
    seen in full."""
    entries = VratAccess.objects.filter(
        entry_counts_at(at), lab=lab, user=user, workplace__isnull=False
    )
    if workplace_id is not None:
        entries = entries.filter(workplace_id=workplace_id)
    return entries.exists() and is_trained(user=user, lab_id=lab.pk, day=czech_day(at))
