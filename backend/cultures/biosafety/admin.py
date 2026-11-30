"""Staff record a lab's permits here and end them; nothing else changes a permit (ADR 0009).

The add form creates a row through biosafety.services; the issuer follows from
the kind. On a recorded permit every field is read-only except the end date
and its reason, and saving with an end date ends it through the service.
Permits are never deleted. Every save runs in an audit context with the
staff user as the actor.

The agents a permit covers (#170) are entered under it, with the permit or once later for a
permit recorded before #170, by their entry code of the list of the permit's kind; the service
writes them. Recorded agents are read-only: a permit with another scope is a new permit.
"""

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.forms.models import BaseInlineFormSet
from django.http import HttpRequest, HttpResponse

from cultures.audit.context import audit_context
from cultures.audit.models import Channel
from cultures.users.models import User

from . import services
from .models import (
    ISSUER_OF,
    AuthorisationKind,
    DestructionMethod,
    LabAuthorisation,
    PermitAgent,
    QuantityUnit,
)

if TYPE_CHECKING:
    AuthorisationFormBase = forms.ModelForm[LabAuthorisation]
    AuthorisationAdminBase = admin.ModelAdmin[LabAuthorisation]
    AgentFormBase = forms.ModelForm[PermitAgent]
    AgentInlineBase = admin.TabularInline[PermitAgent, LabAuthorisation]
    AgentFormSetBase = BaseInlineFormSet[PermitAgent, LabAuthorisation, Any]
else:
    AuthorisationFormBase = forms.ModelForm
    AuthorisationAdminBase = admin.ModelAdmin
    AgentFormBase = forms.ModelForm
    AgentInlineBase = admin.TabularInline
    AgentFormSetBase = BaseInlineFormSet

REASON_HELP = (
    "Why the permit ended, for example 'revoked by decision 2026-114'. Stored for good:"
    " name no person."
)


class AuthorisationForm(AuthorisationFormBase):
    class Meta:
        model = LabAuthorisation
        fields = (
            "lab",
            "kind",
            "permit_reference",
            "valid_from",
            "expires_on",
            "destruction_method",
            "ended_on",
            "end_reason",
        )
        help_texts = {
            "expires_on": "The last day of validity as the permit states it. Empty: none stated.",
            "destruction_method": (
                "For a permit to hold quarantine pests: the method of destruction its"
                " application declared. Destruction records of the lab must use it."
            ),
            "ended_on": "The day the permit stopped being valid before its expiry.",
            "end_reason": REASON_HELP,
        }

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if self.instance.pk is None:
            kind = data.get("kind")
            if kind in ISSUER_OF:
                self.instance.issuer = ISSUER_OF[AuthorisationKind(kind)]
            return data
        ended_on, reason = data.get("ended_on"), (data.get("end_reason") or "").strip()
        if ended_on and not reason:
            self.add_error("end_reason", "Say why the permit ended.")
        if reason and not ended_on:
            self.add_error("ended_on", "Enter the day the permit ended.")
        return data


class AgentForm(AgentFormBase):
    entry_code = forms.CharField(
        max_length=40,
        help_text=(
            "The entry of the list of the permit's kind, as the app writes it: 'annex-1 I.II 2'"
            " (decree 474/2002 Sb.) or 'B.2.2' (Annex II of Regulation (EU) 2019/2072)."
        ),
    )

    class Meta:
        model = PermitAgent
        fields = ("quantity", "unit")
        help_texts = {
            "quantity": "The most the lab may hold at one time, as the permit states it.",
            "unit": "The unit the permit states. Pieces are counted against the vials held.",
        }


def new_agents(formset: Any) -> list[services.NewAgent]:
    """The filled rows of the agent formset, in their order."""
    return [
        services.NewAgent(
            form.cleaned_data["entry_code"],
            Decimal(form.cleaned_data["quantity"]),
            QuantityUnit(form.cleaned_data["unit"]),
        )
        for form in formset.forms
        if form.cleaned_data and form.cleaned_data.get("entry_code")
    ]


class AgentFormSet(AgentFormSetBase):
    def clean(self) -> None:
        super().clean()
        if any(self.errors) or not self.instance.kind:
            return
        try:
            services.agents_check(AuthorisationKind(self.instance.kind), new_agents(self))
        except services.InvalidAuthorisation as refused:
            raise ValidationError(str(refused.detail)) from refused


class PermitAgentInline(AgentInlineBase):
    """The agents of the permit: entered while it has none, read only once recorded."""

    model = PermitAgent
    form = AgentForm
    formset = AgentFormSet
    can_delete = False
    verbose_name = "agent the permit covers"
    verbose_name_plural = "agents the permit covers"

    def _open(self, obj: LabAuthorisation | None) -> bool:
        return obj is None or (obj.ended_on is None and not obj.agents.exists())

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return self._open(obj)

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def get_extra(self, request: HttpRequest, obj: Any = None, **kwargs: Any) -> int:
        return 3 if self._open(obj) else 0

    def get_fields(self, request: HttpRequest, obj: Any = None) -> tuple[str, ...]:
        return (
            ("entry_code", "quantity", "unit")
            if self._open(obj)
            else ("list_entry", "quantity", "unit")
        )

    def get_readonly_fields(self, request: HttpRequest, obj: Any = None) -> list[str]:
        return [] if self._open(obj) else ["list_entry", "quantity", "unit"]


@admin.register(LabAuthorisation)
class LabAuthorisationAdmin(AuthorisationAdminBase):
    form = AuthorisationForm
    inlines = (PermitAgentInline,)
    list_display = (
        "lab",
        "kind",
        "issuer",
        "permit_reference",
        "valid_from",
        "expires_on",
        "ended_on",
    )
    list_filter = ("kind", "issuer")
    search_fields = ("permit_reference", "lab__name", "lab__code")
    ordering = ("lab__name", "kind", "-valid_from")

    def get_fields(
        self, request: HttpRequest, obj: LabAuthorisation | None = None
    ) -> tuple[str, ...]:
        if obj is None:
            return (
                "lab",
                "kind",
                "permit_reference",
                "valid_from",
                "expires_on",
                "destruction_method",
            )
        return (
            "lab",
            "kind",
            "issuer",
            "permit_reference",
            "valid_from",
            "expires_on",
            "destruction_method",
            "ended_on",
            "end_reason",
        )

    def get_readonly_fields(
        self, request: HttpRequest, obj: LabAuthorisation | None = None
    ) -> list[str]:
        if obj is None:
            return []
        fixed = [
            "lab",
            "kind",
            "issuer",
            "permit_reference",
            "valid_from",
            "expires_on",
            "destruction_method",
        ]
        return [*fixed, "ended_on", "end_reason"] if obj.ended_on is not None else fixed

    def has_delete_permission(
        self, request: HttpRequest, obj: LabAuthorisation | None = None
    ) -> bool:
        return False  # a permit that ends gets an end date (ADR 0009)

    def changeform_view(
        self,
        request: HttpRequest,
        object_id: str | None = None,
        form_url: str = "",
        extra_context: dict[str, Any] | None = None,
    ) -> HttpResponse:
        actor = request.user if isinstance(request.user, User) else None
        with audit_context(channel=Channel.WEB, actor=actor):
            return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(
        self, request: HttpRequest, obj: LabAuthorisation, form: Any, change: bool
    ) -> None:
        data = form.cleaned_data
        if not change:
            created = services.authorisation_create(
                lab=data["lab"],
                kind=AuthorisationKind(data["kind"]),
                permit_reference=data["permit_reference"],
                valid_from=data["valid_from"],
                expires_on=data.get("expires_on"),
                destruction_method=(
                    DestructionMethod(data["destruction_method"])
                    if data.get("destruction_method")
                    else None
                ),
            )
            obj.pk, obj.public_id = created.pk, created.public_id
            return
        if data.get("ended_on") and "ended_on" in form.changed_data:
            services.authorisation_end(
                authorisation=obj, ended_on=data["ended_on"], reason=data["end_reason"]
            )

    def save_formset(self, request: HttpRequest, form: Any, formset: Any, change: bool) -> None:
        """The agents go through the service: the formset only fills the admin's history."""
        formset.save(commit=False)  # fills new_objects, changed_objects and deleted_objects
        agents = new_agents(formset)
        if agents:
            services.authorisation_agents_record(authorisation=form.instance, agents=agents)
