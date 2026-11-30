from datetime import date

from rest_framework import serializers

from cultures.biosafety.models import (
    COUNTED_UNITS,
    AuthorisationKind,
    DestructionMethod,
    Issuer,
    LabAuthorisation,
    PermitAgent,
    QuantityUnit,
)
from cultures.biosafety.policy import written
from cultures.biosafety.selectors import Standing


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
    standing = serializers.ChoiceField(
        choices=[(s.value, s.value) for s in Standing], read_only=True
    )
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
