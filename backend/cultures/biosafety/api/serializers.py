from datetime import date

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from cultures.biosafety.models import (
    COUNTED_UNITS,
    AuthorisationKind,
    DestructionMethod,
    DiagnosticDesignation,
    GmoAuthorisation,
    GmoFinalReport,
    GmoOrganism,
    GmoPermitRenewal,
    HealthNotice,
    Issuer,
    LabAuthorisation,
    LabGmo,
    PermitAgent,
    QuantityUnit,
    RatNotice,
    RatNoticeAgent,
)
from cultures.biosafety.policy import (
    OPEN_END,
    gmo_end_day,
    gmo_ended,
    gmo_final_report_due,
    gmo_last_day,
    gmo_start,
    handled_from,
    health_from,
    written,
)
from cultures.biosafety.selectors import Standing

# Where a permit stands on the view's day (selectors.Standing).
PERMIT_STANDINGS = [(s.value, s.value) for s in Standing]


class PermitAgentOutputSerializer(serializers.ModelSerializer[PermitAgent]):
    """An agent a permit covers (#170): its list entry and the most the lab may hold at one
    time, as the permit states it."""

    entry_code = serializers.CharField(source="list_entry.code", read_only=True)
    entry_name = serializers.CharField(source="list_entry.name", read_only=True)
    # A decimal written as the permit writes it, never a float: "10", "0.5".
    quantity = serializers.SerializerMethodField()
    unit = serializers.ChoiceField(choices=QuantityUnit.choices, read_only=True)
    unit_label = serializers.CharField(source="get_unit_display", read_only=True)
    # True: the app counts the vials held against it. False: a person confirms it at preservation.
    counted = serializers.SerializerMethodField()

    class Meta:
        model = PermitAgent
        fields = ("entry_code", "entry_name", "quantity", "unit", "unit_label", "counted")
        read_only_fields = fields

    def get_quantity(self, obj: PermitAgent) -> str:
        return written(obj.quantity)

    def get_counted(self, obj: PermitAgent) -> bool:
        return obj.unit in COUNTED_UNITS


class LabPermitOutputSerializer(serializers.ModelSerializer[LabAuthorisation]):
    """A lab permit as staff recorded it, with where it stands on the selector's day."""

    kind = serializers.ChoiceField(choices=AuthorisationKind.choices, read_only=True)
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    issuer = serializers.ChoiceField(choices=Issuer.choices, read_only=True)
    issuer_label = serializers.CharField(source="get_issuer_display", read_only=True)
    # A quarantine pest's permit: the method its destruction records use (#160). Empty otherwise.
    destruction_method = serializers.ChoiceField(
        choices=DestructionMethod.choices, allow_blank=True, read_only=True
    )
    # Annotated by selectors.permit_list for the same Czech day.
    standing = serializers.ChoiceField(choices=PERMIT_STANDINGS, read_only=True)
    last_valid_day = serializers.DateField(allow_null=True, read_only=True)
    days_left = serializers.SerializerMethodField()
    # #170: what the permit covers. Empty: it covers no agent until staff record them.
    agents = PermitAgentOutputSerializer(many=True, read_only=True)

    class Meta:
        model = LabAuthorisation
        fields = (
            "public_id",
            "kind",
            "kind_label",
            "issuer",
            "issuer_label",
            "permit_reference",
            "valid_from",
            "expires_on",
            "ended_on",
            "end_reason",
            "destruction_method",
            "standing",
            "last_valid_day",
            "days_left",
            "agents",
        )
        read_only_fields = fields

    def get_days_left(self, obj: LabAuthorisation) -> int | None:
        """Whole days from today to the last valid day (0 on that day itself), only for a
        permit in force that states one."""
        last: date | None = getattr(obj, "last_valid_day", None)
        if last is None or getattr(obj, "standing", None) not in _IN_FORCE:
            return None
        today: date = self.context["today"]
        return (last - today).days


_IN_FORCE = frozenset({Standing.VALID.value, Standing.EXPIRES_SOON.value})


# Where a RAT notice stands on the view's day (#181).
NOTICE_STANDINGS = [("waiting", "waiting"), ("in_force", "in_force"), ("ended", "ended")]


class RatNoticeAgentOutputSerializer(serializers.ModelSerializer[RatNoticeAgent]):
    entry_code = serializers.CharField(source="list_entry.code", read_only=True)
    entry_name = serializers.CharField(source="list_entry.name", read_only=True)

    class Meta:
        model = RatNoticeAgent
        fields = ("entry_code", "entry_name")
        read_only_fields = fields


class RatNoticeOutputSerializer(serializers.ModelSerializer[RatNotice]):
    """A lab's notice to SÚJB of the RAT it handles at a workplace (#181), where it stands on
    the view's Czech day: waiting for its 14 days, in force, or ended."""

    workplace = serializers.CharField(source="workplace.name", read_only=True)
    # The first day its agents are handled: day 14 counting the delivery day as day 1 (act
    # 281/2002 Sb., § 17a(1); decision of 2026-12-02).
    handled_from = serializers.SerializerMethodField()
    standing = serializers.SerializerMethodField()
    agents = RatNoticeAgentOutputSerializer(many=True, read_only=True)

    class Meta:
        model = RatNotice
        fields = (
            "public_id",
            "workplace",
            "reference",
            "notified_on",
            "handled_from",
            "standing",
            "ended_on",
            "end_reason",
            "agents",
        )
        read_only_fields = fields

    @extend_schema_field(serializers.DateField())
    def get_handled_from(self, obj: RatNotice) -> date:
        return handled_from(obj.notified_on)

    @extend_schema_field(serializers.ChoiceField(choices=NOTICE_STANDINGS))
    def get_standing(self, obj: RatNotice) -> str:
        today: date = self.context["today"]
        if obj.ended_on is not None and obj.ended_on <= today:
            return "ended"
        return "in_force" if self.get_handled_from(obj) <= today else "waiting"


class DiagnosticDesignationOutputSerializer(serializers.ModelSerializer[DiagnosticDesignation]):
    """A workplace of the lab as a reference or diagnostic laboratory (#181; act 281/2002 Sb.,
    § 17a(4) b))."""

    workplace = serializers.CharField(source="workplace.name", read_only=True)

    class Meta:
        model = DiagnosticDesignation
        fields = ("public_id", "workplace", "basis", "valid_from", "ended_on", "end_reason")
        read_only_fields = fields


# Where a GMO authorisation stands on the view's day (#182).
GMO_STANDINGS = [
    ("waiting", "waiting"),
    ("in_force", "in_force"),
    ("renewal_pending", "renewal_pending"),
    ("ran_out", "ran_out"),
    ("ended", "ended"),
]


class GmoOrganismOutputSerializer(serializers.ModelSerializer[GmoOrganism]):
    name = serializers.CharField(source="gmo.name", read_only=True)

    class Meta:
        model = GmoOrganism
        fields = ("name", "category", "added_on", "risk_assessment")
        read_only_fields = fields


class LabGmoOutputSerializer(serializers.ModelSerializer[LabGmo]):
    """One GMO of the lab's list (#182)."""

    class Meta:
        model = LabGmo
        fields = ("public_id", "name")
        read_only_fields = fields


class GmoPermitRenewalOutputSerializer(serializers.ModelSerializer[GmoPermitRenewal]):
    class Meta:
        model = GmoPermitRenewal
        fields = ("requested_on", "decided_on", "renewed_until")
        read_only_fields = fields


class GmoFinalReportOutputSerializer(serializers.ModelSerializer[GmoFinalReport]):
    """The final report sent to the ministry (#354; act 78/2004 Sb., § 19 d)), with the name of
    who recorded it as it was then (#351)."""

    class Meta:
        model = GmoFinalReport
        fields = ("public_id", "sent_on", "reference", "recorded_by_name", "created_at")
        read_only_fields = fields


class GmoFinalReportInputSerializer(serializers.Serializer[dict[str, object]]):
    sent_on = serializers.DateField()
    reference = serializers.CharField(max_length=100, trim_whitespace=True)


class GmoAuthorisationOutputSerializer(serializers.ModelSerializer[GmoAuthorisation]):
    """A lab's authorisation for contained use of GMOs at a workplace (#182; act 78/2004 Sb.),
    where it stands on the view's Czech day."""

    workplace = serializers.CharField(source="workplace.name", read_only=True)
    # The first day it covers its GMOs (§ 16(2), § 16a(3)).
    covers_from = serializers.SerializerMethodField()
    # The last day it covers them, its end aside; null while a renewal asked in time waits or for
    # a notification, which is not limited in time (§ 16c(4)).
    last_day = serializers.SerializerMethodField()
    standing = serializers.SerializerMethodField()
    organisms = GmoOrganismOutputSerializer(many=True, read_only=True)
    renewals = GmoPermitRenewalOutputSerializer(many=True, read_only=True)
    # #354: the day contained use ended (null while it lasts), the last day of its final report
    # (60 days after, § 19 d)) and the report once recorded.
    use_ended_on = serializers.SerializerMethodField()
    final_report_due = serializers.SerializerMethodField()
    final_report = serializers.SerializerMethodField()

    class Meta:
        model = GmoAuthorisation
        fields = (
            "public_id",
            "workplace",
            "kind",
            "category",
            "reference",
            "filed_on",
            "consent_on",
            "effective_on",
            "expires_on",
            "covers_from",
            "last_day",
            "standing",
            "ended_on",
            "end_reason",
            "organisms",
            "renewals",
            "use_ended_on",
            "final_report_due",
            "final_report",
        )
        read_only_fields = fields

    @extend_schema_field(serializers.DateField(allow_null=True))
    def get_use_ended_on(self, obj: GmoAuthorisation) -> date | None:
        return gmo_end_day(obj, obj.renewals.all(), self.context["today"])

    @extend_schema_field(serializers.DateField(allow_null=True))
    def get_final_report_due(self, obj: GmoAuthorisation) -> date | None:
        end = gmo_end_day(obj, obj.renewals.all(), self.context["today"])
        return None if end is None else gmo_final_report_due(end)

    @extend_schema_field(GmoFinalReportOutputSerializer(allow_null=True))
    def get_final_report(self, obj: GmoAuthorisation) -> dict[str, object] | None:
        report = next(iter(obj.final_reports.all()), None)
        return None if report is None else dict(GmoFinalReportOutputSerializer(report).data)

    @extend_schema_field(serializers.DateField())
    def get_covers_from(self, obj: GmoAuthorisation) -> date:
        return gmo_start(obj)

    @extend_schema_field(serializers.DateField(allow_null=True))
    def get_last_day(self, obj: GmoAuthorisation) -> date | None:
        last = gmo_last_day(obj, obj.renewals.all())
        return None if last == OPEN_END else last

    @extend_schema_field(serializers.ChoiceField(choices=GMO_STANDINGS))
    def get_standing(self, obj: GmoAuthorisation) -> str:
        today: date = self.context["today"]
        if gmo_ended(obj, today):
            return "ended"
        if gmo_start(obj) > today:
            return "waiting"
        last = gmo_last_day(obj, obj.renewals.all())
        if last < today:
            return "ran_out"
        if obj.expires_on is not None and obj.expires_on < today:
            return "renewal_pending" if last == OPEN_END else "in_force"
        return "in_force"


class HealthNoticeOutputSerializer(serializers.ModelSerializer[HealthNotice]):
    """A lab's notice to the public health authority for a workplace (#184), where it stands on
    the view's Czech day: waiting for its 30 days, in force, or ended."""

    workplace = serializers.CharField(source="workplace.name", read_only=True)
    # The first day strains of its groups are used: the 30th day after delivery (act 258/2000
    # Sb., § 41(1); policy.health_from).
    used_from = serializers.SerializerMethodField()
    standing = serializers.SerializerMethodField()

    class Meta:
        model = HealthNotice
        fields = (
            "public_id",
            "workplace",
            "authority",
            "reference",
            "notified_on",
            "highest_group",
            "used_from",
            "standing",
            "ended_on",
            "end_reason",
        )
        read_only_fields = fields

    @extend_schema_field(serializers.DateField())
    def get_used_from(self, obj: HealthNotice) -> date:
        return health_from(obj.notified_on)

    @extend_schema_field(serializers.ChoiceField(choices=NOTICE_STANDINGS))
    def get_standing(self, obj: HealthNotice) -> str:
        today: date = self.context["today"]
        if obj.ended_on is not None and obj.ended_on <= today:
            return "ended"
        return "in_force" if self.get_used_from(obj) <= today else "waiting"
