from datetime import date
from functools import cached_property
from typing import Any

from django.db.models import Model, QuerySet
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from cultures.biosafety import selectors, services
from cultures.biosafety.models import (
    DiagnosticDesignation,
    GmoAuthorisation,
    HealthNotice,
    LabAuthorisation,
    LabGmo,
    RatNotice,
)
from cultures.biosafety.policy import permit_today
from cultures.core.api import ScopedReadOnlyViewSet
from cultures.core.errors import PROBLEM_CONTENT_TYPE as PROBLEM
from cultures.core.errors import ProblemSerializer
from cultures.labs import selectors as labs
from cultures.labs.access import access_of
from cultures.labs.models import Lab
from cultures.labs.permissions import Perm

from .serializers import (
    DiagnosticDesignationOutputSerializer,
    GmoAuthorisationOutputSerializer,
    GmoFinalReportInputSerializer,
    HealthNoticeOutputSerializer,
    LabGmoOutputSerializer,
    LabPermitOutputSerializer,
    RatNoticeOutputSerializer,
)

LAB_PARAMETER = OpenApiParameter("lab_public_id", OpenApiTypes.UUID, OpenApiParameter.PATH)


# The lab's permits (ADR 0009, Lab authorisation), read only: staff record and end them in
# Django admin. Managers read them (biosafety.view_permits); a member of another role gets 403
# on the list and 404 on a single permit (the rows are scoped by the permission, like deposits),
# a non-member 404 on both. All of them in one answer, not paged: a lab holds a few permits per
# kind, and a page would cut the history from what expires soon. Each row says where it stands
# on today's Czech day (policy.permit_today), the same day for every row of the answer.
# (Comments, not a docstring: a docstring becomes the description of every operation.)
@extend_schema(parameters=[LAB_PARAMETER])
class PermitViewSet(ScopedReadOnlyViewSet):
    action_perms = {"list": Perm.VIEW_LAB_PERMITS, "retrieve": Perm.VIEW_LAB_PERMITS}
    serializer_class = LabPermitOutputSerializer
    pagination_class = None

    @cached_property
    def lab(self) -> Lab:
        return labs.lab_get(access=access_of(self.request), public_id=self.kwargs["lab_public_id"])

    @cached_property
    def today(self) -> date:
        return permit_today()

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.permit_list(access=access_of(self.request), lab=self.lab, today=self.today)

    def get_serializer_context(self) -> dict[str, Any]:
        return {**super().get_serializer_context(), "today": self.today}

    def has_perm(self, perm: str, obj: Model | None) -> bool:
        lab_id = obj.lab_id if isinstance(obj, LabAuthorisation) else self.lab.pk
        return access_of(self.request).can(Perm(perm), lab_id)


# The lab's RAT notices to SÚJB (#181), read like the permits: managers, all in one answer.
@extend_schema(parameters=[LAB_PARAMETER])
class RatNoticeViewSet(PermitViewSet):
    serializer_class = RatNoticeOutputSerializer  # type: ignore[assignment]

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.rat_notice_list(access=access_of(self.request), lab=self.lab)

    def has_perm(self, perm: str, obj: Model | None) -> bool:
        lab_id = obj.lab_id if isinstance(obj, RatNotice) else self.lab.pk
        return access_of(self.request).can(Perm(perm), lab_id)


# The lab's designations as a reference or diagnostic laboratory (#181), read like the permits.
@extend_schema(parameters=[LAB_PARAMETER])
class DiagnosticDesignationViewSet(PermitViewSet):
    serializer_class = DiagnosticDesignationOutputSerializer  # type: ignore[assignment]

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.designation_list(access=access_of(self.request), lab=self.lab)

    def has_perm(self, perm: str, obj: Model | None) -> bool:
        lab_id = obj.lab_id if isinstance(obj, DiagnosticDesignation) else self.lab.pk
        return access_of(self.request).can(Perm(perm), lab_id)


# The lab's authorisations for contained use of GMOs (#182), read like the permits.
@extend_schema(parameters=[LAB_PARAMETER])
class GmoAuthorisationViewSet(PermitViewSet):
    action_perms = {
        "list": Perm.VIEW_LAB_PERMITS,
        "retrieve": Perm.VIEW_LAB_PERMITS,
        "final_report": Perm.APPROVE_REGULATED,
    }
    serializer_class = GmoAuthorisationOutputSerializer  # type: ignore[assignment]

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.gmo_authorisation_list(access=access_of(self.request), lab=self.lab)

    def has_perm(self, perm: str, obj: Model | None) -> bool:
        lab_id = obj.lab_id if isinstance(obj, GmoAuthorisation) else self.lab.pk
        return access_of(self.request).can(Perm(perm), lab_id)

    # #354: a manager records the final report sent to the ministry (act 78/2004 Sb., § 19 d)).
    @extend_schema(
        request=GmoFinalReportInputSerializer,
        responses={
            200: GmoAuthorisationOutputSerializer,
            (400, PROBLEM): OpenApiResponse(
                ProblemSerializer,
                "Invalid input on a field: an empty reference, a day in the future or before the"
                " use ended, a GMO diary not closed yet",
            ),
            (409, PROBLEM): OpenApiResponse(
                ProblemSerializer,
                "gmo_final_report_not_due: the use has not ended; gmo_final_report_recorded: the"
                " report is recorded already",
            ),
            (422, PROBLEM): OpenApiResponse(ProblemSerializer, "name_missing"),
        },
    )
    @action(detail=True, methods=["post"], url_path="final-report")
    def final_report(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        authorisation: GmoAuthorisation = self.get_object()
        data = GmoFinalReportInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.gmo_final_report_record(
            access=access_of(request),
            authorisation=authorisation,
            sent_on=data.validated_data["sent_on"],
            reference=data.validated_data["reference"],
        )
        fresh = self.scoped_queryset().get(pk=authorisation.pk)
        return Response(self.get_serializer(fresh).data)


# The lab's list of GMOs (#182): what a curator picks for a GMO restriction, read by whoever reads
# the lab's strains. Staff add to it with the authorisations, in the admin.
@extend_schema(parameters=[LAB_PARAMETER])
class LabGmoViewSet(PermitViewSet):
    action_perms = {"list": Perm.VIEW_STRAINS, "retrieve": Perm.VIEW_STRAINS}
    serializer_class = LabGmoOutputSerializer  # type: ignore[assignment]

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.lab_gmo_list(access=access_of(self.request), lab=self.lab)

    def has_perm(self, perm: str, obj: Model | None) -> bool:
        lab_id = obj.lab_id if isinstance(obj, LabGmo) else self.lab.pk
        return access_of(self.request).can(Perm(perm), lab_id)


# The lab's notices to the public health authority (#184), read like the permits.
@extend_schema(parameters=[LAB_PARAMETER])
class HealthNoticeViewSet(PermitViewSet):
    serializer_class = HealthNoticeOutputSerializer  # type: ignore[assignment]

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.health_notice_list(access=access_of(self.request), lab=self.lab)

    def has_perm(self, perm: str, obj: Model | None) -> bool:
        lab_id = obj.lab_id if isinstance(obj, HealthNotice) else self.lab.pk
        return access_of(self.request).can(Perm(perm), lab_id)
