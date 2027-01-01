"""Every write on labs and memberships. Each one runs in audited_atomic() and records its event.

Two layers, like zulip's check_* and do_*:
- lab_* and membership_* are trusted: staff in Django admin and commands call
  them. They keep the rules that hold for everybody (an active user, one
  membership per user and lab, a lab never loses its last active manager)
  and audit.
- member_* are the lab managers' writes through the API. Under the same lab
  lock they first re-read the grantor's role from the database, then refuse a
  grant above it, and only then call the trusted layer. The viewset already
  answered 403 from the request's access object; the re-check closes the race
  with a concurrent demotion of the grantor.

Lock order: user rows (by pk), then lab rows (by pk), then memberships. Every
member change of a lab takes the lab lock before it reads the lab's managers,
so "is this the last active manager?" is answered on committed data and two
managers cannot demote each other at the same time. Only active managers
count: an inactive user keeps the membership but cannot manage anybody.

Deactivating users (cultures.users.services) holds their rows locked and calls
users_deactivation_check, which locks every lab they belong to and refuses to
leave a lab without an active manager, then vrat_access_end_for_users and
location_grants_end_for_users, which end their open VRAT access entries and
location grants under the same lab locks. membership_create
locks the new member's user row, so no membership appears for a user while the
user is being deactivated. The admin names a replacement first: there is no forced
deactivation (ADR 0006). One exception to the order: the admin lab form runs
lab_update before its inline adds members (ADR 0006, known limits).
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date

from django.db.models import Q
from django.utils import timezone

from cultures.audit.context import audited_atomic, current_context
from cultures.audit.events import Change, record_event
from cultures.audit.registry import (
    LAB_CREATED,
    LAB_UPDATED,
    LOCATION_GRANT_ADDED,
    LOCATION_GRANT_CONFIRMED,
    LOCATION_GRANT_REVOKED,
    MEMBER_ADDED,
    MEMBER_REMOVED,
    MEMBER_ROLE_CHANGED,
    REGISTER_KEEPER_DESIGNATED,
    REGISTER_KEEPER_ENDED,
    TRAINING_CONFIRMED,
    TRAINING_RECORDED,
    TRAINING_WITHDRAWN,
    VRAT_ACCESS_CONFIRMED,
    VRAT_ACCESS_ENDED,
    VRAT_ACCESS_GRANTED,
    WORKPLACE_CREATED,
)
from cultures.core.constraints import save_arbitrated
from cultures.core.exceptions import DomainError, Forbidden, NotFound, RuleViolation
from cultures.users.models import User
from cultures.users.names import full_name, signing_name

from .access import Access
from .locks import lock_lab, require_committed
from .models import (
    LAB_CODE_UNIQUE,
    LAB_NAME_UNIQUE,
    LOCATION_GRANT_OPEN_UNIQUE,
    MEMBERSHIP_UNIQUE,
    REGISTER_KEEPER_OPEN_UNIQUE,
    VRAT_ACCESS_OPEN_UNIQUE,
    WORKPLACE_NAME_UNIQUE,
    Lab,
    LocationGrant,
    Membership,
    RegisterKeeper,
    Training,
    TrainingKind,
    VratAccess,
    Workplace,
)
from .permissions import Perm, Role, may_grant
from .selectors import czech_day, is_trained

LAB = "lab"
MEMBERSHIP = "membership"
LOCATION_GRANT = "location_grant"
VRAT_ACCESS = "vrat_access"
TRAINING = "training"
TRAINER_MAX = 300
LEFT_THE_LAB = "The member left the lab."
DEACTIVATED = "The account was deactivated."
ERASED = "The account was erased."


class DuplicateLab(DomainError):
    default_code = "unique"
    default_detail = "A lab with this value already exists."


class UnknownUser(DomainError):
    """The same error for a username that does not exist and for an inactive user."""

    default_code = "invalid_user"
    default_detail = "No active user with this username."


class AlreadyMember(DomainError):
    default_code = "already_member"
    default_detail = "This user is already a member of the lab."


class LastManager(RuleViolation):
    default_code = "last_manager"
    default_detail = "A lab needs at least one active manager."


class GrantAboveOwnRole(Forbidden):
    default_code = "grant_above_own_role"
    default_detail = "You cannot grant or change a role above your own."


def _lock_active_user(user: User) -> None:
    """The user row, so a deactivation of this user waits for us or we see its result."""
    if not _locked_active(user.pk):
        raise UnknownUser(attr="username")


def _locked_active(user_id: int) -> bool:
    """Whether the user is active, with the row locked when it is."""
    return User.objects.select_for_update(no_key=True).filter(pk=user_id, is_active=True).exists()


def _user_id(user: User) -> str:
    return str(user.public_id)  # pseudonymous: names never go into audit changes


# Labs: staff in admin, commands.


def lab_create(*, name: str, code: str) -> Lab:
    name = name.strip()  # trimmed as the database asks (#40), from a command too
    with audited_atomic():
        lab = Lab(name=name, code=code)
        save_arbitrated(lab, _lab_errors())
        record_event(
            LAB_CREATED,
            Change(LAB, lab.public_id, {"name": [None, name], "code": [None, code]}, lab_id=lab.pk),
        )
    return lab


def lab_update(*, lab: Lab, name: str, code: str) -> Lab:
    name = name.strip()
    with audited_atomic():
        locked = lock_lab(lab.pk)
        changes = {
            field: [old, new]
            for field, old, new in (("name", locked.name, name), ("code", locked.code, code))
            if old != new
        }
        if not changes:
            return locked
        locked.name, locked.code = name, code
        save_arbitrated(locked, _lab_errors())
        record_event(LAB_UPDATED, Change(LAB, locked.public_id, changes, lab_id=locked.pk))
    return locked


def _lab_errors() -> dict[str, DomainError]:
    return {
        LAB_NAME_UNIQUE: DuplicateLab("A lab with this name already exists.", attr="name"),
        LAB_CODE_UNIQUE: DuplicateLab("A lab with this code already exists.", attr="code"),
    }


# Memberships, trusted: staff in admin, commands. The rules here hold for everybody.


def membership_create(*, lab: Lab, user: User, role: Role) -> Membership:
    """Lock order: the user, then the lab (callers that hold the lab lock took the user first)."""
    with audited_atomic():
        _lock_active_user(user)
        lock_lab(lab.pk)
        membership = Membership(lab=lab, user=user, role=role)
        save_arbitrated(membership, {MEMBERSHIP_UNIQUE: AlreadyMember(attr="username")})
        record_event(
            MEMBER_ADDED,
            Change(
                MEMBERSHIP,
                membership.public_id,
                {"user": [None, _user_id(user)], "role": [None, role]},
                lab_id=lab.pk,
            ),
        )
    return membership


def membership_set_role(*, membership: Membership, role: Role) -> Membership:
    with audited_atomic():
        locked = _locked_membership(membership)
        if locked.role == role:
            return locked
        if locked.role == Role.MANAGER:
            _keep_a_manager(locked.lab_id, leaving=Q(pk=locked.pk))
        old = locked.role
        locked.role = role
        locked.save(update_fields=["role", "updated_at"])
        user = _user_id(locked.user)
        record_event(
            MEMBER_ROLE_CHANGED,
            Change(
                MEMBERSHIP,
                locked.public_id,
                {"user": [user, user], "role": [old, role]},
                lab_id=locked.lab_id,
            ),
        )
    return locked


def membership_delete(*, membership: Membership) -> None:
    with audited_atomic():
        locked = _locked_membership(membership)
        if locked.role == Role.MANAGER:
            _keep_a_manager(locked.lab_id, leaving=Q(pk=locked.pk))
        public_id, lab_id, role = locked.public_id, locked.lab_id, locked.role
        user = _user_id(locked.user)
        _revoke_open_grant(lab_id, locked.user, LEFT_THE_LAB)
        # Before the delete: the guard at commit (labs 0006) finds no open entry of a member gone.
        _end_open_vrat_access(lab_id, locked.user, LEFT_THE_LAB)
        # #353: the register's designation goes with the membership, as the VRAT access does.
        _end_open_keeper(lab_id, locked.user, LEFT_THE_LAB)
        locked.delete()
        record_event(
            MEMBER_REMOVED,
            Change(
                MEMBERSHIP, public_id, {"user": [user, None], "role": [role, None]}, lab_id=lab_id
            ),
        )


def _locked_membership(membership: Membership) -> Membership:
    """The lab first, then the row, both locked. Gone in the meantime: NotFound."""
    lock_lab(membership.lab_id)
    locked = (
        Membership.objects.select_for_update(of=("self",))
        .select_related("user")
        .filter(pk=membership.pk)
        .first()
    )
    if locked is None:
        raise NotFound
    return locked


def _keep_a_manager(lab_id: int, *, leaving: Q, detail: str | None = None) -> None:
    """Refuse when no active manager is left once the memberships in `leaving` stop counting.

    Caller holds the lab lock, so no other change of this lab's members runs meanwhile.
    """
    managers = Membership.objects.filter(lab_id=lab_id, role=Role.MANAGER, user__is_active=True)
    if not managers.exclude(leaving).exists():
        raise LastManager(detail)


def users_deactivation_check(*, users: Collection[User]) -> None:
    """Before these users become inactive: lock their labs by pk, keep an active manager in each.

    Caller holds the users' rows locked (cultures.users.services), so no new
    membership of theirs appears meanwhile. Every lab they belong to is locked,
    whatever their role there: a promotion to manager also waits for the lab.
    Refuses the whole call when one lab would be left without an active manager.
    """
    user_ids = [user.pk for user in users]
    lab_ids = (
        Membership.objects.filter(user_id__in=user_ids)
        .order_by("lab_id")
        .values_list("lab_id", flat=True)
        .distinct()
    )
    for lab_id in list(lab_ids):
        lab = lock_lab(lab_id)
        leaving = Membership.objects.filter(lab_id=lab_id, user_id__in=user_ids)
        if leaving.filter(role=Role.MANAGER, user__is_active=True).exists():
            _keep_a_manager(lab_id, leaving=Q(user_id__in=user_ids), detail=_last_manager_of(lab))


def _last_manager_of(lab: Lab) -> str:
    return (
        f"This would leave {lab.name} ({lab.code}) without an active manager."
        " Make another member a manager first."
    )


def labs_left_without_manager(*, users: Collection[User]) -> list[Lab]:
    """The labs that deactivating these users would leave without an active manager.

    A read without locks, for forms that want to show the error before saving.
    The service (users_deactivation_check) decides under the locks.
    """
    user_ids = [user.pk for user in users]
    active_managers = Membership.objects.filter(role=Role.MANAGER, user__is_active=True)
    managed = active_managers.filter(user_id__in=user_ids).values("lab_id")
    covered = active_managers.exclude(user_id__in=user_ids).values("lab_id")
    return list(Lab.objects.filter(pk__in=managed).exclude(pk__in=covered).order_by("pk"))


# Memberships, checked: a lab manager through the API.


def member_add(*, access: Access, lab: Lab, user: User, role: Role) -> Membership:
    with audited_atomic():
        _lock_active_user(user)  # users before labs
        lock_lab(lab.pk)
        _check_grant(require_committed(access, lab.pk, Perm.MANAGE_MEMBERS), role)
        return membership_create(lab=lab, user=user, role=role)


def member_change_role(*, access: Access, membership: Membership, role: Role) -> Membership:
    with audited_atomic():
        lock_lab(membership.lab_id)
        grantor = require_committed(access, membership.lab_id, Perm.MANAGE_MEMBERS)
        _check_grant(grantor, role)
        _check_grant(grantor, _current_role(membership))
        return membership_set_role(membership=membership, role=role)


def member_remove(*, access: Access, membership: Membership) -> None:
    with audited_atomic():
        lock_lab(membership.lab_id)
        _check_grant(
            require_committed(access, membership.lab_id, Perm.MANAGE_MEMBERS),
            _current_role(membership),
        )
        membership_delete(membership=membership)


def _current_role(membership: Membership) -> Role:
    role = Membership.objects.filter(pk=membership.pk).values_list("role", flat=True).first()
    if role is None:
        raise NotFound
    return Role(role)


def _check_grant(grantor: Role, role: Role) -> None:
    """Grant only up to your own role, and touch nobody who outranks you."""
    if not may_grant(grantor, role):
        raise GrantAboveOwnRole


# Location grants (ADR 0009, amendment of 2026-10-19): who may see where a lab's regulated
# strains are stored. Proposed by one of the lab's managers, confirmed by another who is not the
# holder (#267), revoked by any of them; part of no role.


class GrantExists(DomainError):
    """A field error: the form shows it on the member."""

    default_code = "already_granted"
    default_detail = "This member may see regulated locations already."

    def __init__(self, detail: str | None = None, *, attr: str | None = "member") -> None:
        super().__init__(detail, attr=attr)


class UnknownMember(DomainError):
    default_code = "does_not_exist"
    default_detail = "Invalid membership."

    def __init__(self, detail: str | None = None, *, attr: str | None = "member") -> None:
        super().__init__(detail, attr=attr)


class GrantRevoked(DomainError):
    status_code = 409
    default_code = "grant_revoked"
    default_detail = "This grant has been revoked already."


class GrantConfirmed(DomainError):
    status_code = 409
    default_code = "grant_confirmed"
    default_detail = "This grant has been confirmed already."


class ConfirmOwnProposal(RuleViolation):
    default_code = "confirm_own_proposal"
    default_detail = "Another manager confirms a grant you proposed."


class ConfirmOwnGrant(RuleViolation):
    default_code = "confirm_own_grant"
    default_detail = "Another manager confirms a grant of your own."


def _reason(reason: str) -> str:
    text = reason.strip()
    if not text:
        raise RuleViolation("A reason is required.", code="reason_required", attr="reason")
    return text


def holds_location_grant(*, lab_id: int, user: User) -> bool:
    """Whether the user may see where the lab's regulated strains are stored, as committed
    now: an open grant, an active account and a membership of the lab. Callers that decide
    on it hold the lab lock, so a revocation at the same moment is seen in full."""
    return LocationGrant.objects.filter(
        lab_id=lab_id,
        user=user,
        confirmed_at__isnull=False,
        revoked_at__isnull=True,
        user__is_active=True,
        user__memberships__lab_id=lab_id,
    ).exists()


def location_grant_add(
    *, access: Access, lab: Lab, membership: Membership, reason: str
) -> LocationGrant:
    """A manager proposes that a member of the lab see regulated locations, with a reason. It
    reveals nothing until another manager confirms it (location_grant_confirm)."""
    reason = _reason(reason)
    with audited_atomic():
        lock_lab(lab.pk)
        require_committed(access, lab.pk, Perm.MANAGE_MEMBERS)
        member = (
            Membership.objects.filter(pk=membership.pk, lab_id=lab.pk)
            .select_related("user")
            .first()
        )
        if member is None:
            raise UnknownMember
        grant = LocationGrant(
            lab_id=lab.pk, user=member.user, granted_by=access.user, reason=reason
        )
        save_arbitrated(grant, {LOCATION_GRANT_OPEN_UNIQUE: GrantExists()})
        record_event(
            LOCATION_GRANT_ADDED,
            Change(
                LOCATION_GRANT,
                grant.public_id,
                {"user": [None, _user_id(member.user)]},
                lab_id=lab.pk,
            ),
            reason=reason,
        )
    return grant


def location_grant_confirm(*, access: Access, grant: LocationGrant, reason: str) -> LocationGrant:
    """A second manager confirms a proposed grant, with a reason (#267): not the one who
    proposed it and not its holder, so nobody lets themselves see regulated locations alone."""
    reason = _reason(reason)
    with audited_atomic():
        lock_lab(grant.lab_id)
        require_committed(access, grant.lab_id, Perm.MANAGE_MEMBERS)
        locked = _locked_grant(grant)
        if locked.confirmed_at is not None:
            raise GrantConfirmed
        if locked.granted_by_id == access.user.pk:
            raise ConfirmOwnProposal
        if locked.user_id == access.user.pk:
            raise ConfirmOwnGrant
        locked.confirmed_by, locked.confirmed_at = access.user, timezone.now()
        locked.save(update_fields=["confirmed_by", "confirmed_at", "updated_at"])
        record_event(
            LOCATION_GRANT_CONFIRMED,
            Change(
                LOCATION_GRANT,
                locked.public_id,
                {
                    "user": [None, _user_id(locked.user)],
                    "confirmed_by": [None, _user_id(access.user)],
                },
                lab_id=locked.lab_id,
            ),
            reason=reason,
        )
    return locked


def _locked_grant(grant: LocationGrant) -> LocationGrant:
    """The open grant, locked: caller holds the lab lock."""
    locked = (
        LocationGrant.objects.select_for_update(of=("self",))
        .select_related("user")
        .filter(pk=grant.pk, lab_id=grant.lab_id)
        .first()
    )
    if locked is None:
        raise NotFound
    if locked.revoked_at is not None:
        raise GrantRevoked
    return locked


def location_grant_revoke(*, access: Access, grant: LocationGrant, reason: str) -> LocationGrant:
    """A manager ends a grant, or withdraws a proposed one, with a reason. The row stays."""
    reason = _reason(reason)
    with audited_atomic():
        lock_lab(grant.lab_id)
        require_committed(access, grant.lab_id, Perm.MANAGE_MEMBERS)
        locked = _locked_grant(grant)
        _end(locked, reason)
    return locked


def _revoke_open_grant(lab_id: int, user: User, reason: str) -> None:
    """With the membership: caller holds the lab lock."""
    open_grant = (
        LocationGrant.objects.select_for_update(of=("self",))
        .select_related("user")
        .filter(lab_id=lab_id, user=user, revoked_at__isnull=True)
        .first()
    )
    if open_grant is not None:
        _end(open_grant, reason)


def location_grants_end_for_users(*, users: Collection[User], reason: str) -> int:
    """End every open location grant of these users, proposed or confirmed, before they become
    inactive (#508): activating them again brings none back, a new grant takes two managers again.

    Caller holds the users' rows locked (cultures.users.services). Locks the labs of the open
    grants by pk (users_deactivation_check took them already: taking them again changes
    nothing), then the grants. Returns how many ended.
    """
    open_grants = LocationGrant.objects.filter(
        user_id__in=[user.pk for user in users], revoked_at__isnull=True
    )
    lab_ids = sorted(set(open_grants.values_list("lab_id", flat=True)))
    if not lab_ids:
        return 0
    for lab_id in lab_ids:
        lock_lab(lab_id)
    grants = list(open_grants.select_for_update(of=("self",)).select_related("user").order_by("pk"))
    for grant in grants:
        _end(grant, reason)
    return len(grants)


def _end(grant: LocationGrant, reason: str) -> None:
    grant.revoked_at = timezone.now()
    grant.revoked_by = current_context().actor
    grant.revoke_reason = reason
    grant.save(update_fields=["revoked_at", "revoked_by", "revoke_reason", "updated_at"])
    record_event(
        LOCATION_GRANT_REVOKED,
        Change(
            LOCATION_GRANT,
            grant.public_id,
            {"user": [_user_id(grant.user), _user_id(grant.user)], "revoked": [False, True]},
            lab_id=grant.lab_id,
        ),
        reason=reason,
    )


# The VRAT access list (act 281/2002 Sb., § 14a(4), ADR 0009 amendment of 2026-11-03): who has
# access to the lab's highly risky agents. Put on it and taken off it by the lab's managers, each
# with a reason; part of no role. A manager's own entry counts only once another manager of the
# lab confirmed it (#518), as a manager's own training record. Only an active member is on it:
# leaving the lab, a deactivation and an erasure end the entry in the same transaction. Separate
# from the location grant.


class NotAMember(DomainError):
    """The same field error as an unknown or inactive user (UnknownUser)."""

    default_code = "invalid_user"
    default_detail = "No active member of this lab with this username."

    def __init__(self, detail: str | None = None, *, attr: str | None = "username") -> None:
        super().__init__(detail, attr=attr)


class AlreadyOnList(DomainError):
    default_code = "already_on_list"
    default_detail = "This member is on the VRAT access list already."

    def __init__(self, detail: str | None = None, *, attr: str | None = "username") -> None:
        super().__init__(detail, attr=attr)


class VratAccessEnded(DomainError):
    status_code = 409
    default_code = "vrat_access_ended"
    default_detail = "This entry of the VRAT access list has ended already."


class NothingToConfirm(DomainError):
    """An entry or record for another person, or one confirmed already (#518)."""

    status_code = 409
    default_code = "nothing_to_confirm"
    default_detail = "Only a manager's own entry or training waits for a confirmation, once."


class ConfirmOwnEntry(RuleViolation):
    default_code = "confirm_own_entry"
    default_detail = "Another manager of the lab confirms your own entry on the VRAT access list."


LEFT_OR_INACTIVE = "The person is no active member of this lab any more."


class ConfirmOwnTraining(RuleViolation):
    default_code = "confirm_own_training"
    default_detail = "Another manager of the lab confirms your own training."


class UnknownWorkplace(DomainError):
    default_code = "invalid_workplace"
    default_detail = "Choose a workplace of this lab."

    def __init__(self, detail: str | None = None, *, attr: str | None = "workplace") -> None:
        super().__init__(detail, attr=attr)


class TrainingRequired(RuleViolation):
    """Act 281/2002 Sb., § 14a(6): everyone with access to a VRAT is trained every year (#330)."""

    default_code = "training_required"
    default_detail = (
        "This member holds no VRAT security training of the lab from the last year: record the"
        " training first (act 281/2002 Sb., § 14a(6))."
    )

    def __init__(self, detail: str | None = None, *, attr: str | None = "username") -> None:
        super().__init__(detail, attr=attr)


def vrat_access_grant(
    *, access: Access, lab: Lab, user: User, reason: str, workplace: Workplace
) -> VratAccess:
    """A manager puts an active member of the lab on the VRAT access list of one of its
    workplaces (#329), with a reason. Only a member trained in VRAT security within the year
    (#330, selectors.is_trained) goes on it. A manager's own entry counts once a second manager
    confirmed it (vrat_access_confirm, #518).

    Lock order: the user's row (a deactivation of this user waits for us, or we see it
    inactive), then the lab (a removal of the member waits, or we see it gone)."""
    reason = _reason(reason)
    with audited_atomic():
        _lock_active_user(user)
        lock_lab(lab.pk)
        require_committed(access, lab.pk, Perm.MANAGE_MEMBERS)
        if not Membership.objects.filter(lab_id=lab.pk, user=user).exists():
            raise NotAMember
        if workplace.lab_id != lab.pk:
            raise UnknownWorkplace
        if not is_trained(user=user, lab_id=lab.pk, day=_today()):
            raise TrainingRequired
        # The list names the person and who put them on (act 281/2002 Sb. § 14a(4)); both names
        # stay on the entry through an erasure (#351).
        entry = VratAccess(
            lab_id=lab.pk,
            workplace=workplace,
            user=user,
            granted_by=access.user,
            reason=reason,
            person_name=signing_name(user, "username"),
            granted_by_name=signing_name(access.user),
        )
        save_arbitrated(entry, {VRAT_ACCESS_OPEN_UNIQUE: AlreadyOnList()})
        changes: dict[str, list[object]] = {
            "user": [None, _user_id(user)],
            "workplace": [None, str(workplace.public_id)],
        }
        if entry.awaits_confirmation:
            changes["awaits_confirmation"] = [None, True]
        record_event(
            VRAT_ACCESS_GRANTED,
            Change(VRAT_ACCESS, entry.public_id, changes, lab_id=lab.pk),
            reason=reason,
        )
    return entry


def vrat_access_confirm(*, access: Access, entry: VratAccess, reason: str) -> VratAccess:
    """A second manager confirms a manager's own entry on the VRAT access list, with a reason
    (#518, Mirek's decision of 2026-12-26): not its holder, who put themselves on. From now on it
    counts. The holder still needs a VRAT security training of the year, as at the entry. An
    entry for another person counts from when it was made and is confirmed by nobody.

    Lock order: the lab, then the entry. A removal or a deactivation of the holder takes the lab
    lock too and ends the entry, so an open entry here has an active member as its holder."""
    reason = _reason(reason)
    with audited_atomic():
        lock_lab(entry.lab_id)
        require_committed(access, entry.lab_id, Perm.MANAGE_MEMBERS)
        locked = (
            VratAccess.objects.select_for_update(of=("self",))
            .select_related("user")
            .filter(pk=entry.pk, lab_id=entry.lab_id)
            .first()
        )
        if locked is None:
            raise NotFound
        if locked.ended_at is not None:
            raise VratAccessEnded
        if not locked.awaits_confirmation:
            raise NothingToConfirm
        if locked.user_id == access.user.pk:
            raise ConfirmOwnEntry
        if not is_trained(user=locked.user, lab_id=locked.lab_id, day=_today()):
            raise TrainingRequired(attr=None)
        locked.confirmed_by, locked.confirmed_at = access.user, timezone.now()
        locked.save(update_fields=["confirmed_by", "confirmed_at", "updated_at"])
        record_event(
            VRAT_ACCESS_CONFIRMED,
            Change(
                VRAT_ACCESS,
                locked.public_id,
                {
                    "user": [_user_id(locked.user), _user_id(locked.user)],
                    "confirmed_by": [None, _user_id(access.user)],
                },
                lab_id=locked.lab_id,
            ),
            reason=reason,
        )
    return locked


def vrat_access_end(*, access: Access, entry: VratAccess, reason: str) -> VratAccess:
    """A manager takes a person off the lab's VRAT access list, with a reason. The row stays."""
    reason = _reason(reason)
    with audited_atomic():
        lock_lab(entry.lab_id)
        require_committed(access, entry.lab_id, Perm.MANAGE_MEMBERS)
        locked = (
            VratAccess.objects.select_for_update(of=("self",))
            .select_related("user")
            .filter(pk=entry.pk)
            .first()
        )
        if locked is None:
            raise NotFound
        if locked.ended_at is not None:
            raise VratAccessEnded
        _end_vrat_access(locked, reason)
    return locked


def vrat_access_end_for_users(*, users: Collection[User], reason: str) -> int:
    """End every open VRAT access entry of these users, before they become inactive or erased.

    Caller holds the users' rows locked (cultures.users.services). Locks the labs of the open
    entries by pk (users_deactivation_check took them already: taking them again changes
    nothing), then the entries. Returns how many ended.
    """
    user_ids = [user.pk for user in users]
    open_entries = VratAccess.objects.filter(user_id__in=user_ids, ended_at__isnull=True)
    lab_ids = sorted(set(open_entries.values_list("lab_id", flat=True)))
    if not lab_ids:
        return 0
    for lab_id in lab_ids:
        lock_lab(lab_id)
    entries = list(
        open_entries.select_for_update(of=("self",)).select_related("user").order_by("pk")
    )
    for entry in entries:
        _end_vrat_access(entry, reason)
    return len(entries)


def _end_open_vrat_access(lab_id: int, user: User, reason: str) -> None:
    """With the membership, at every workplace: caller holds the lab lock."""
    entries = list(
        VratAccess.objects.select_for_update(of=("self",))
        .select_related("user")
        .filter(lab_id=lab_id, user=user, ended_at__isnull=True)
        .order_by("pk")
    )
    for entry in entries:
        _end_vrat_access(entry, reason)


def _end_vrat_access(entry: VratAccess, reason: str) -> None:
    entry.ended_at = timezone.now()
    entry.ended_by = current_context().actor
    # Kept as it is now, empty for a command or a person without a recorded name: ending an access
    # is never held back for a missing name (#351).
    entry.ended_by_name = full_name(entry.ended_by) if entry.ended_by else ""
    entry.end_reason = reason
    entry.save(update_fields=["ended_at", "ended_by", "ended_by_name", "end_reason", "updated_at"])
    record_event(
        VRAT_ACCESS_ENDED,
        Change(
            VRAT_ACCESS,
            entry.public_id,
            {"user": [_user_id(entry.user), _user_id(entry.user)], "ended": [False, True]},
            lab_id=entry.lab_id,
        ),
        reason=reason,
    )


# --- Trainings (#330): act 281/2002 Sb., § 14a(6) for VRAT, act 78/2004 Sb., § 19 g) for GMO. --


class InvalidTraining(DomainError):
    default_code = "invalid"


class TrainingWithdrawn(DomainError):
    status_code = 409
    default_code = "training_withdrawn"
    default_detail = "This training was withdrawn already."


@dataclass(frozen=True)
class NewTraining:
    kind: str
    trained_on: date
    topic: str
    trainer: str


def _today() -> date:
    return czech_day(timezone.now())


def _checked_training(data: NewTraining) -> NewTraining:
    if data.kind not in TrainingKind.values:
        raise InvalidTraining("Choose what the training was about.", attr="kind")
    if data.trained_on > _today():
        raise InvalidTraining("A training is recorded once it took place.", attr="trained_on")
    topic, trainer = data.topic.strip(), data.trainer.strip()
    if not topic:
        raise InvalidTraining("Say what the training covered.", attr="topic")
    if not trainer:
        raise InvalidTraining("Name who trained.", attr="trainer")
    if len(trainer) > TRAINER_MAX:
        raise InvalidTraining("Use at most 300 characters.", code="max_length", attr="trainer")
    return NewTraining(data.kind, data.trained_on, topic, trainer)


def training_record(*, access: Access, lab: Lab, user: User, data: NewTraining) -> Training:
    """A manager records a training a member of the lab took, with its day, topic and trainer.
    The record names the person and who recorded it (#351): both need a recorded name. A
    manager's own record counts once a second manager confirmed it (training_confirm, #518)."""
    data = _checked_training(data)
    with audited_atomic():
        _lock_active_user(user)
        lock_lab(lab.pk)
        require_committed(access, lab.pk, Perm.MANAGE_MEMBERS)
        if not Membership.objects.filter(lab_id=lab.pk, user=user).exists():
            raise NotAMember
        training = Training.objects.create(
            lab_id=lab.pk,
            user=user,
            kind=data.kind,
            trained_on=data.trained_on,
            topic=data.topic,
            trainer=data.trainer,
            recorded_by=access.user,
            person_name=signing_name(user, "username"),
            recorded_by_name=signing_name(access.user),
        )
        changes: dict[str, list[object]] = {
            "user": [None, _user_id(user)],
            "kind": [None, data.kind],
            "trained_on": [None, data.trained_on.isoformat()],
        }
        if training.awaits_confirmation:
            changes["awaits_confirmation"] = [None, True]
        record_event(
            TRAINING_RECORDED, Change(TRAINING, training.public_id, changes, lab_id=lab.pk)
        )
    return training


def training_confirm(*, access: Access, training: Training, reason: str) -> Training:
    """A second manager confirms a training a manager recorded of themselves, with a reason
    (#518, Mirek's decision of 2026-12-26): not the person trained. From now on it counts. A
    record of another person counts from when it was made and is confirmed by nobody.

    Lock order as training_record: the person's row (a deactivation waits for us, or we see it
    inactive), then the lab (a removal of the member waits, or we see it gone), then the record."""
    reason = _reason(reason)
    with audited_atomic():
        active = _locked_active(training.user_id)
        lock_lab(training.lab_id)
        require_committed(access, training.lab_id, Perm.MANAGE_MEMBERS)
        locked = (
            Training.objects.select_for_update(of=("self",))
            .select_related("user")
            .filter(pk=training.pk, lab_id=training.lab_id)
            .first()
        )
        if locked is None:
            raise NotFound
        if locked.withdrawn_at is not None:
            raise TrainingWithdrawn
        if not locked.awaits_confirmation:
            raise NothingToConfirm
        if locked.user_id == access.user.pk:
            raise ConfirmOwnTraining
        if (
            not active
            or not Membership.objects.filter(lab_id=locked.lab_id, user_id=locked.user_id).exists()
        ):
            raise NotAMember(LEFT_OR_INACTIVE, attr=None)
        locked.confirmed_by, locked.confirmed_at = access.user, timezone.now()
        locked.save(update_fields=["confirmed_by", "confirmed_at", "updated_at"])
        record_event(
            TRAINING_CONFIRMED,
            Change(
                TRAINING,
                locked.public_id,
                {
                    "user": [_user_id(locked.user), _user_id(locked.user)],
                    "confirmed_by": [None, _user_id(access.user)],
                },
                lab_id=locked.lab_id,
            ),
            reason=reason,
        )
    return locked


def training_withdraw(*, access: Access, training: Training, reason: str) -> Training:
    """A manager withdraws a training recorded in error, with a reason. It never counted; the row
    stays."""
    reason = _reason(reason)
    with audited_atomic():
        lock_lab(training.lab_id)
        require_committed(access, training.lab_id, Perm.MANAGE_MEMBERS)
        locked = (
            Training.objects.select_for_update(of=("self",))
            .select_related("user")
            .filter(pk=training.pk)
            .first()
        )
        if locked is None:
            raise NotFound
        if locked.withdrawn_at is not None:
            raise TrainingWithdrawn
        locked.withdrawn_at = timezone.now()
        locked.withdrawn_by = access.user
        locked.withdrawn_by_name = full_name(access.user)
        locked.withdraw_reason = reason
        locked.save(
            update_fields=[
                "withdrawn_at",
                "withdrawn_by",
                "withdrawn_by_name",
                "withdraw_reason",
                "updated_at",
            ]
        )
        record_event(
            TRAINING_WITHDRAWN,
            Change(
                TRAINING,
                locked.public_id,
                {
                    "user": [_user_id(locked.user), _user_id(locked.user)],
                    "withdrawn": [False, True],
                },
                lab_id=locked.lab_id,
            ),
            reason=reason,
        )
    return locked


# --- The register's workplaces and keepers (#171): staff in admin, commands. -------------------


class WorkplaceTaken(DomainError):
    default_code = "workplace_taken"
    default_detail = "The lab has a workplace of this name already."

    def __init__(self, detail: str | None = None, *, attr: str | None = "name") -> None:
        super().__init__(detail, attr=attr)


class AlreadyKeeper(DomainError):
    default_code = "already_keeper"
    default_detail = "This member keeps the register already."

    def __init__(self, detail: str | None = None, *, attr: str | None = "user") -> None:
        super().__init__(detail, attr=attr)


class KeeperEnded(DomainError):
    status_code = 409
    default_code = "keeper_ended"
    default_detail = "This designation has ended already."


def workplace_create(*, lab: Lab, name: str, location: str) -> Workplace:
    """A workplace of the lab, its name and place as the permit or the notice names them (act
    281/2002 Sb., § 16 odst. 2). Never changed: another name or place is a new workplace."""
    name, location = " ".join(name.split()), location.strip()
    if not name:
        raise RuleViolation("Give the workplace's name.", attr="name")
    if not location:
        raise RuleViolation("Give where the workplace is.", attr="location")
    with audited_atomic():
        lock_lab(lab.pk)
        workplace = Workplace(lab_id=lab.pk, name=name, location=location)
        save_arbitrated(workplace, {WORKPLACE_NAME_UNIQUE: WorkplaceTaken()})
        record_event(
            WORKPLACE_CREATED,
            Change(
                "workplace",
                workplace.public_id,
                {"name": [None, name], "location": [None, location]},
                lab_id=lab.pk,
            ),
        )
    return workplace


def register_keeper_designate(*, lab: Lab, user: User, by: User, reason: str) -> RegisterKeeper:
    """Staff (`by`) designate an active member of the lab to keep its VRAT and RAT register
    (decree 474/2002 Sb., § 4 odst. 1), with a reason."""
    reason = _reason(reason)
    with audited_atomic():
        _lock_active_user(user)
        lock_lab(lab.pk)
        if not Membership.objects.filter(lab_id=lab.pk, user=user).exists():
            raise NotAMember(attr="user")
        keeper = RegisterKeeper(lab_id=lab.pk, user=user, designated_by=by, reason=reason)
        save_arbitrated(keeper, {REGISTER_KEEPER_OPEN_UNIQUE: AlreadyKeeper()})
        record_event(
            REGISTER_KEEPER_DESIGNATED,
            Change(
                "register_keeper",
                keeper.public_id,
                {"user": [None, _user_id(user)]},
                lab_id=lab.pk,
            ),
            reason=reason,
        )
    return keeper


def register_keeper_end(*, keeper: RegisterKeeper, reason: str) -> RegisterKeeper:
    """Staff end a designation, with a reason. The row stays: the lines it signed name it."""
    reason = _reason(reason)
    with audited_atomic():
        lock_lab(keeper.lab_id)
        locked = (
            RegisterKeeper.objects.select_for_update(of=("self",))
            .select_related("user")
            .filter(pk=keeper.pk)
            .first()
        )
        if locked is None:
            raise NotFound
        if locked.ended_at is not None:
            raise KeeperEnded
        _end_keeper(locked, reason)
    return locked


def _end_keeper(keeper: RegisterKeeper, reason: str) -> None:
    """Caller holds the lab lock and the keeper's row."""
    keeper.ended_at = timezone.now()
    keeper.ended_by = current_context().actor
    keeper.end_reason = reason
    keeper.save(update_fields=["ended_at", "ended_by", "end_reason", "updated_at"])
    record_event(
        REGISTER_KEEPER_ENDED,
        Change(
            "register_keeper",
            keeper.public_id,
            {"user": [_user_id(keeper.user), None]},
            lab_id=keeper.lab_id,
        ),
        reason=reason,
    )


def _end_open_keeper(lab_id: int, user: User, reason: str) -> None:
    """With the membership (#353): caller holds the lab lock."""
    keeper = (
        RegisterKeeper.objects.select_for_update(of=("self",))
        .select_related("user")
        .filter(lab_id=lab_id, user=user, ended_at__isnull=True)
        .first()
    )
    if keeper is not None:
        _end_keeper(keeper, reason)


def register_keepers_end_for_users(*, users: Collection[User], reason: str) -> int:
    """End every open register designation of these users, before they become inactive (#353):
    a designation is for an active member of the lab (decree 474/2002 Sb., § 4 odst. 1), and a
    person active again is no keeper without a new one. Caller holds the users' rows locked;
    locks the labs by pk, then the designations. Returns how many ended."""
    open_keepers = RegisterKeeper.objects.filter(
        user_id__in=[user.pk for user in users], ended_at__isnull=True
    )
    lab_ids = sorted(set(open_keepers.values_list("lab_id", flat=True)))
    if not lab_ids:
        return 0
    for lab_id in lab_ids:
        lock_lab(lab_id)
    keepers = list(
        open_keepers.select_for_update(of=("self",)).select_related("user").order_by("pk")
    )
    for keeper in keepers:
        _end_keeper(keeper, reason)
    return len(keepers)
