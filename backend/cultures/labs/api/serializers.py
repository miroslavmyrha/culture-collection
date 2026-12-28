from datetime import date
from typing import Any

from django.db.models import QuerySet
from rest_framework import serializers
from rest_framework.request import Request

from cultures.core.api import ScopedRelatedField
from cultures.labs.access import access_of
from cultures.labs.models import (
    Lab,
    LocationGrant,
    Membership,
    Training,
    TrainingKind,
    VratAccess,
    Workplace,
)
from cultures.labs.permissions import Perm, Role
from cultures.labs.selectors import training_valid_until
from cultures.users.models import User


class LabOutputSerializer(serializers.ModelSerializer[Lab]):
    """A lab and the caller's role in it (annotated by the selector, never one query per row)."""

    my_role = serializers.ChoiceField(choices=Role.choices, read_only=True)

    class Meta:
        model = Lab
        fields = ("public_id", "name", "code", "my_role")
        read_only_fields = fields


class MemberOutputSerializer(serializers.ModelSerializer[Membership]):
    username = serializers.CharField(source="user.username", read_only=True)
    first_name = serializers.CharField(source="user.first_name", read_only=True)
    last_name = serializers.CharField(source="user.last_name", read_only=True)

    class Meta:
        model = Membership
        fields = ("public_id", "username", "first_name", "last_name", "role", "created_at")
        read_only_fields = fields


def active_users(request: Request) -> QuerySet[User]:
    """Who a manager may add: any active user. Unknown and inactive give the same error."""
    return User.objects.filter(is_active=True)


class MemberCreateInputSerializer(serializers.Serializer[None]):
    # By username, resolved through a scope: a missing, an inactive and a malformed
    # username all give "Invalid user.", so the field cannot tell them apart.
    username = ScopedRelatedField(model=User, scope=active_users, slug_field="username")
    role = serializers.ChoiceField(choices=Role.choices)

    def validate_role(self, value: Any) -> Role:
        return Role(value)


class MemberRoleInputSerializer(serializers.Serializer[None]):
    role = serializers.ChoiceField(choices=Role.choices)

    def validate_role(self, value: Any) -> Role:
        return Role(value)


REASON_HELP = "Why, in a sentence. Stored for good: name no person."


class LocationGrantOutputSerializer(serializers.ModelSerializer[LocationGrant]):
    """An open grant: who may see where the lab's regulated strains are (ADR 0009). A proposal
    until a second manager confirms it (#267): `confirmed_at` null, and it reveals nothing."""

    member = serializers.UUIDField(source="membership_public_id", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    proposed_by = serializers.CharField(source="granted_by.username", read_only=True)
    confirmed_by = serializers.CharField(
        source="confirmed_by.username", read_only=True, allow_null=True, default=None
    )
    may_confirm = serializers.SerializerMethodField(
        help_text="The caller may confirm this proposal: a manager who neither proposed nor holds"
        " it. The service checks it again."
    )

    def get_may_confirm(self, grant: LocationGrant) -> bool:
        caller = self.context["request"].user.pk
        return grant.confirmed_at is None and caller not in {grant.granted_by_id, grant.user_id}

    class Meta:
        model = LocationGrant
        fields = (
            "public_id",
            "member",
            "username",
            "reason",
            "created_at",
            "proposed_by",
            "confirmed_by",
            "confirmed_at",
            "may_confirm",
        )
        read_only_fields = fields


def lab_members(request: Request) -> QuerySet[Membership]:
    """Members of any lab the caller manages: the view keeps the lab of the URL."""
    return Membership.objects.for_access(access_of(request), Perm.MANAGE_MEMBERS)


class LocationGrantInputSerializer(serializers.Serializer[None]):
    member = ScopedRelatedField(model=Membership, scope=lab_members)
    reason = serializers.CharField(help_text=REASON_HELP)


class LocationRevokeInputSerializer(serializers.Serializer[None]):
    reason = serializers.CharField(help_text=REASON_HELP)


class LocationConfirmInputSerializer(serializers.Serializer[None]):
    reason = serializers.CharField(help_text=REASON_HELP)


class VratAccessOutputSerializer(serializers.ModelSerializer[VratAccess]):
    """An entry of the lab's VRAT access list (act 281/2002 Sb., § 14a(4)): who, from when, until
    when, put on and taken off by whom and why. Open while `ended_at` is null. The usernames are
    read through the user rows; the names (`person_name`, `granted_by_name`, `ended_by_name`) are
    kept on the entry as they were and outlast an erasure (#351)."""

    username = serializers.CharField(source="user.username", read_only=True)
    first_name = serializers.CharField(source="user.first_name", read_only=True)
    last_name = serializers.CharField(source="user.last_name", read_only=True)
    granted_at = serializers.DateTimeField(source="created_at", read_only=True)
    granted_by = serializers.CharField(source="granted_by.username", read_only=True)
    # Null when nobody signed in ended it (a command deactivated the account).
    ended_by = serializers.CharField(source="ended_by.username", read_only=True, allow_null=True)
    # The workplace whose list it is on (#329); null on an entry made before #329 in a lab with no
    # workplace or several: it counts nowhere and its manager enters it again.
    workplace = serializers.UUIDField(source="workplace.public_id", read_only=True, allow_null=True)
    workplace_name = serializers.CharField(source="workplace.name", read_only=True, allow_null=True)
    # #518: a manager's own entry counts once another manager confirmed it.
    awaits_confirmation = serializers.BooleanField(
        read_only=True,
        help_text="A manager's own entry no second manager confirmed yet: it counts for nothing.",
    )
    confirmed_by = serializers.CharField(
        source="confirmed_by.username", read_only=True, allow_null=True, default=None
    )
    may_confirm = serializers.SerializerMethodField(
        help_text="The caller may confirm this entry: it waits and is not the caller's own. The"
        " service checks it again."
    )

    def get_may_confirm(self, entry: VratAccess) -> bool:
        caller = self.context["request"].user.pk
        return entry.ended_at is None and entry.awaits_confirmation and entry.user_id != caller

    class Meta:
        model = VratAccess
        fields = (
            "public_id",
            "workplace",
            "workplace_name",
            "username",
            "first_name",
            "last_name",
            "granted_at",
            "granted_by",
            "reason",
            "ended_at",
            "ended_by",
            "end_reason",
            "person_name",
            "granted_by_name",
            "ended_by_name",
            "awaits_confirmation",
            "confirmed_by",
            "confirmed_at",
            "may_confirm",
        )
        read_only_fields = fields


def managed_workplaces(request: Request) -> QuerySet[Workplace]:
    """Workplaces of any lab the caller manages: the service keeps the lab of the URL."""
    return Workplace.objects.for_access(access_of(request), Perm.MANAGE_MEMBERS)


class VratAccessInputSerializer(serializers.Serializer[None]):
    # By username, like adding a member: a missing, an inactive and a malformed username give
    # the same error, and the service gives it too for an active user who is not a member.
    username = ScopedRelatedField(model=User, scope=active_users, slug_field="username")
    # The workplace whose list the member goes on (#329).
    workplace = ScopedRelatedField(model=Workplace, scope=managed_workplaces)
    reason = serializers.CharField(help_text=REASON_HELP)


class VratAccessEndInputSerializer(serializers.Serializer[None]):
    reason = serializers.CharField(help_text=REASON_HELP)


class VratAccessConfirmInputSerializer(serializers.Serializer[None]):
    reason = serializers.CharField(help_text=REASON_HELP)


class TrainingOutputSerializer(serializers.ModelSerializer[Training]):
    """A training a person of the lab took (#330): its kind, day, topic and trainer, who recorded
    it, and `valid_until`, the last Czech day it counts (a year by the calendar). Withdrawn when
    recorded in error: then it never counted. The names stay on the row through an erasure."""

    username = serializers.CharField(source="user.username", read_only=True)
    recorded_by = serializers.CharField(source="recorded_by.username", read_only=True)
    valid_until = serializers.SerializerMethodField()
    # #518: a manager's own record counts once another manager confirmed it.
    awaits_confirmation = serializers.BooleanField(
        read_only=True,
        help_text="A manager's own record no second manager confirmed yet: it counts for nothing.",
    )
    confirmed_by = serializers.CharField(
        source="confirmed_by.username", read_only=True, allow_null=True, default=None
    )
    may_confirm = serializers.SerializerMethodField(
        help_text="The caller may confirm this record: it waits and is not the caller's own. The"
        " service checks it again."
    )

    def get_may_confirm(self, training: Training) -> bool:
        caller = self.context["request"].user.pk
        return (
            training.withdrawn_at is None
            and training.awaits_confirmation
            and training.user_id != caller
        )

    class Meta:
        model = Training
        fields = (
            "public_id",
            "username",
            "person_name",
            "kind",
            "trained_on",
            "valid_until",
            "topic",
            "trainer",
            "recorded_by",
            "recorded_by_name",
            "created_at",
            "withdrawn_at",
            "withdrawn_by_name",
            "withdraw_reason",
            "awaits_confirmation",
            "confirmed_by",
            "confirmed_at",
            "may_confirm",
        )
        read_only_fields = fields

    def get_valid_until(self, training: Training) -> date:
        return training_valid_until(training.trained_on)


class TrainingInputSerializer(serializers.Serializer[None]):
    username = ScopedRelatedField(model=User, scope=active_users, slug_field="username")
    kind = serializers.ChoiceField(choices=TrainingKind.choices)
    trained_on = serializers.DateField()
    topic = serializers.CharField(allow_blank=True, trim_whitespace=False)
    trainer = serializers.CharField(allow_blank=True, trim_whitespace=False)


class TrainingWithdrawInputSerializer(serializers.Serializer[None]):
    reason = serializers.CharField(help_text=REASON_HELP)


class TrainingConfirmInputSerializer(serializers.Serializer[None]):
    reason = serializers.CharField(help_text=REASON_HELP)
