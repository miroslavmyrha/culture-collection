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
from django.core.exceptions import PermissionDenied, ValidationError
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
    DiagnosticDesignation,
    GmoAuthorisation,
    GmoOrganism,
    GmoPermitRenewal,
    HealthNotice,
    LabAuthorisation,
    LabGmo,
    PermitAgent,
    QuantityUnit,
    RatNotice,
)

if TYPE_CHECKING:
    AuthorisationFormBase = forms.ModelForm[LabAuthorisation]
    AuthorisationAdminBase = admin.ModelAdmin[LabAuthorisation]
    AgentFormBase = forms.ModelForm[PermitAgent]
    AgentInlineBase = admin.TabularInline[PermitAgent, LabAuthorisation]
    AgentFormSetBase = BaseInlineFormSet[PermitAgent, LabAuthorisation, Any]
    NoticeFormBase = forms.ModelForm[RatNotice]
    NoticeAdminBase = admin.ModelAdmin[RatNotice]
    DesignationFormBase = forms.ModelForm[DiagnosticDesignation]
    DesignationAdminBase = admin.ModelAdmin[DiagnosticDesignation]
    GmoFormBase = forms.ModelForm[GmoAuthorisation]
    GmoAdminBase = admin.ModelAdmin[GmoAuthorisation]
    GmoOrganismAdminBase = admin.ModelAdmin[GmoOrganism]
    GmoOrganismFormBase = forms.ModelForm[GmoOrganism]
    LabGmoAdminBase = admin.ModelAdmin[LabGmo]
    RenewalAdminBase = admin.ModelAdmin[GmoPermitRenewal]
    HealthFormBase = forms.ModelForm[HealthNotice]
    HealthAdminBase = admin.ModelAdmin[HealthNotice]
else:
    HealthFormBase = forms.ModelForm
    HealthAdminBase = admin.ModelAdmin
    AuthorisationFormBase = forms.ModelForm
    AuthorisationAdminBase = admin.ModelAdmin
    AgentFormBase = forms.ModelForm
    AgentInlineBase = admin.TabularInline
    AgentFormSetBase = BaseInlineFormSet
    NoticeFormBase = forms.ModelForm
    NoticeAdminBase = admin.ModelAdmin
    DesignationFormBase = forms.ModelForm
    DesignationAdminBase = admin.ModelAdmin
    GmoFormBase = forms.ModelForm
    GmoAdminBase = admin.ModelAdmin
    GmoOrganismAdminBase = admin.ModelAdmin
    GmoOrganismFormBase = forms.ModelForm
    LabGmoAdminBase = admin.ModelAdmin
    RenewalAdminBase = admin.ModelAdmin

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
            "expires_on": (
                "The last day of validity as the permit states it. Required for a permit to hold"
                " quarantine pests, which is granted for a limited period; empty for a VRAT"
                " permit that states none."
            ),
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
                self._check_new(AuthorisationKind(kind), data)
            return data
        ended_on, reason = data.get("ended_on"), (data.get("end_reason") or "").strip()
        if ended_on and not reason:
            self.add_error("end_reason", "Say why the permit ended.")
        if reason and not ended_on:
            self.add_error("ended_on", "Enter the day the permit ended.")
        return data

    def _check_new(self, kind: AuthorisationKind, data: dict[str, Any]) -> None:
        """The service's refusal of a new permit on its field (a quarantine pest's permit
        without its last day, #394), before the save."""
        if self.has_error("permit_reference") or self.has_error("valid_from"):
            return
        method = data.get("destruction_method")
        try:
            services.authorisation_check(
                kind=kind,
                permit_reference=data.get("permit_reference") or "",
                valid_from=data["valid_from"],
                expires_on=data.get("expires_on"),
                destruction_method=DestructionMethod(method) if method else None,
            )
        except services.InvalidAuthorisation as refused:
            field = refused.attr if refused.attr in self.fields else None
            self.add_error(field, str(refused.detail))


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


def _in_audit(request: HttpRequest) -> Any:
    actor = request.user if isinstance(request.user, User) else None
    return audit_context(channel=Channel.WEB, actor=actor)


def _codes(text: str) -> list[str]:
    """One entry code a line, blank lines left out."""
    return [line.strip() for line in text.splitlines() if line.strip()]


class NoticeForm(NoticeFormBase):
    """A RAT notice (#181): the agents are entered with it, one entry code a line; afterwards
    only its end."""

    agents = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 4}),
        required=False,
        help_text=(
            "The RAT the notice names, one entry of annex 2 of decree 474/2002 Sb. a line, as"
            " the app writes it: 'annex-2 I.II 3'."
        ),
    )

    class Meta:
        model = RatNotice
        fields = ("lab", "workplace", "notified_on", "reference", "ended_on", "end_reason")
        help_texts = {
            "notified_on": "The day the notice reached SÚJB. Its agents are handled from the"
            " 14th day after it.",
            "reference": "SÚJB's reference of the notice.",
            "end_reason": "Why the notice ended, for example 'entered in error'. Name no person.",
        }

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if self.instance.pk is None:
            try:
                services.rat_notice_check(_codes(data.get("agents") or ""))
            except services.InvalidNotice as refused:
                self.add_error("agents", str(refused.detail))
        return data


@admin.register(RatNotice)
class RatNoticeAdmin(NoticeAdminBase):
    form = NoticeForm
    list_display = ("lab", "workplace", "reference", "notified_on", "ended_on")
    search_fields = ("reference", "lab__name", "lab__code")
    ordering = ("lab__name", "-notified_on")

    def get_fields(self, request: HttpRequest, obj: RatNotice | None = None) -> tuple[str, ...]:
        if obj is None:
            return ("lab", "workplace", "notified_on", "reference", "agents")
        return ("lab", "workplace", "notified_on", "reference", "covers", "ended_on", "end_reason")

    def get_readonly_fields(self, request: HttpRequest, obj: RatNotice | None = None) -> list[str]:
        if obj is None:
            return []
        fixed = ["lab", "workplace", "notified_on", "reference", "covers"]
        return [*fixed, "ended_on", "end_reason"] if obj.ended_on is not None else fixed

    @admin.display(description="agents the notice covers")
    def covers(self, obj: RatNotice) -> str:
        agents = obj.agents.select_related("list_entry").order_by("pk")
        return ", ".join(a.list_entry.code for a in agents)

    def has_delete_permission(self, request: HttpRequest, obj: RatNotice | None = None) -> bool:
        return False

    def changeform_view(
        self,
        request: HttpRequest,
        object_id: str | None = None,
        form_url: str = "",
        extra_context: dict[str, Any] | None = None,
    ) -> HttpResponse:
        with _in_audit(request):
            return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(self, request: HttpRequest, obj: RatNotice, form: Any, change: bool) -> None:
        data = form.cleaned_data
        if not change:
            created = services.rat_notice_create(
                lab=data["lab"],
                workplace=data["workplace"],
                notified_on=data["notified_on"],
                reference=data["reference"],
                agents=_codes(data.get("agents") or ""),
            )
            obj.pk, obj.public_id = created.pk, created.public_id
            return
        if data.get("ended_on") and "ended_on" in form.changed_data:
            services.rat_notice_end(
                notice=obj, ended_on=data["ended_on"], reason=data.get("end_reason") or ""
            )


class HealthNoticeForm(HealthFormBase):
    """A notice to the public health authority (#184); afterwards only its end."""

    class Meta:
        model = HealthNotice
        fields = (
            "lab",
            "workplace",
            "notified_on",
            "reference",
            "authority",
            "highest_group",
            "ended_on",
            "end_reason",
        )
        help_texts = {
            "notified_on": "The day the notice reached the authority. Strains of its groups are"
            " used from the 30th day after it.",
            "reference": "The authority's reference of the notice.",
            "authority": "The public health authority, for example 'KHS Jihomoravského kraje'.",
            "highest_group": "The highest risk group the notice covers: 2, 3 or 4.",
            "end_reason": "Why the notice ended, for example 'entered in error'. Name no person.",
        }


@admin.register(HealthNotice)
class HealthNoticeAdmin(HealthAdminBase):
    form = HealthNoticeForm
    list_display = ("lab", "workplace", "authority", "reference", "notified_on", "highest_group")
    search_fields = ("reference", "authority", "lab__name", "lab__code")
    ordering = ("lab__name", "-notified_on")
    FIXED = ("lab", "workplace", "notified_on", "reference", "authority", "highest_group")

    def get_fields(self, request: HttpRequest, obj: HealthNotice | None = None) -> tuple[str, ...]:
        return self.FIXED if obj is None else (*self.FIXED, "ended_on", "end_reason")

    def get_readonly_fields(
        self, request: HttpRequest, obj: HealthNotice | None = None
    ) -> list[str]:
        if obj is None:
            return []
        fixed = list(self.FIXED)
        return [*fixed, "ended_on", "end_reason"] if obj.ended_on is not None else fixed

    def has_delete_permission(self, request: HttpRequest, obj: HealthNotice | None = None) -> bool:
        return False

    def changeform_view(
        self,
        request: HttpRequest,
        object_id: str | None = None,
        form_url: str = "",
        extra_context: dict[str, Any] | None = None,
    ) -> HttpResponse:
        with _in_audit(request):
            return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(self, request: HttpRequest, obj: HealthNotice, form: Any, change: bool) -> None:
        data = form.cleaned_data
        if not change:
            created = services.health_notice_create(
                lab=data["lab"],
                workplace=data["workplace"],
                notified_on=data["notified_on"],
                reference=data["reference"],
                authority=data["authority"],
                highest_group=data["highest_group"],
            )
            obj.pk, obj.public_id = created.pk, created.public_id
            return
        if data.get("ended_on") and "ended_on" in form.changed_data:
            services.health_notice_end(
                notice=obj, ended_on=data["ended_on"], reason=data.get("end_reason") or ""
            )


@admin.register(DiagnosticDesignation)
class DiagnosticDesignationAdmin(DesignationAdminBase):
    list_display = ("lab", "workplace", "basis", "valid_from", "ended_on")
    ordering = ("lab__name", "-valid_from")
    fields = ("lab", "workplace", "basis", "valid_from", "ended_on", "end_reason")

    def get_readonly_fields(
        self, request: HttpRequest, obj: DiagnosticDesignation | None = None
    ) -> list[str]:
        if obj is None:
            return ["ended_on", "end_reason"]
        fixed = ["lab", "workplace", "basis", "valid_from"]
        return [*fixed, "ended_on", "end_reason"] if obj.ended_on is not None else fixed

    def has_delete_permission(
        self, request: HttpRequest, obj: DiagnosticDesignation | None = None
    ) -> bool:
        return False

    def changeform_view(
        self,
        request: HttpRequest,
        object_id: str | None = None,
        form_url: str = "",
        extra_context: dict[str, Any] | None = None,
    ) -> HttpResponse:
        with _in_audit(request):
            return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(
        self, request: HttpRequest, obj: DiagnosticDesignation, form: Any, change: bool
    ) -> None:
        data = form.cleaned_data
        if not change:
            created = services.diagnostic_designation_create(
                lab=data["lab"],
                workplace=data["workplace"],
                basis=data["basis"],
                valid_from=data["valid_from"],
            )
            obj.pk, obj.public_id = created.pk, created.public_id
            return
        if data.get("ended_on") and "ended_on" in form.changed_data:
            services.diagnostic_designation_end(
                designation=obj, ended_on=data["ended_on"], reason=data.get("end_reason") or ""
            )


# --- #182: GMO authorisations ------------------------------------------------------------------


def _gmos(text: str) -> list[services.NewGmo]:
    """One GMO a line, "name | category"; blank lines left out. A line without a category reads
    as category 0, which the service refuses with its sentence."""
    found = []
    for line in text.splitlines():
        if not line.strip():
            continue
        name, _, category = line.rpartition("|") if "|" in line else (line, "", "")
        found.append(
            services.NewGmo(name.strip(), int(category) if category.strip().isdigit() else 0)
        )
    return found


def _new_gmo_authorisation(data: dict[str, Any]) -> services.NewGmoAuthorisation:
    return services.NewGmoAuthorisation(
        kind=data.get("kind") or "",
        category=data.get("category") or 0,
        reference=data.get("reference") or "",
        filed_on=data["filed_on"],
        organisms=_gmos(data.get("organisms") or ""),
        consent_on=data.get("consent_on"),
        effective_on=data.get("effective_on"),
        expires_on=data.get("expires_on"),
    )


class GmoAuthorisationForm(GmoFormBase):
    """A GMO authorisation (#182): its GMOs are entered with it, one "name | category" a line,
    each one of the lab's list (written there when new), and a category 2 notification's
    consent with it; afterwards only its end (decision of 2026-12-03)."""

    organisms = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 4}),
        required=False,
        help_text=(
            "The GMOs it covers, one a line as the notification or permit names them, with the"
            " risk category from the risk assessment: 'E. coli K-12 pUC19-gfp | 1'."
        ),
    )

    class Meta:
        model = GmoAuthorisation
        fields = (
            "lab",
            "workplace",
            "kind",
            "category",
            "reference",
            "filed_on",
            "consent_on",
            "effective_on",
            "expires_on",
            "ended_on",
            "end_reason",
        )
        help_texts = {
            "category": "1 or 2 for a notification, 3 or 4 for a permit (act 78/2004 Sb.,"
            " § 16(2)).",
            "filed_on": "The day the notification or the permit application was filed with the"
            " ministry. A category 2 notification covers its GMOs from its 45th day, the filing"
            " day being day 1.",
            "consent_on": "Category 2 only: the day the ministry consented to an earlier start,"
            " entered with the notification.",
            "effective_on": "A permit only: the day it took legal effect.",
            "expires_on": "A permit only: its last day.",
            "end_reason": "Why it ended, for example 'entered in error'. Name no person.",
        }

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if self.instance.pk is None and data.get("filed_on"):
            try:
                services.gmo_authorisation_check(_new_gmo_authorisation(data))
            except services.InvalidGmoAuthorisation as refused:
                field = (refused.attr or "").split(".")[0] or None
                self.add_error(field if field in self.fields else None, str(refused.detail))
        return data


@admin.register(GmoAuthorisation)
class GmoAuthorisationAdmin(GmoAdminBase):
    form = GmoAuthorisationForm
    list_display = ("lab", "workplace", "kind", "category", "reference", "filed_on", "ended_on")
    search_fields = ("reference", "lab__name", "lab__code")
    ordering = ("lab__name", "-filed_on")
    FIXED = (
        "lab",
        "workplace",
        "kind",
        "category",
        "reference",
        "filed_on",
        "effective_on",
        "expires_on",
        "covers",
    )

    def get_fields(
        self, request: HttpRequest, obj: GmoAuthorisation | None = None
    ) -> tuple[str, ...]:
        if obj is None:
            return (*self.FIXED[:6], "consent_on", "effective_on", "expires_on", "organisms")
        return (*self.FIXED, "consent_on", "ended_on", "end_reason")

    def get_readonly_fields(
        self, request: HttpRequest, obj: GmoAuthorisation | None = None
    ) -> list[str]:
        if obj is None:
            return []
        fixed = [*self.FIXED, "consent_on"]
        return [*fixed, "ended_on", "end_reason"] if obj.ended_on is not None else fixed

    @admin.display(description="GMOs it covers")
    def covers(self, obj: GmoAuthorisation) -> str:
        organisms = obj.organisms.select_related("gmo").order_by("pk")
        return ", ".join(f"{o.gmo.name} ({o.category})" for o in organisms)

    def has_delete_permission(
        self, request: HttpRequest, obj: GmoAuthorisation | None = None
    ) -> bool:
        return False

    def changeform_view(
        self,
        request: HttpRequest,
        object_id: str | None = None,
        form_url: str = "",
        extra_context: dict[str, Any] | None = None,
    ) -> HttpResponse:
        with _in_audit(request):
            return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(
        self, request: HttpRequest, obj: GmoAuthorisation, form: Any, change: bool
    ) -> None:
        data = form.cleaned_data
        if not change:
            created = services.gmo_authorisation_create(
                lab=data["lab"], workplace=data["workplace"], data=_new_gmo_authorisation(data)
            )
            obj.pk, obj.public_id = created.pk, created.public_id
            return
        if data.get("ended_on") and "ended_on" in form.changed_data:
            services.gmo_authorisation_end(
                authorisation=obj, ended_on=data["ended_on"], reason=data.get("end_reason") or ""
            )


class GmoOrganismForm(GmoOrganismFormBase):
    """A GMO a notified workplace takes by its risk assessment: named as the assessment names
    it, one of the lab's list (written there when new)."""

    name = forms.CharField(
        max_length=200, required=False, help_text="As the risk assessment names it."
    )

    class Meta:
        model = GmoOrganism
        fields = ("authorisation", "risk_assessment", "added_on")


@admin.register(GmoOrganism)
class GmoOrganismAdmin(GmoOrganismAdminBase):
    """A GMO of category 1 a notified workplace takes by a risk assessment (§ 16a(4)); the GMOs an
    authorisation itself names come with it. Never changed."""

    form = GmoOrganismForm
    list_display = ("gmo", "category", "authorisation", "added_on", "risk_assessment")
    search_fields = ("gmo__name", "authorisation__reference")

    def get_fields(self, request: HttpRequest, obj: GmoOrganism | None = None) -> tuple[str, ...]:
        if obj is None:
            return ("authorisation", "name", "risk_assessment", "added_on")
        return ("authorisation", "gmo", "category", "risk_assessment", "added_on")

    def get_readonly_fields(
        self, request: HttpRequest, obj: GmoOrganism | None = None
    ) -> list[str]:
        return (
            []
            if obj is None
            else ["authorisation", "gmo", "category", "risk_assessment", "added_on"]
        )

    def has_delete_permission(self, request: HttpRequest, obj: GmoOrganism | None = None) -> bool:
        return False

    def changeform_view(
        self,
        request: HttpRequest,
        object_id: str | None = None,
        form_url: str = "",
        extra_context: dict[str, Any] | None = None,
    ) -> HttpResponse:
        with _in_audit(request):
            return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(self, request: HttpRequest, obj: GmoOrganism, form: Any, change: bool) -> None:
        if change:
            return
        data = form.cleaned_data
        created = services.gmo_organism_add(
            authorisation=data["authorisation"],
            name=data.get("name") or "",
            risk_assessment=data.get("risk_assessment") or "",
            added_on=data["added_on"],
        )
        obj.pk, obj.public_id = created.pk, created.public_id


@admin.register(LabGmo)
class LabGmoAdmin(LabGmoAdminBase):
    """The lab's list of GMOs (#182), read only: a GMO joins it with an authorisation or a risk
    assessment, and is never renamed or deleted."""

    list_display = ("name", "lab")
    search_fields = ("name", "lab__name", "lab__code")
    ordering = ("lab__name", "name")

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: LabGmo | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: LabGmo | None = None) -> bool:
        return False

    def save_model(self, request: HttpRequest, obj: LabGmo, form: Any, change: bool) -> None:
        """Never reached: the admin neither adds nor changes. A GMO joins the list through
        services.gmo_authorisation_create or gmo_organism_add, with their events."""
        raise PermissionDenied


@admin.register(GmoPermitRenewal)
class GmoPermitRenewalAdmin(RenewalAdminBase):
    """A GMO permit's renewal request, then the ministry's decision on it, once (§ 16c(4))."""

    list_display = ("authorisation", "requested_on", "decided_on", "renewed_until")
    fields = ("authorisation", "requested_on", "decided_on", "renewed_until")

    def get_readonly_fields(
        self, request: HttpRequest, obj: GmoPermitRenewal | None = None
    ) -> list[str]:
        if obj is None:
            return ["decided_on", "renewed_until"]
        fixed = ["authorisation", "requested_on"]
        return [*fixed, "decided_on", "renewed_until"] if obj.decided_on is not None else fixed

    def has_delete_permission(
        self, request: HttpRequest, obj: GmoPermitRenewal | None = None
    ) -> bool:
        return False

    def changeform_view(
        self,
        request: HttpRequest,
        object_id: str | None = None,
        form_url: str = "",
        extra_context: dict[str, Any] | None = None,
    ) -> HttpResponse:
        with _in_audit(request):
            return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(
        self, request: HttpRequest, obj: GmoPermitRenewal, form: Any, change: bool
    ) -> None:
        data = form.cleaned_data
        if not change:
            created = services.gmo_permit_renewal_request(
                authorisation=data["authorisation"], requested_on=data["requested_on"]
            )
            obj.pk, obj.public_id = created.pk, created.public_id
            return
        if data.get("decided_on") and "decided_on" in form.changed_data:
            services.gmo_permit_renewal_decide(
                renewal=obj, decided_on=data["decided_on"], renewed_until=data.get("renewed_until")
            )
