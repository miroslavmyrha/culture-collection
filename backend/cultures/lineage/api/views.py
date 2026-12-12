from collections.abc import Sequence
from datetime import date
from functools import cached_property
from typing import Any

from django.db.models import Model, QuerySet
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from cultures.biosafety.models import DestructionMethod, GmoAuthorisation, LabAuthorisation
from cultures.biosafety.policy import permit_today
from cultures.core.api import ScopedReadOnlyViewSet
from cultures.core.errors import PROBLEM_CONTENT_TYPE as PROBLEM
from cultures.core.errors import ProblemSerializer
from cultures.growth.services import Growth
from cultures.labs import selectors as labs
from cultures.labs.access import access_of
from cultures.labs.models import Lab, Membership
from cultures.labs.permissions import Perm
from cultures.lineage import selectors, services
from cultures.lineage.filters import (
    BatchCheckFilter,
    BatchFilter,
    DestructionFilter,
    GmoDiaryEntryFilter,
    PassageFilter,
    RegisterLineFilter,
    VialFilter,
)
from cultures.lineage.models import (
    Batch,
    BatchCheck,
    CheckKind,
    CheckMethod,
    CheckResult,
    CheckStage,
    CheckUnit,
    DestructionRecord,
    GmoDiary,
    GmoDiaryEntry,
    Method,
    Passage,
    Purpose,
    QuarantineEndNotice,
    RegisterBook,
    RegisterLine,
    RegisterSheet,
    Vial,
    VialStatus,
)
from cultures.lineage.quarantine_end import end_notices_due
from cultures.lineage.register_csv import book_csv, register_csv
from cultures.storage.models import StorageUnit
from cultures.strains.models import Strain
from cultures.users import signin
from cultures.users.api.factor_views import StepUpRequired

from .serializers import (
    BarcodeInputSerializer,
    BatchCheckOutputSerializer,
    BatchDecisionInputSerializer,
    BatchOutputSerializer,
    BoxGridOutputSerializer,
    BoxOutputSerializer,
    CheckErrorInputSerializer,
    CheckInputSerializer,
    DestructionErrorInputSerializer,
    DestructionInputSerializer,
    DestructionOutputSerializer,
    EscapeNoticeInputSerializer,
    GmoDiaryCloseInputSerializer,
    GmoDiaryCorrectInputSerializer,
    GmoDiaryDescribeInputSerializer,
    GmoDiaryEntryInputSerializer,
    GmoDiaryEntryOutputSerializer,
    GmoDiaryOpenInputSerializer,
    GmoDiaryOutputSerializer,
    GrowthOverrideInputSerializer,
    LocationSerializer,
    LossReportInputSerializer,
    PassageOutputSerializer,
    PlacedVialsOutputSerializer,
    PlaceInputSerializer,
    PlaceManyInputSerializer,
    PreserveInputSerializer,
    QuarantineEndDueSerializer,
    QuarantineEndNoticeInputSerializer,
    QuarantineEndNoticeOutputSerializer,
    RegisterBookCloseInputSerializer,
    RegisterBookHandoverInputSerializer,
    RegisterBookKeeperOutputSerializer,
    RegisterBookOpeningInputSerializer,
    RegisterBookOutputSerializer,
    RegisterBookSignInputSerializer,
    RegisterCorrectInputSerializer,
    RegisterLineOutputSerializer,
    RegisterOpenOutputSerializer,
    RegisterSheetOutputSerializer,
    RegisterSignInputSerializer,
    RevealOutputSerializer,
    SubcultureInputSerializer,
    VialOutputSerializer,
    VialStatusInputSerializer,
    vial_context,
)

# 401, 403, 404 and 429 with the Problem body are added to every operation by core.schema.
INVALID = OpenApiResponse(
    ProblemSerializer,
    "Invalid input on a field: an unknown passage or box, a box that may not take the strain"
    " (not_a_box, unit_not_active, risk_group_above_cap), a full box (box_full), a position"
    " outside the box (outside_box), a date in the future, a state that cannot follow",
)
CONFLICT = OpenApiResponse(
    ProblemSerializer,
    "strain_not_active; position_taken; vial_not_in_collection; batch_number_taken",
)
RULE = OpenApiResponse(ProblemSerializer, "reason_required")
PLACE_MANY_INVALID = OpenApiResponse(
    ProblemSerializer,
    "Invalid input on an entry of placements (attr placements.<i>.vial, .row, .col, or"
    " placements.<i> for the position): an unknown vial, a vial or a position twice"
    " (duplicate, position_twice), a position outside the box (outside_box), a strain above the"
    " box's cap (risk_group_above_cap); without attr, a box out of service (unit_not_active)",
)
PLACE_MANY_CONFLICT = OpenApiResponse(
    ProblemSerializer,
    "On an entry of placements: position_taken; vial_not_in_collection; vial_already_placed."
    " Without attr: vial_placed_meanwhile, or position_taken at the same moment",
)
STATUS_INVALID = OpenApiResponse(
    ProblemSerializer,
    "Invalid input on a field. On the status: transition_not_allowed, a state that cannot follow;"
    " vial_has_history, entered in error after a change; strain_material_destroyed, the strain"
    " was deaccessioned with its material destroyed and its vials go only to destruction. A"
    " vial is destroyed only through a destruction record (#160)",
)
RELEASE_RULE = OpenApiResponse(
    ProblemSerializer,
    "reason_required; checks_not_passed: the latest identity, purity or viability check is"
    " missing or failed",
)
DECISION_CONFLICT = OpenApiResponse(ProblemSerializer, "batch_exhausted")
CHECK_INVALID = OpenApiResponse(
    ProblemSerializer,
    "Invalid input on a field: an unknown batch, vial or check to correct, a method that is not"
    " of the kind, a value without its unit, a reduced result without a note, a date in the"
    " future or before the batch was preserved",
)
CHECK_CONFLICT = OpenApiResponse(
    ProblemSerializer,
    "batch_exhausted; vial_not_available; check_entered_in_error; vial_not_in_collection",
)
DESTRUCTION_INVALID = OpenApiResponse(
    ProblemSerializer,
    "Invalid input on a field: an unknown strain, vial (vials.<i>) or member, a vial twice, a"
    " date in the future or before a vial was marked to destroy, other without its description,"
    " a firm without its handover document; for a regulated strain a missing verification; for"
    " a VRAT a missing witness, one who is the recorder (witness_is_recorder) or one who was"
    " not on the lab's VRAT access list on the day (witness_without_vrat_access), material"
    " handed to a firm alive (inactivate_before_handover); for a quarantine pest no permit on"
    " the day (lab_authorisation_required) or another method than the permit declares"
    " (method_not_authorised)",
)
DESTRUCTION_CONFLICT = OpenApiResponse(
    ProblemSerializer,
    "vial_not_to_destroy and vial_in_destruction (on vials.<i>); destruction_not_awaiting: the"
    " record was confirmed, entered in error or needed no confirmation; destruction_outdated:"
    " the strain's restrictions changed and the record no longer holds what they ask;"
    " destruction_entered_in_error",
)
DESTRUCTION_RULE = OpenApiResponse(
    ProblemSerializer,
    "reason_required; authorisation_method_missing: the lab's ÚKZÚZ permit has no declared"
    " destruction method recorded",
)
LAB_PARAMETER = OpenApiParameter("lab_public_id", OpenApiTypes.UUID, OpenApiParameter.PATH)


def growth_of(values: dict[str, Any] | None) -> Growth | None:
    """The conditions the caller gave, or None: the passage then records the strain's."""
    if values is None:
        return None
    return Growth(
        medium=values["medium"],
        temperature_low_c=values["temperature_low_c"],
        temperature_high_c=values["temperature_high_c"],
        atmosphere=values["atmosphere"],
    )


class LabNested(ScopedReadOnlyViewSet, abstract=True):
    """The lab comes from the URL and is resolved through the caller's labs first: not a
    member gives 404 for every action, before any role check or input validation."""

    model: type[Model]

    @cached_property
    def lab(self) -> Lab:
        return labs.lab_get(access=access_of(self.request), public_id=self.kwargs["lab_public_id"])

    def has_perm(self, perm: str, obj: Model | None) -> bool:
        lab_id = obj.lab_id if isinstance(obj, self.model) else self.lab.pk  # type: ignore[attr-defined]
        return access_of(self.request).can(Perm(perm), lab_id)


# Passages of the lab's strains: the material as received (from the deposit), subcultures and
# revivals. Viewers and up read (strains.view); technicians and up grow a subculture
# (vials.handle). A revival is an action of the vial it consumes. Passages are never changed
# or deleted. (Comments, not a docstring: a docstring becomes the description of every
# operation.)
@extend_schema(parameters=[LAB_PARAMETER])
class PassageViewSet(LabNested):
    model = Passage
    action_perms = {
        "list": Perm.VIEW_STRAINS,
        "retrieve": Perm.VIEW_STRAINS,
        "create": Perm.HANDLE_VIALS,
    }
    serializer_class = PassageOutputSerializer
    filterset_class = PassageFilter

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.passage_list(access=access_of(self.request), lab=self.lab)

    @extend_schema(
        request=SubcultureInputSerializer,
        responses={
            201: PassageOutputSerializer,
            (400, PROBLEM): INVALID,
            (409, PROBLEM): CONFLICT,
        },
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        lab = self.lab  # first: an outsider gets 404, never a 400 that reveals the lab
        data = SubcultureInputSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        parent: Passage = data.validated_data["source_passage"]
        if parent.lab_id != lab.pk:  # the same error as an unknown passage
            raise services.InvalidVial(
                "Invalid passage.", code="does_not_exist", attr="source_passage"
            )
        passage = services.passage_subculture(
            access=access_of(request),
            parent=parent,
            growth=growth_of(data.validated_data["growth"]),
        )
        fresh = self.scoped_queryset().get(pk=passage.pk)
        return Response(PassageOutputSerializer(fresh).data, status=status.HTTP_201_CREATED)


# Batches of the lab's strains: one preservation of one passage each. Viewers and up read
# (strains.view); technicians and up preserve (vials.handle), optionally into a box in fill
# order. Curators and up release a batch once its latest identity, purity and viability checks
# passed, or hold it, each with a reason (batches.release). A failed check holds it on its own.
# A batch is never deleted.
@extend_schema(parameters=[LAB_PARAMETER])
class BatchViewSet(LabNested):
    model = Batch
    action_perms = {
        "list": Perm.VIEW_STRAINS,
        "retrieve": Perm.VIEW_STRAINS,
        "create": Perm.HANDLE_VIALS,
        "release": Perm.RELEASE_BATCHES,
        "hold": Perm.RELEASE_BATCHES,
    }
    serializer_class = BatchOutputSerializer
    filterset_class = BatchFilter

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.batch_list(access=access_of(self.request), lab=self.lab)

    @extend_schema(
        request=PreserveInputSerializer,
        responses={
            201: BatchOutputSerializer,
            (400, PROBLEM): INVALID,
            (409, PROBLEM): CONFLICT,
        },
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        lab = self.lab
        data = PreserveInputSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        values = data.validated_data
        passage: Passage = values["passage"]
        if passage.lab_id != lab.pk:
            raise services.InvalidVial("Invalid passage.", code="does_not_exist", attr="passage")
        batch = services.batch_preserve(
            access=access_of(request),
            passage=passage,
            data=services.NewBatch(
                method=Method(values["method"]),
                purpose=Purpose(values["purpose"]),
                preserved_on=values["preserved_on"],
                vial_count=values["vial_count"],
                cryoprotectant=values["cryoprotectant"],
                box=values["box"],
                within_permit=values["within_permit"],
            ),
        )
        fresh = self.scoped_queryset().get(pk=batch.pk)
        return Response(BatchOutputSerializer(fresh).data, status=status.HTTP_201_CREATED)

    def _decided(self, batch: Batch) -> Response:
        """The batch as committed now, with its checks, through the same scoped query."""
        return Response(BatchOutputSerializer(self.scoped_queryset().get(pk=batch.pk)).data)

    @extend_schema(
        request=BatchDecisionInputSerializer,
        responses={
            200: BatchOutputSerializer,
            (409, PROBLEM): DECISION_CONFLICT,
            (422, PROBLEM): RELEASE_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="release")
    def release(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        batch: Batch = self.get_object()  # first: 404 or 403 before the input is read
        data = BatchDecisionInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.batch_release(
            access=access_of(request), batch=batch, reason=data.validated_data["reason"]
        )
        return self._decided(batch)

    @extend_schema(
        request=BatchDecisionInputSerializer,
        responses={
            200: BatchOutputSerializer,
            (409, PROBLEM): DECISION_CONFLICT,
            (422, PROBLEM): RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="hold")
    def hold(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        batch: Batch = self.get_object()
        data = BatchDecisionInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.batch_hold(
            access=access_of(request), batch=batch, reason=data.validated_data["reason"]
        )
        return self._decided(batch)


# The checks of the lab's batches (#17, ADR 0008, D16): identity, purity and viability, newest
# first, entered in error included. Viewers and up read (strains.view); technicians and up
# record a check, which may consume the vial checked and move the batch, and enter a wrong one
# in error with a reason (vials.handle). A check is never changed otherwise or deleted.
@extend_schema(parameters=[LAB_PARAMETER])
class BatchCheckViewSet(LabNested):
    model = BatchCheck
    action_perms = {
        "list": Perm.VIEW_STRAINS,
        "retrieve": Perm.VIEW_STRAINS,
        "create": Perm.HANDLE_VIALS,
        "enter_in_error": Perm.HANDLE_VIALS,
    }
    serializer_class = BatchCheckOutputSerializer
    filterset_class = BatchCheckFilter

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.check_list(access=access_of(self.request), lab=self.lab)

    @extend_schema(
        request=CheckInputSerializer,
        responses={
            201: BatchCheckOutputSerializer,
            (400, PROBLEM): CHECK_INVALID,
            (409, PROBLEM): CHECK_CONFLICT,
            (422, PROBLEM): RULE,
        },
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        lab = self.lab  # first: an outsider gets 404, never a 400 that reveals the lab
        data = CheckInputSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        values = data.validated_data
        batch: Batch = values["batch"]
        if batch.lab_id != lab.pk:  # the same error as an unknown batch
            raise services.InvalidCheck("Invalid batch.", code="does_not_exist", attr="batch")
        unit = values["unit"]
        check = services.check_record(
            access=access_of(request),
            batch=batch,
            data=services.NewCheck(
                kind=CheckKind(values["kind"]),
                stage=CheckStage(values["stage"]),
                checked_on=values["checked_on"],
                method=CheckMethod(values["method"]),
                result=CheckResult(values["result"]),
                method_detail=values["method_detail"],
                value=values["value"],
                unit=None if unit is None else CheckUnit(unit),
                vial=values["vial"],
                note=values["note"],
            ),
            supersedes=values["supersedes"],
            reason=values["reason"],
        )
        fresh = self.scoped_queryset().get(pk=check.pk)
        return Response(BatchCheckOutputSerializer(fresh).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=CheckErrorInputSerializer,
        responses={
            200: BatchCheckOutputSerializer,
            (409, PROBLEM): CHECK_CONFLICT,
            (422, PROBLEM): RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="enter-in-error")
    def enter_in_error(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        check: BatchCheck = self.get_object()
        data = CheckErrorInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.check_enter_in_error(
            access=access_of(request), check=check, reason=data.validated_data["reason"]
        )
        return Response(BatchCheckOutputSerializer(self.scoped_queryset().get(pk=check.pk)).data)


# The destruction records of the lab's strains (#160, ADR 0008 and ADR 0009 amendments of
# 2026-11-03), newest first, entered in error included. Viewers and up read (strains.view);
# technicians and up record one and enter a waiting or unconfirmed one in error (vials.handle);
# a manager other than the recorder confirms a regulated strain's record, which destroys its
# vials, and enters a confirmed one in error (vials.confirm_destruction, checked by the
# service). Records are never changed otherwise or deleted. No answer holds a place.
@extend_schema(parameters=[LAB_PARAMETER])
class DestructionViewSet(LabNested):
    model = DestructionRecord
    action_perms = {
        "list": Perm.VIEW_STRAINS,
        "retrieve": Perm.VIEW_STRAINS,
        "create": Perm.HANDLE_VIALS,
        "confirm": Perm.CONFIRM_DESTRUCTION,
        "enter_in_error": Perm.HANDLE_VIALS,
    }
    serializer_class = DestructionOutputSerializer
    filterset_class = DestructionFilter

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.destruction_list(access=access_of(self.request), lab=self.lab)

    def _fresh(self, record: DestructionRecord, code: int = status.HTTP_200_OK) -> Response:
        """The record as committed now, through the same scoped query."""
        fresh = self.scoped_queryset().get(pk=record.pk)
        return Response(DestructionOutputSerializer(fresh).data, status=code)

    @extend_schema(
        request=DestructionInputSerializer,
        responses={
            201: DestructionOutputSerializer,
            (400, PROBLEM): DESTRUCTION_INVALID,
            (409, PROBLEM): DESTRUCTION_CONFLICT,
            (422, PROBLEM): DESTRUCTION_RULE,
        },
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        lab = self.lab  # first: an outsider gets 404, never a 400 that reveals the lab
        data = DestructionInputSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        values = data.validated_data
        strain: Strain = values["strain"]
        if strain.lab_id != lab.pk:  # the same error as an unknown strain
            raise services.InvalidDestruction(
                "Invalid strain.", code="does_not_exist", attr="strain"
            )
        member: Membership | None = values["witness"]
        if member is not None and member.lab_id != lab.pk:
            raise services.InvalidDestruction(
                "Invalid member.", code="does_not_exist", attr="witness"
            )
        record = services.destruction_record(
            access=access_of(request),
            strain=strain,
            data=services.NewDestruction(
                vials=values["vials"],
                destroyed_on=values["destroyed_on"],
                method=DestructionMethod(values["method"]),
                reason=values["reason"],
                method_detail=values["method_detail"],
                verification=values["verification"],
                contractor=values["contractor"],
                handover_document=values["handover_document"],
                inactivated_in_lab=values["inactivated_in_lab"],
                run=values["run"],
                witness=None if member is None else member.user,
            ),
        )
        return self._fresh(record, status.HTTP_201_CREATED)

    @extend_schema(
        request=None,
        responses={200: DestructionOutputSerializer, (409, PROBLEM): DESTRUCTION_CONFLICT},
    )
    @action(detail=True, methods=["post"], url_path="confirm")
    def confirm(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        record: DestructionRecord = self.get_object()
        services.destruction_confirm(access=access_of(request), record=record)
        return self._fresh(record)

    @extend_schema(
        request=DestructionErrorInputSerializer,
        responses={
            200: DestructionOutputSerializer,
            (409, PROBLEM): DESTRUCTION_CONFLICT,
            (422, PROBLEM): RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="enter-in-error")
    def enter_in_error(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        record: DestructionRecord = self.get_object()
        data = DestructionErrorInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.destruction_enter_in_error(
            access=access_of(request), record=record, reason=data.validated_data["reason"]
        )
        return self._fresh(record)


# Vials of the lab's strains, paged, by strain, batch and number. Viewers and up read
# (strains.view); technicians and up place, move, change the state, set a barcode and revive
# (vials.handle); managers record that the loss of a VRAT or RAT vial was reported to the police
# (#159, distribution.approve_regulated). The location of a vial of a regulated strain is never
# in this list or in any answer but the reveal, which needs the lab's location grant (ADR 0009,
# amendment of 2026-10-19). Vials are never deleted.
@extend_schema(parameters=[LAB_PARAMETER])
class VialViewSet(LabNested):
    model = Vial
    action_perms = {
        "list": Perm.VIEW_STRAINS,
        "retrieve": Perm.VIEW_STRAINS,
        "place": Perm.HANDLE_VIALS,
        "set_status": Perm.HANDLE_VIALS,
        "barcode": Perm.HANDLE_VIALS,
        "revive": Perm.HANDLE_VIALS,
        "reveal_location": Perm.VIEW_STRAINS,
        # Managers answer to the authority for regulated agents (labs.permissions).
        "report_loss": Perm.APPROVE_REGULATED,
        "notify_escape": Perm.APPROVE_REGULATED,
    }
    serializer_class = VialOutputSerializer
    filterset_class = VialFilter

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.vial_list(access=access_of(self.request), lab=self.lab)

    def _context(self, vials: Sequence[Vial]) -> dict[str, Any]:
        return vial_context(
            self.get_serializer_context(),
            lab=self.lab,
            user=access_of(self.request).user,
            vials=vials,
        )

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        rows = list(page if page is not None else queryset)
        data = VialOutputSerializer(rows, many=True, context=self._context(rows)).data
        return self.get_paginated_response(data) if page is not None else Response(data)

    def _shown(self, vial: Vial) -> Response:
        return Response(VialOutputSerializer(vial, context=self._context([vial])).data)

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self._shown(self.get_object())

    def _detail(self, vial: Vial) -> Response:
        """The vial as committed now, through the same scoped query: masked when regulated."""
        return self._shown(self.scoped_queryset().get(pk=vial.pk))

    @extend_schema(
        request=PlaceInputSerializer,
        responses={
            200: VialOutputSerializer,
            (400, PROBLEM): INVALID,
            (409, PROBLEM): CONFLICT,
        },
    )
    @action(detail=True, methods=["post"], url_path="place")
    def place(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        vial: Vial = self.get_object()  # first: 404 or 403 before the input is read
        data = PlaceInputSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        values = data.validated_data
        services.vial_place(
            access=access_of(request),
            vial=vial,
            box=values["box"],
            row=values["row"],
            col=values["col"],
        )
        return self._detail(vial)

    @extend_schema(
        request=VialStatusInputSerializer,
        responses={
            200: VialOutputSerializer,
            (400, PROBLEM): STATUS_INVALID,
            (422, PROBLEM): RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="status")
    def set_status(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        vial: Vial = self.get_object()
        data = VialStatusInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.vial_transition(
            access=access_of(request),
            vial=vial,
            status=VialStatus(data.validated_data["status"]),
            reason=data.validated_data["reason"],
        )
        return self._detail(vial)

    @extend_schema(
        request=BarcodeInputSerializer,
        responses={200: VialOutputSerializer, (400, PROBLEM): INVALID},
    )
    @action(detail=True, methods=["post"], url_path="barcode")
    def barcode(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        vial: Vial = self.get_object()
        data = BarcodeInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.vial_set_barcode(
            access=access_of(request), vial=vial, barcode=data.validated_data["barcode"]
        )
        return self._detail(vial)

    @extend_schema(
        request=GrowthOverrideInputSerializer,
        responses={
            201: PassageOutputSerializer,
            (400, PROBLEM): INVALID,
            (409, PROBLEM): CONFLICT,
        },
    )
    @action(detail=True, methods=["post"], url_path="revive")
    def revive(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        vial: Vial = self.get_object()
        data = GrowthOverrideInputSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        data.is_valid(raise_exception=True)
        passage = services.vial_revive(
            access=access_of(request), vial=vial, growth=growth_of(data.validated_data["growth"])
        )
        fresh = selectors.passage_list(access=access_of(request), lab=self.lab).get(pk=passage.pk)
        return Response(PassageOutputSerializer(fresh).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=LossReportInputSerializer,
        responses={
            200: VialOutputSerializer,
            (400, PROBLEM): OpenApiResponse(
                ProblemSerializer,
                "Invalid input on a field: a reference left empty, a day in the future or before"
                " the loss",
            ),
            (409, PROBLEM): OpenApiResponse(
                ProblemSerializer,
                "vial_not_lost: the vial was found; loss_changed: found and lost again since it"
                " was read; loss_not_reportable: its strain was not a VRAT or RAT when it was"
                " lost; loss_reported: this loss's report is recorded already",
            ),
            (422, PROBLEM): RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="loss-report")
    def report_loss(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        vial: Vial = self.get_object()
        data = LossReportInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        services.vial_loss_report(
            access=access_of(request),
            vial=vial,
            lost_at=values["lost_at"],
            reported_on=values["reported_on"],
            reference=values["reference"],
            reason=values["reason"],
        )
        return self._detail(vial)

    @extend_schema(
        request=EscapeNoticeInputSerializer,
        responses={
            200: VialOutputSerializer,
            (400, PROBLEM): OpenApiResponse(
                ProblemSerializer,
                "Invalid input on a field: a reference left empty, a day in the future or before"
                " the loss",
            ),
            (409, PROBLEM): OpenApiResponse(
                ProblemSerializer,
                "vial_not_lost: the vial was found; loss_changed: found and lost again since it"
                " was read; escape_not_due: its strain was not of this authority's kind when it"
                " was lost; escape_notified: this notice is recorded already",
            ),
            (422, PROBLEM): RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="escape-notice")
    def notify_escape(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        vial: Vial = self.get_object()
        data = EscapeNoticeInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        services.vial_escape_notice(
            access=access_of(request),
            vial=vial,
            lost_at=values["lost_at"],
            authority=values["authority"],
            notified_on=values["notified_on"],
            reference=values["reference"],
            reason=values["reason"],
        )
        return self._detail(vial)

    @extend_schema(
        request=None,
        responses={
            200: RevealOutputSerializer,
            (403, PROBLEM): OpenApiResponse(
                ProblemSerializer, "location_grant_required: the caller holds no location grant"
            ),
        },
    )
    @action(detail=True, methods=["post"], url_path="reveal-location")
    def reveal_location(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        vial: Vial = self.get_object()
        location = services.vial_reveal_location(access=access_of(request), vial=vial)
        body = {"location": None if location is None else LocationSerializer(location).data}
        response = Response(body)  # the shape of RevealOutputSerializer
        response["Cache-Control"] = "no-store"  # shown once, kept by no cache
        return response


# The boxes of the lab with what their positions hold: the box grid (#15). Viewers and up read
# (strains.view, on boxes they see through storage.view; both are a viewer's). A taken position
# of a regulated strain's vial is `masked` and names no vial, to every reader (ADR 0009).
# A vial is moved through the vial's place action; technicians and up place several vials in no
# box into one box at once (vials.handle, #77), all or nothing. The answer is the vials as the
# vial list shows them: a regulated strain's vial without its place. The list is paged, by tree
# order; a box's positions come in one query, never one per position.
@extend_schema(parameters=[LAB_PARAMETER])
class BoxViewSet(LabNested):
    model = StorageUnit
    action_perms = {
        "list": Perm.VIEW_STRAINS,
        "retrieve": Perm.VIEW_STRAINS,
        "place": Perm.HANDLE_VIALS,
    }

    def get_serializer_class(self) -> type[BoxOutputSerializer]:
        return BoxOutputSerializer if self.action == "list" else BoxGridOutputSerializer

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.box_list(access=access_of(self.request), lab=self.lab)

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        box: StorageUnit = self.get_object()
        positions = selectors.box_positions(access=access_of(request), box=box)
        return Response(BoxGridOutputSerializer(box, context={"positions": positions}).data)

    @extend_schema(
        request=PlaceManyInputSerializer,
        responses={
            200: PlacedVialsOutputSerializer,
            (400, PROBLEM): PLACE_MANY_INVALID,
            (409, PROBLEM): PLACE_MANY_CONFLICT,
        },
    )
    @action(detail=True, methods=["post"], url_path="place")
    def place(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        box: StorageUnit = self.get_object()  # first: 404 or 403 before the input is read
        data = PlaceManyInputSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        access = access_of(request)
        placed = services.vials_place(
            access=access,
            box=box,
            placements=[
                services.NewPlacement(vial=p["vial"], row=p["row"], col=p["col"])
                for p in data.validated_data["placements"]
            ],
        )
        # As committed now, through the vial list's scoped query: masked when regulated.
        fresh = {
            v.pk: v
            for v in selectors.vial_list(access=access, lab=self.lab).filter(
                pk__in=[v.pk for v in placed]
            )
        }
        rows = [fresh[v.pk] for v in placed]
        context = vial_context(
            self.get_serializer_context(), lab=self.lab, user=access.user, vials=rows
        )
        # The shape of PlacedVialsOutputSerializer.
        return Response({"vials": VialOutputSerializer(rows, many=True, context=context).data})


# The VRAT and RAT register (#171): curators and managers read it (vials.view_register), and so
# do the lab's register keepers, who also sign and correct its lines and open its sheets. The
# app writes the lines as vials move; nothing here writes a movement.
REGISTER_REFUSED = OpenApiResponse(
    ProblemSerializer,
    "not_a_register_keeper: only a keeper of the lab signs, corrects or opens; step_up_required:"
    " confirm with your second factor first",
)
REGISTER_RULE = OpenApiResponse(
    ProblemSerializer,
    "line_signed; earlier_line_unsigned; invalid on quantity, received, issued or note: a"
    " quantity given in a counted unit or missing in a measured one, more than three decimal"
    " places, an issue above the stock, a correction without its note",
)


class RegisterNested(LabNested, abstract=True):
    def has_perm(self, perm: str, obj: Model | None) -> bool:
        if super().has_perm(perm, obj):
            return True
        user_id = access_of(self.request).user.pk
        return perm == Perm.VIEW_REGISTER and (
            selectors.is_keeper(self.lab.pk, user_id)
            or selectors.is_statutory(self.lab.pk, user_id)
        )


def _fresh_factor(request: Request) -> None:
    """Signing and correcting the register is a signature: a second factor within the step-up
    window, like changing one's factors (#176)."""
    if not signin.fresh(request._request):
        raise StepUpRequired


@extend_schema(parameters=[LAB_PARAMETER])
class RegisterSheetViewSet(RegisterNested):
    model = RegisterSheet
    action_perms = {
        "list": Perm.VIEW_REGISTER,
        "retrieve": Perm.VIEW_REGISTER,
        "export": Perm.VIEW_REGISTER,
        "open": Perm.VIEW_REGISTER,
    }
    serializer_class = RegisterSheetOutputSerializer

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.register_sheets(access=access_of(self.request), lab=self.lab)

    def get_serializer_context(self) -> dict[str, Any]:
        return {
            **super().get_serializer_context(),
            "keeper": selectors.is_keeper(self.lab.pk, access_of(self.request).user.pk),
        }

    @extend_schema(
        parameters=[
            OpenApiParameter("from", OpenApiTypes.DATE, OpenApiParameter.QUERY),
            OpenApiParameter("to", OpenApiTypes.DATE, OpenApiParameter.QUERY),
        ],
        responses={(200, "text/csv"): OpenApiTypes.STR},
    )
    @action(detail=True, methods=["get"], url_path="export")
    def export(self, request: Request, *args: Any, **kwargs: Any) -> HttpResponse:
        """The sheet's lines as CSV, the columns of Annex 3, for a period (decree 474/2002 Sb.,
        § 5 odst. 2 d): "přehled skutečného stavu změn evidenční knihy za určité časové
        období")."""
        sheet: RegisterSheet = self.get_object()
        lines = selectors.register_lines(access=access_of(request), lab=self.lab).filter(
            sheet=sheet
        )
        start, end = _day(request, "from"), _day(request, "to")
        if start is not None:
            lines = lines.filter(entered_on__gte=start)
        if end is not None:
            lines = lines.filter(entered_on__lte=end)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="register-{sheet.book}-{sheet.ordinal}.csv"'
        )
        response["Cache-Control"] = "no-store"
        register_csv(response, sheet, lines)
        return response

    @extend_schema(
        request=None,
        responses={200: RegisterOpenOutputSerializer, (403, PROBLEM): REGISTER_REFUSED},
    )
    @action(detail=False, methods=["post"], url_path="open")
    def open(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """A keeper opens a sheet for every agent the lab holds and has none yet."""
        lab = self.lab
        _fresh_factor(request)
        opened = services.register_open(access=access_of(request), lab_id=lab.pk)
        return Response({"opened": len(opened)})


def _day(request: Request, name: str) -> date | None:
    value = request.query_params.get(name)
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise services.InvalidRegisterLine("Give a date as YYYY-MM-DD.", attr=name) from None


@extend_schema(parameters=[LAB_PARAMETER])
class RegisterLineViewSet(RegisterNested):
    model = RegisterLine
    action_perms = {
        "list": Perm.VIEW_REGISTER,
        "retrieve": Perm.VIEW_REGISTER,
        "sign": Perm.VIEW_REGISTER,
        "correct": Perm.VIEW_REGISTER,
    }
    serializer_class = RegisterLineOutputSerializer
    filterset_class = RegisterLineFilter

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.register_lines(access=access_of(self.request), lab=self.lab)

    def _fresh(self, line: RegisterLine, code: int = status.HTTP_200_OK) -> Response:
        fresh = self.scoped_queryset().get(pk=line.pk)
        return Response(RegisterLineOutputSerializer(fresh).data, status=code)

    @extend_schema(
        request=RegisterSignInputSerializer,
        responses={
            200: RegisterLineOutputSerializer,
            (403, PROBLEM): REGISTER_REFUSED,
            (422, PROBLEM): REGISTER_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="sign")
    def sign(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        line: RegisterLine = self.get_object()
        data = RegisterSignInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        # The service checks the second factor of the signature itself (#353).
        signed = services.register_line_sign(
            access=access_of(request),
            line=line,
            factor_at=request.session.get(signin.VERIFIED_AT),
            quantity=data.validated_data.get("quantity"),
        )
        return self._fresh(signed)

    @extend_schema(
        request=RegisterCorrectInputSerializer,
        responses={
            201: RegisterLineOutputSerializer,
            (403, PROBLEM): REGISTER_REFUSED,
            (422, PROBLEM): REGISTER_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="correct")
    def correct(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        line: RegisterLine = self.get_object()
        data = RegisterCorrectInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        _fresh_factor(request)
        values = data.validated_data
        written = services.register_line_correct(
            access=access_of(request),
            line=line,
            received=values.get("received"),
            issued=values.get("issued"),
            note=values["note"],
        )
        return self._fresh(written, status.HTTP_201_CREATED)


# --- the register book (#355) -----------------------------------------------------------------

BOOK_RULE = OpenApiResponse(
    ProblemSerializer,
    "register_book_signed; register_book_statutory_signed; register_book_handed_over;"
    " name_missing; invalid on holder_name, holder_seat, holder_ico, records_from, address,"
    " closed_on, reason, handed_over_on or reference",
)
BOOK_CLOSED = OpenApiResponse(ProblemSerializer, "register_book_closed: the book is closed")
BOOK_STATUTORY_REFUSED = OpenApiResponse(
    ProblemSerializer,
    "not_a_statutory_representative: only a statutory representative of the lab signs for its"
    " statutory body; step_up_required: confirm with your second factor first",
)


@extend_schema(parameters=[LAB_PARAMETER])
class RegisterBookViewSet(RegisterNested):
    """The lab's register books (#355): the opening page, the designated persons' signatures,
    the close and the handover to SÚJB, each a keeper's signature with a fresh second factor
    (the service checks it); the whole book as CSV."""

    model = RegisterBook
    action_perms = {
        "list": Perm.VIEW_REGISTER,
        "retrieve": Perm.VIEW_REGISTER,
        "export": Perm.VIEW_REGISTER,
        "opening": Perm.VIEW_REGISTER,
        "sign": Perm.VIEW_REGISTER,
        "close": Perm.VIEW_REGISTER,
        "handover": Perm.VIEW_REGISTER,
        "statutory_sign": Perm.VIEW_REGISTER,
    }
    serializer_class = RegisterBookOutputSerializer

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.register_books(access=access_of(self.request), lab=self.lab)

    def get_serializer_context(self) -> dict[str, Any]:
        lab_id = self.lab.pk
        return {
            **super().get_serializer_context(),
            "keeper": selectors.is_keeper(lab_id, access_of(self.request).user.pk),
            "vrat_permit_ended": selectors.vrat_permit_ended(lab_id, permit_today()),
            "reader_id": access_of(self.request).user.pk,
            "statutory": selectors.is_statutory(lab_id, access_of(self.request).user.pk),
        }

    def _fresh(self, book: RegisterBook) -> Response:
        fresh = self.scoped_queryset().get(pk=book.pk)
        return Response(self.get_serializer(fresh).data)

    def _factor(self, request: Request) -> object:
        return request.session.get(signin.VERIFIED_AT)

    @extend_schema(responses={(200, "text/csv"): OpenApiTypes.STR})
    @action(detail=True, methods=["get"], url_path="export")
    def export(self, request: Request, *args: Any, **kwargs: Any) -> HttpResponse:
        """The whole book as CSV: the opening page, the list of registered agents and every sheet
        with its lines (decree 474/2002 Sb., § 5 odst. 3; act 281/2002 Sb., § 16 odst. 3)."""
        book: RegisterBook = self.get_object()
        lines = selectors.register_lines(access=access_of(request), lab=self.lab)
        sheets = [
            (sheet, lines.filter(sheet=sheet))
            for sheet in RegisterSheet.objects.filter(register_book=book).order_by("ordinal", "pk")
        ]
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        group = "vrat" if book.book == "cz_vrat" else "rat"
        response["Content-Disposition"] = (
            f'attachment; filename="register-book-{group}-{book.number}.csv"'
        )
        response["Cache-Control"] = "no-store"
        book_csv(response, book, book.keepers.order_by("signed_at", "pk"), sheets)
        return response

    @extend_schema(
        request=RegisterBookOpeningInputSerializer,
        responses={
            200: RegisterBookOutputSerializer,
            (403, PROBLEM): REGISTER_REFUSED,
            (409, PROBLEM): BOOK_CLOSED,
            (422, PROBLEM): BOOK_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="opening")
    def opening(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """A keeper records the book's opening page (§ 5 odst. 3 a) 1, 2, 4)."""
        book: RegisterBook = self.get_object()
        data = RegisterBookOpeningInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.register_book_opening(
            access=access_of(request),
            book=book,
            factor_at=self._factor(request),
            **data.validated_data,
        )
        return self._fresh(book)

    @extend_schema(
        request=RegisterBookSignInputSerializer,
        responses={
            201: RegisterBookKeeperOutputSerializer,
            (403, PROBLEM): REGISTER_REFUSED,
            (409, PROBLEM): BOOK_CLOSED,
            (422, PROBLEM): BOOK_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="sign")
    def sign(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """A keeper signs the opening page as a designated person, with their permanent address
        (§ 5 odst. 3 a) 5)."""
        book: RegisterBook = self.get_object()
        data = RegisterBookSignInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        signed = services.register_book_sign(
            access=access_of(request),
            book=book,
            address=data.validated_data["address"],
            factor_at=self._factor(request),
        )
        return Response(
            RegisterBookKeeperOutputSerializer(signed).data, status=status.HTTP_201_CREATED
        )

    @extend_schema(
        request=RegisterBookSignInputSerializer,
        responses={
            200: RegisterBookOutputSerializer,
            (403, PROBLEM): BOOK_STATUTORY_REFUSED,
            (409, PROBLEM): BOOK_CLOSED,
            (422, PROBLEM): BOOK_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="statutory-sign")
    def statutory_sign(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """A statutory representative signs the opening page for the statutory body, with their
        permanent address (§ 5 odst. 3 a) 4; Mirek's decision of 2026-12-07)."""
        book: RegisterBook = self.get_object()
        data = RegisterBookSignInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.register_book_statutory_sign(
            access=access_of(request),
            book=book,
            address=data.validated_data["address"],
            factor_at=self._factor(request),
        )
        return self._fresh(book)

    @extend_schema(
        request=RegisterBookCloseInputSerializer,
        responses={
            200: RegisterBookOutputSerializer,
            (403, PROBLEM): REGISTER_REFUSED,
            (409, PROBLEM): BOOK_CLOSED,
            (422, PROBLEM): BOOK_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="close")
    def close(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """A keeper closes the book (§ 5 odst. 3 a) 3, odst. 5; kept ten years, § 6a)."""
        book: RegisterBook = self.get_object()
        data = RegisterBookCloseInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.register_book_close(
            access=access_of(request),
            book=book,
            closed_on=data.validated_data["closed_on"],
            reason=data.validated_data["reason"],
            factor_at=self._factor(request),
        )
        return self._fresh(book)

    @extend_schema(
        request=RegisterBookHandoverInputSerializer,
        responses={
            200: RegisterBookOutputSerializer,
            (403, PROBLEM): REGISTER_REFUSED,
            (422, PROBLEM): BOOK_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="handover")
    def handover(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """A keeper records the closed book's handover to SÚJB (act 281/2002 Sb., § 16 odst. 3)."""
        book: RegisterBook = self.get_object()
        data = RegisterBookHandoverInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.register_book_handover(
            access=access_of(request),
            book=book,
            handed_over_on=data.validated_data["handed_over_on"],
            reference=data.validated_data["reference"],
            factor_at=self._factor(request),
        )
        return self._fresh(book)


# --- the GMO operating diary (#183) -------------------------------------------------------------

DIARY_REFUSED = OpenApiResponse(
    ProblemSerializer,
    "not_a_diary_writer: only a member who handles the lab's vials or a register keeper writes;"
    " not_a_register_keeper: only a keeper signs, describes or closes; step_up_required: confirm"
    " with your second factor first",
)
DIARY_RULE = OpenApiResponse(
    ProblemSerializer,
    "gmo_diary_entry_signed; invalid on kind, text, result, reason, occurred_on, decided_by,"
    " description, closed_on, final_report or assessment",
)
DIARY_CLOSED = OpenApiResponse(ProblemSerializer, "gmo_diary_closed: the diary is closed")


class DiaryNested(LabNested, abstract=True):
    """Members who handle the lab's vials read and write its GMO diaries; its register keepers
    too, whatever their role."""

    def has_perm(self, perm: str, obj: Model | None) -> bool:
        if super().has_perm(perm, obj):
            return True
        return perm == Perm.HANDLE_VIALS and selectors.is_keeper(
            self.lab.pk, access_of(self.request).user.pk
        )

    def get_serializer_context(self) -> dict[str, Any]:
        return {
            **super().get_serializer_context(),
            "keeper": selectors.is_keeper(self.lab.pk, access_of(self.request).user.pk),
        }


def _gmo_authorisation(lab: Lab, public_id: Any) -> GmoAuthorisation:
    found = GmoAuthorisation.objects.filter(lab=lab, public_id=public_id).first()
    if found is None:
        raise services.InvalidDiaryEntry(
            "Invalid authorisation.", code="does_not_exist", attr="authorisation"
        )
    return found


@extend_schema(parameters=[LAB_PARAMETER])
class GmoDiaryViewSet(DiaryNested):
    model = GmoDiary
    action_perms = {
        "list": Perm.HANDLE_VIALS,
        "retrieve": Perm.HANDLE_VIALS,
        "open": Perm.HANDLE_VIALS,
        "describe": Perm.HANDLE_VIALS,
        "close": Perm.HANDLE_VIALS,
    }
    serializer_class = GmoDiaryOutputSerializer

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.gmo_diaries(access=access_of(self.request), lab=self.lab)

    def _fresh(self, diary: GmoDiary, code: int = status.HTTP_200_OK) -> Response:
        fresh = self.scoped_queryset().get(pk=diary.pk)
        return Response(
            GmoDiaryOutputSerializer(fresh, context=self.get_serializer_context()).data,
            status=code,
        )

    @extend_schema(
        request=GmoDiaryOpenInputSerializer,
        responses={200: GmoDiaryOutputSerializer, (403, PROBLEM): DIARY_REFUSED},
    )
    @action(detail=False, methods=["post"], url_path="open")
    def open(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Open the diary of a GMO authorisation of the lab (its own when it has one)."""
        lab = self.lab
        data = GmoDiaryOpenInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        authorisation = _gmo_authorisation(lab, data.validated_data["authorisation"])
        diary = services.gmo_diary_open(access=access_of(request), authorisation=authorisation)
        return self._fresh(diary)

    @extend_schema(
        request=GmoDiaryDescribeInputSerializer,
        responses={
            200: GmoDiaryOutputSerializer,
            (403, PROBLEM): DIARY_REFUSED,
            (409, PROBLEM): DIARY_CLOSED,
            (422, PROBLEM): DIARY_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="describe")
    def describe(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        diary: GmoDiary = self.get_object()
        data = GmoDiaryDescribeInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        described = services.gmo_diary_describe(
            access=access_of(request),
            diary=diary,
            description=data.validated_data["description"],
            factor_at=request.session.get(signin.VERIFIED_AT),
        )
        return self._fresh(described)

    @extend_schema(
        request=GmoDiaryCloseInputSerializer,
        responses={
            200: GmoDiaryOutputSerializer,
            (403, PROBLEM): DIARY_REFUSED,
            (409, PROBLEM): DIARY_CLOSED,
            (422, PROBLEM): DIARY_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="close")
    def close(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        diary: GmoDiary = self.get_object()
        data = GmoDiaryCloseInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        closed = services.gmo_diary_close(
            access=access_of(request),
            diary=diary,
            closed_on=values["closed_on"],
            final_report=values["final_report"],
            assessment=values["assessment"],
            factor_at=request.session.get(signin.VERIFIED_AT),
        )
        return self._fresh(closed)


@extend_schema(parameters=[LAB_PARAMETER])
class GmoDiaryEntryViewSet(DiaryNested):
    model = GmoDiaryEntry
    action_perms = {
        "list": Perm.HANDLE_VIALS,
        "retrieve": Perm.HANDLE_VIALS,
        "create": Perm.HANDLE_VIALS,
        "sign": Perm.HANDLE_VIALS,
        "correct": Perm.HANDLE_VIALS,
    }
    serializer_class = GmoDiaryEntryOutputSerializer
    filterset_class = GmoDiaryEntryFilter

    def scoped_queryset(self) -> QuerySet[Any]:
        return selectors.gmo_diary_entries(access=access_of(self.request), lab=self.lab)

    def _fresh(self, entry: GmoDiaryEntry, code: int = status.HTTP_200_OK) -> Response:
        fresh = self.scoped_queryset().get(pk=entry.pk)
        return Response(GmoDiaryEntryOutputSerializer(fresh).data, status=code)

    @extend_schema(
        request=GmoDiaryEntryInputSerializer,
        responses={
            201: GmoDiaryEntryOutputSerializer,
            (403, PROBLEM): DIARY_REFUSED,
            (409, PROBLEM): DIARY_CLOSED,
            (422, PROBLEM): DIARY_RULE,
        },
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        lab = self.lab
        data = GmoDiaryEntryInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        diary = (
            selectors.gmo_diaries(access=access_of(request), lab=lab)
            .filter(public_id=values["diary"])
            .first()
        )
        if diary is None:
            raise services.InvalidDiaryEntry("Invalid diary.", code="does_not_exist", attr="diary")
        entry = services.gmo_diary_entry_write(
            access=access_of(request),
            diary=diary,
            entry=services.ManualEntry(
                kind=values["kind"],
                text=values["text"],
                result=values["result"],
                reason=values["reason"],
                occurred_on=values["occurred_on"],
            ),
        )
        return self._fresh(entry, status.HTTP_201_CREATED)

    @extend_schema(
        request=None,
        responses={
            200: GmoDiaryEntryOutputSerializer,
            (403, PROBLEM): DIARY_REFUSED,
            (422, PROBLEM): DIARY_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="sign")
    def sign(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        entry: GmoDiaryEntry = self.get_object()
        signed = services.gmo_diary_entry_sign(
            access=access_of(request),
            entry=entry,
            factor_at=request.session.get(signin.VERIFIED_AT),
        )
        return self._fresh(signed)

    @extend_schema(
        request=GmoDiaryCorrectInputSerializer,
        responses={
            201: GmoDiaryEntryOutputSerializer,
            (403, PROBLEM): DIARY_REFUSED,
            (409, PROBLEM): DIARY_CLOSED,
            (422, PROBLEM): DIARY_RULE,
        },
    )
    @action(detail=True, methods=["post"], url_path="correct")
    def correct(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        entry: GmoDiaryEntry = self.get_object()
        data = GmoDiaryCorrectInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        member = (
            Membership.objects.filter(lab=self.lab, public_id=values["decided_by"])
            .select_related("user")
            .first()
        )
        decided_by = member.user if member is not None else None
        written = services.gmo_diary_entry_correct(
            access=access_of(request),
            entry=entry,
            text=values["text"],
            reason=values["reason"],
            decided_by=decided_by,
        )
        return self._fresh(written, status.HTTP_201_CREATED)


# --- the notice of the end of the quarantine activity (#162) -------------------------------------

END_NOTICE_REFUSED = OpenApiResponse(
    ProblemSerializer,
    "quarantine_end_not_due: nothing is owed for this permit or strain; quarantine_end_notified:"
    " recorded already",
)
END_NOTICE_RULE = OpenApiResponse(
    ProblemSerializer,
    "invalid on authorisation, strain, notified_on, reference or reason; name_missing",
)


# The lab's notices to ÚKZÚZ of the end of the quarantine activity, read like the permits; the
# notices owed (due) and recording one (record) for the managers. (Comments, not a docstring.)
@extend_schema(parameters=[LAB_PARAMETER])
class QuarantineEndNoticeViewSet(LabNested):
    model = QuarantineEndNotice
    action_perms = {
        "list": Perm.VIEW_LAB_PERMITS,
        "retrieve": Perm.VIEW_LAB_PERMITS,
        "due": Perm.VIEW_LAB_PERMITS,
        "record": Perm.APPROVE_REGULATED,
    }
    serializer_class = QuarantineEndNoticeOutputSerializer
    pagination_class = None

    def scoped_queryset(self) -> QuerySet[Any]:
        return (
            QuarantineEndNotice.objects.for_access(access_of(self.request), Perm.VIEW_LAB_PERMITS)
            .filter(lab=self.lab)
            .select_related("authorisation", "strain")
            .order_by("-notified_on", "-pk")
        )

    @extend_schema(responses={200: QuarantineEndDueSerializer(many=True)})
    @action(detail=False, methods=["get"], url_path="due")
    def due(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """The notices ÚKZÚZ is owed by the lab today."""
        lab = self.lab
        self.check_permissions(request)
        owed = end_notices_due([lab.pk], permit_today())
        return Response(QuarantineEndDueSerializer(owed, many=True).data)

    @extend_schema(
        request=QuarantineEndNoticeInputSerializer,
        responses={
            201: QuarantineEndNoticeOutputSerializer,
            (409, PROBLEM): END_NOTICE_REFUSED,
            (422, PROBLEM): END_NOTICE_RULE,
        },
    )
    @action(detail=False, methods=["post"], url_path="record")
    def record(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Record that ÚKZÚZ was told of the end of the activity, with a reason."""
        lab = self.lab
        data = QuarantineEndNoticeInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        authorisation = LabAuthorisation.objects.filter(
            lab=lab, public_id=values["authorisation"]
        ).first()
        if authorisation is None:
            raise services.InvalidEndNotice(
                "Invalid permit.", code="does_not_exist", attr="authorisation"
            )
        strain = None
        if values["strain"] is not None:
            strain = Strain.objects.filter(lab=lab, public_id=values["strain"]).first()
            if strain is None:
                raise services.InvalidEndNotice(
                    "Invalid strain.", code="does_not_exist", attr="strain"
                )
        notice = services.quarantine_end_notice_record(
            access=access_of(request),
            authorisation=authorisation,
            strain=strain,
            notified_on=values["notified_on"],
            reference=values["reference"],
            reason=values["reason"],
        )
        fresh = self.scoped_queryset().get(pk=notice.pk)
        return Response(
            QuarantineEndNoticeOutputSerializer(fresh).data, status=status.HTTP_201_CREATED
        )
