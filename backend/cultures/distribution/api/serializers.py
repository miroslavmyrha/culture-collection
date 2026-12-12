"""Shapes only: the rules across fields and rows are the services' and the policy's.

Input never names the lab (it comes from the URL), a status, a number, the destination (copied
from the requester), the terms or the MTA version of a line (pinned by the service). Requesters,
strains and MTA versions are referenced by public id through ScopedRelatedField, scoped to the
lab in the URL: another lab's id, an unknown id and a malformed one give the same error.

A request's detail is read by viewers too: it names the requester's institution, never a person.
The signer of an MTA acceptance, the responsible person of a shipment or a prepared one and the
documents reach a person, so they are serialised only for a caller who may view requesters
(`show_people` in the context).
"""

from typing import Any

from django.db.models import QuerySet
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.request import Request

from cultures.biosafety.policy import permit_today
from cultures.core.api import ScopedRelatedField
from cultures.deposits.models import MtaTemplate, Use
from cultures.distribution import selectors
from cultures.distribution.models import (
    MAX_VIALS_PER_LINE,
    BorderNotice,
    BorderNoticeKind,
    ClassificationBasis,
    Coolant,
    DepositorAnswer,
    DistributionRequest,
    Document,
    DocumentType,
    LegalForm,
    MtaAcceptance,
    PackingInstruction,
    PermitKind,
    RecipientPermit,
    Requester,
    RequestLine,
    RequestStatus,
    Shipment,
    ShipmentDocument,
    ShipmentDocumentKind,
    ShipmentPreparation,
    SignerRole,
    TransportClass,
)
from cultures.distribution.policy import Severity
from cultures.distribution.services import border
from cultures.labs.access import access_of
from cultures.labs.models import Lab
from cultures.labs.permissions import Perm
from cultures.strains.api.serializers import COUNTRY_CHOICES, REASON_HELP
from cultures.strains.models import Strain

TEXT_HELP = "Stored for good: name no person."


def _lab(request: Request) -> Lab:
    """The lab of the URL, as the view resolved it (the view's cached lab, no second query)."""
    lab: Lab = request.parser_context["view"].lab
    return lab


def lab_requesters(request: Request) -> QuerySet[Requester]:
    return selectors.requesters_to_use(access_of(request)).filter(lab=_lab(request))


def lab_strains(request: Request) -> QuerySet[Strain]:
    return Strain.objects.for_access(access_of(request), Perm.MANAGE_DISTRIBUTION).filter(
        lab=_lab(request)
    )


def lab_lines(request: Request) -> QuerySet[RequestLine]:
    return RequestLine.objects.for_access(access_of(request), Perm.MANAGE_DISTRIBUTION).filter(
        lab=_lab(request)
    )


def lab_mtas(request: Request) -> QuerySet[MtaTemplate]:
    return MtaTemplate.objects.for_access(access_of(request), Perm.MANAGE_DISTRIBUTION).filter(
        lab=_lab(request)
    )


class DocumentOutputSerializer(serializers.ModelSerializer[Document]):
    content_type = serializers.ChoiceField(choices=DocumentType.choices, read_only=True)

    class Meta:
        model = Document
        fields = ("public_id", "content_type", "size_bytes", "sha256", "created_at")
        read_only_fields = fields


class PermitOutputSerializer(serializers.ModelSerializer[RecipientPermit]):
    requester = serializers.UUIDField(source="requester.public_id", read_only=True)
    kind = serializers.ChoiceField(choices=PermitKind.choices, read_only=True)
    document = DocumentOutputSerializer(read_only=True)
    valid_today = serializers.SerializerMethodField()

    class Meta:
        model = RecipientPermit
        fields = (
            "public_id",
            "requester",
            "kind",
            "issuer",
            "issuer_country",
            "reference",
            "valid_from",
            "expires_on",
            "covers",
            "quantity_allowed",
            "sendings_allowed",
            "endorsement_reference",
            "endorsed_on",
            "gmo_category",
            "risk_group",
            "document",
            "ended_on",
            "end_reason",
            "valid_today",
            "created_at",
        )
        read_only_fields = fields

    def get_valid_today(self, permit: RecipientPermit) -> bool:
        """Valid on today's Czech day: started, not expired, not ended."""
        today = permit_today()
        return (
            permit.valid_from <= today
            and (permit.expires_on is None or permit.expires_on >= today)
            and (permit.ended_on is None or permit.ended_on > today)
        )


class RequesterOutputSerializer(serializers.ModelSerializer[Requester]):
    legal_form = serializers.ChoiceField(choices=LegalForm.choices, read_only=True)
    name = serializers.CharField(source="contact.name", read_only=True)
    email = serializers.CharField(source="contact.email", read_only=True)
    postal_address = serializers.CharField(source="contact.postal_address", read_only=True)
    erased = serializers.SerializerMethodField()
    permits = PermitOutputSerializer(source="permit_list", many=True, read_only=True)

    class Meta:
        model = Requester
        fields = (
            "public_id",
            "institution",
            "legal_form",
            "registration_number",
            "seat",
            "country",
            "lab_evidence",
            "lab_confirmed_on",
            "name",
            "email",
            "postal_address",
            "erased",
            "permits",
            "created_at",
        )
        read_only_fields = fields

    def get_erased(self, requester: Requester) -> bool:
        return requester.contact.erased_at is not None


class RequesterInputSerializer(serializers.Serializer[None]):
    institution = serializers.CharField(max_length=200)
    legal_form = serializers.ChoiceField(choices=LegalForm.choices)
    registration_number = serializers.CharField(
        max_length=40, required=False, allow_blank=True, default=""
    )
    seat = serializers.CharField(
        max_length=300,
        required=False,
        allow_blank=True,
        default="",
        help_text="The registered office, as the business register gives it.",
    )
    country = serializers.ChoiceField(choices=COUNTRY_CHOICES)
    lab_evidence = serializers.CharField(max_length=2000, help_text=TEXT_HELP)
    lab_confirmed_on = serializers.DateField()
    # The responsible scientist, and the laboratory's delivery address.
    name = serializers.CharField(max_length=200)
    email = serializers.EmailField(max_length=254, required=False, allow_blank=True, default="")
    postal_address = serializers.CharField(max_length=1000)


class PermitInputSerializer(serializers.Serializer[None]):
    """Sent as multipart/form-data with the file."""

    requester = ScopedRelatedField(model=Requester, scope=lab_requesters)
    kind = serializers.ChoiceField(choices=PermitKind.choices)
    issuer = serializers.CharField(max_length=200)
    issuer_country = serializers.ChoiceField(choices=COUNTRY_CHOICES)
    reference = serializers.CharField(max_length=200)
    valid_from = serializers.DateField()
    expires_on = serializers.DateField(required=False, allow_null=True, default=None)
    covers = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    quantity_allowed = serializers.IntegerField(
        min_value=1, max_value=100_000, required=False, allow_null=True, default=None
    )
    sendings_allowed = serializers.IntegerField(
        min_value=1, max_value=1000, required=False, allow_null=True, default=None
    )
    endorsement_reference = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default=""
    )
    endorsed_on = serializers.DateField(required=False, allow_null=True, default=None)
    gmo_category = serializers.IntegerField(
        min_value=1, max_value=4, required=False, allow_null=True, default=None
    )
    risk_group = serializers.IntegerField(
        min_value=1, max_value=4, required=False, allow_null=True, default=None
    )
    file = serializers.FileField(allow_empty_file=False)


class PermitEndInputSerializer(serializers.Serializer[None]):
    ended_on = serializers.DateField()
    reason = serializers.CharField(max_length=2000, help_text=REASON_HELP)


class RequesterBriefSerializer(serializers.ModelSerializer[Requester]):
    class Meta:
        model = Requester
        fields = ("public_id", "institution", "country")
        read_only_fields = fields


class RequestListOutputSerializer(serializers.ModelSerializer[DistributionRequest]):
    number = serializers.CharField(source="label", read_only=True)
    requester = RequesterBriefSerializer(read_only=True)
    status = serializers.ChoiceField(choices=RequestStatus.choices, read_only=True)
    use = serializers.ChoiceField(choices=Use.choices, read_only=True)
    line_count = serializers.IntegerField(read_only=True)
    vial_count = serializers.IntegerField(read_only=True)
    regulated = serializers.BooleanField(read_only=True)

    class Meta:
        model = DistributionRequest
        fields: tuple[str, ...] = (
            "public_id",
            "number",
            "requester",
            "destination_country",
            "use",
            "status",
            "line_count",
            "vial_count",
            "regulated",
            "created_at",
            "decided_at",
        )
        read_only_fields: tuple[str, ...] = fields


class LineStrainSerializer(serializers.ModelSerializer[Strain]):
    taxon = serializers.CharField(source="taxon.name", read_only=True)

    class Meta:
        model = Strain
        fields = ("public_id", "accession_number", "taxon", "risk_group")
        read_only_fields = fields


class MtaBriefSerializer(serializers.ModelSerializer[MtaTemplate]):
    class Meta:
        model = MtaTemplate
        fields = ("public_id", "code", "version", "title")
        read_only_fields = fields


class ReservedVialSerializer(serializers.Serializer[None]):
    """A reserved or shipped vial by its label only, never its place (ADR 0009). Reads a row
    with a `vial`: a reservation or a shipment's vial."""

    public_id = serializers.UUIDField(source="vial.public_id")
    label = serializers.SerializerMethodField()  # type: ignore[assignment]  # shadows Field.label

    def get_label(self, row: Any) -> str:
        vial = row.vial
        return f"{vial.batch.strain.accession_number} / {vial.batch.number} / {vial.seq}"


class ApprovedPermitSerializer(serializers.Serializer[None]):
    public_id = serializers.UUIDField(source="permit.public_id")
    kind = serializers.ChoiceField(source="permit.kind", choices=PermitKind.choices)
    reference = serializers.CharField(source="permit.reference")


class DepositorAnswerOutputSerializer(serializers.ModelSerializer[DepositorAnswer]):
    """The depositor's answer on a line (#144). Every member reads the answer, its day and the
    note (it names nobody); the file only a caller who may view requesters: a letter or an
    e-mail names its writer."""

    recorded_by = serializers.CharField(source="recorded_by.username", read_only=True)
    document = serializers.SerializerMethodField()

    class Meta:
        model = DepositorAnswer
        fields = (
            "public_id",
            "agreed",
            "answered_on",
            "note",
            "document",
            "recorded_by",
            "recorded_at",
        )
        read_only_fields = fields

    @extend_schema_field(DocumentOutputSerializer(allow_null=True))
    def get_document(self, answer: DepositorAnswer) -> dict[str, Any] | None:
        if answer.document is None or not self.context.get("show_people"):
            return None
        return dict(DocumentOutputSerializer(answer.document).data)


class LineOutputSerializer(serializers.ModelSerializer[RequestLine]):
    strain = LineStrainSerializer(read_only=True)
    terms_version = serializers.IntegerField(source="terms.version", read_only=True)
    mta = MtaBriefSerializer(read_only=True, allow_null=True)
    reserved = ReservedVialSerializer(source="open_reservations", many=True, read_only=True)
    shipped = ReservedVialSerializer(source="shipped_vial_list", many=True, read_only=True)
    permits = ApprovedPermitSerializer(source="approved_permits", many=True, read_only=True)
    # The pinned terms leave the request's use on request to the depositor (#144).
    on_request = serializers.BooleanField(read_only=True)
    depositor_answer = serializers.SerializerMethodField()

    class Meta:
        model = RequestLine
        fields = (
            "public_id",
            "strain",
            "quantity",
            "terms_version",
            "mta",
            "reserved",
            "shipped",
            "permits",
            "on_request",
            "depositor_answer",
        )
        read_only_fields = fields

    @extend_schema_field(DepositorAnswerOutputSerializer(allow_null=True))
    def get_depositor_answer(self, line: RequestLine) -> dict[str, Any] | None:
        answer = getattr(line, "depositor_answer", None)  # a reverse one-to-one: absent raises
        if answer is None:
            return None
        return dict(DepositorAnswerOutputSerializer(answer, context=self.context).data)


class AcceptanceOutputSerializer(serializers.ModelSerializer[MtaAcceptance]):
    mta = MtaBriefSerializer(read_only=True)
    signer_role = serializers.ChoiceField(choices=SignerRole.choices, read_only=True)
    signer_name = serializers.SerializerMethodField()
    document = serializers.SerializerMethodField()

    class Meta:
        model = MtaAcceptance
        fields = (
            "public_id",
            "mta",
            "signer_name",
            "signer_role",
            "authorised_signatory",
            "accepted_on",
            "document",
            "created_at",
        )
        read_only_fields = fields

    def _people(self) -> bool:
        return bool(self.context.get("show_people"))

    def get_signer_name(self, acceptance: MtaAcceptance) -> str | None:
        """Null for a caller who may not see people; empty once the signer was erased."""
        return acceptance.signer.name if self._people() else None

    @extend_schema_field(DocumentOutputSerializer(allow_null=True))
    def get_document(self, acceptance: MtaAcceptance) -> dict[str, Any] | None:
        if not self._people():
            return None
        return dict(DocumentOutputSerializer(acceptance.document).data)


class PackageOutputSerializer(serializers.ModelSerializer[Shipment | ShipmentPreparation]):
    """The package's facts, of a shipment or a prepared one."""

    transport_class = serializers.ChoiceField(choices=TransportClass.choices, read_only=True)
    classification_basis = serializers.ChoiceField(
        choices=ClassificationBasis.choices, read_only=True
    )
    packing_instruction = serializers.ChoiceField(
        choices=PackingInstruction.choices, read_only=True
    )
    coolant = serializers.ChoiceField(choices=Coolant.choices, read_only=True)
    responsible_name = serializers.SerializerMethodField()
    responsible_phone = serializers.SerializerMethodField()

    PACKAGE = (
        "public_id",
        "transport_class",
        "classification_basis",
        "basis_note",
        "packing_instruction",
        "coolant",
        "coolant_kg",
        "responsible_name",
        "responsible_phone",
        "carrier",
        "tracking_number",
    )

    def _people(self) -> bool:
        return bool(self.context.get("show_people"))

    def get_responsible_name(self, package: Shipment | ShipmentPreparation) -> str | None:
        """Null for a caller who may not see people; empty once the person was erased."""
        return package.responsible.name if self._people() else None

    def get_responsible_phone(self, package: Shipment | ShipmentPreparation) -> str | None:
        return package.responsible.phone if self._people() else None


class PreparationOutputSerializer(PackageOutputSerializer):
    """A prepared shipment (#89): open while it waits for a second person, or withdrawn and
    kept as history. `confirm_refusal` says why the caller may not confirm it: they approved the
    request or prepared it (ADR 0009); null when they may, as far as identity goes."""

    prepared_by = serializers.CharField(source="prepared_by.username", read_only=True)
    withdrawn_by = serializers.CharField(
        source="withdrawn_by.username", read_only=True, allow_null=True
    )
    confirm_refusal = serializers.SerializerMethodField()

    class Meta:
        model = ShipmentPreparation
        fields = (
            *PackageOutputSerializer.PACKAGE,
            "prepared_by",
            "prepared_at",
            "withdrawn_by",
            "withdrawn_at",
            "withdraw_reason",
            "carrier_informed_on",
            "carrier_information",
            "confirm_refusal",
        )
        read_only_fields = fields

    @extend_schema_field(
        serializers.ChoiceField(
            choices=["confirm_own_approval", "confirm_own_preparation"], allow_null=True
        )
    )
    def get_confirm_refusal(self, preparation: ShipmentPreparation) -> str | None:
        request: Request | None = self.context.get("request")
        user_id = getattr(getattr(request, "user", None), "pk", None)
        if preparation.request.decided_by_id == user_id:
            return "confirm_own_approval"
        if preparation.prepared_by_id == user_id:
            return "confirm_own_preparation"
        return None


class ShipmentDocumentBriefSerializer(serializers.ModelSerializer[ShipmentDocument]):
    """A document of a shipment as a request's detail lists it, for every reader: what it is,
    the line's strain, and its SHA-256. The text names a person: ShipmentDocumentSerializer."""

    kind = serializers.ChoiceField(choices=ShipmentDocumentKind.choices, read_only=True)
    strain = serializers.CharField(
        source="line.strain.accession_number", read_only=True, allow_null=True, default=None
    )

    class Meta:
        model = ShipmentDocument
        fields: tuple[str, ...] = ("public_id", "kind", "strain", "text_sha256", "created_at")
        read_only_fields: tuple[str, ...] = fields


class ShipmentDocumentSerializer(ShipmentDocumentBriefSerializer):
    """One document with its text as it was sent, for a caller who may view requesters."""

    request = serializers.UUIDField(source="shipment.request.public_id", read_only=True)
    request_number = serializers.CharField(source="shipment.request.label", read_only=True)
    shipment = serializers.UUIDField(source="shipment.public_id", read_only=True)

    class Meta(ShipmentDocumentBriefSerializer.Meta):
        fields = (
            *ShipmentDocumentBriefSerializer.Meta.fields,
            "request",
            "request_number",
            "shipment",
            "text",
        )
        read_only_fields = fields


class ShipmentOutputSerializer(PackageOutputSerializer):
    """For a confirmed shipment of a regulated request, `preparation` names what was confirmed:
    classified_by and classified_at are the preparer and when, shipped_by and shipped_at the
    confirmer and when."""

    classified_by = serializers.CharField(source="classified_by.username", read_only=True)
    shipped_by = serializers.CharField(source="shipped_by.username", read_only=True)
    preparation = serializers.UUIDField(
        source="preparation.public_id", read_only=True, allow_null=True
    )
    # Written with the shipment (#90): the delivery note first, then per line.
    documents = ShipmentDocumentBriefSerializer(source="document_list", many=True, read_only=True)

    class Meta:
        model = Shipment
        fields = (
            *PackageOutputSerializer.PACKAGE,
            "classified_by",
            "classified_at",
            "shipped_by",
            "shipped_at",
            "preparation",
            "documents",
        )
        read_only_fields = fields


class FindingSerializer(serializers.Serializer[None]):
    code = serializers.CharField()
    severity = serializers.ChoiceField(choices=[(s.value, s.value) for s in Severity])
    sentence = serializers.CharField()
    line = serializers.UUIDField(allow_null=True)


class BorderNoticeOutputSerializer(serializers.ModelSerializer[BorderNotice]):
    """A recorded notice of a border crossing (#172): the recorder by the name kept on it."""

    kind = serializers.ChoiceField(choices=BorderNoticeKind.choices, read_only=True)

    class Meta:
        model = BorderNotice
        fields = (
            "public_id",
            "kind",
            "notified_on",
            "reference",
            "content",
            "last_day",
            "late",
            "recorded_by_name",
            "recorded_at",
        )
        read_only_fields = fields


class BorderDueSerializer(serializers.Serializer[None]):
    """A notice of a border crossing owed now (#172): to the ministry before a GMO leaves (no
    last day: the shipment waits for it), or to SÚJB by `last_day`, the 5th day after a VRAT or
    RAT left or entered."""

    kind = serializers.ChoiceField(choices=BorderNoticeKind.choices)
    last_day = serializers.DateField(allow_null=True)


class BorderNoticeInputSerializer(serializers.Serializer[None]):
    kind = serializers.ChoiceField(
        choices=[BorderNoticeKind.MINISTRY_GMO, BorderNoticeKind.SUJB_EXPORT]
    )
    notified_on = serializers.DateField()
    reference = serializers.CharField(max_length=100)
    content = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class RequestDetailOutputSerializer(RequestListOutputSerializer):
    lines = LineOutputSerializer(source="line_list", many=True, read_only=True)
    acceptances = AcceptanceOutputSerializer(source="acceptance_list", many=True, read_only=True)
    submitted_by = serializers.CharField(source="submitted_by.username", read_only=True)
    decided_by = serializers.CharField(
        source="decided_by.username", read_only=True, allow_null=True
    )
    cancelled_by = serializers.CharField(
        source="cancelled_by.username", read_only=True, allow_null=True
    )
    findings = serializers.SerializerMethodField()
    shipment = serializers.SerializerMethodField()
    # Newest first: the open one while the request awaits confirmation, then the withdrawn ones.
    preparations = PreparationOutputSerializer(source="preparation_list", many=True, read_only=True)
    border_notices = BorderNoticeOutputSerializer(
        source="border_notice_list", many=True, read_only=True
    )
    border_due = serializers.SerializerMethodField()

    class Meta(RequestListOutputSerializer.Meta):
        fields = (
            *RequestListOutputSerializer.Meta.fields,
            "end_use",
            "containment_level",
            "submitted_by",
            "decided_by",
            "decision_reason",
            "cancelled_by",
            "cancelled_at",
            "cancel_reason",
            "lines",
            "acceptances",
            "findings",
            "shipment",
            "preparations",
            "border_notices",
            "border_due",
        )
        read_only_fields = fields

    @extend_schema_field(BorderDueSerializer(many=True))
    def get_border_due(self, request: DistributionRequest) -> list[dict[str, Any]]:
        """The notices of crossing the border owed now (#172), from distribution.services.border."""
        return border.request_due(request)

    @extend_schema_field(ShipmentOutputSerializer(allow_null=True))
    def get_shipment(self, request: DistributionRequest) -> dict[str, Any] | None:
        shipment = getattr(request, "shipment", None)  # a reverse one-to-one: absent raises
        if shipment is None:
            return None
        return dict(ShipmentOutputSerializer(shipment, context=self.context).data)

    @extend_schema_field(FindingSerializer(many=True))
    def get_findings(self, request: DistributionRequest) -> list[dict[str, Any]]:
        """What the policy finds today: while the request waits for a decision, every finding;
        once approved, what stands before the shipment, a blocker or a finding that asks for a
        manager and arose after the approval (#263); else none."""
        findings = self.context.get("findings") or []
        return [
            {
                "code": f.code,
                "severity": f.severity.value,
                "sentence": f.sentence,
                "line": None if f.line is None else f.line.public_id,
            }
            for f in findings
        ]


class LineInputSerializer(serializers.Serializer[None]):
    strain = ScopedRelatedField(model=Strain, scope=lab_strains)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_VIALS_PER_LINE)


class RequestInputSerializer(serializers.Serializer[None]):
    requester = ScopedRelatedField(model=Requester, scope=lab_requesters)
    use = serializers.ChoiceField(choices=Use.choices)
    end_use = serializers.CharField(max_length=2000, help_text=TEXT_HELP)
    containment_level = serializers.IntegerField(min_value=1, max_value=4)
    # max_length on a many=True serializer is DRF's (ListSerializer, 3.14+); the stubs lack it.
    lines = LineInputSerializer(many=True, max_length=20)  # type: ignore[call-arg]


class ApproveInputSerializer(serializers.Serializer[None]):
    reason = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default="", help_text=REASON_HELP
    )


class ReasonInputSerializer(serializers.Serializer[None]):
    reason = serializers.CharField(max_length=2000, help_text=REASON_HELP)


class ShipInputSerializer(serializers.Serializer[None]):
    """What the shipper decided and who answers for the package. Only the classes this
    collection ships are accepted (ADR 0009): Category A is no choice, and UN 3245 only for a
    request with a GMO line (#173, the service decides against the strains)."""

    transport_class = serializers.ChoiceField(choices=TransportClass.choices)
    classification_basis = serializers.ChoiceField(choices=ClassificationBasis.choices)
    basis_note = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default="", help_text=TEXT_HELP
    )
    packing_instruction = serializers.ChoiceField(choices=PackingInstruction.choices)
    coolant = serializers.ChoiceField(
        choices=Coolant.choices, required=False, allow_blank=True, default=""
    )
    coolant_kg = serializers.DecimalField(
        max_digits=6, decimal_places=2, required=False, allow_null=True, default=None
    )
    responsible_name = serializers.CharField(max_length=200)
    responsible_phone = serializers.CharField(max_length=40)
    carrier = serializers.CharField(max_length=200)
    tracking_number = serializers.CharField(
        max_length=100, required=False, allow_blank=True, default=""
    )
    # #172: for a VRAT, when the carrier was informed and how that is documented (§ 13 i)).
    carrier_informed_on = serializers.DateField(required=False, allow_null=True, default=None)
    carrier_information = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default=""
    )


class ConfirmInputSerializer(serializers.Serializer[None]):
    """The prepared shipment the confirmer read: another one open now is a conflict."""

    preparation = serializers.UUIDField()


class AcceptanceInputSerializer(serializers.Serializer[None]):
    """Sent as multipart/form-data with the signed copy."""

    mta = ScopedRelatedField(model=MtaTemplate, scope=lab_mtas)
    signer_name = serializers.CharField(max_length=200)
    signer_email = serializers.EmailField(
        max_length=254, required=False, allow_blank=True, default=""
    )
    signer_role = serializers.ChoiceField(choices=SignerRole.choices)
    authorised_signatory = serializers.BooleanField()
    accepted_on = serializers.DateField()
    file = serializers.FileField(allow_empty_file=False)


class DepositorAnswerInputSerializer(serializers.Serializer[None]):
    """Sent as multipart/form-data, with the depositor's letter or e-mail as a file, a note, or
    both."""

    line = ScopedRelatedField(model=RequestLine, scope=lab_lines)
    agreed = serializers.BooleanField()
    answered_on = serializers.DateField()
    note = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default="", help_text=TEXT_HELP
    )
    file = serializers.FileField(required=False, allow_null=True, default=None)
