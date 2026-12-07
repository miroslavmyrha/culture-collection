"""Staff record the representatives of a lab's statutory body for its register books (#355,
Mirek's decision of 2026-12-07). Every save goes through the services
(cultures.lineage.services), audited with the staff user as the actor; a representative ends
once with a reason and is never deleted.
"""

from typing import TYPE_CHECKING, Any, cast

from django import forms
from django.contrib import admin
from django.http import HttpRequest

from cultures.audit.context import audit_context
from cultures.audit.models import Channel
from cultures.labs.models import Membership
from cultures.users.models import User

from . import services
from .models import StatutoryRepresentative

# django-stubs makes these generic for mypy only; at run time Django's classes take no type
# arguments and the project does not install django_stubs_ext.
if TYPE_CHECKING:
    StatutoryAdminBase = admin.ModelAdmin[StatutoryRepresentative]
    StatutoryFormBase = forms.ModelForm[StatutoryRepresentative]
else:
    StatutoryAdminBase = admin.ModelAdmin
    StatutoryFormBase = forms.ModelForm


class StatutoryForm(StatutoryFormBase):
    class Meta:
        model = StatutoryRepresentative
        fields = ("lab", "user", "reason", "end_reason")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.pk is None:
            self.fields.pop("end_reason", None)
            return
        # Recorded, a representative only ends: every other field is read only.
        for name, field in self.fields.items():
            field.disabled = name != "end_reason"
        if "end_reason" in self.fields:
            self.fields["end_reason"].required = True

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        lab, user = data.get("lab"), data.get("user")
        new = self.instance.pk is None and lab is not None and user is not None
        if new and not Membership.objects.filter(lab=lab, user=user, user__is_active=True).exists():
            self.add_error("user", "No active member of this lab.")
        return data


@admin.register(StatutoryRepresentative)
class StatutoryRepresentativeAdmin(StatutoryAdminBase):
    """Staff record a member of a lab as a representative of its statutory body, who signs the
    opening page of the lab's register books, and end it with a reason."""

    form = StatutoryForm
    list_display = ("user", "lab", "created_at", "ended_at")
    list_filter = ("lab",)

    def get_fields(
        self, request: HttpRequest, obj: StatutoryRepresentative | None = None
    ) -> tuple[str, ...]:
        # A new representative has no end yet: the add page shows no end reason.
        fields = ("lab", "user", "reason", "end_reason")
        return fields if obj is not None else fields[:-1]

    def has_delete_permission(
        self, request: HttpRequest, obj: StatutoryRepresentative | None = None
    ) -> bool:
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: StatutoryRepresentative | None = None
    ) -> bool:
        ended = obj is not None and obj.ended_at is not None
        return not ended and super().has_change_permission(request, obj)

    def save_model(
        self, request: HttpRequest, obj: StatutoryRepresentative, form: Any, change: bool
    ) -> None:
        # Only a signed-in staff user reaches the admin.
        actor = cast(User, request.user)
        with audit_context(channel=Channel.WEB, actor=actor):
            if change:
                services.statutory_end(representative=obj, reason=obj.end_reason)
                return
            created = services.statutory_designate(
                lab=obj.lab, user=obj.user, by=actor, reason=obj.reason
            )
        obj.pk, obj.public_id = created.pk, created.public_id
        obj._state.adding = False
