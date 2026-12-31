"""Distribution (#18, part A): who may receive material, the documents they show, the requests
with their lines, and the vials reserved at approval (ADR 0008, D18 and D19, amendment of
2026-10-20; ADR 0009, amendment of the same day).

A requester is an institution, never a private person: a legal person or a natural person
licensed to do business, with a microbiology laboratory the curator confirmed (DSMZ, CCM, CECT
all supply only such laboratories). Its responsible scientist is a deposits.Contact (D11), and
the contact's postal address is the delivery address, the laboratory's: personal data stays out
of every audited row and goes with an erasure.

A recipient permit is a document the requester holds (a SÚJB permit, a Letter of Authority, a
contained-use authorisation): never deleted, ended with a day and a reason. Its file is a
Document, frozen with its SHA-256 like an MTA version's text.

A request has a number per lab and year, a requester, the destination copied from it, the use
(D10) and the end use in words, and the containment level the requester declares. It is
submitted, then approved, rejected or cancelled. Its lines name a strain, a number of vials, and
the terms and MTA version the request was entered under (pinned). The policy (policy.py) decides
on them; approval writes the permits each line was approved against and reserves one vial per
row, only from lineage.selectors.distributable(). Stock stays a query: there is no counter.
Where a line's terms leave the request's use on request to the depositor, the depositor's answer
is recorded on the line (#144): a yes lets the line pass that gate, a no rejects the request.

A shipment (#88) sends all the vials an approved request reserved, at once: the transport class
a person decided with its basis, the packing, the coolant, the responsible person (a contact),
the carrier, who shipped it and when. Approved > shipped, each reservation ended as shipped, each
vial distributed, all in one transaction. Never changed or deleted.

A request with a regulated line leaves in two steps (#89, ADR 0009): one person records the
shipment as a ShipmentPreparation (approved > awaiting_confirmation, nothing leaves), and a
different person, neither the approver nor the preparer, confirms it, which writes the Shipment
from it (awaiting_confirmation > shipped). A preparation is withdrawn with a reason
(awaiting_confirmation > approved) and stays as history.

The documents a shipment needs (#90) are written in the transaction that ships it, from the data
as it is then: the delivery note, an ABS sheet per line whose terms are in scope of 511/2014, a
register entry with its handover protocol per line of a VRAT or RAT. Each is text rendered once
and kept with its SHA-256, never changed (documents.py, ADR 0009 amendment of 2026-10-23).
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from cultures.core.models import PublicModel
from cultures.deposits.models import Contact, DepositTerms, MtaTemplate, Use
from cultures.labs.models import Lab
from cultures.labs.querysets import LabScopedQuerySet
from cultures.lineage.models import Vial
from cultures.strains.countries import COUNTRY_CODES
from cultures.strains.models import Strain

REQUEST_NUMBER_UNIQUE = "distribution_request_lab_year_number_uniq"
COUNTER_UNIQUE = "distribution_counter_lab_year_uniq"
LINE_STRAIN_UNIQUE = "distribution_line_request_strain_uniq"
ACCEPTANCE_UNIQUE = "distribution_acceptance_request_mta_uniq"
LINE_PERMIT_UNIQUE = "distribution_linepermit_line_permit_uniq"
FINDING_DECISION_UNIQUE = "distribution_findingdecision_request_key_uniq"
ONE_OPEN_RESERVATION = "distribution_reservation_one_open_per_vial"

TRIMMED = r"^\S(.*\S)?$"
# A request asks for at most this many vials of one strain: more is a production order.
MAX_VIALS_PER_LINE = 50
# The largest file of a permit or a signed MTA. A scan of a few pages fits.
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
COUNTRIES = sorted(COUNTRY_CODES)


def trimmed_or_empty(field: str) -> Q:
    return Q(**{field: ""}) | Q(**{f"{field}__regex": TRIMMED})


class LegalForm(models.TextChoices):
    """Who may receive material: an institution, never a private person (act 78/2004 Sb.,
    § 16(1) for a GMO; every collection read supplies only institutions)."""

    LEGAL_PERSON = "legal_person", "Legal person (an institution or a company)"
    BUSINESS = "business", "Natural person licensed to do business"


class Requester(PublicModel):
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    # The responsible scientist, and in the contact's postal address the delivery address of
    # the laboratory. Personal data, so in deposits.Contact (ADR 0008, D11).
    contact = models.OneToOneField(Contact, on_delete=models.PROTECT, related_name="requester")
    institution = models.CharField(max_length=200)
    legal_form = models.CharField(max_length=20, choices=LegalForm.choices)
    # The company number (IČO in the Czech Republic), if it has one: the register asks for it.
    registration_number = models.CharField(max_length=40, blank=True)
    # The registered office ("sídlo") as the business register gives it: the address of the
    # institution, not of a person, printed in the register entry (decree 474/2002 Sb., Annex 3).
    # One line. Blank for requesters entered before it was asked: the entry then says not known.
    seat = models.CharField(max_length=300, blank=True, default="", db_default="")
    country = models.CharField(max_length=2)  # ISO 3166-1 alpha-2, where the laboratory is
    # How the curator confirmed that the institution has a microbiology laboratory: the page,
    # the document or the call, in a sentence that names no person.
    lab_evidence = models.TextField()
    lab_confirmed_on = models.DateField()

    objects = LabScopedQuerySet["Requester"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.CheckConstraint(
                condition=Q(institution__regex=TRIMMED),
                name="distribution_requester_institution_trimmed",
            ),
            models.CheckConstraint(
                condition=Q(legal_form__in=LegalForm.values),
                name="distribution_requester_legal_form_valid",
            ),
            models.CheckConstraint(
                condition=trimmed_or_empty("registration_number"),
                name="distribution_requester_registration_number_trimmed",
            ),
            models.CheckConstraint(
                condition=trimmed_or_empty("seat"), name="distribution_requester_seat_trimmed"
            ),
            models.CheckConstraint(
                condition=Q(country__in=COUNTRIES), name="distribution_requester_country_iso_3166"
            ),
            models.CheckConstraint(
                condition=Q(lab_evidence__regex=r"\S"),
                name="distribution_requester_lab_evidence_given",
            ),
        ]

    def __str__(self) -> str:
        return f"requester {self.public_id}"


class DocumentType(models.TextChoices):
    """The types a document may be, read from its first bytes, never from the name or header."""

    PDF = "application/pdf", "PDF"
    PNG = "image/png", "PNG image"
    JPEG = "image/jpeg", "JPEG image"


class Document(PublicModel):
    """A file a requester or a signer gave: a permit, a signed MTA. Frozen: a trigger refuses
    changes and deletes, and checks on insert that sha256 and size are those of the content.
    No file name is kept: a name often names a person, and the download names the document by
    its public id."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    content = models.BinaryField()
    content_type = models.CharField(max_length=40, choices=DocumentType.choices)
    size_bytes = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)

    objects = LabScopedQuerySet["Document"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.CheckConstraint(
                condition=Q(content_type__in=DocumentType.values),
                name="distribution_document_type_valid",
            ),
            models.CheckConstraint(
                condition=Q(size_bytes__gte=1, size_bytes__lte=MAX_DOCUMENT_BYTES),
                name="distribution_document_size_range",
            ),
        ]

    def __str__(self) -> str:
        return f"document {self.public_id}"


class PermitKind(models.TextChoices):
    """The documents a recipient shows before material goes out (s10, section 8)."""

    SUJB_VRAT = "sujb_vrat", "SÚJB permit to handle highly risky agents (VRAT)"
    SUJB_RAT_NOTICE = "sujb_rat_notice", "Notice to SÚJB of handling risky agents (RAT)"
    SUJB_EXCEPTION = "sujb_exception", "SÚJB decision allowing a VRAT to a non-holder"
    PLANT_HEALTH_LOA = "plant_health_loa", "Letter of Authority for a quarantine pest"
    PLANT_HEALTH_ISOLATION = (
        "plant_health_isolation",
        "Authorisation of an isolation facility for quarantine pests",
    )
    GMO_CONTAINED_USE = "gmo_contained_use", "Authorisation for contained use of GMOs"
    PATHOGEN_WORK_PERMIT = "pathogen_work_permit", "Permit to work with pathogens"


K = PermitKind
# These name the agents or pests they cover, as written on them: the policy reads the strain's
# taxon there (act 281/2002 Sb., § 11(3) fixes the kinds in a VRAT permit; § 17a(3) a) the kind
# of agent in a RAT notice; 2019/829 Annex II Part A names the pest).
NAMES_AGENTS: frozenset[PermitKind] = frozenset(
    {K.SUJB_VRAT, K.SUJB_RAT_NOTICE, K.SUJB_EXCEPTION, K.PLANT_HEALTH_LOA}
)


class RecipientPermit(PublicModel):
    """A document a requester holds. Never deleted: ended with the first day it no longer
    holds and a reason, so "which permit did the recipient hold that day" stays a query. Days
    are Czech days (biosafety.policy.permit_today): `expires_on` is the last valid day."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    requester = models.ForeignKey(Requester, on_delete=models.PROTECT, related_name="permits")
    kind = models.CharField(max_length=30, choices=PermitKind.choices)
    issuer = models.CharField(max_length=200)  # the authority, as on the document: "SÚJB"
    issuer_country = models.CharField(max_length=2)  # ISO 3166-1 alpha-2
    reference = models.CharField(max_length=200)
    valid_from = models.DateField()
    expires_on = models.DateField(null=True, blank=True)  # the last valid day, if it states one
    # The agents or pests it names, as written on it. Required for the kinds in NAMES_AGENTS.
    covers = models.TextField(blank=True)
    # A Letter of Authority: the quantity and the number of sendings it allows (2019/829,
    # Annex I and Art. 6(4)), and the endorsement of the member state of origin (Art. 6(2)),
    # which part B requires before a shipment.
    quantity_allowed = models.PositiveIntegerField(null=True, blank=True)
    sendings_allowed = models.PositiveIntegerField(null=True, blank=True)
    endorsement_reference = models.CharField(max_length=200, blank=True)
    endorsed_on = models.DateField(null=True, blank=True)
    # A contained-use authorisation: its category, 1 to 4 (act 78/2004 Sb., § 15).
    gmo_category = models.PositiveSmallIntegerField(null=True, blank=True)
    # A permit to work with pathogens: the highest risk group it covers.
    risk_group = models.PositiveSmallIntegerField(null=True, blank=True)
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="+")
    ended_on = models.DateField(null=True, blank=True)
    end_reason = models.TextField(blank=True)

    objects = LabScopedQuerySet["RecipientPermit"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.CheckConstraint(
                condition=Q(kind__in=PermitKind.values), name="distribution_permit_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(issuer__regex=TRIMMED), name="distribution_permit_issuer_trimmed"
            ),
            models.CheckConstraint(
                condition=Q(issuer_country__in=COUNTRIES),
                name="distribution_permit_issuer_country_iso_3166",
            ),
            models.CheckConstraint(
                condition=Q(reference__regex=TRIMMED), name="distribution_permit_reference_trimmed"
            ),
            models.CheckConstraint(
                condition=Q(expires_on__isnull=True) | Q(expires_on__gte=F("valid_from")),
                name="distribution_permit_expires_after_start",
            ),
            models.CheckConstraint(
                condition=Q(ended_on__isnull=True) | Q(ended_on__gte=F("valid_from")),
                name="distribution_permit_ends_after_start",
            ),
            models.CheckConstraint(
                condition=Q(ended_on__isnull=True, end_reason="")
                | Q(ended_on__isnull=False, end_reason__regex=r"\S"),
                name="distribution_permit_end_has_reason",
            ),
            models.CheckConstraint(
                condition=~Q(kind__in=NAMES_AGENTS) | Q(covers__regex=r"\S"),
                name="distribution_permit_names_what_it_covers",
            ),
            # isnull=False spelled out: a CHECK passes when its condition is NULL.
            models.CheckConstraint(
                condition=Q(
                    kind=K.PLANT_HEALTH_LOA,
                    quantity_allowed__isnull=False,
                    quantity_allowed__gte=1,
                    sendings_allowed__isnull=False,
                    sendings_allowed__gte=1,
                )
                | (
                    ~Q(kind=K.PLANT_HEALTH_LOA)
                    & Q(quantity_allowed__isnull=True, sendings_allowed__isnull=True)
                ),
                name="distribution_permit_quantity_iff_loa",
            ),
            models.CheckConstraint(
                condition=Q(endorsement_reference="", endorsed_on__isnull=True)
                | Q(
                    kind=K.PLANT_HEALTH_LOA,
                    endorsement_reference__regex=TRIMMED,
                    endorsed_on__isnull=False,
                ),
                name="distribution_permit_endorsement_of_loa",
            ),
            models.CheckConstraint(
                condition=Q(
                    kind=K.GMO_CONTAINED_USE,
                    gmo_category__isnull=False,
                    gmo_category__gte=1,
                    gmo_category__lte=4,
                )
                | (~Q(kind=K.GMO_CONTAINED_USE) & Q(gmo_category__isnull=True)),
                name="distribution_permit_category_iff_gmo",
            ),
            models.CheckConstraint(
                condition=Q(
                    kind=K.PATHOGEN_WORK_PERMIT,
                    risk_group__isnull=False,
                    risk_group__gte=1,
                    risk_group__lte=4,
                )
                | (~Q(kind=K.PATHOGEN_WORK_PERMIT) & Q(risk_group__isnull=True)),
                name="distribution_permit_risk_group_iff_work_permit",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.reference}"


class RequestStatus(models.TextChoices):
    SUBMITTED = "submitted", "Submitted"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    CANCELLED = "cancelled", "Cancelled"
    SHIPPED = "shipped", "Shipped"
    # A regulated request whose shipment one person prepared, waiting for a second (#89).
    AWAITING_CONFIRMATION = "awaiting_confirmation", "Awaiting confirmation"


R = RequestStatus
# Which status may follow which. The request trigger (migration 0008) refuses every other pair,
# and tests/test_request_states.py tries all 36 against both. A shipped request is final; a
# request awaiting confirmation is not cancelled before its preparation is withdrawn.
REQUEST_EDGES: dict[RequestStatus, frozenset[RequestStatus]] = {
    R.SUBMITTED: frozenset({R.APPROVED, R.REJECTED, R.CANCELLED}),
    R.APPROVED: frozenset({R.CANCELLED, R.SHIPPED, R.AWAITING_CONFIRMATION}),
    R.AWAITING_CONFIRMATION: frozenset({R.APPROVED, R.SHIPPED}),
    R.REJECTED: frozenset(),
    R.CANCELLED: frozenset(),
    R.SHIPPED: frozenset(),
}


class DistributionRequest(PublicModel):
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    # Numbered per lab and year from RequestCounter under the lab lock: "2026/7".
    year = models.PositiveSmallIntegerField()
    number = models.PositiveIntegerField()
    requester = models.ForeignKey(Requester, on_delete=models.PROTECT, related_name="requests")
    # Copied from the requester when the request is entered, never typed twice.
    destination_country = models.CharField(max_length=2)
    use = models.CharField(max_length=40, choices=Use.choices)  # D10
    # What the recipient will do with it, in words (2021/821 Art. 12(4), 281/2002 § 14(8)
    # ask for a concrete purpose). Names no person.
    end_use = models.TextField()
    # The containment level the requester declares for its laboratory (Directive 2000/54/EC).
    containment_level = models.PositiveSmallIntegerField()
    status = models.CharField(
        max_length=30, choices=RequestStatus.choices, default=RequestStatus.SUBMITTED
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    # Who approved or rejected it, and when; kept once it is shipped. The shipment of a regulated
    # line is never confirmed by the person who approved it (#89, ADR 0009, two-person rule).
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    # Required for a rejection, and for an approval a manager gives over findings. Names nobody.
    decision_reason = models.TextField(blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.TextField(blank=True)

    objects = LabScopedQuerySet["DistributionRequest"].as_manager()

    @property
    def label(self) -> str:
        return f"{self.year}/{self.number}"

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(fields=["lab", "year", "number"], name=REQUEST_NUMBER_UNIQUE),
            models.CheckConstraint(
                condition=Q(number__gte=1), name="distribution_request_number_positive"
            ),
            models.CheckConstraint(
                condition=Q(destination_country__in=COUNTRIES),
                name="distribution_request_destination_iso_3166",
            ),
            models.CheckConstraint(
                condition=Q(use__in=Use.values), name="distribution_request_use_valid"
            ),
            models.CheckConstraint(
                condition=Q(end_use__regex=r"\S"), name="distribution_request_end_use_given"
            ),
            models.CheckConstraint(
                condition=Q(containment_level__gte=1, containment_level__lte=4),
                name="distribution_request_containment_1_to_4",
            ),
            # Each status with exactly its facts; no other status passes.
            models.CheckConstraint(
                condition=Q(
                    status=R.SUBMITTED,
                    decided_by__isnull=True,
                    decided_at__isnull=True,
                    decision_reason="",
                    cancelled_by__isnull=True,
                    cancelled_at__isnull=True,
                    cancel_reason="",
                )
                | Q(
                    status=R.APPROVED,
                    decided_by__isnull=False,
                    decided_at__isnull=False,
                    cancelled_by__isnull=True,
                    cancelled_at__isnull=True,
                    cancel_reason="",
                )
                | Q(
                    status=R.REJECTED,
                    decided_by__isnull=False,
                    decided_at__isnull=False,
                    decision_reason__regex=r"\S",
                    cancelled_by__isnull=True,
                    cancelled_at__isnull=True,
                    cancel_reason="",
                )
                | Q(
                    status=R.CANCELLED,
                    cancelled_by__isnull=False,
                    cancelled_at__isnull=False,
                    cancel_reason__regex=r"\S",
                )
                | Q(
                    status__in=[R.SHIPPED, R.AWAITING_CONFIRMATION],
                    decided_by__isnull=False,
                    decided_at__isnull=False,
                    cancelled_by__isnull=True,
                    cancelled_at__isnull=True,
                    cancel_reason="",
                ),
                name="distribution_request_facts_of_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=["lab", "status", "-year", "-number"], name="distribution_request_list_idx"
            )
        ]

    def __str__(self) -> str:
        return f"request {self.label}"


class RequestCounter(models.Model):
    """The last request number of a lab in a year. Read and raised only under the lab lock."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    year = models.PositiveSmallIntegerField()
    last_number = models.PositiveIntegerField(default=0)

    objects = LabScopedQuerySet["RequestCounter"].as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["lab", "year"], name=COUNTER_UNIQUE),
        ]

    def __str__(self) -> str:
        return f"{self.lab_id} {self.year}: {self.last_number}"


class RequestLine(PublicModel):
    """One strain of a request. Never changed: the terms and MTA version are those in force
    when the request was entered (BCCM MTA, clause 14), held by the line trigger."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    # No index of its own: the unique (request, strain) leads with it.
    request = models.ForeignKey(
        DistributionRequest, on_delete=models.PROTECT, related_name="lines", db_index=False
    )
    strain = models.ForeignKey(Strain, on_delete=models.PROTECT, related_name="request_lines")
    quantity = models.PositiveSmallIntegerField()
    terms = models.ForeignKey(DepositTerms, on_delete=models.PROTECT, related_name="+")
    # The terms' MTA version, or none when the terms name none (the policy then blocks).
    mta = models.ForeignKey(
        MtaTemplate, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )

    objects = LabScopedQuerySet["RequestLine"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(fields=["request", "strain"], name=LINE_STRAIN_UNIQUE),
            models.CheckConstraint(
                condition=Q(quantity__gte=1, quantity__lte=MAX_VIALS_PER_LINE),
                name="distribution_line_quantity_range",
            ),
        ]

    def __str__(self) -> str:
        return f"line {self.public_id}"


class LinePermit(models.Model):
    """A permit a line was approved against, written at approval, never changed: the decision
    can be replayed (s10, section 8)."""

    # No index of its own: the unique (line, permit) leads with it.
    line = models.ForeignKey(
        RequestLine, on_delete=models.PROTECT, related_name="permits", db_index=False
    )
    permit = models.ForeignKey(RecipientPermit, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["line", "permit"], name=LINE_PERMIT_UNIQUE),
        ]

    def __str__(self) -> str:
        return f"{self.line_id}: {self.permit_id}"


class FindingDecision(models.Model):
    """A finding that asks for a manager, decided for a request: at its approval, or at a second
    approval when the finding arose after the first (#263, R-DIST-03). Never changed; the
    shipment refuses while a manager finding stands that no row decided. `key` is the finding's
    code, with its line's public id when the finding is of one line, and with the restriction kind
    or the list entry it is about."""

    # No index of its own: the unique (request, key) leads with it.
    request = models.ForeignKey(
        DistributionRequest, on_delete=models.PROTECT, related_name="finding_decisions",
        db_index=False,
    )  # fmt: skip
    key = models.CharField(max_length=120)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField()
    reason = models.TextField(blank=True)  # a manager's decision names it; a curator's has none

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["request", "key"], name=FINDING_DECISION_UNIQUE),
        ]

    def __str__(self) -> str:
        return f"{self.request_id}: {self.key}"


class SignerRole(models.TextChoices):
    RESPONSIBLE_SCIENTIST = "responsible_scientist", "Responsible scientist"
    HEAD_OF_INSTITUTION = "head_of_institution", "Head of the institution or department"
    AUTHORISED_REPRESENTATIVE = "authorised_representative", "Authorised representative"


class MtaAcceptance(PublicModel):
    """The requester's acceptance of one MTA version for one request, recorded by a curator
    from the signed copy (its file is the evidence). Never changed. The MTA binds the
    institution, so only an acceptance signed by someone with authority to bind it counts
    (ATCC MTA: persons with full authority to bind)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    # No index of its own: the unique (request, mta) leads with it.
    request = models.ForeignKey(
        DistributionRequest, on_delete=models.PROTECT, related_name="acceptances", db_index=False
    )
    mta = models.ForeignKey(MtaTemplate, on_delete=models.PROTECT, related_name="+")
    # Who signed: a person, so a contact (D11), erased with an erasure request.
    signer = models.OneToOneField(Contact, on_delete=models.PROTECT, related_name="+")
    signer_role = models.CharField(max_length=30, choices=SignerRole.choices)
    authorised_signatory = models.BooleanField()
    accepted_on = models.DateField()
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="+")

    objects = LabScopedQuerySet["MtaAcceptance"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(fields=["request", "mta"], name=ACCEPTANCE_UNIQUE),
            models.CheckConstraint(
                condition=Q(signer_role__in=SignerRole.values),
                name="distribution_acceptance_role_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"acceptance {self.public_id}"


class DepositorAnswer(PublicModel):
    """What the depositor answered for one line whose pinned terms leave the request's use on
    request to the depositor (#144, ADR 0008 amendment of 2026-10-28): yes or no, the Czech day
    the depositor gave it, and the evidence, a document (the letter or e-mail as a file) and/or
    a note. Recorded by a curator or a manager while the request waits for a decision, once per
    line, never changed (the trigger). A yes lets the line pass that gate; a no rejects the
    request in the same transaction, with the answer as the reason."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    line = models.OneToOneField(
        RequestLine, on_delete=models.PROTECT, related_name="depositor_answer"
    )
    agreed = models.BooleanField()
    answered_on = models.DateField()
    # What the depositor said, in words a person can check. Names no person.
    note = models.TextField(blank=True)
    document = models.ForeignKey(
        Document, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recorded_at = models.DateTimeField()

    objects = LabScopedQuerySet["DepositorAnswer"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.CheckConstraint(
                condition=Q(note__regex=r"\S") | Q(document__isnull=False),
                name="distribution_depositoranswer_has_evidence",
            ),
        ]

    def __str__(self) -> str:
        return f"depositor answer {self.public_id}"


class ReservationEnd(models.TextChoices):
    """Why a vial stopped being reserved: its request was cancelled or shipped (#88);
    deaccessioned comes with #20."""

    CANCELLED = "cancelled", "Request cancelled"
    SHIPPED = "shipped", "Shipped"
    DEACCESSIONED = "deaccessioned", "Strain deaccessioned"


class VialReservation(PublicModel):
    """One vial held for one line from its approval (D19, no expiry). Open while ended_at is
    null, at most one open per vial; an open reservation and the vial's status reserved go
    together (the deferred triggers of migration 0003)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    line = models.ForeignKey(RequestLine, on_delete=models.PROTECT, related_name="reservations")
    vial = models.ForeignKey(Vial, on_delete=models.PROTECT, related_name="reservations")
    reserved_at = models.DateTimeField()
    reserved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    end_reason = models.CharField(max_length=20, choices=ReservationEnd.choices, blank=True)

    objects = LabScopedQuerySet["VialReservation"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["vial"], condition=Q(ended_at__isnull=True), name=ONE_OPEN_RESERVATION
            ),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True, ended_by__isnull=True, end_reason="")
                | Q(
                    ended_at__isnull=False,
                    ended_by__isnull=False,
                    end_reason__in=ReservationEnd.values,
                ),
                name="distribution_reservation_end_complete",
            ),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=F("reserved_at")),
                name="distribution_reservation_ended_after_reserved",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.vial_id} for {self.line_id}"


class TransportClass(models.TextChoices):
    """What the shipper decided the package is (WHO transport guidance 2025-2026, 4 and 5; RID
    and ADR 2.2.62). Category A (UN 2814, UN 2900) is refused, never recorded (ADR 0009
    amendment of 2026-10-20). UN 3245 is recorded for a request with a GMO line only (#173):
    study s10 reads a genetically modified micro-organism that is not an infectious substance
    into UN 3245, and services.shipment._check_gmo holds the pair together."""

    NOT_SUBJECT = "not_subject", "Not subject to the dangerous goods rules (exempt)"
    UN3373 = "un3373", "UN 3373, Biological substance, Category B"
    UN3245 = "un3245", "UN 3245, Genetically modified micro-organisms"


class ClassificationBasis(models.TextChoices):
    """Why the shipper chose the class. The shipper classifies (WHO 2.1), so a person states it."""

    EXEMPT_NON_PATHOGENIC = "exempt_non_pathogenic", "Exempt: not pathogenic to humans or animals"
    EXEMPT_INACTIVATED = "exempt_inactivated", "Exempt: neutralised or inactivated"
    INDICATIVE_LIST = "indicative_list", "Not on the indicative list of Category A"
    PROFESSIONAL_JUDGEMENT = "professional_judgement", "Professional judgement"
    GMO_NOT_INFECTIOUS = (
        "gmo_not_infectious",
        "A genetically modified micro-organism that is not an infectious substance",
    )


# The bases each class may rest on: an exemption is never Category B, the reasons for Category B
# never make a package exempt, and UN 3245 rests on the one statement that sends a GMO there.
# The check constraint and the service read this.
BASES: dict[TransportClass, frozenset[ClassificationBasis]] = {
    TransportClass.NOT_SUBJECT: frozenset(
        {ClassificationBasis.EXEMPT_NON_PATHOGENIC, ClassificationBasis.EXEMPT_INACTIVATED}
    ),
    TransportClass.UN3373: frozenset(
        {ClassificationBasis.INDICATIVE_LIST, ClassificationBasis.PROFESSIONAL_JUDGEMENT}
    ),
    TransportClass.UN3245: frozenset({ClassificationBasis.GMO_NOT_INFECTIOUS}),
}


class PackingInstruction(models.TextChoices):
    """UN 3373 travels in P650 and UN 3245 in P904 (ADR 2025 4.1.4.1: "Tento pokyn se použije
    pro UN číslo 3373." and "Tento pokyn se použije pro UN číslo 3245.", #401); an exempt
    culture by air in a basic triple packaging (WHO 4.6), which P650 packaging also is."""

    P650 = "p650", "P650"
    P904 = "p904", "P904"
    TRIPLE = "triple_packaging", "Basic triple packaging"


class Coolant(models.TextChoices):
    NONE = "", "None"
    DRY_ICE = "dry_ice", "Dry ice (UN 1845)"
    COLD_PACKS = "cold_packs", "Ice or cold packs"
    LIQUID_NITROGEN = "liquid_nitrogen", "Liquid nitrogen in a dry shipper"


def package_constraints() -> list[models.BaseConstraint]:
    """The rules of a package's facts, for the preparation and the shipment alike."""
    return [
        models.CheckConstraint(
            condition=Q(
                transport_class=TransportClass.NOT_SUBJECT,
                classification_basis__in=BASES[TransportClass.NOT_SUBJECT],
            )
            | Q(
                transport_class=TransportClass.UN3373,
                classification_basis__in=BASES[TransportClass.UN3373],
            )
            | Q(
                transport_class=TransportClass.UN3245,
                classification_basis__in=BASES[TransportClass.UN3245],
            ),
            name="%(app_label)s_%(class)s_class_and_basis",
        ),
        models.CheckConstraint(
            condition=~Q(classification_basis=ClassificationBasis.PROFESSIONAL_JUDGEMENT)
            | Q(basis_note__regex=r"\S"),
            name="%(app_label)s_%(class)s_judgement_has_note",
        ),
        models.CheckConstraint(
            condition=Q(packing_instruction__in=PackingInstruction.values)
            & (
                ~Q(transport_class=TransportClass.UN3373)
                | Q(packing_instruction=PackingInstruction.P650)
            ),
            name="%(app_label)s_%(class)s_un3373_in_p650",
        ),
        # P904 is the packing instruction of UN 3245 and of no other number (ADR 4.1.4.1, #401).
        models.CheckConstraint(
            condition=Q(
                transport_class=TransportClass.UN3245,
                packing_instruction=PackingInstruction.P904,
            )
            | (
                ~Q(transport_class=TransportClass.UN3245)
                & ~Q(packing_instruction=PackingInstruction.P904)
            ),
            name="%(app_label)s_%(class)s_un3245_in_p904",
        ),
        models.CheckConstraint(
            condition=Q(coolant=Coolant.NONE, coolant_kg__isnull=True)
            | Q(coolant=Coolant.DRY_ICE, coolant_kg__isnull=False, coolant_kg__gt=0)
            | (
                Q(coolant__in=[Coolant.COLD_PACKS, Coolant.LIQUID_NITROGEN])
                & (Q(coolant_kg__isnull=True) | Q(coolant_kg__gt=0))
            ),
            name="%(app_label)s_%(class)s_coolant_quantity",
        ),
        models.CheckConstraint(
            condition=Q(carrier__regex=TRIMMED), name="%(app_label)s_%(class)s_carrier_trimmed"
        ),
        models.CheckConstraint(
            condition=trimmed_or_empty("tracking_number"),
            name="%(app_label)s_%(class)s_tracking_trimmed",
        ),
    ]


class Package(PublicModel):
    """What the shipper decided about the package and who answers for it: the facts a
    preparation records and its shipment repeats. The responsible person, who answers the phone
    about the package at all times (WHO 8.1), is a contact: personal data, erased with an
    erasure request (D11)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    transport_class = models.CharField(max_length=20, choices=TransportClass.choices)
    classification_basis = models.CharField(max_length=30, choices=ClassificationBasis.choices)
    # Why, in words: required for professional judgement. Names no person.
    basis_note = models.TextField(blank=True)
    packing_instruction = models.CharField(max_length=20, choices=PackingInstruction.choices)
    coolant = models.CharField(max_length=20, choices=Coolant.choices, blank=True)
    # In kilograms; required for dry ice, whose quantity is marked on the package.
    coolant_kg = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    responsible = models.OneToOneField(Contact, on_delete=models.PROTECT, related_name="+")
    carrier = models.CharField(max_length=200)
    tracking_number = models.CharField(max_length=100, blank=True)

    class Meta(PublicModel.Meta):
        abstract = True


# The package's own columns: a confirmation copies them from its preparation, and the shipment
# trigger compares them (migration 0008).
PACKAGE_FIELDS = (
    "transport_class",
    "classification_basis",
    "basis_note",
    "packing_instruction",
    "coolant",
    "coolant_kg",
    "responsible",
    "carrier",
    "tracking_number",
)
ONE_OPEN_PREPARATION = "distribution_preparation_one_open_per_request"


class ShipmentPreparation(Package):
    """The shipment of a request with a regulated line as one person recorded it (#89, ADR 0009).
    A different person confirms it, which writes the Shipment from it, or someone withdraws it
    with a reason. Inserted once; the one later change is the withdrawal, written once (the
    trigger). Never deleted: a withdrawn preparation stays as history. At most one per request
    is not withdrawn (a partial unique index)."""

    request = models.ForeignKey(
        DistributionRequest, on_delete=models.PROTECT, related_name="preparations"
    )
    prepared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    prepared_at = models.DateTimeField()
    withdrawn_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    # Why it was withdrawn. Names nobody.
    withdraw_reason = models.TextField(blank=True)
    # #172: the carrier of a VRAT is told the nature of the goods and their safe handling, and
    # that is documented (act 281/2002 Sb., § 13 i)): the Czech day it was done and how it is
    # documented, in words. Both or neither; required for a VRAT shipment.
    carrier_informed_on = models.DateField(null=True, blank=True)
    carrier_information = models.TextField(blank=True, default="", db_default="")

    objects = LabScopedQuerySet["ShipmentPreparation"].as_manager()

    class Meta(Package.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            *package_constraints(),
            models.UniqueConstraint(
                fields=["request"],
                condition=Q(withdrawn_at__isnull=True),
                name=ONE_OPEN_PREPARATION,
            ),
            models.CheckConstraint(
                condition=Q(
                    withdrawn_at__isnull=True, withdrawn_by__isnull=True, withdraw_reason=""
                )
                | Q(
                    withdrawn_at__isnull=False,
                    withdrawn_by__isnull=False,
                    withdraw_reason__regex=r"\S",
                ),
                name="distribution_preparation_withdrawal_complete",
            ),
            models.CheckConstraint(
                condition=Q(withdrawn_at__isnull=True) | Q(withdrawn_at__gte=F("prepared_at")),
                name="distribution_preparation_withdrawn_after_prepared",
            ),
            models.CheckConstraint(
                condition=Q(carrier_informed_on__isnull=True, carrier_information="")
                | Q(carrier_informed_on__isnull=False, carrier_information__regex=TRIMMED),
                name="distribution_preparation_carrier_information_complete",
            ),
        ]

    def __str__(self) -> str:
        return f"preparation {self.public_id}"


class Shipment(Package):
    """All the vials an approved request reserved, sent at once (#88). Inserted once with its
    vials, never changed or deleted (the trigger and the grants). Of a regulated request it is
    written by the confirmation of its preparation (#89): `preparation` points at it, the
    classification is the preparer's (classified_by and classified_at are who prepared it and
    when) and the shipment is the confirmer's (shipped_by and shipped_at), and every package
    fact equals the preparation's (the trigger)."""

    request = models.OneToOneField(
        DistributionRequest, on_delete=models.PROTECT, related_name="shipment"
    )
    classified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    classified_at = models.DateTimeField()
    shipped_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    shipped_at = models.DateTimeField()
    # The preparation it confirms; null for a request with no regulated line (one step).
    preparation = models.OneToOneField(
        ShipmentPreparation,
        on_delete=models.PROTECT,
        related_name="shipment",
        null=True,
        blank=True,
    )

    objects = LabScopedQuerySet["Shipment"].as_manager()

    class Meta(Package.Meta):
        constraints = [*PublicModel.Meta.constraints, *package_constraints()]

    def __str__(self) -> str:
        return f"shipment {self.public_id}"


class ShipmentVial(models.Model):
    """One vial of a shipment, of one of its request's lines: a vial goes out once (unique).
    Inserted while the vial's reservation for the line is open, never changed (the trigger);
    at commit the shipment holds exactly the vials its request reserved."""

    shipment = models.ForeignKey(Shipment, on_delete=models.PROTECT, related_name="vials")
    line = models.ForeignKey(RequestLine, on_delete=models.PROTECT, related_name="shipped_vials")
    vial = models.OneToOneField(Vial, on_delete=models.PROTECT, related_name="shipment_vial")

    def __str__(self) -> str:
        return f"{self.vial_id} in {self.shipment_id}"


class ShipmentDocumentKind(models.TextChoices):
    """The documents a shipment needs (#90, s10 sections 2, 3 and 5)."""

    DELIVERY_NOTE = "delivery_note", "Delivery note"
    ABS_SHEET = "abs_sheet", "ABS information for the recipient"
    REGISTER_ENTRY = "register_entry", "Register entry and handover protocol"


# The kinds written once per line; the delivery note is one per shipment and names no line.
PER_LINE: frozenset[ShipmentDocumentKind] = frozenset(
    {ShipmentDocumentKind.ABS_SHEET, ShipmentDocumentKind.REGISTER_ENTRY}
)
ONE_DOCUMENT = "distribution_shipmentdocument_one_per_kind_and_line"


class ShipmentDocument(PublicModel):
    """A document of a shipment as it was sent: plain text rendered once in the transaction that
    shipped, with its SHA-256. Frozen: a trigger refuses changes and deletes, and checks on insert
    that text_sha256 is the SHA-256 of the text and that the shipment was written in the same
    transaction. Reading one returns this text, never a new rendering. The text names the
    responsible person, so it is personal data: no event holds it, and erasing the contact does
    not rewrite it (the sender keeps the record it handed over, ADR 0009)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    # No index of its own: the unique (shipment, kind, line) leads with it.
    shipment = models.ForeignKey(
        Shipment, on_delete=models.PROTECT, related_name="documents", db_index=False
    )
    kind = models.CharField(max_length=20, choices=ShipmentDocumentKind.choices)
    # The line an ABS sheet or a register entry is about; none for the delivery note.
    line = models.ForeignKey(
        RequestLine, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    text = models.TextField()
    text_sha256 = models.CharField(max_length=64)

    objects = LabScopedQuerySet["ShipmentDocument"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["shipment", "kind", "line"], name=ONE_DOCUMENT, nulls_distinct=False
            ),
            models.CheckConstraint(
                condition=Q(kind=ShipmentDocumentKind.DELIVERY_NOTE, line__isnull=True)
                | Q(kind__in=sorted(PER_LINE), line__isnull=False),
                name="distribution_shipmentdocument_line_iff_per_line",
            ),
            models.CheckConstraint(
                condition=Q(text__regex=r"\S"), name="distribution_shipmentdocument_text_given"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.public_id}"


class BorderNoticeKind(models.TextChoices):
    """The notices when regulated material crosses the Czech border (#172). Every foreign
    recipient or sender counts, EU states included (Mirek's decision of 2026-12-08; Q-SUJB-6,
    Q-MZP-3)."""

    # Act 78/2004 Sb., § 25(5): the ministry, at the latest 5 days before a GMO leaves.
    MINISTRY_GMO = "ministry_gmo", "To the ministry before a GMO leaves"
    # ... and at the latest 5 days before a GMO deposited from abroad comes (decision of
    # 2026-12-09): recorded on the deposit, marked late when made fewer than 5 days before.
    MINISTRY_GMO_IMPORT = "ministry_gmo_import", "To the ministry before a GMO is imported"
    # Act 281/2002 Sb., § 14(5) and § 17b(1): SÚJB, within 5 days after a VRAT or RAT left
    SUJB_EXPORT = "sujb_export", "To SÚJB after a VRAT or RAT left"
    # ... or entered.
    SUJB_IMPORT = "sujb_import", "To SÚJB after a VRAT or RAT entered"


BORDER_NOTICE_ONE_PER_REQUEST = "distribution_bordernotice_one_per_kind_and_request"
BORDER_NOTICE_ONE_PER_DEPOSIT = "distribution_bordernotice_one_per_kind_and_deposit"


class BorderNotice(PublicModel):
    """That a notice of a border crossing was made (#172): its Czech day, the authority's
    reference and, to the ministry, what it said (the kind and quantity of the GMOs and the
    expected exit or entry point, act 78/2004 Sb., § 25(5)). One per kind and request or deposit.
    A notice to SÚJB keeps the last day it was due (the 5th day after the crossing,
    policy.period_end), one to the ministry of an import the last day it could be made (5 days
    before the receipt), and both whether it came later: a late one is recorded and marked,
    never refused. Added once,
    never changed or deleted (the trigger); the recorder's name is kept on the row (#351)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20, choices=BorderNoticeKind.choices)
    request = models.ForeignKey(
        DistributionRequest,
        on_delete=models.PROTECT,
        related_name="border_notices",
        null=True,
        blank=True,
    )
    deposit = models.ForeignKey(
        "deposits.Deposit", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    notified_on = models.DateField()
    # The reference the authority gave the notice. Names no person.
    reference = models.CharField(max_length=100)
    # To the ministry: what the notice said. Names no person.
    content = models.TextField(blank=True)
    # To SÚJB and to the ministry of an import: the last day the notice was due, and whether it
    # was made after it.
    last_day = models.DateField(null=True, blank=True)
    late = models.BooleanField(default=False)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recorded_by_name = models.CharField(max_length=301)
    recorded_at = models.DateTimeField()

    objects = LabScopedQuerySet["BorderNotice"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["kind", "request"],
                condition=Q(request__isnull=False),
                name=BORDER_NOTICE_ONE_PER_REQUEST,
            ),
            models.UniqueConstraint(
                fields=["kind", "deposit"],
                condition=Q(deposit__isnull=False),
                name=BORDER_NOTICE_ONE_PER_DEPOSIT,
            ),
            models.CheckConstraint(
                condition=Q(kind__in=BorderNoticeKind.values),
                name="distribution_bordernotice_kind_valid",
            ),
            models.CheckConstraint(
                condition=Q(
                    kind__in=[BorderNoticeKind.MINISTRY_GMO, BorderNoticeKind.SUJB_EXPORT],
                    request__isnull=False,
                    deposit__isnull=True,
                )
                | Q(
                    kind__in=[BorderNoticeKind.SUJB_IMPORT, BorderNoticeKind.MINISTRY_GMO_IMPORT],
                    request__isnull=True,
                    deposit__isnull=False,
                ),
                name="distribution_bordernotice_target_of_its_kind",
            ),
            models.CheckConstraint(
                condition=Q(
                    kind=BorderNoticeKind.MINISTRY_GMO,
                    content__regex=r"\S",
                    last_day__isnull=True,
                    late=False,
                )
                | Q(
                    kind__in=[BorderNoticeKind.SUJB_EXPORT, BorderNoticeKind.SUJB_IMPORT],
                    content="",
                    last_day__isnull=False,
                )
                | Q(
                    kind=BorderNoticeKind.MINISTRY_GMO_IMPORT,
                    content__regex=r"\S",
                    last_day__isnull=False,
                ),
                name="distribution_bordernotice_facts_of_its_kind",
            ),
            models.CheckConstraint(
                condition=Q(last_day__isnull=True)
                | Q(late=True, notified_on__gt=F("last_day"))
                | Q(late=False, notified_on__lte=F("last_day")),
                name="distribution_bordernotice_late_after_last_day",
            ),
            models.CheckConstraint(
                condition=Q(reference__regex=TRIMMED),
                name="distribution_bordernotice_reference_trimmed",
            ),
            models.CheckConstraint(
                condition=Q(recorded_by_name__regex=TRIMMED),
                name="distribution_bordernotice_recorder_named",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} notice {self.public_id}"
