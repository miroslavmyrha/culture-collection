"""Shapes only: the rules across fields and rows are the services' (lineage.services).

Input never names the lab (it comes from the URL), a number, a status a service decides or a
strain (it comes from the passage). Passages, vials and boxes are referenced by public id
through ScopedRelatedField: an unknown id, a malformed one and one out of scope give the
same error.

A vial's location is in the output only when its strain is not regulated: `location` is null
and `location_masked` true for every reader of a regulated vial, a holder of the location
grant too, who reveals it one vial at a time (ADR 0009, amendment of 2026-10-19).
"""

from collections.abc import Mapping, Sequence
from contextlib import suppress
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import QuerySet
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail
from rest_framework.request import Request

from cultures.biosafety.models import (
    COUNTED_UNITS,
    DestructionMethod,
    Issuer,
    QuantityUnit,
    RestrictionKind,
)
from cultures.core.api import ScopedRelatedField
from cultures.growth.api.serializers import GrowthInputSerializer, GrowthOutputSerializer
from cultures.labs.access import access_of
from cultures.labs.models import Lab, Membership
from cultures.labs.services import holds_location_grant
from cultures.lineage import selectors
from cultures.lineage.models import (
    CHECK_VALUE_DIGITS,
    CHECK_VALUE_PLACES,
    MAX_VIALS_PER_BATCH,
    Batch,
    BatchCheck,
    BatchStatus,
    CheckKind,
    CheckMethod,
    CheckResult,
    CheckStage,
    CheckStatus,
    CheckUnit,
    DestructionRecord,
    DestructionStatus,
    DestructionVial,
    GmoDiary,
    GmoDiaryEntry,
    GmoDiaryEntryKind,
    Method,
    Passage,
    Purpose,
    QuarantineEndNotice,
    QuarantineEndOccasion,
    RegisterBook,
    RegisterBookKeeper,
    RegisterLine,
    RegisterLineKind,
    RegisterSheet,
    Vial,
    VialPlacement,
    VialStatus,
)
from cultures.lineage.services import MANUAL_TARGETS, Location, position_label
from cultures.storage.models import StorageUnit
from cultures.strains.models import Strain
from cultures.users.models import User

REASON_HELP = "Why, in a sentence. Stored for good: name no person."
NOTE_HELP = "What was seen, in a sentence. Required for a reduced result. Name no person."


def passages_to_preserve(request: Request) -> QuerySet[Passage]:
    return selectors.passages_to_preserve(access_of(request))


def boxes_to_fill(request: Request) -> QuerySet[StorageUnit]:
    """Boxes of any lab where the caller handles vials: the service keeps the vial's own lab."""
    return selectors.boxes_to_fill(access_of(request))


class PassageOutputSerializer(serializers.ModelSerializer[Passage]):
    strain = serializers.UUIDField(source="strain.public_id", read_only=True)
    source_kind = serializers.SerializerMethodField()
    # The passage it was grown from, for a subculture.
    source_passage = serializers.UUIDField(
        source="source_passage.public_id", read_only=True, allow_null=True, default=None
    )
    # The vial it was revived from, for a revival.
    source_vial = serializers.UUIDField(
        source="source_vial.public_id", read_only=True, allow_null=True, default=None
    )
    # Where it sits in the strain's tree from the deposit (#19): the passage it was grown from,
    # or for a revival the passage the vial's batch was preserved from. Null for passage 0.
    parent = serializers.SerializerMethodField()  # type: ignore[assignment]  # Field.parent
    # The revived vial's label, for a revival.
    source_vial_label = serializers.SerializerMethodField()
    # How it was grown (#79): the strain's conditions unless the caller gave others.
    growth = GrowthOutputSerializer(source="*", read_only=True)

    class Meta:
        model = Passage
        fields = (
            "public_id",
            "strain",
            "number",
            "source_kind",
            "source_passage",
            "source_vial",
            "parent",
            "source_vial_label",
            "growth",
            "created_at",
        )
        read_only_fields = fields

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_parent(self, passage: Passage) -> str | None:
        if passage.source_passage is not None:
            return str(passage.source_passage.public_id)
        if passage.source_vial is not None:
            return str(passage.source_vial.batch.passage.public_id)
        return None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_source_vial_label(self, passage: Passage) -> str | None:
        vial = passage.source_vial
        if vial is None:
            return None
        return f"{passage.strain.accession_number} / {vial.batch.number} / {vial.seq}"

    @extend_schema_field(serializers.ChoiceField(choices=["deposit", "passage", "vial"]))
    def get_source_kind(self, passage: Passage) -> str:
        if passage.source_deposit_id is not None:
            return "deposit"
        return "passage" if passage.source_passage_id is not None else "vial"


class GrowthOverrideInputSerializer(serializers.Serializer[None]):
    """The conditions a subculture or a revival used, when they are not the strain's. Left out,
    the passage records the strain's own."""

    growth = GrowthInputSerializer(required=False, allow_null=True, default=None)


class SubcultureInputSerializer(GrowthOverrideInputSerializer):
    source_passage = ScopedRelatedField(model=Passage, scope=passages_to_preserve)


class LatestChecksSerializer(serializers.Serializer[Batch]):
    """The result of the batch's latest valid check of each kind, null when there is none
    (selectors.batch_list)."""

    identity = serializers.ChoiceField(
        choices=CheckResult.choices, source="latest_identity", allow_null=True
    )
    purity = serializers.ChoiceField(
        choices=CheckResult.choices, source="latest_purity", allow_null=True
    )
    viability = serializers.ChoiceField(
        choices=CheckResult.choices, source="latest_viability", allow_null=True
    )


class BatchOutputSerializer(serializers.ModelSerializer[Batch]):
    strain = serializers.UUIDField(source="strain.public_id", read_only=True)
    passage = serializers.UUIDField(source="passage.public_id", read_only=True)
    passage_number = serializers.IntegerField(source="passage.number", read_only=True)
    method = serializers.ChoiceField(choices=Method.choices, read_only=True)
    purpose = serializers.ChoiceField(choices=Purpose.choices, read_only=True)
    status = serializers.ChoiceField(choices=BatchStatus.choices, read_only=True)
    vials_available = serializers.IntegerField(read_only=True)
    # Available vials that may go out: of a released distribution batch, else 0.
    vials_distributable = serializers.IntegerField(read_only=True)
    latest_checks = LatestChecksSerializer(source="*", read_only=True)

    class Meta:
        model = Batch
        fields = (
            "public_id",
            "strain",
            "number",
            "passage",
            "passage_number",
            "method",
            "cryoprotectant",
            "preserved_on",
            "purpose",
            "status",
            "status_reason",
            "status_changed_at",
            "latest_checks",
            "vial_count_created",
            "vials_available",
            "vials_distributable",
            "created_at",
        )
        read_only_fields = fields


class BatchDecisionInputSerializer(serializers.Serializer[None]):
    """A release or a hold: why, in a sentence."""

    reason = serializers.CharField(help_text=REASON_HELP)


def batches_to_check(request: Request) -> QuerySet[Batch]:
    return selectors.batches_to_check(access_of(request))


def vials_to_check(request: Request) -> QuerySet[Vial]:
    return selectors.vials_to_check(access_of(request))


def checks_to_correct(request: Request) -> QuerySet[BatchCheck]:
    return selectors.checks_to_correct(access_of(request))


class BatchCheckOutputSerializer(serializers.ModelSerializer[BatchCheck]):
    batch = serializers.UUIDField(source="batch.public_id", read_only=True)
    batch_number = serializers.IntegerField(source="batch.number", read_only=True)
    kind = serializers.ChoiceField(choices=CheckKind.choices, read_only=True)
    stage = serializers.ChoiceField(choices=CheckStage.choices, read_only=True)
    method = serializers.ChoiceField(choices=CheckMethod.choices, read_only=True)
    result = serializers.ChoiceField(choices=CheckResult.choices, read_only=True)
    unit = serializers.ChoiceField(choices=CheckUnit.choices, allow_blank=True, read_only=True)
    status = serializers.ChoiceField(choices=CheckStatus.choices, read_only=True)
    # The username of the person who made the check: shown to the lab's members, like the
    # member list. The audit trail holds only the user's id.
    performed_by = serializers.CharField(source="performed_by.username", read_only=True)
    vial = serializers.UUIDField(
        source="vial.public_id", read_only=True, allow_null=True, default=None
    )
    vial_label = serializers.SerializerMethodField()
    supersedes = serializers.UUIDField(
        source="supersedes.public_id", read_only=True, allow_null=True, default=None
    )

    class Meta:
        model = BatchCheck
        fields = (
            "public_id",
            "batch",
            "batch_number",
            "kind",
            "stage",
            "checked_on",
            "performed_by",
            "method",
            "method_detail",
            "result",
            "value",
            "unit",
            "vial",
            "vial_label",
            "note",
            "status",
            "supersedes",
            "reason",
            "created_at",
        )
        read_only_fields = fields

    def get_vial_label(self, check: BatchCheck) -> str | None:
        if check.vial is None:
            return None
        return f"{check.batch.strain.accession_number} / {check.batch.number} / {check.vial.seq}"


class CheckInputSerializer(serializers.Serializer[None]):
    batch = ScopedRelatedField(model=Batch, scope=batches_to_check)
    kind = serializers.ChoiceField(choices=CheckKind.choices)
    stage = serializers.ChoiceField(choices=CheckStage.choices)
    checked_on = serializers.DateField()
    method = serializers.ChoiceField(choices=CheckMethod.choices)
    method_detail = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default=""
    )
    result = serializers.ChoiceField(choices=CheckResult.choices)
    value = serializers.DecimalField(
        max_digits=CHECK_VALUE_DIGITS,
        decimal_places=CHECK_VALUE_PLACES,
        required=False,
        allow_null=True,
        default=None,
    )
    unit = serializers.ChoiceField(
        choices=CheckUnit.choices, required=False, allow_null=True, default=None
    )
    vial = ScopedRelatedField(
        model=Vial, scope=vials_to_check, required=False, allow_null=True, default=None
    )
    note = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default="", help_text=NOTE_HELP
    )
    # A correction: the check this one replaces, entered in error with the reason.
    supersedes = ScopedRelatedField(
        model=BatchCheck,
        scope=checks_to_correct,
        required=False,
        allow_null=True,
        default=None,
    )
    reason = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default="", help_text=REASON_HELP
    )


class CheckErrorInputSerializer(serializers.Serializer[None]):
    reason = serializers.CharField(max_length=2000, help_text=REASON_HELP)


class PreserveInputSerializer(serializers.Serializer[None]):
    passage = ScopedRelatedField(model=Passage, scope=passages_to_preserve)
    method = serializers.ChoiceField(choices=Method.choices)
    purpose = serializers.ChoiceField(choices=Purpose.choices)
    cryoprotectant = serializers.CharField(
        max_length=100, required=False, allow_blank=True, default=""
    )
    preserved_on = serializers.DateField()
    vial_count = serializers.IntegerField(min_value=1, max_value=MAX_VIALS_PER_BATCH)
    box = ScopedRelatedField(
        model=StorageUnit, scope=boxes_to_fill, required=False, allow_null=True, default=None
    )
    # #170: the lab stays within a quantity of its permit the app does not measure (a mass, a
    # volume, CFU). Asked only when such a permit covers the strain's agent: the answer
    # within_permit_unconfirmed says the quantity.
    within_permit = serializers.BooleanField(required=False, default=False)


class LocationSerializer(serializers.Serializer[Location]):
    box = serializers.UUIDField(source="box.public_id")
    box_name = serializers.CharField(source="box.name")
    # The names from the root down to the box: "Freezer A / Rack 1 / Box 1".
    path = serializers.ListField(child=serializers.CharField())
    row = serializers.IntegerField()
    col = serializers.IntegerField()
    # A field named label shadows Field.label for the type checker only: DRF's metaclass takes
    # declared fields off the class.
    label = serializers.CharField()  # type: ignore[assignment]


def _location(placement: VialPlacement, paths: dict[int, list[str]]) -> Location:
    return Location(
        box=placement.box, path=paths[placement.box_id], row=placement.row, col=placement.col
    )


def vial_context(
    base: Mapping[str, Any], *, lab: Lab, user: User, vials: Sequence[Vial]
) -> dict[str, Any]:
    """The context of VialOutputSerializer for rows of selectors.vial_list: the box paths of the
    rows, in one query, and whether the reader may reveal. Every answer that shows vials builds
    it here, so the masking is the same wherever a vial is listed (ADR 0009)."""
    boxes = [p.box for vial in vials for p in vars(vial)["open_placements"]]
    return {
        **base,
        "paths": selectors.box_paths(boxes),
        "may_reveal": holds_location_grant(lab_id=lab.pk, user=user),
    }


class PoliceReportSerializer(serializers.Serializer[Vial]):
    """The loss a vial is in, when the police must be told of it (#159, act 281/2002 Sb.,
    § 5(5)): the day it was reported and the police reference, both null until a manager records
    them."""

    reported_on = serializers.DateField(source="loss_reported_on", allow_null=True)
    reference = serializers.CharField(source="loss_reference", allow_null=True)


class EscapeNoticeSerializer(serializers.Serializer[dict[str, Any]]):
    """A notice of an escape a lost vial owes (#184): to SÚJB for a VRAT, to ÚKZÚZ for a
    quarantine pest; the day and reference null until a manager records them."""

    authority = serializers.ChoiceField(choices=Issuer.choices)
    notified_on = serializers.DateField(allow_null=True)
    reference = serializers.CharField(allow_null=True)


class VialOutputSerializer(serializers.ModelSerializer[Vial]):
    """Context: `paths`, the box paths of the rows shown (selectors.box_paths), and
    `may_reveal`, whether the reader holds the lab's location grant: vial_context."""

    label = serializers.SerializerMethodField()  # type: ignore[assignment]  # see LocationSerializer
    batch = serializers.UUIDField(source="batch.public_id", read_only=True)
    batch_number = serializers.IntegerField(source="batch.number", read_only=True)
    status = serializers.ChoiceField(choices=VialStatus.choices, read_only=True)
    placed = serializers.SerializerMethodField()
    location = serializers.SerializerMethodField()
    location_masked = serializers.SerializerMethodField()
    can_reveal = serializers.SerializerMethodField()
    # Null unless the vial is lost and was lost while its strain was a VRAT or RAT (#159).
    police_report = serializers.SerializerMethodField()
    # The notices of an escape the loss owes (#184), empty unless the vial is lost while its
    # strain was a VRAT or a quarantine pest.
    escape_notices = serializers.SerializerMethodField()

    class Meta:
        model = Vial
        fields = (
            "public_id",
            "label",
            "batch",
            "batch_number",
            "seq",
            "barcode",
            "status",
            "status_changed_at",
            "placed",
            "location",
            "location_masked",
            "can_reveal",
            "police_report",
            "escape_notices",
        )
        read_only_fields = fields

    def get_label(self, vial: Vial) -> str:
        return f"{vial.batch.strain.accession_number} / {vial.batch.number} / {vial.seq}"

    def _open(self, vial: Vial) -> VialPlacement | None:
        found: list[VialPlacement] = vars(vial)["open_placements"]  # the prefetch, at most one
        return found[0] if found else None

    # Whether the vial is in a box: true for a masked one too, a fact the bench sees anyway.
    def get_placed(self, vial: Vial) -> bool:
        return self._open(vial) is not None

    @extend_schema_field(LocationSerializer(allow_null=True))
    def get_location(self, vial: Vial) -> dict[str, Any] | None:
        placement = self._open(vial)
        if vars(vial)["regulated"] or placement is None:
            return None
        return LocationSerializer(_location(placement, self.context["paths"])).data

    def get_location_masked(self, vial: Vial) -> bool:
        return bool(vars(vial)["regulated"]) and self._open(vial) is not None

    def get_can_reveal(self, vial: Vial) -> bool:
        return self.get_location_masked(vial) and bool(self.context.get("may_reveal"))

    @extend_schema_field(PoliceReportSerializer(allow_null=True))
    def get_police_report(self, vial: Vial) -> dict[str, Any] | None:
        if not vars(vial)["loss_reportable"]:
            return None
        return PoliceReportSerializer(vial).data

    @extend_schema_field(EscapeNoticeSerializer(many=True))
    def get_escape_notices(self, vial: Vial) -> list[dict[str, Any]]:
        found = vars(vial)
        return [
            {
                "authority": authority,
                "notified_on": found[f"escape_{authority}_on"],
                "reference": found[f"escape_{authority}_reference"],
            }
            for authority in (Issuer.SUJB, Issuer.UKZUZ)
            if found.get(f"escape_{authority}_due")
        ]


class PlaceInputSerializer(serializers.Serializer[None]):
    box = ScopedRelatedField(model=StorageUnit, scope=boxes_to_fill)
    row = serializers.IntegerField(min_value=1, max_value=26)
    col = serializers.IntegerField(min_value=1, max_value=26)


def vials_to_place(request: Request) -> QuerySet[Vial]:
    """Vials of any lab where the caller handles vials: the service keeps the box's lab."""
    return selectors.vials_to_check(access_of(request))


class PlacementInputSerializer(serializers.Serializer[None]):
    # The vial's public id, resolved with the others of the list in one query
    # (PlaceManyInputSerializer), with ScopedRelatedField's one error for a missing, malformed
    # or foreign id.
    vial = serializers.CharField(max_length=64)
    row = serializers.IntegerField(min_value=1, max_value=26)
    col = serializers.IntegerField(min_value=1, max_value=26)


class PlacedVialsOutputSerializer(serializers.Serializer[None]):
    """The vials placed by one call (#77), in the order asked, as the vial list shows them."""

    vials = VialOutputSerializer(many=True)


class PlaceManyInputSerializer(serializers.Serializer[None]):
    """Several vials in no box, each to its own position of the box in the URL (#77)."""

    placements = serializers.ListField(
        child=PlacementInputSerializer(), allow_empty=False, max_length=MAX_VIALS_PER_BATCH
    )

    def validate_placements(self, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ids: dict[int, UUID] = {}
        for i, entry in enumerate(entries):
            with suppress(ValueError):
                ids[i] = UUID(entry["vial"])
        found = {
            vial.public_id: vial
            for vial in vials_to_place(self.context["request"]).filter(
                public_id__in=set(ids.values())
            )
        }
        missing = {
            str(i): {"vial": [ErrorDetail("Invalid vial.", code="does_not_exist")]}
            for i in range(len(entries))
            if ids.get(i) not in found
        }
        if missing:
            raise serializers.ValidationError(missing)
        return [{**entry, "vial": found[ids[i]]} for i, entry in enumerate(entries)]


MANUAL_CHOICES = [(s.value, s.label) for s in VialStatus if s in MANUAL_TARGETS]


class VialStatusInputSerializer(serializers.Serializer[None]):
    status = serializers.ChoiceField(choices=MANUAL_CHOICES)
    reason = serializers.CharField(help_text=REASON_HELP)


class LossReportInputSerializer(serializers.Serializer[None]):
    # The vial's status_changed_at as the page read it: which loss is reported.
    lost_at = serializers.DateTimeField()
    reported_on = serializers.DateField()
    reference = serializers.CharField(
        max_length=100,
        help_text="The reference the police gave the report, as they wrote it. Name no person.",
    )
    reason = serializers.CharField(help_text=REASON_HELP)


class EscapeNoticeInputSerializer(serializers.Serializer[None]):
    # The vial's status_changed_at as the page read it: which loss is notified.
    lost_at = serializers.DateTimeField()
    authority = serializers.ChoiceField(choices=Issuer.choices)
    notified_on = serializers.DateField()
    reference = serializers.CharField(
        max_length=100,
        help_text="The reference the authority gave the notice, as written. Name no person.",
    )
    reason = serializers.CharField(help_text=REASON_HELP)


# The destruction record (#160).
# A strain's vials marked to destroy at one time: several batches of a deaccessioned strain fit.
MAX_VIALS_PER_DESTRUCTION = 1000


def strains_to_destroy(request: Request) -> QuerySet[Strain]:
    return selectors.strains_to_destroy(access_of(request))


def witnesses(request: Request) -> QuerySet[Membership]:
    return selectors.witnesses(access_of(request))


class DestructionVialSerializer(serializers.Serializer[DestructionVial]):
    public_id = serializers.UUIDField(source="vial.public_id")
    # "<accession number> / <batch> / <number>", never a place (ADR 0009).
    label = serializers.SerializerMethodField()  # type: ignore[assignment]

    def get_label(self, row: DestructionVial) -> str:
        number = self.context["accession_number"] or "-"
        return f"{number} / {row.vial.batch.number} / {row.vial.seq}"


class DestructionOutputSerializer(serializers.ModelSerializer[DestructionRecord]):
    """A destruction record as recorded. People are usernames, shown to the lab's members like
    the member list; their first and last names (`*_name`) are kept on the record as they were
    and outlast an erasure (#351); the audit trail holds only their ids (ADR 0005)."""

    number = serializers.CharField(source="label", read_only=True)
    strain = serializers.UUIDField(source="strain.public_id", read_only=True)
    method = serializers.ChoiceField(choices=DestructionMethod.choices, read_only=True)
    status = serializers.ChoiceField(choices=DestructionStatus.choices, read_only=True)
    witness = serializers.CharField(
        source="witness.username", read_only=True, allow_null=True, default=None
    )
    # The quarantine pest's permit whose declared method the record used.
    permit_reference = serializers.CharField(
        source="authorisation.permit_reference", read_only=True, allow_null=True, default=None
    )
    recorded_by = serializers.CharField(source="recorded_by.username", read_only=True)
    confirmed_by = serializers.CharField(
        source="confirmed_by.username", read_only=True, allow_null=True, default=None
    )
    entered_in_error_by = serializers.CharField(
        source="entered_in_error_by.username", read_only=True, allow_null=True, default=None
    )
    # A regulated strain's record that a manager other than the recorder has still to confirm.
    awaits_confirmation = serializers.SerializerMethodField()
    vials = serializers.SerializerMethodField()

    class Meta:
        model = DestructionRecord
        fields = (
            "public_id",
            "number",
            "strain",
            "destroyed_on",
            "method",
            "method_detail",
            "verification",
            "contractor",
            "handover_document",
            "inactivated_in_lab",
            "run",
            "reason",
            "witness",
            "permit_reference",
            "recorded_by",
            "recorded_at",
            "confirmed_by",
            "confirmed_at",
            "completed_at",
            "awaits_confirmation",
            "status",
            "error_reason",
            "entered_in_error_by",
            "entered_in_error_at",
            "vials",
            "recorded_by_name",
            "witness_name",
            "confirmed_by_name",
            "entered_in_error_by_name",
        )
        read_only_fields = fields

    def get_awaits_confirmation(self, record: DestructionRecord) -> bool:
        return record.status == DestructionStatus.VALID and record.completed_at is None

    @extend_schema_field(DestructionVialSerializer(many=True))
    def get_vials(self, record: DestructionRecord) -> list[dict[str, Any]]:
        rows: Any = record.vials.all()
        context = {"accession_number": record.strain.accession_number}
        return list(DestructionVialSerializer(rows, many=True, context=context).data)


class DestructionInputSerializer(serializers.Serializer[None]):
    strain = ScopedRelatedField(model=Strain, scope=strains_to_destroy)
    # The vials' public ids, resolved in one query (as PlaceManyInputSerializer), with one error
    # for a missing, malformed or foreign id.
    vials = serializers.ListField(
        child=serializers.CharField(max_length=64),
        allow_empty=False,
        max_length=MAX_VIALS_PER_DESTRUCTION,
    )
    destroyed_on = serializers.DateField()
    method = serializers.ChoiceField(choices=DestructionMethod.choices)
    method_detail = serializers.CharField(
        max_length=200,
        required=False,
        allow_blank=True,
        default="",
        help_text="The method in words: required for other. Name no person.",
    )
    verification = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        default="",
        help_text=(
            "How the inactivation was verified, for example the indicator and its result."
            " Required for a regulated strain. Name no person."
        ),
    )
    contractor = serializers.CharField(
        max_length=200,
        required=False,
        allow_blank=True,
        default="",
        help_text="The outside firm that took the material: its name and company number.",
    )
    handover_document = serializers.CharField(
        max_length=100, required=False, allow_blank=True, default=""
    )
    inactivated_in_lab = serializers.BooleanField(required=False, default=True)
    run = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        default="",
        help_text="The autoclave cycle or run, as the lab names it. Name no person.",
    )
    # A member of the lab, by their membership's public id (the member list's).
    witness = ScopedRelatedField(
        model=Membership, scope=witnesses, required=False, allow_null=True, default=None
    )
    reason = serializers.CharField(max_length=2000, help_text=REASON_HELP)

    def validate_vials(self, entries: list[str]) -> list[Vial]:
        ids: dict[int, UUID] = {}
        for i, entry in enumerate(entries):
            with suppress(ValueError):
                ids[i] = UUID(entry)
        found = {
            vial.public_id: vial
            for vial in vials_to_place(self.context["request"]).filter(
                public_id__in=set(ids.values())
            )
        }
        missing = {
            str(i): [ErrorDetail("Invalid vial.", code="does_not_exist")]
            for i in range(len(entries))
            if ids.get(i) not in found
        }
        if missing:
            raise serializers.ValidationError(missing)
        return [found[ids[i]] for i in range(len(entries))]


class DestructionErrorInputSerializer(serializers.Serializer[None]):
    reason = serializers.CharField(max_length=2000, help_text=REASON_HELP)


class BarcodeInputSerializer(serializers.Serializer[None]):
    barcode = serializers.CharField(max_length=64, allow_blank=True)


class RevealOutputSerializer(serializers.Serializer[None]):
    location = LocationSerializer(allow_null=True)


# The box grid (#15). A position names its vial only when the vial's strain is not regulated:
# a regulated vial's position says `masked` and nothing else, to every reader, a holder of the
# location grant too (ADR 0009). The grid shows that the position is taken, never by what.


class BoxVialSerializer(serializers.Serializer[Vial]):
    public_id = serializers.UUIDField()
    label = serializers.SerializerMethodField()  # type: ignore[assignment]  # see LocationSerializer
    status = serializers.ChoiceField(choices=VialStatus.choices)
    barcode = serializers.CharField(allow_null=True)
    strain = serializers.UUIDField(source="batch.strain.public_id")
    accession_number = serializers.CharField(source="batch.strain.accession_number")
    # The organism (#80): the name of the strain's current taxon, without its authority.
    taxon_name = serializers.CharField(source="batch.strain.taxon.name")

    def get_label(self, vial: Vial) -> str:
        return f"{vial.batch.strain.accession_number} / {vial.batch.number} / {vial.seq}"


class BoxPositionSerializer(serializers.Serializer[selectors.BoxPosition]):
    """One taken position (selectors.box_positions): the vial, or `masked` without it. The
    selector leaves the vial of a regulated strain out already (ADR 0009, #233)."""

    row = serializers.IntegerField()
    col = serializers.IntegerField()
    label = serializers.SerializerMethodField()  # type: ignore[assignment]
    masked = serializers.BooleanField(read_only=True)
    vial = serializers.SerializerMethodField()

    def get_label(self, position: selectors.BoxPosition) -> str:
        return position_label(position.row, position.col)

    @extend_schema_field(BoxVialSerializer(allow_null=True))
    def get_vial(self, position: selectors.BoxPosition) -> dict[str, Any] | None:
        return None if position.vial is None else BoxVialSerializer(position.vial).data


class BoxOutputSerializer(serializers.ModelSerializer[StorageUnit]):
    """A box in the list: its size, without its positions."""

    rows = serializers.IntegerField(read_only=True)  # a box always has a size
    cols = serializers.IntegerField(read_only=True)

    class Meta:
        model = StorageUnit
        fields: tuple[str, ...] = ("public_id", "name", "rows", "cols")
        read_only_fields: tuple[str, ...] = fields


class BoxGridOutputSerializer(BoxOutputSerializer):
    """A box with every taken position (context `positions`, selectors.box_positions). A
    position missing from the list is empty."""

    positions = serializers.SerializerMethodField()

    class Meta(BoxOutputSerializer.Meta):
        fields = (*BoxOutputSerializer.Meta.fields, "positions")
        read_only_fields = fields

    @extend_schema_field(BoxPositionSerializer(many=True))
    def get_positions(self, box: StorageUnit) -> list[dict[str, Any]]:
        return list(BoxPositionSerializer(self.context["positions"], many=True).data)


# The reveal log (#83): who revealed where a regulated vial is, which vial and when, for the
# lab's managers. Built from the event and the rows it names (selectors.reveal_list); no field
# here reads a placement, a box or a path, and the event holds none (ADR 0009).


class RevealFilterSerializer(serializers.Serializer[None]):
    """The query of the reveal log. Days are Czech days, both included."""

    since = serializers.DateField(required=False, help_text="From this Czech day on")
    until = serializers.DateField(required=False, help_text="Up to this Czech day, included")
    person = serializers.UUIDField(required=False, help_text="The public id of a user")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        since, until = attrs.get("since"), attrs.get("until")
        if since is not None and until is not None and since > until:
            raise serializers.ValidationError(
                {"until": "The last day comes before the first."}, code="invalid_range"
            )
        return attrs


class RevealPersonSerializer(serializers.Serializer[dict[str, Any]]):
    """The user who revealed, as the user row holds them now (ADR 0005): an erased person keeps
    the tombstone username, empty names and `erased` true."""

    public_id = serializers.UUIDField()
    username = serializers.CharField()
    first_name = serializers.CharField()
    last_name = serializers.CharField()
    erased = serializers.BooleanField()


class RevealLogEntrySerializer(serializers.Serializer[Any]):
    occurred_at = serializers.DateTimeField()
    # Null for an actor that is not a user; a reveal needs a signed-in person, so none yet.
    person = serializers.SerializerMethodField()
    vial = serializers.UUIDField(source="subject_id")
    # "<accession> / <batch> / <seq>", the vial's label everywhere; null when the row is gone.
    vial_label = serializers.SerializerMethodField()
    strain = serializers.UUIDField(source="strain_id", allow_null=True)
    accession_number = serializers.CharField(allow_null=True)

    @extend_schema_field(RevealPersonSerializer(allow_null=True))
    def get_person(self, event: Any) -> dict[str, Any] | None:
        facts = vars(event)
        if facts["person_id"] is None:
            return None
        return {
            "public_id": facts["person_id"],
            "username": facts["person_username"],
            "first_name": facts["person_first_name"],
            "last_name": facts["person_last_name"],
            "erased": facts["person_erased_at"] is not None,
        }

    def get_vial_label(self, event: Any) -> str | None:
        facts = vars(event)
        number, batch, seq = facts["accession_number"], facts["batch_number"], facts["vial_seq"]
        if number is None or batch is None or seq is None:
            return None
        return f"{number} / {batch} / {seq}"


# --- The VRAT and RAT register (#171) ----------------------------------------------------------


class RegisterSheetOutputSerializer(serializers.ModelSerializer[RegisterSheet]):
    """A sheet of the register with its head (decree 474/2002 Sb., Annex 3): workplace, agent and
    its ordinal, unit; its last number, the stock its last line states (empty while a keeper has
    not given a measured quantity), and the lines waiting for a signature."""

    book = serializers.ChoiceField(choices=RestrictionKind.choices, read_only=True)
    unit = serializers.ChoiceField(choices=QuantityUnit.choices, read_only=True)
    unit_label = serializers.CharField(source="get_unit_display", read_only=True)
    counted = serializers.SerializerMethodField()
    workplace = serializers.CharField(source="workplace.name", read_only=True)
    workplace_location = serializers.CharField(source="workplace.location", read_only=True)
    unsigned = serializers.IntegerField(read_only=True)
    last_number = serializers.IntegerField(read_only=True, allow_null=True)
    stock = serializers.DecimalField(
        max_digits=14, decimal_places=3, read_only=True, allow_null=True
    )
    opening_signed = serializers.BooleanField(read_only=True)
    # Whether the reader keeps the lab's register: only a keeper signs, corrects and opens.
    can_sign = serializers.SerializerMethodField()

    class Meta:
        model = RegisterSheet
        fields = (
            "public_id",
            "book",
            "agent_key",
            "agent_name",
            "ordinal",
            "unit",
            "unit_label",
            "counted",
            "workplace",
            "workplace_location",
            "unsigned",
            "last_number",
            "stock",
            "opening_signed",
            "can_sign",
            "closed_at",
            "created_at",
        )
        read_only_fields = fields

    def get_counted(self, sheet: RegisterSheet) -> bool:
        return sheet.unit in COUNTED_UNITS

    def get_can_sign(self, sheet: RegisterSheet) -> bool:
        return bool(self.context.get("keeper", False))


class RegisterLineOutputSerializer(serializers.ModelSerializer[RegisterLine]):
    """A line of a sheet, the columns of Annex 3. People are usernames, shown to the people who
    read the register; their first and last names (`written_by_name`, `signed_by_name`) are kept
    on the line as they were and outlast an erasure (#351); the audit trail holds only their ids
    (ADR 0005)."""

    sheet = serializers.UUIDField(source="sheet.public_id", read_only=True)
    kind = serializers.ChoiceField(choices=RegisterLineKind.choices, read_only=True)
    corrects = serializers.IntegerField(
        source="corrects.number", read_only=True, allow_null=True, default=None
    )
    written_by = serializers.CharField(
        source="written_by.username", read_only=True, allow_null=True, default=None
    )
    signed_by = serializers.CharField(
        source="signed_by.username", read_only=True, allow_null=True, default=None
    )

    class Meta:
        model = RegisterLine
        fields = (
            "public_id",
            "sheet",
            "number",
            "kind",
            "entered_on",
            "received",
            "issued",
            "stock",
            "vials",
            "counterparty",
            "document",
            "note",
            "corrects",
            "written_by",
            "signed_by",
            "signed_at",
            "written_by_name",
            "signed_by_name",
        )
        read_only_fields = fields


class RegisterSignInputSerializer(serializers.Serializer[dict[str, Any]]):
    # A measured unit's quantity of the line (its stock for the opening); none in a counted unit.
    quantity = serializers.DecimalField(
        max_digits=14, decimal_places=3, min_value=Decimal(0), required=False, allow_null=True
    )


class RegisterCorrectInputSerializer(serializers.Serializer[dict[str, Any]]):
    received = serializers.DecimalField(
        max_digits=14, decimal_places=3, min_value=Decimal(0), required=False, allow_null=True
    )
    issued = serializers.DecimalField(
        max_digits=14, decimal_places=3, min_value=Decimal(0), required=False, allow_null=True
    )
    # Blank passes here: the service says what is missing ("Say what the correction corrects.").
    note = serializers.CharField(max_length=500, allow_blank=True)


class RegisterOpenOutputSerializer(serializers.Serializer[dict[str, Any]]):
    # How many sheets the keeper opened; none when every agent held has its sheet.
    opened = serializers.IntegerField()


# --- the register book (#355) -----------------------------------------------------------------


class RegisterBookKeeperOutputSerializer(serializers.ModelSerializer[RegisterBookKeeper]):
    """A designated person who signed the book's opening page: the name and permanent address
    kept on the book as they were (decree 474/2002 Sb., § 5 odst. 3 a) 5; #351)."""

    class Meta:
        model = RegisterBookKeeper
        fields = ("public_id", "name", "address", "signed_at")
        read_only_fields = fields


class RegisterBookSheetSerializer(serializers.ModelSerializer[RegisterSheet]):
    """A sheet on the book's list of registered agents (§ 5 odst. 3 b))."""

    unit_label = serializers.CharField(source="get_unit_display", read_only=True)

    class Meta:
        model = RegisterSheet
        fields = ("public_id", "ordinal", "agent_name", "unit_label", "closed_at")
        read_only_fields = fields


class RegisterBookOutputSerializer(serializers.ModelSerializer[RegisterBook]):
    """A register book (#355): its opening page with the designated persons who signed it, its
    list of registered agents, its close with the keep-until day and its handover to SÚJB. Names
    and addresses are those kept on the book, shown to the people who read the register."""

    book = serializers.ChoiceField(choices=RestrictionKind.choices, read_only=True)
    workplace = serializers.CharField(source="workplace.name", read_only=True)
    workplace_location = serializers.CharField(source="workplace.location", read_only=True)
    keepers = RegisterBookKeeperOutputSerializer(many=True, read_only=True)
    sheets = RegisterBookSheetSerializer(many=True, read_only=True)
    sheet_count = serializers.IntegerField(read_only=True)
    unsigned = serializers.IntegerField(read_only=True)
    # The holder and the day records start recorded, the statutory representative and one
    # designated person signed (§ 5 odst. 3 a)).
    opening_complete = serializers.SerializerMethodField()
    # A VRAT book whose lab no longer holds a valid VRAT permit and that is not handed over yet:
    # close it and hand the whole register to SÚJB (act 281/2002 Sb., § 16 odst. 3).
    handover_due = serializers.SerializerMethodField()
    can_sign = serializers.SerializerMethodField()
    # Whether the reader signed the opening page already: a designated person signs it once.
    signed_by_reader = serializers.SerializerMethodField()
    # Whether the reader represents the lab's statutory body and may sign for it (#355).
    can_sign_statutory = serializers.SerializerMethodField()

    class Meta:
        model = RegisterBook
        fields = (
            "public_id",
            "book",
            "number",
            "workplace",
            "workplace_location",
            "holder_name",
            "holder_seat",
            "holder_ico",
            "records_from",
            "statutory_name",
            "statutory_address",
            "statutory_signed_at",
            "recorded_by_name",
            "keepers",
            "sheets",
            "sheet_count",
            "unsigned",
            "opening_complete",
            "closed_on",
            "close_reason",
            "last_record_on",
            "closed_by_name",
            "keep_until",
            "handed_over_on",
            "handover_reference",
            "handed_over_by_name",
            "handover_due",
            "can_sign",
            "signed_by_reader",
            "can_sign_statutory",
            "created_at",
        )
        read_only_fields = fields

    def get_opening_complete(self, book: RegisterBook) -> bool:
        return book.opening_complete and vars(book).get("signed_keepers", 0) > 0

    def get_handover_due(self, book: RegisterBook) -> bool:
        ended = self.context.get("vrat_permit_ended", False)
        return book.book == RestrictionKind.CZ_VRAT and ended and book.handed_over_on is None

    def get_can_sign(self, book: RegisterBook) -> bool:
        return bool(self.context.get("keeper", False))

    def get_can_sign_statutory(self, book: RegisterBook) -> bool:
        return bool(self.context.get("statutory", False))

    def get_signed_by_reader(self, book: RegisterBook) -> bool:
        reader = self.context.get("reader_id")
        return any(k.user_id == reader for k in book.keepers.all())


class RegisterBookOpeningInputSerializer(serializers.Serializer[dict[str, Any]]):
    # Blank passes here: the service names what is missing on its field.
    holder_name = serializers.CharField(max_length=200, allow_blank=True)
    holder_seat = serializers.CharField(max_length=300, allow_blank=True)
    holder_ico = serializers.CharField(max_length=20, allow_blank=True)
    records_from = serializers.DateField()


class RegisterBookSignInputSerializer(serializers.Serializer[dict[str, Any]]):
    address = serializers.CharField(max_length=300, allow_blank=True)


class RegisterBookCloseInputSerializer(serializers.Serializer[dict[str, Any]]):
    closed_on = serializers.DateField()
    reason = serializers.CharField(max_length=2000, allow_blank=True)


class RegisterBookHandoverInputSerializer(serializers.Serializer[dict[str, Any]]):
    handed_over_on = serializers.DateField()
    reference = serializers.CharField(max_length=100, allow_blank=True)


# --- the GMO operating diary (#183) -------------------------------------------------------------


class GmoDiaryOutputSerializer(serializers.ModelSerializer[GmoDiary]):
    """A GMO diary: its authorisation and workplace, the description of the handling, how many
    entries it holds and how many wait for a signature, and its close with the keep-until day.
    People are the names kept on the record when they wrote (Mirek's decision of 2026-12-05),
    shown to the people who read the diary; the audit trail holds only their ids (ADR 0005)."""

    authorisation = serializers.UUIDField(source="authorisation.public_id", read_only=True)
    reference = serializers.CharField(source="authorisation.reference", read_only=True)
    category = serializers.IntegerField(source="authorisation.category", read_only=True)
    workplace = serializers.CharField(source="authorisation.workplace.name", read_only=True)
    workplace_location = serializers.CharField(
        source="authorisation.workplace.location", read_only=True
    )
    entry_count = serializers.IntegerField(read_only=True)
    unsigned = serializers.IntegerField(read_only=True)
    # Whether the reader keeps the lab's register: only a keeper signs, describes and closes.
    can_sign = serializers.SerializerMethodField()

    class Meta:
        model = GmoDiary
        fields = (
            "public_id",
            "authorisation",
            "reference",
            "category",
            "workplace",
            "workplace_location",
            "description",
            "described_by_name",
            "entry_count",
            "unsigned",
            "closed_on",
            "final_report",
            "assessment",
            "closed_by_name",
            "keep_until",
            "can_sign",
            "created_at",
        )
        read_only_fields = fields

    def get_can_sign(self, diary: GmoDiary) -> bool:
        return bool(self.context.get("keeper", False))


class GmoDiaryEntryOutputSerializer(serializers.ModelSerializer[GmoDiaryEntry]):
    """An entry of a GMO diary (decree 209/2004 Sb., § 8 odst. 3): its day, what it records, the
    material a movement moved, and the names of who wrote, decided and signed it, kept on the
    entry as they were then."""

    diary = serializers.UUIDField(source="diary.public_id", read_only=True)
    kind = serializers.ChoiceField(choices=GmoDiaryEntryKind.choices, read_only=True)
    strain = serializers.CharField(
        source="strain.accession_number", read_only=True, allow_null=True, default=None
    )
    gmo = serializers.CharField(source="gmo.name", read_only=True, allow_null=True, default=None)
    corrects = serializers.IntegerField(
        source="corrects.number", read_only=True, allow_null=True, default=None
    )

    class Meta:
        model = GmoDiaryEntry
        fields = (
            "public_id",
            "diary",
            "number",
            "kind",
            "entered_on",
            "text",
            "result",
            "reason",
            "occurred_on",
            "strain",
            "gmo",
            "vials",
            "received",
            "corrects",
            "decided_by_name",
            "written_by_name",
            "signed_by_name",
            "signed_at",
        )
        read_only_fields = fields


class GmoDiaryOpenInputSerializer(serializers.Serializer[dict[str, Any]]):
    authorisation = serializers.UUIDField()


class GmoDiaryDescribeInputSerializer(serializers.Serializer[dict[str, Any]]):
    # Blank passes here: the service says what is missing ("Describe the handling.").
    description = serializers.CharField(allow_blank=True, trim_whitespace=False)


class GmoDiaryCloseInputSerializer(serializers.Serializer[dict[str, Any]]):
    closed_on = serializers.DateField()
    final_report = serializers.CharField(allow_blank=True)
    assessment = serializers.CharField(allow_blank=True)


class GmoDiaryEntryInputSerializer(serializers.Serializer[dict[str, Any]]):
    diary = serializers.UUIDField()
    # The service refuses a kind people do not write (a movement, a correction) on the field.
    kind = serializers.CharField(max_length=20)
    text = serializers.CharField(allow_blank=True, trim_whitespace=False)
    result = serializers.CharField(allow_blank=True, required=False, default="")
    reason = serializers.CharField(allow_blank=True, required=False, default="")
    occurred_on = serializers.DateField(required=False, allow_null=True, default=None)


class GmoDiaryCorrectInputSerializer(serializers.Serializer[dict[str, Any]]):
    text = serializers.CharField(allow_blank=True, trim_whitespace=False)
    reason = serializers.CharField(allow_blank=True)
    # The membership (members list) of who decided the correction; none or another lab's is
    # refused on the field.
    decided_by = serializers.UUIDField(required=False, allow_null=True, default=None)


# --- the notice of the end of the quarantine activity (#162) -------------------------------------


class QuarantineEndNoticeOutputSerializer(serializers.ModelSerializer[QuarantineEndNotice]):
    """A recorded notice to ÚKZÚZ: its permit, the strain for the last material, the day and
    ÚKZÚZ's reference, and who recorded it by name as it was then (#351)."""

    authorisation = serializers.UUIDField(source="authorisation.public_id", read_only=True)
    permit_reference = serializers.CharField(
        source="authorisation.permit_reference", read_only=True
    )
    strain = serializers.UUIDField(source="strain.public_id", allow_null=True, read_only=True)
    strain_label = serializers.SerializerMethodField()

    class Meta:
        model = QuarantineEndNotice
        fields = (
            "public_id",
            "occasion",
            "authorisation",
            "permit_reference",
            "strain",
            "strain_label",
            "notified_on",
            "reference",
            "recorded_by_name",
            "recorded_at",
        )
        read_only_fields = fields

    def get_strain_label(self, obj: QuarantineEndNotice) -> str | None:
        if obj.strain is None:
            return None
        return obj.strain.accession_number or obj.strain.name_as_received


class QuarantineEndDueSerializer(serializers.Serializer[Any]):
    """A notice ÚKZÚZ is owed (lineage.quarantine_end.EndDue)."""

    occasion = serializers.ChoiceField(choices=QuarantineEndOccasion.choices)
    authorisation = serializers.UUIDField(source="authorisation.public_id")
    permit_reference = serializers.CharField(source="authorisation.permit_reference")
    strain = serializers.SerializerMethodField()
    strain_label = serializers.SerializerMethodField()
    ends_on = serializers.DateField()
    notify_by = serializers.DateField()

    def get_strain(self, obj: Any) -> str | None:
        return str(obj.strain.public_id) if obj.strain is not None else None

    def get_strain_label(self, obj: Any) -> str | None:
        if obj.strain is None:
            return None
        return str(obj.strain.accession_number or obj.strain.name_as_received)


class QuarantineEndNoticeInputSerializer(serializers.Serializer[dict[str, Any]]):
    authorisation = serializers.UUIDField()
    strain = serializers.UUIDField(required=False, allow_null=True, default=None)
    notified_on = serializers.DateField()
    reference = serializers.CharField(allow_blank=True, max_length=200)
    reason = serializers.CharField(allow_blank=True)
