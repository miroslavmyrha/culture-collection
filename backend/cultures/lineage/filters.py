import django_filters
from django.db.models import QuerySet

from .models import (
    Batch,
    BatchCheck,
    DestructionRecord,
    GmoDiaryEntry,
    Passage,
    RegisterLine,
    Vial,
    VialStatus,
)
from .selectors import vials_by_code


class PassageFilter(django_filters.FilterSet):  # type: ignore[misc]  # FilterSet is Any: no types
    """Applied to the viewset's scoped queryset, never to all rows. An unknown strain id
    narrows the list to nothing, a malformed one answers 400."""

    strain = django_filters.UUIDFilter(field_name="strain__public_id")

    class Meta:
        model = Passage
        fields = ("strain",)


class BatchFilter(django_filters.FilterSet):  # type: ignore[misc]
    strain = django_filters.UUIDFilter(field_name="strain__public_id")

    class Meta:
        model = Batch
        fields = ("strain",)


class BatchCheckFilter(django_filters.FilterSet):  # type: ignore[misc]
    batch = django_filters.UUIDFilter(field_name="batch__public_id")
    strain = django_filters.UUIDFilter(field_name="batch__strain__public_id")

    class Meta:
        model = BatchCheck
        fields = ("batch", "strain")


class VialFilter(django_filters.FilterSet):  # type: ignore[misc]
    strain = django_filters.UUIDFilter(field_name="batch__strain__public_id")
    batch = django_filters.UUIDFilter(field_name="batch__public_id")
    # One vial, the one a search result opens on its strain's Material tab (#76).
    vial = django_filters.UUIDFilter(field_name="public_id")
    # What a person types or a scanner sends at the bench (#15): the vial's barcode, exactly,
    # or its label, the accession number without regard to case.
    code = django_filters.CharFilter(method="by_code", max_length=200)
    # The vials in one state: the destruction dialog lists the strain's vials to destroy (#160).
    status = django_filters.ChoiceFilter(choices=VialStatus.choices)

    class Meta:
        model = Vial
        fields = ("strain", "batch", "vial", "code", "status")

    def by_code(self, queryset: QuerySet[Vial], name: str, value: str) -> QuerySet[Vial]:
        return vials_by_code(queryset, value)


class DestructionFilter(django_filters.FilterSet):  # type: ignore[misc]
    strain = django_filters.UUIDFilter(field_name="strain__public_id")

    class Meta:
        model = DestructionRecord
        fields = ("strain",)


class RegisterLineFilter(django_filters.FilterSet):  # type: ignore[misc]
    sheet = django_filters.UUIDFilter(field_name="sheet__public_id")
    unsigned = django_filters.BooleanFilter(field_name="signed_by", lookup_expr="isnull")

    class Meta:
        model = RegisterLine
        fields = ("sheet", "unsigned")


class GmoDiaryEntryFilter(django_filters.FilterSet):  # type: ignore[misc]
    diary = django_filters.UUIDFilter(field_name="diary__public_id")
    unsigned = django_filters.BooleanFilter(field_name="signed_by", lookup_expr="isnull")
    entered_from = django_filters.DateFilter(field_name="entered_on", lookup_expr="gte")
    entered_to = django_filters.DateFilter(field_name="entered_on", lookup_expr="lte")

    class Meta:
        model = GmoDiaryEntry
        fields = ("diary", "unsigned", "entered_from", "entered_to")
