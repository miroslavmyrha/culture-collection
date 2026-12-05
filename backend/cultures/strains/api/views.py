from functools import cached_property
from typing import Any

from django.db.models import Model, QuerySet
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from cultures.biosafety import selectors as biosafety
from cultures.biosafety.models import RestrictionKind
from cultures.core.api import ScopedReadOnlyViewSet
from cultures.core.errors import PROBLEM_CONTENT_TYPE as PROBLEM
from cultures.core.errors import ProblemSerializer
from cultures.core.exceptions import NotFound
from cultures.deposits import selectors as deposits
from cultures.deposits.api.serializers import StrainTermsOutputSerializer
from cultures.distribution import selectors as distribution
from cultures.growth.api.serializers import StrainGrowthInputSerializer
from cultures.growth.services import Growth
from cultures.labs import selectors as labs
from cultures.labs.access import access_of
from cultures.labs.models import Lab
from cultures.labs.permissions import Perm
from cultures.overview import activity
from cultures.overview.api.serializers import HistoryLineSerializer, HistoryPageSerializer
from cultures.strains import selectors, services
from cultures.strains.filters import StrainFilter
from cultures.strains.models import DeaccessionCause, FinalUse, Strain, StrainRestriction

from .serializers import (
    DeaccessionConfirmInputSerializer,
    DeaccessionInputSerializer,
    DeaccessionWithdrawInputSerializer,
    EndConfirmInputSerializer,
    EndProposeInputSerializer,
    EndWithdrawInputSerializer,
    ListDisagreementOutputSerializer,
    ListMatchOutputSerializer,
    ReclassifyInputSerializer,
    RestrictionAddInputSerializer,
    RiskGroupConfirmInputSerializer,
    RiskGroupInputSerializer,
    RiskGroupProposeInputSerializer,
    RiskGroupWithdrawInputSerializer,
    StrainDetailOutputSerializer,
    StrainListOutputSerializer,
    StrainShipmentOutputSerializer,
)

# 401, 403, 404 and 429 with the Problem body are added to every operation by core.schema.
INVALID = OpenApiResponse(
    ProblemSerializer,
    "Invalid input, an unknown taxon, a risk group 4 agent, a group above the cap of a box"
    " holding the strain's vials (risk_group_above_box_cap), or a raise of more than one step"
    " (risk_group_step_too_big), on risk_group",
)
RULE = OpenApiResponse(
    ProblemSerializer,
    "lab_authorisation_required: the lab holds no valid permit for a restriction's kind;"
    " reason_required",
)
# #174: a risk group change names its basis; a lower group takes two people.
RISK_GROUP_RULE = OpenApiResponse(
    ProblemSerializer,
    "reason_required; basis_required: the change names what the group rests on;"
    " risk_group_second_person_required: a lower group is proposed, not set;"
    " risk_group_not_lower: this is not a lower group, change it in one step",
)
RISK_GROUP_PROPOSED = OpenApiResponse(
    ProblemSerializer,
    "strain_deaccessioned; risk_group_proposed: a proposal waits",
)
RISK_GROUP_SETTLED = OpenApiResponse(
    ProblemSerializer,
    "strain_deaccessioned; risk_group_not_proposed: no proposal is open;"
    " risk_group_proposal_changed: another proposal is open than the one named;"
    " risk_group_proposal_outdated: the strain's group changed since the proposal",
)
RISK_GROUP_OWN = OpenApiResponse(
    ProblemSerializer,
    "permission_denied: confirming is a manager's; confirm_own_risk_group: the caller proposed"
    " it, a different manager confirms",
)
PROPOSED = OpenApiResponse(
    ProblemSerializer,
    "restriction_ended; end_proposed: someone proposed to end it already, a proposal waits",
)
SETTLED = OpenApiResponse(
    ProblemSerializer,
    "restriction_ended; end_not_proposed: no proposal is open; end_proposal_changed: another"
    " proposal is open than the one named",
)
OWN = OpenApiResponse(
    ProblemSerializer,
    "permission_denied: confirming is a manager's; confirm_own_end_proposal: the caller proposed"
    " it, a different manager confirms",
)
LEAVES = OpenApiResponse(
    ProblemSerializer,
    "Invalid input; final_use_required: a quarantine pest states its final use;"
    " final_use_not_applicable: only a quarantine pest does (both on final_use)",
)
LEAVE_RULE = OpenApiResponse(
    ProblemSerializer,
    "reason_required; second_person_required: the strain is regulated, propose it;"
    " deaccession_in_one_step: the strain is not regulated, deaccession it in one step",
)
LEAVE_STATE = OpenApiResponse(
    ProblemSerializer,
    "strain_deaccessioned: it left already; deaccession_proposed: a proposal waits;"
    " request_awaits_confirmation: a shipment of the strain waits for its second person",
)
DEACCESSION_SETTLED = OpenApiResponse(
    ProblemSerializer,
    "strain_deaccessioned; deaccession_not_proposed: no proposal is open;"
    " deaccession_proposal_changed: another proposal is open than the one named;"
    " deaccession_proposal_outdated: the restrictions changed since;"
    " request_awaits_confirmation",
)
DEACCESSION_OWN = OpenApiResponse(
    ProblemSerializer,
    "permission_denied: confirming is a manager's; confirm_own_deaccession: the caller proposed"
    " it, a different manager confirms",
)
LAB_PARAMETER = OpenApiParameter("lab_public_id", OpenApiTypes.UUID, OpenApiParameter.PATH)
RESTRICTION_PARAMETER = OpenApiParameter("restriction_id", OpenApiTypes.UUID, OpenApiParameter.PATH)
PAGE_PARAMETERS = [
    OpenApiParameter("limit", OpenApiTypes.INT, OpenApiParameter.QUERY, description="At most 200"),
    OpenApiParameter("offset", OpenApiTypes.INT, OpenApiParameter.QUERY),
]


def restrictions_of(items: list[dict[str, Any]]) -> list[services.RestrictionInput]:
    return [
        services.RestrictionInput(
            kind=RestrictionKind(item["kind"]),
            reference=item["reference"],
            act=item["act"],
            gmo_category=item["gmo_category"],
            diagnostic_culture=item["diagnostic_culture"],
            gmo=item["gmo"],
        )
        for item in items
    ]


# The strains of one lab, nested under it. The lab comes from the URL and is resolved
# through the caller's labs first: not a member gives 404 for every action, before any
# role check or input validation. Viewers and up read (strains.view), curators and up
# write (strains.manage); the services re-read the role under the lab lock. Strains are
# never changed in place or deleted: each change is an action with its reason. They are not
# created here either: a strain comes from an accepted deposit (deposits, ADR 0008 amendment
# of 2026-10-19), and later from the catalogue import.
# (Comments, not a docstring: a docstring becomes the description of every operation.)
@extend_schema(parameters=[LAB_PARAMETER])
class StrainViewSet(ScopedReadOnlyViewSet):
    action_perms = {
        "list": Perm.VIEW_STRAINS,
        "retrieve": Perm.VIEW_STRAINS,
        "reclassify": Perm.MANAGE_STRAINS,
        "risk_group": Perm.MANAGE_STRAINS,
        # #174: a lower risk group takes two people (ADR 0009).
        "propose_risk_group": Perm.MANAGE_STRAINS,
        "confirm_risk_group": Perm.CONFIRM_RISK_GROUP,
        "withdraw_risk_group": Perm.MANAGE_STRAINS,
        "growth": Perm.MANAGE_STRAINS,
        "add_restriction": Perm.MANAGE_STRAINS,
        # #105: a restriction ends in two steps, by two people (ADR 0009).
        "propose_end": Perm.MANAGE_STRAINS,
        "confirm_end": Perm.CONFIRM_RESTRICTION_END,
        "withdraw_end": Perm.MANAGE_STRAINS,
        # #20: one person deaccessions a strain that is not regulated, two a regulated one.
        "deaccession": Perm.MANAGE_STRAINS,
        "propose_deaccession": Perm.MANAGE_STRAINS,
        "confirm_deaccession": Perm.CONFIRM_DEACCESSION,
        "withdraw_deaccession": Perm.MANAGE_STRAINS,
        "shipments": Perm.VIEW_DISTRIBUTION,
        "history": Perm.VIEW_STRAINS,
        "terms": Perm.VIEW_TERMS,
        # #169: what the official lists say about the strain's taxon. A read, for everyone who
        # sees the strain: recording any of it is a write with a reason of its own.
        "list_matches": Perm.VIEW_STRAINS,
        # #169: where the lab's record and the official lists disagree. A manager's read.
        "list_disagreements": Perm.VIEW_LIST_DISAGREEMENTS,
    }
    filterset_class = StrainFilter

    @cached_property
    def lab(self) -> Lab:
        return labs.lab_get(access=access_of(self.request), public_id=self.kwargs["lab_public_id"])

    def get_serializer_class(self) -> type[StrainListOutputSerializer]:
        return StrainListOutputSerializer if self.action == "list" else StrainDetailOutputSerializer

    def scoped_queryset(self) -> QuerySet[Any]:
        access = access_of(self.request)
        if self.action == "list":
            return selectors.strain_list(access=access, lab=self.lab)
        if self.action in ("history", "terms", "shipments", "list_disagreements"):
            return selectors.strain_rows(access=access, lab=self.lab)
        return selectors.strain_detail(access=access, lab=self.lab)

    def has_perm(self, perm: str, obj: Model | None) -> bool:
        lab_id = obj.lab_id if isinstance(obj, Strain) else self.lab.pk
        return access_of(self.request).can(Perm(perm), lab_id)

    def get_serializer_context(self) -> dict[str, Any]:
        context = dict(super().get_serializer_context())
        # #154: the deposit a strain came from, for those who may open it (the deposit names
        # its depositor, a person's contact: deposits.view, labs.permissions).
        context["show_deposit"] = access_of(self.request).can(Perm.VIEW_DEPOSITS, self.lab.pk)
        return context

    def _detail(self, strain: Strain) -> Response:
        fresh = selectors.strain_detail(access=access_of(self.request), lab=self.lab).get(
            pk=strain.pk
        )
        # The request in the context: a proposal says whether the caller may confirm it.
        return Response(
            StrainDetailOutputSerializer(fresh, context=self.get_serializer_context()).data
        )

    def _restriction(self, strain: Strain, restriction_id: str) -> StrainRestriction:
        # Through the strain: a restriction of another strain is not found here.
        history: list[StrainRestriction] = vars(strain)["all_restrictions"]  # the prefetch
        restriction = next((r for r in history if str(r.public_id) == restriction_id), None)
        if restriction is None:
            raise NotFound
        return restriction

    @extend_schema(responses={200: ListMatchOutputSerializer(many=True)})
    @action(detail=True, methods=["get"], url_path="list-matches")  # paged, like the history
    def list_matches(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """What the official lists say about this strain's taxon (#169): the entries that match
        its name, the name of its accepted taxon, the name of any synonym of that taxon, or the
        genus of one of those, never a part of a name. Each entry says which reading of which
        list it comes from, the restriction it would give and the risk group it states.

        A suggestion only. Recording a restriction is `restrictions`, a risk group is
        `risk-group` or `risk-group-proposal`, each with a reason that goes into the trail.
        """
        strain: Strain = self.get_object()
        page = self.paginate_queryset(biosafety.list_matches(strain.taxon))
        return self.get_paginated_response(ListMatchOutputSerializer(page or [], many=True).data)

    @extend_schema(responses={200: ListDisagreementOutputSerializer(many=True)})
    @action(detail=False, methods=["get"], url_path="list-disagreements")
    def list_disagreements(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Every strain of the lab whose classification disagrees with the official lists (#169).

        A manager's read: the lists say one thing and the record another, and only a person can
        settle which is right. Three disagreements: an entry names a restriction the strain does
        not carry, the strain carries one of a kind no matching entry names, or an entry of annex
        7 of government order 361/2007 Sb. states another risk group.

        Computed at every read, so it follows every reclassification and every new reading of a
        list by itself. Settling one is a write of its own, with a reason (`restrictions`,
        `risk-group`, `risk-group-proposal`, `reclassify`).
        """
        rows = selectors.list_disagreements(access=access_of(request), lab=self.lab)
        page = self.paginate_queryset(rows)
        return self.get_paginated_response(
            [ListDisagreementOutputSerializer(row).data for row in page or []]
        )

    @extend_schema(
        request=ReclassifyInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (400, PROBLEM): INVALID,
            (422, PROBLEM): RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="reclassify")
    def reclassify(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        strain: Strain = self.get_object()  # first: 404 or 403 before the input is read
        data = ReclassifyInputSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        values = data.validated_data
        services.strain_reclassify(
            access=access_of(request),
            strain=strain,
            taxon=values["taxon"],
            identified_on=values["identified_on"],
            method=values["method"],
            reason=values["reason"],
        )
        return self._detail(strain)

    @extend_schema(
        request=RiskGroupInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (400, PROBLEM): INVALID,
            (422, PROBLEM): RISK_GROUP_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="risk-group")
    def risk_group(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Raises the risk group, or records the same one again, with the basis and the reason
        (#174). A lower group is proposed instead (risk-group-proposal)."""
        strain: Strain = self.get_object()
        data = RiskGroupInputSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        services.strain_set_risk_group(
            access=access_of(request),
            strain=strain,
            risk_group=data.validated_data["risk_group"],
            basis=data.validated_data["basis"],
            basis_entry=data.validated_data["basis_entry"],
            reason=data.validated_data["reason"],
        )
        return self._detail(strain)

    @extend_schema(
        request=RiskGroupProposeInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (400, PROBLEM): INVALID,
            (409, PROBLEM): RISK_GROUP_PROPOSED,
            (422, PROBLEM): RISK_GROUP_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="risk-group-proposal")
    def propose_risk_group(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Proposes a lower risk group, with the basis it rests on (#174, ADR 0009). Nothing
        changes for the strain until a manager other than the proposer confirms the proposal, so
        every rule still reads the higher group."""
        strain: Strain = self.get_object()
        data = RiskGroupProposeInputSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        data.is_valid(raise_exception=True)
        values = data.validated_data
        services.strain_risk_group_lower_propose(
            access=access_of(request),
            strain=strain,
            risk_group=values["risk_group"],
            basis=values["basis"],
            basis_entry=values["basis_entry"],
            reason=values["reason"],
        )
        return self._detail(strain)

    @extend_schema(
        request=RiskGroupConfirmInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (400, PROBLEM): INVALID,
            (403, PROBLEM): RISK_GROUP_OWN,
            (409, PROBLEM): RISK_GROUP_SETTLED,
        },
    )
    @action(detail=True, methods=["post"], url_path="risk-group-proposal/confirm")
    def confirm_risk_group(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """A manager other than the proposer confirms the proposal they read: the risk group
        drops now, with the proposal's basis."""
        strain: Strain = self.get_object()
        data = RiskGroupConfirmInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.strain_risk_group_lower_confirm(
            access=access_of(request), strain=strain, proposal=data.validated_data["proposal"]
        )
        return self._detail(strain)

    @extend_schema(
        request=RiskGroupWithdrawInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (409, PROBLEM): RISK_GROUP_SETTLED,
            (422, PROBLEM): RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="risk-group-proposal/withdraw")
    def withdraw_risk_group(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Withdraws the open proposal the caller read, with a reason. The group stays."""
        strain: Strain = self.get_object()
        data = RiskGroupWithdrawInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.strain_risk_group_lower_withdraw(
            access=access_of(request),
            strain=strain,
            proposal=data.validated_data["proposal"],
            reason=data.validated_data["reason"],
        )
        return self._detail(strain)

    @extend_schema(
        request=StrainGrowthInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (400, PROBLEM): INVALID,
            (422, PROBLEM): RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="growth")
    def growth(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        strain: Strain = self.get_object()
        data = StrainGrowthInputSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        values = data.validated_data
        services.strain_set_growth(
            access=access_of(request),
            strain=strain,
            growth=Growth(
                medium=values["medium"],
                temperature_low_c=values["temperature_low_c"],
                temperature_high_c=values["temperature_high_c"],
                atmosphere=values["atmosphere"],
            ),
            reason=values["reason"],
        )
        return self._detail(strain)

    @extend_schema(
        request=RestrictionAddInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (400, PROBLEM): INVALID,
            (422, PROBLEM): RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="restrictions")
    def add_restriction(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        strain: Strain = self.get_object()
        data = RestrictionAddInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        (restriction,) = restrictions_of([values])
        services.strain_restriction_add(
            access=access_of(request),
            strain=strain,
            restriction=restriction,
            reason=values["reason"],
        )
        return self._detail(strain)

    @extend_schema(
        parameters=[RESTRICTION_PARAMETER],
        request=EndProposeInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (409, PROBLEM): PROPOSED,
            (422, PROBLEM): RULE,
        },
    )
    @action(
        detail=True,
        methods=["post"],
        url_path=r"restrictions/(?P<restriction_id>[0-9a-f-]+)/end-proposal",
    )
    def propose_end(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Proposes to end a restriction, with the reason it will end with (#105). The
        restriction stays active until a manager other than the proposer confirms it."""
        strain: Strain = self.get_object()
        restriction = self._restriction(strain, kwargs["restriction_id"])
        data = EndProposeInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.strain_restriction_end_propose(
            access=access_of(request), restriction=restriction, reason=data.validated_data["reason"]
        )
        return self._detail(strain)

    @extend_schema(
        parameters=[RESTRICTION_PARAMETER],
        request=EndConfirmInputSerializer,
        responses={200: StrainDetailOutputSerializer, (403, PROBLEM): OWN, (409, PROBLEM): SETTLED},
    )
    @action(
        detail=True,
        methods=["post"],
        url_path=r"restrictions/(?P<restriction_id>[0-9a-f-]+)/end-proposal/confirm",
    )
    def confirm_end(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """A manager other than the proposer confirms the proposal they read: the restriction
        ends now, with the proposal's reason."""
        strain: Strain = self.get_object()
        restriction = self._restriction(strain, kwargs["restriction_id"])
        data = EndConfirmInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.strain_restriction_end_confirm(
            access=access_of(request),
            restriction=restriction,
            proposal=data.validated_data["proposal"],
        )
        return self._detail(strain)

    @extend_schema(
        parameters=[RESTRICTION_PARAMETER],
        request=EndWithdrawInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (409, PROBLEM): SETTLED,
            (422, PROBLEM): RULE,
        },
    )
    @action(
        detail=True,
        methods=["post"],
        url_path=r"restrictions/(?P<restriction_id>[0-9a-f-]+)/end-proposal/withdraw",
    )
    def withdraw_end(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Withdraws the open proposal the caller read, with a reason. The restriction stays."""
        strain: Strain = self.get_object()
        restriction = self._restriction(strain, kwargs["restriction_id"])
        data = EndWithdrawInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.strain_restriction_end_withdraw(
            access=access_of(request),
            restriction=restriction,
            proposal=data.validated_data["proposal"],
            reason=data.validated_data["reason"],
        )
        return self._detail(strain)

    @staticmethod
    def _leaving(values: dict[str, Any]) -> services.Deaccession:
        final_use = values["final_use"]
        return services.Deaccession(
            cause=DeaccessionCause(values["cause"]),
            reason=values["reason"],
            final_use=FinalUse(final_use) if final_use else None,
        )

    @extend_schema(
        request=DeaccessionInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (400, PROBLEM): LEAVES,
            (409, PROBLEM): LEAVE_STATE,
            (422, PROBLEM): LEAVE_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="deaccession")
    def deaccession(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """The strain leaves the collection, with the cause and the reason (#20): its open
        requests are cancelled and its vials still held are marked for destruction. The strain,
        its number and its history stay. A regulated strain is proposed instead."""
        strain: Strain = self.get_object()
        data = DeaccessionInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.strain_deaccession(
            access=access_of(request), strain=strain, data=self._leaving(data.validated_data)
        )
        return self._detail(strain)

    @extend_schema(
        request=DeaccessionInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (400, PROBLEM): LEAVES,
            (409, PROBLEM): LEAVE_STATE,
            (422, PROBLEM): LEAVE_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="deaccession-proposal")
    def propose_deaccession(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Proposes to deaccession a regulated strain (#20, ADR 0009). Nothing changes for it
        until a manager other than the proposer confirms the proposal."""
        strain: Strain = self.get_object()
        data = DeaccessionInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.strain_deaccession_propose(
            access=access_of(request), strain=strain, data=self._leaving(data.validated_data)
        )
        return self._detail(strain)

    @extend_schema(
        request=DeaccessionConfirmInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (403, PROBLEM): DEACCESSION_OWN,
            (409, PROBLEM): DEACCESSION_SETTLED,
        },
    )
    @action(detail=True, methods=["post"], url_path="deaccession-proposal/confirm")
    def confirm_deaccession(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """A manager other than the proposer confirms the proposal they read: the strain leaves
        now, with the proposal's cause, reason and final use."""
        strain: Strain = self.get_object()
        data = DeaccessionConfirmInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.strain_deaccession_confirm(
            access=access_of(request), strain=strain, proposal=data.validated_data["proposal"]
        )
        return self._detail(strain)

    @extend_schema(
        request=DeaccessionWithdrawInputSerializer,
        responses={
            200: StrainDetailOutputSerializer,
            (409, PROBLEM): DEACCESSION_SETTLED,
            (422, PROBLEM): RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="deaccession-proposal/withdraw")
    def withdraw_deaccession(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Withdraws the open proposal the caller read, with a reason. The strain stays."""
        strain: Strain = self.get_object()
        data = DeaccessionWithdrawInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.strain_deaccession_withdraw(
            access=access_of(request),
            strain=strain,
            proposal=data.validated_data["proposal"],
            reason=data.validated_data["reason"],
        )
        return self._detail(strain)

    @extend_schema(
        parameters=PAGE_PARAMETERS, responses={200: StrainShipmentOutputSerializer(many=True)}
    )
    @action(detail=True, methods=["get"], url_path="shipments")
    def shipments(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Where the strain's distributed vials went, oldest shipment first, a page at a time
        (#20): the request, the institution, when and how many vials. Names no person."""
        strain: Strain = self.get_object()
        rows = distribution.strain_shipments(access=access_of(request), strain=strain)
        page = self.paginate_queryset(rows) or []
        return self.get_paginated_response([StrainShipmentOutputSerializer(r).data for r in page])

    @extend_schema(parameters=PAGE_PARAMETERS, responses={200: HistoryPageSerializer})
    @action(detail=True, methods=["get"], url_path="history")
    def history(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Everything that happened to the strain that the person may read, newest first, one
        line each, a page at a time: the rules of the activity on Home (overview.activity). A
        line names its subject and the actor's pseudonymous label, never a location or a
        person's data."""
        strain: Strain = self.get_object()
        access = access_of(request)
        page = self.paginate_queryset(activity.strain_history(access=access, strain=strain))
        rows = activity.lines(page or [], access=access)
        return self.get_paginated_response([HistoryLineSerializer(row).data for row in rows])

    @extend_schema(responses={200: StrainTermsOutputSerializer})
    @action(detail=True, methods=["get"], url_path="terms")
    def terms(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """The strain's terms of use, every version newest first, with the MTA each names. The
        deposit they belong to only for a reader who may open deposits."""
        strain: Strain = self.get_object()
        access = access_of(request)
        versions = list(deposits.strain_terms(access=access, strain=strain))
        deposit = versions[0].deposit.public_id if versions else None
        shown = deposit if access.can(Perm.VIEW_DEPOSITS, strain.lab_id) else None
        data = {"deposit": shown, "versions": versions}
        return Response(StrainTermsOutputSerializer(data).data)
