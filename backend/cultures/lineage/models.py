"""The lineage of a strain's material (ADR 0008, D1): deposit > passage > batch > vial.

A passage has exactly one source: the deposit (the material as received,
passage 0, D3), a parent passage (a subculture), or a vial that was revived.
Each is numbered one more than its source. Passages are never changed or
deleted: a guard trigger holds it (migration 0002). That a source belongs to
the same strain crosses rows: the services check it.

A batch is one preservation of one passage, a vial one physical item of a
batch, used whole (no quantity: stock is a count of rows). Where a vial is, is a
placement: one row per stay in one position of one box, with a start and an end
(D5). The amendment of 2026-10-19 (#16) to ADR 0008 has the states and edges.
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Func, Q
from django.db.models.lookups import Exact

from cultures.biosafety.models import (
    DestructionMethod,
    Issuer,
    LabAuthorisation,
    QuantityUnit,
    RestrictionKind,
)
from cultures.core.models import PublicModel
from cultures.deposits.models import Deposit
from cultures.growth.models import GrowthConditions, growth_constraints, medium_index
from cultures.labs.models import Lab, Workplace
from cultures.labs.querysets import LabScopedQuerySet
from cultures.storage.models import StorageUnit
from cultures.strains.models import KEEPS_MATERIAL, Strain, StrainStatus

BATCH_NUMBER_UNIQUE = "lineage_batch_strain_number_uniq"
VIAL_SEQ_UNIQUE = "lineage_vial_batch_seq_uniq"
VIAL_BARCODE_UNIQUE = "lineage_vial_lab_barcode_uniq"
ONE_OPEN_PLACEMENT = "lineage_placement_one_open_per_vial"
POSITION_TAKEN = "lineage_placement_one_open_per_position"

# A batch is made at the bench in one go: more vials than a box holds are two batches.
MAX_VIALS_PER_BATCH = 200
TRIMMED = r"^\S(.*\S)?$"


class Passage(PublicModel, GrowthConditions):
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    strain = models.ForeignKey(Strain, on_delete=models.PROTECT, related_name="passages")
    # Counted from receipt: the material as received is 0 (ADR 0008, D3).
    number = models.PositiveIntegerField()
    source_deposit = models.OneToOneField(
        Deposit, on_delete=models.PROTECT, related_name="first_passage", null=True, blank=True
    )
    source_passage = models.ForeignKey(
        "self", on_delete=models.PROTECT, related_name="children", null=True, blank=True
    )
    # A revival: the vial is consumed, and is the source of this one passage only.
    source_vial = models.OneToOneField(
        "Vial", on_delete=models.PROTECT, related_name="revived_as", null=True, blank=True
    )

    objects = LabScopedQuerySet["Passage"].as_manager()

    class Meta(PublicModel.Meta):
        indexes = [medium_index("passage_growth_medium_idx")]
        constraints = [
            *PublicModel.Meta.constraints,
            *growth_constraints("lineage_passage"),
            models.CheckConstraint(
                condition=Exact(
                    Func(
                        F("source_deposit"),
                        F("source_passage"),
                        F("source_vial"),
                        function="num_nonnulls",
                        output_field=models.IntegerField(),
                    ),
                    1,
                ),
                name="lineage_passage_one_source",
            ),
            models.CheckConstraint(
                condition=Q(source_deposit__isnull=False, number=0)
                | Q(source_deposit__isnull=True, number__gte=1),
                name="lineage_passage_zero_iff_from_deposit",
            ),
        ]

    def __str__(self) -> str:
        return f"passage {self.number} of {self.strain_id}"


class Method(models.TextChoices):
    CRYO_MINUS80 = "cryo_minus80", "Frozen at -80 °C"
    CRYO_LN2 = "cryo_ln2", "Frozen in liquid nitrogen"
    LYOPHILISED = "lyophilised", "Freeze-dried"


class Purpose(models.TextChoices):
    """ADR 0008, D15: the seed stock is never distributed (OECD BRC guidelines, General 11.2)."""

    SEED = "seed", "Seed stock"
    DISTRIBUTION = "distribution", "Distribution stock"


class BatchStatus(models.TextChoices):
    """A batch starts pending its checks (ADR 0008, D16, amendment of 2026-10-20)."""

    PENDING_CHECK = "pending_check", "Pending check"
    RELEASED = "released", "Released"
    ON_HOLD = "on_hold", "On hold"
    EXHAUSTED = "exhausted", "Exhausted"


B = BatchStatus
# Which batch status may follow which. The batch trigger (migration 0006) refuses every other
# pair, and tests/test_batch_states.py tries all 16 against both. A curator releases from
# pending_check or on_hold, and holds from pending_check or released. The checks move a batch
# on their own only towards safety: to on_hold when the latest check of a kind failed, and from
# released back to pending_check when a check it was released on is entered in error. Exhausted
# is set by distribution or the last vial leaving (#18).
BATCH_EDGES: dict[BatchStatus, frozenset[BatchStatus]] = {
    B.PENDING_CHECK: frozenset({B.RELEASED, B.ON_HOLD, B.EXHAUSTED}),
    B.RELEASED: frozenset({B.ON_HOLD, B.PENDING_CHECK, B.EXHAUSTED}),
    B.ON_HOLD: frozenset({B.RELEASED, B.EXHAUSTED}),
    B.EXHAUSTED: frozenset(),
}


class Batch(PublicModel):
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    # No index of its own: the unique (strain, number) below leads with it.
    strain = models.ForeignKey(
        Strain, on_delete=models.PROTECT, related_name="batches", db_index=False
    )
    passage = models.ForeignKey(Passage, on_delete=models.PROTECT, related_name="batches")
    number = models.PositiveIntegerField()
    method = models.CharField(max_length=20, choices=Method.choices)
    # Free text that names no person: "10 % glycerol", or the lyoprotectant ("skim milk").
    cryoprotectant = models.CharField(max_length=100, blank=True)
    preserved_on = models.DateField()  # a Czech day, never in the future (the service)
    vial_count_created = models.PositiveIntegerField()
    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    status = models.CharField(
        max_length=20, choices=BatchStatus.choices, default=BatchStatus.PENDING_CHECK
    )
    # Why the batch has its status, from the first change on: the curator's reason for a release
    # or a hold, or the check that moved it. Free text that names no person.
    status_reason = models.TextField(blank=True, db_default="")
    # Null until the first change of status.
    status_changed_at = models.DateTimeField(null=True, blank=True)

    objects = LabScopedQuerySet["Batch"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(fields=["strain", "number"], name=BATCH_NUMBER_UNIQUE),
            models.CheckConstraint(
                condition=Q(number__gte=1), name="lineage_batch_number_positive"
            ),
            models.CheckConstraint(
                condition=Q(method__in=Method.values), name="lineage_batch_method_valid"
            ),
            models.CheckConstraint(
                condition=Q(purpose__in=Purpose.values), name="lineage_batch_purpose_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=BatchStatus.values), name="lineage_batch_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(vial_count_created__gte=1, vial_count_created__lte=MAX_VIALS_PER_BATCH),
                name="lineage_batch_vial_count_range",
            ),
            models.CheckConstraint(
                condition=Q(cryoprotectant="") | Q(cryoprotectant__regex=TRIMMED),
                name="lineage_batch_cryoprotectant_trimmed",
            ),
            # Pending its checks as made, without a reason; every later status has one.
            models.CheckConstraint(
                condition=Q(
                    status=BatchStatus.PENDING_CHECK,
                    status_changed_at__isnull=True,
                    status_reason="",
                )
                | Q(status_changed_at__isnull=False, status_reason__regex=r"\S"),
                name="lineage_batch_status_reason_once_changed",
            ),
        ]

    def __str__(self) -> str:
        return f"batch {self.number} of {self.strain_id}"


class VialStatus(models.TextChoices):
    """ADR 0008, D7. The edges are in EDGES below and in the vial trigger (migration 0014)."""

    AVAILABLE = "available", "Available"
    RESERVED = "reserved", "Reserved"
    CONSUMED = "consumed", "Consumed"
    QUARANTINED = "quarantined", "Quarantined"
    TO_DESTROY = "to_destroy", "To destroy"
    DESTROYED = "destroyed", "Destroyed"
    LOST = "lost", "Lost"
    DISTRIBUTED = "distributed", "Distributed"
    ENTERED_IN_ERROR = "entered_in_error", "Entered in error"


S = VialStatus
# Which status may follow which. The vial trigger refuses every other pair, and
# tests/test_vial_states.py tries all 81 against both.
EDGES: dict[VialStatus, frozenset[VialStatus]] = {
    S.AVAILABLE: frozenset(
        {S.RESERVED, S.CONSUMED, S.QUARANTINED, S.TO_DESTROY, S.LOST, S.ENTERED_IN_ERROR}
    ),
    S.RESERVED: frozenset({S.AVAILABLE, S.DISTRIBUTED, S.TO_DESTROY}),
    S.QUARANTINED: frozenset({S.AVAILABLE, S.TO_DESTROY}),
    S.TO_DESTROY: frozenset({S.DESTROYED}),
    S.LOST: frozenset({S.AVAILABLE}),
    S.CONSUMED: frozenset(),
    S.DESTROYED: frozenset(),
    S.DISTRIBUTED: frozenset(),
    S.ENTERED_IN_ERROR: frozenset(),
}
# The states of a vial the collection still holds for use.
HELD: frozenset[VialStatus] = frozenset({S.AVAILABLE, S.RESERVED, S.QUARANTINED})
# The edges of a vial whose strain was deaccessioned with its material destroyed (#150, ADR 0008
# amendment of 2026-10-31): no state the collection holds for use, and a vial lost at the
# deaccession goes to destruction once it is found. The vial trigger chooses the same table.
EDGES_MATERIAL_DESTROYED: dict[VialStatus, frozenset[VialStatus]] = {
    old: (targets - HELD) | (frozenset({S.TO_DESTROY}) if old == S.LOST else frozenset())
    for old, targets in EDGES.items()
}


def material_destroyed(strain: Strain) -> bool:
    """The strain was deaccessioned and its material destroyed: every final use but collection
    and storage, and none (strains.services._leave marks its held vials to_destroy then)."""
    return strain.status == StrainStatus.DEACCESSIONED and strain.final_use not in KEEPS_MATERIAL


def vial_edges(strain: Strain) -> dict[VialStatus, frozenset[VialStatus]]:
    """The edges of the strain's vials. The one to destroyed is taken only by a destruction
    record (#160, services.destructions), never by a state change on its own; the vial trigger
    (migration 0014) asks for the record at commit."""
    return EDGES_MATERIAL_DESTROYED if material_destroyed(strain) else EDGES


# A vial in one of these is not in a box: its placement is closed with the status as reason.
NOT_IN_A_BOX: frozenset[VialStatus] = frozenset(
    {S.CONSUMED, S.DESTROYED, S.DISTRIBUTED, S.ENTERED_IN_ERROR, S.LOST}
)


class Vial(PublicModel):
    # No index of their own: the unique (lab, barcode) and (batch, seq) lead with them.
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="vials", db_index=False)
    seq = models.PositiveIntegerField()
    # A pre-printed or scanned code (D17). Null when the tube has none (never two the same).
    barcode = models.CharField(max_length=64, null=True, blank=True)  # noqa: DJ001 (null: none)
    status = models.CharField(
        max_length=20, choices=VialStatus.choices, default=VialStatus.AVAILABLE
    )
    # Null until the first change of status: only such a vial may be entered in error.
    status_changed_at = models.DateTimeField(null=True, blank=True)

    objects = LabScopedQuerySet["Vial"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(fields=["batch", "seq"], name=VIAL_SEQ_UNIQUE),
            models.UniqueConstraint(fields=["lab", "barcode"], name=VIAL_BARCODE_UNIQUE),
            models.CheckConstraint(condition=Q(seq__gte=1), name="lineage_vial_seq_positive"),
            models.CheckConstraint(
                condition=Q(status__in=VialStatus.values), name="lineage_vial_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(barcode__isnull=True) | Q(barcode__regex=r"^\S+$"),
                name="lineage_vial_barcode_no_spaces",
            ),
            models.CheckConstraint(
                condition=Q(status=VialStatus.AVAILABLE) | Q(status_changed_at__isnull=False),
                name="lineage_vial_changed_at_once_changed",
            ),
        ]

    def __str__(self) -> str:
        return f"vial {self.seq} of {self.batch_id}"


class RemovalReason(models.TextChoices):
    MOVED = "moved", "Moved"
    CONSUMED = "consumed", "Consumed"
    DESTROYED = "destroyed", "Destroyed"
    DISTRIBUTED = "distributed", "Distributed"
    LOST = "lost", "Lost"
    ENTERED_IN_ERROR = "entered_in_error", "Entered in error"


class VialPlacement(PublicModel):
    """One stay of a vial in one position (ADR 0008, D5): open while removed_at is null."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    vial = models.ForeignKey(Vial, on_delete=models.PROTECT, related_name="placements")
    # No index of its own: lineage_placement_box_pos_idx leads with it.
    box = models.ForeignKey(
        StorageUnit, on_delete=models.PROTECT, related_name="placements", db_index=False
    )
    row = models.PositiveSmallIntegerField()
    col = models.PositiveSmallIntegerField()
    placed_at = models.DateTimeField()
    placed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
    )
    removal_reason = models.CharField(max_length=20, choices=RemovalReason.choices, blank=True)

    objects = LabScopedQuerySet["VialPlacement"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["vial"], condition=Q(removed_at__isnull=True), name=ONE_OPEN_PLACEMENT
            ),
            models.UniqueConstraint(
                fields=["box", "row", "col"],
                condition=Q(removed_at__isnull=True),
                name=POSITION_TAKEN,
            ),
            # The upper bound is the box's size: the service checks it under the box's lock
            # and the placement trigger on insert (migration 0005).
            models.CheckConstraint(
                condition=Q(row__gte=1, col__gte=1), name="lineage_placement_position_positive"
            ),
            models.CheckConstraint(
                condition=Q(
                    removed_at__isnull=True,
                    removed_by__isnull=True,
                    removal_reason="",
                )
                | Q(
                    removed_at__isnull=False,
                    removed_by__isnull=False,
                    removal_reason__in=RemovalReason.values,
                ),
                name="lineage_placement_removal_complete",
            ),
            models.CheckConstraint(
                condition=Q(removed_at__isnull=True) | Q(removed_at__gte=F("placed_at")),
                name="lineage_placement_removed_after_placed",
            ),
        ]
        indexes = [
            models.Index(fields=["box", "row", "col"], name="lineage_placement_box_pos_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.vial_id} in {self.box_id} at {self.row},{self.col}"


# Checks of a batch (#17, ADR 0008, D16): identity, purity and viability, each an append-only
# row. OECD BRC guidelines, General 10.3, and WFCC guidelines 8.2 to 8.5: identity is confirmed
# after receipt, before and after preservation, at intervals and at dispatch, not viability alone.


class CheckKind(models.TextChoices):
    IDENTITY = "identity", "Identity"
    PURITY = "purity", "Purity"
    VIABILITY = "viability", "Viability"


class CheckStage(models.TextChoices):
    """When in the batch's life the check was made. Receipt is the deposit's check (#12)."""

    AFTER_PRESERVATION = "after_preservation", "After preservation"
    PERIODIC = "periodic", "Periodic"
    BEFORE_DISPATCH = "before_dispatch", "Before dispatch"


class CheckResult(models.TextChoices):
    """Reduced: the culture grows and is pure, but less than expected (fewer colonies, a slower
    start). It counts as passed for a release, and the check says what was seen (a note)."""

    PASS = "pass", "Passed"
    REDUCED = "reduced", "Reduced"
    FAIL = "fail", "Failed"


PASSING: frozenset[CheckResult] = frozenset({CheckResult.PASS, CheckResult.REDUCED})


class CheckMethod(models.TextChoices):
    """A short list per kind (METHODS_BY_KIND), and `other` with the method described."""

    MORPHOLOGY = "morphology", "Colony and cell morphology"
    BIOCHEMICAL = "biochemical", "Biochemical profile"
    MALDI_TOF = "maldi_tof", "MALDI-TOF mass spectrometry"
    SEQUENCING = "sequencing", "Gene sequencing"
    STREAK_PLATE = "streak_plate", "Streak plate"
    MICROSCOPY = "microscopy", "Microscopy"
    GROWTH = "growth", "Growth after revival"
    PLATE_COUNT = "plate_count", "Plate count"
    LIVE_DEAD_STAIN = "live_dead_stain", "Live and dead staining"
    OTHER = "other", "Other"


M = CheckMethod
METHODS_BY_KIND: dict[CheckKind, tuple[CheckMethod, ...]] = {
    CheckKind.IDENTITY: (M.MORPHOLOGY, M.BIOCHEMICAL, M.MALDI_TOF, M.SEQUENCING, M.OTHER),
    CheckKind.PURITY: (M.STREAK_PLATE, M.MICROSCOPY, M.OTHER),
    CheckKind.VIABILITY: (M.GROWTH, M.PLATE_COUNT, M.LIVE_DEAD_STAIN, M.OTHER),
}


class CheckUnit(models.TextChoices):
    CFU_PER_ML = "cfu_per_ml", "CFU/mL"
    PERCENT = "percent", "%"


class CheckStatus(models.TextChoices):
    """A check is never changed or deleted. A wrong one is entered in error with a reason, and
    a correction is a new row that supersedes it."""

    VALID = "valid", "Valid"
    ENTERED_IN_ERROR = "entered_in_error", "Entered in error"


# The largest value: 10^12 CFU/mL is beyond any culture.
CHECK_VALUE_DIGITS, CHECK_VALUE_PLACES = 16, 4
MAX_PERCENT = 100


class BatchCheck(PublicModel):
    """One check of one batch. Rows are only added; the one change a row takes is being entered
    in error (the guard trigger of migration 0006)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    # No index of its own: lineage_batchcheck_latest_idx leads with it.
    batch = models.ForeignKey(
        Batch, on_delete=models.PROTECT, related_name="checks", db_index=False
    )
    kind = models.CharField(max_length=20, choices=CheckKind.choices)
    stage = models.CharField(max_length=20, choices=CheckStage.choices)
    checked_on = models.DateField()  # a Czech day, not before preservation, not in the future
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    method = models.CharField(max_length=20, choices=CheckMethod.choices)
    # The method in words: required for `other`, else optional ("16S rRNA gene, Sanger").
    method_detail = models.CharField(max_length=200, blank=True)
    result = models.CharField(max_length=20, choices=CheckResult.choices)
    value = models.DecimalField(
        max_digits=CHECK_VALUE_DIGITS, decimal_places=CHECK_VALUE_PLACES, null=True, blank=True
    )
    unit = models.CharField(max_length=20, choices=CheckUnit.choices, blank=True)
    # The vial thawed or opened for the check: consumed by it. One vial may serve the checks of
    # several kinds (one plate shows growth and purity).
    vial = models.ForeignKey(
        Vial, on_delete=models.PROTECT, related_name="checks", null=True, blank=True
    )
    # What was seen, in a sentence: required for a reduced result. Names no person.
    note = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=CheckStatus.choices, default=CheckStatus.VALID)
    # The row this one corrects: that row is entered in error in the same transaction.
    supersedes = models.OneToOneField(
        "self", on_delete=models.PROTECT, related_name="superseded_by", null=True, blank=True
    )
    # Why the row was entered in error, set with that status. Names no person.
    reason = models.TextField(blank=True)

    objects = LabScopedQuerySet["BatchCheck"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.CheckConstraint(
                condition=Q(kind__in=CheckKind.values), name="lineage_batchcheck_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(stage__in=CheckStage.values), name="lineage_batchcheck_stage_valid"
            ),
            models.CheckConstraint(
                condition=Q(result__in=CheckResult.values),
                name="lineage_batchcheck_result_valid",
            ),
            models.CheckConstraint(
                condition=Q(kind=CheckKind.IDENTITY, method__in=METHODS_BY_KIND[CheckKind.IDENTITY])
                | Q(kind=CheckKind.PURITY, method__in=METHODS_BY_KIND[CheckKind.PURITY])
                | Q(kind=CheckKind.VIABILITY, method__in=METHODS_BY_KIND[CheckKind.VIABILITY]),
                name="lineage_batchcheck_method_of_kind",
            ),
            models.CheckConstraint(
                condition=Q(method_detail="") | Q(method_detail__regex=TRIMMED),
                name="lineage_batchcheck_method_detail_trimmed",
            ),
            models.CheckConstraint(
                condition=~Q(method=CheckMethod.OTHER) | ~Q(method_detail=""),
                name="lineage_batchcheck_other_described",
            ),
            models.CheckConstraint(
                condition=Q(value__isnull=True, unit="")
                | Q(value__isnull=False, value__gte=0, unit__in=CheckUnit.values),
                name="lineage_batchcheck_value_with_unit",
            ),
            # A missing value is lineage_batchcheck_value_with_unit's to refuse.
            models.CheckConstraint(
                condition=~Q(unit=CheckUnit.PERCENT)
                | Q(value__isnull=True)
                | Q(value__isnull=False, value__lte=MAX_PERCENT),
                name="lineage_batchcheck_percent_range",
            ),
            models.CheckConstraint(
                condition=~Q(result=CheckResult.REDUCED) | Q(note__regex=r"\S"),
                name="lineage_batchcheck_reduced_has_note",
            ),
            # Also the only statuses there are: valid, or entered in error with a reason.
            models.CheckConstraint(
                condition=Q(status=CheckStatus.VALID, reason="")
                | Q(status=CheckStatus.ENTERED_IN_ERROR, reason__regex=r"\S"),
                name="lineage_batchcheck_reason_iff_in_error",
            ),
        ]
        indexes = [
            # The latest valid check of each kind of a batch (selectors.latest_checks).
            models.Index(
                fields=["batch", "kind", "-checked_on", "-id"], name="lineage_batchcheck_latest_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} check of {self.batch_id}"


# Act 281/2002 Sb., § 5(5): whoever finds a loss of a highly risky (VRAT) or risky (RAT) agent
# reports it to the Police of the Czech Republic without undue delay (#159). These are the
# restriction kinds of those two lists (decree 474/2002 Sb., Annexes 1 and 2).
LOSS_REPORTED_KINDS: tuple[RestrictionKind, ...] = (RestrictionKind.CZ_VRAT, RestrictionKind.CZ_RAT)
LOSS_REPORT_ONE_PER_LOSS = "lineage_viallossreport_one_per_loss"


class VialLossReport(PublicModel):
    """That the loss of a vial of a VRAT or RAT strain was reported to the police (#159, act
    281/2002 Sb., § 5(5)): the Czech day of the report and the police reference. One per loss: a
    loss is the vial's going to lost, named by the moment it went (the vial's status_changed_at
    then), so a vial found and lost again owes a new report. Added once, never changed or
    deleted (the trigger, migration 0012). The reason is the event's."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    # No index of its own: the unique (vial, lost_at) leads with it.
    vial = models.ForeignKey(
        Vial, on_delete=models.PROTECT, related_name="loss_reports", db_index=False
    )
    lost_at = models.DateTimeField()
    reported_on = models.DateField()
    # The reference the police gave the report (a case number). Names no person.
    reference = models.CharField(max_length=100)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recorded_at = models.DateTimeField()

    objects = LabScopedQuerySet["VialLossReport"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(fields=["vial", "lost_at"], name=LOSS_REPORT_ONE_PER_LOSS),
            models.CheckConstraint(
                condition=Q(reference__regex=TRIMMED),
                name="lineage_viallossreport_reference_trimmed",
            ),
        ]

    def __str__(self) -> str:
        return f"loss report of {self.vial_id}"


# #184: every loss of a VRAT vial is an escape SÚJB is told of (act 281/2002 Sb., § 13 l)), and of a
# quarantine pest vial one ÚKZÚZ is told of (Regulation (EU) 2019/829, Art. 8(b)): Mirek's
# decision of 2026-12-06. A strain that is both owes both. #397: a RAT vial the same, to SÚJB
# (§ 17c(1) c)), as #184 decided for VRAT.
ESCAPE_NOTIFIED_KINDS: dict[str, str] = {
    RestrictionKind.CZ_VRAT: Issuer.SUJB,
    RestrictionKind.CZ_RAT: Issuer.SUJB,
    RestrictionKind.QUARANTINE_PEST: Issuer.UKZUZ,
}
ESCAPE_NOTICE_ONE_PER_LOSS = "lineage_vialescapenotice_one_per_loss"


class VialEscapeNotice(PublicModel):
    """That the loss of a VRAT, RAT or quarantine pest vial was notified to its authority as an
    escape (#184, #397): SÚJB without undue delay (act 281/2002 Sb., § 13 l), § 17c(1) c)),
    ÚKZÚZ immediately (Regulation (EU) 2019/829, Art. 8(b)). The Czech day and the authority's
    reference, one per loss and authority, the loss named as in VialLossReport. Added once, never
    changed or deleted (the trigger). The reason is the event's."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    # No index of its own: the unique (vial, lost_at, authority) leads with it.
    vial = models.ForeignKey(
        Vial, on_delete=models.PROTECT, related_name="escape_notices", db_index=False
    )
    lost_at = models.DateTimeField()
    authority = models.CharField(max_length=10, choices=Issuer.choices)
    notified_on = models.DateField()
    # The reference the authority gave the notice. Names no person.
    reference = models.CharField(max_length=100)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recorded_at = models.DateTimeField()

    objects = LabScopedQuerySet["VialEscapeNotice"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["vial", "lost_at", "authority"], name=ESCAPE_NOTICE_ONE_PER_LOSS
            ),
            models.CheckConstraint(
                condition=Q(reference__regex=TRIMMED),
                name="lineage_vialescapenotice_reference_trimmed",
            ),
        ]

    def __str__(self) -> str:
        return f"escape notice of {self.vial_id} to {self.authority}"


QUARANTINE_END_NOTICE_OF_AUTHORISATION = "lineage_quarantineendnotice_one_per_authorisation"
QUARANTINE_END_NOTICE_OF_STRAIN = "lineage_quarantineendnotice_one_per_strain"


class QuarantineEndWatch(models.Model):
    """The Czech day the notices of the end of the quarantine activity start to be asked (#162,
    Mirek's decision of 2026-12-09): ends and destructions before it raise nothing. One row,
    written by the migration that deployed the feature (lineage 0028); the app only reads it."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    since = models.DateField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="lineage_quarantineendwatch_one_row"),
        ]

    def __str__(self) -> str:
        return f"notices of the end asked from {self.since}"


class QuarantineEndOccasion(models.TextChoices):
    """Why the end of the quarantine activity is notified (#162): the permit's activity ends,
    or the last material of a quarantine pest strain of the lab was destroyed."""

    AUTHORISATION_ENDS = "authorisation_ends", "The permit's activity ends"
    LAST_MATERIAL = "last_material", "The last material of a quarantine pest was destroyed"


class QuarantineEndNotice(PublicModel):
    """That ÚKZÚZ was told of the end of the activity with quarantine material (#162; the ÚKZÚZ
    guide for confinement facilities, 2022: "oznámit ukončení činnosti alespoň 1 měsíc před
    plánovaným termínem ukončení"). Always on a quarantine pest permit of the lab; for the last
    material of a strain also the strain. The Czech day and ÚKZÚZ's reference, which names no
    person; who recorded it by name as it was then (#351). Added once, never changed or deleted
    (the trigger of migration 0027). The reason is the event's."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    occasion = models.CharField(max_length=20, choices=QuarantineEndOccasion.choices)
    # No index of its own: the unique constraints lead with it.
    authorisation = models.ForeignKey(
        LabAuthorisation, on_delete=models.PROTECT, related_name="end_notices", db_index=False
    )
    strain = models.ForeignKey(
        Strain, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    notified_on = models.DateField()
    # ÚKZÚZ's reference of the notice: it carries a number and names no person.
    reference = models.CharField(max_length=100)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recorded_by_name = models.CharField(max_length=300)
    recorded_at = models.DateTimeField()

    objects = LabScopedQuerySet["QuarantineEndNotice"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["authorisation"],
                condition=Q(occasion=QuarantineEndOccasion.AUTHORISATION_ENDS),
                name=QUARANTINE_END_NOTICE_OF_AUTHORISATION,
            ),
            models.UniqueConstraint(
                fields=["strain"],
                condition=Q(occasion=QuarantineEndOccasion.LAST_MATERIAL),
                name=QUARANTINE_END_NOTICE_OF_STRAIN,
            ),
            # The strain only with the last material, and always there.
            models.CheckConstraint(
                condition=Q(occasion=QuarantineEndOccasion.AUTHORISATION_ENDS, strain__isnull=True)
                | Q(occasion=QuarantineEndOccasion.LAST_MATERIAL, strain__isnull=False),
                name="lineage_quarantineendnotice_strain_of_occasion",
            ),
            models.CheckConstraint(
                condition=Q(reference__regex=TRIMMED) & Q(reference__regex=r"[0-9]"),
                name="lineage_quarantineendnotice_reference_numbered",
            ),
            models.CheckConstraint(
                condition=Q(recorded_by_name__regex=TRIMMED),
                name="lineage_quarantineendnotice_recorder_named",
            ),
        ]

    def __str__(self) -> str:
        return f"ÚKZÚZ end notice {self.reference}"


# The destruction of material (#160, ADR 0008 and ADR 0009 amendments of 2026-11-03; study s12,
# decisions of 2026-11-02). One record per strain per destruction: the strain's vials marked to
# destroy go destroyed with it, their placements closed in the same transaction. The rules by
# restriction kind are the service's (services.destructions.required_by); the trigger of
# migration 0014 holds the shape.


class DestructionStatus(models.TextChoices):
    """A record is never changed or deleted. A wrong one is entered in error with a reason
    (decree 474/2002 Sb., § 5(4): a correction keeps the original readable)."""

    VALID = "valid", "Valid"
    ENTERED_IN_ERROR = "entered_in_error", "Entered in error"


DESTRUCTION_NUMBER_UNIQUE = "lineage_destructionrecord_lab_year_number_uniq"
DESTRUCTION_VIAL_UNIQUE = "lineage_destructionvial_record_vial_uniq"


class DestructionRecord(PublicModel):
    """The destruction of vials of one strain at one time (#160). One strain per record: the
    VRAT/RAT register keeps one sheet per agent (decree 474/2002 Sb., § 5(3) c)) and its column 7
    cites one document. Numbered per lab and year ("2026/7"), the number part 2's protocol and
    register line cite.

    A strain that is not regulated is destroyed at recording (`completed_at` = `recorded_at`).
    A regulated strain's record waits for a manager other than the recorder (ADR 0009, decision
    Q2), and its vials are destroyed at the confirmation (`completed_at` = `confirmed_at`).
    Inserted once; its one change is the confirmation or being entered in error (the trigger,
    migration 0014). Free text names no person: who did what is a user reference only (ADR
    0005, decision Q10)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    strain = models.ForeignKey(Strain, on_delete=models.PROTECT, related_name="destructions")
    # The Czech year of recording and the running number in it, per lab.
    year = models.PositiveSmallIntegerField()
    number = models.PositiveIntegerField()
    # The Czech day of the destruction (decree 209/2004 Sb., § 8(8) h) "datum likvidace").
    destroyed_on = models.DateField()
    # How, a code on every record (decision Q5), and in words for `other` (method_detail).
    method = models.CharField(max_length=20, choices=DestructionMethod.choices)
    method_detail = models.CharField(max_length=200, blank=True)
    # How the inactivation was verified (an indicator and its result, a cycle printout).
    # Required for every regulated strain (decision Q4). Names no person.
    verification = models.CharField(max_length=500, blank=True)
    # The outside firm that took the material, when the lab did not finish it itself: its name
    # and company number, with the number of the handover document (decision Q9). A sole
    # trader's name names a person, so the row audit stores a marker and events leave it out.
    contractor = models.CharField(max_length=200, blank=True)
    handover_document = models.CharField(max_length=100, blank=True)
    # The material was inactivated in the lab before it went to the firm: required for a VRAT
    # (act 281/2002 Sb., § 13 h), decision Q9) and a RAT (§ 17a). Always true without a firm.
    inactivated_in_lab = models.BooleanField(default=True)
    # The autoclave cycle or run that destroyed this with other records, as the lab names it
    # (decision Q3). Records with the same run in a lab belong together.
    run = models.CharField(max_length=100, blank=True)
    # Why the material was destroyed. Names no person.
    reason = models.TextField()
    # A VRAT: the member present at the destruction, not the recorder (decision Q2).
    witness = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    # A quarantine pest: the lab's permit whose declared method this record used (decision Q6).
    authorisation = models.ForeignKey(
        LabAuthorisation, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recorded_at = models.DateTimeField()
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    # When its vials went destroyed: null while a regulated record waits for its confirmation.
    completed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=20, choices=DestructionStatus.choices, default=DestructionStatus.VALID
    )
    error_reason = models.TextField(blank=True)
    entered_in_error_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    entered_in_error_at = models.DateTimeField(null=True, blank=True)
    # The first and last name of each person, kept as they were (#351): an erasure clears the
    # user's names, never these.
    recorded_by_name = models.CharField(max_length=301, blank=True, db_default="")
    witness_name = models.CharField(max_length=301, blank=True, db_default="")
    confirmed_by_name = models.CharField(max_length=301, blank=True, db_default="")
    entered_in_error_by_name = models.CharField(max_length=301, blank=True, db_default="")

    objects = LabScopedQuerySet["DestructionRecord"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["lab", "year", "number"], name=DESTRUCTION_NUMBER_UNIQUE
            ),
            models.CheckConstraint(
                condition=Q(number__gte=1), name="lineage_destructionrecord_number_positive"
            ),
            models.CheckConstraint(
                condition=Q(method__in=DestructionMethod.values),
                name="lineage_destructionrecord_method_valid",
            ),
            models.CheckConstraint(
                condition=Q(method_detail="") | Q(method_detail__regex=TRIMMED),
                name="lineage_destructionrecord_method_detail_trimmed",
            ),
            models.CheckConstraint(
                condition=~Q(method=DestructionMethod.OTHER) | ~Q(method_detail=""),
                name="lineage_destructionrecord_other_described",
            ),
            models.CheckConstraint(
                condition=Q(verification="") | Q(verification__regex=TRIMMED),
                name="lineage_destructionrecord_verification_trimmed",
            ),
            models.CheckConstraint(
                condition=Q(run="") | Q(run__regex=TRIMMED),
                name="lineage_destructionrecord_run_trimmed",
            ),
            # A firm with its handover document, or neither; without a firm the lab finished it.
            models.CheckConstraint(
                condition=Q(contractor="", handover_document="", inactivated_in_lab=True)
                | Q(contractor__regex=TRIMMED, handover_document__regex=TRIMMED),
                name="lineage_destructionrecord_contractor_with_document",
            ),
            models.CheckConstraint(
                condition=Q(reason__regex=r"\S"), name="lineage_destructionrecord_reason_given"
            ),
            # Decision Q2: the second person and the witness are not the recorder.
            models.CheckConstraint(
                condition=Q(witness__isnull=True) | ~Q(witness=F("recorded_by")),
                name="lineage_destructionrecord_witness_not_recorder",
            ),
            models.CheckConstraint(
                condition=Q(confirmed_by__isnull=True) | ~Q(confirmed_by=F("recorded_by")),
                name="lineage_destructionrecord_confirmer_not_recorder",
            ),
            models.CheckConstraint(
                condition=Q(confirmed_at__isnull=True, confirmed_by__isnull=True)
                | Q(
                    confirmed_at__isnull=False,
                    confirmed_by__isnull=False,
                    completed_at=F("confirmed_at"),
                ),
                name="lineage_destructionrecord_confirmation_complete",
            ),
            # Done at recording, at the confirmation, or not yet.
            models.CheckConstraint(
                condition=Q(completed_at__isnull=True)
                | Q(completed_at=F("recorded_at"))
                | Q(completed_at=F("confirmed_at")),
                name="lineage_destructionrecord_completed_when",
            ),
            models.CheckConstraint(
                condition=Q(
                    status=DestructionStatus.VALID,
                    error_reason="",
                    entered_in_error_by__isnull=True,
                    entered_in_error_at__isnull=True,
                )
                | Q(
                    status=DestructionStatus.ENTERED_IN_ERROR,
                    error_reason__regex=r"\S",
                    entered_in_error_by__isnull=False,
                    entered_in_error_at__isnull=False,
                ),
                name="lineage_destructionrecord_error_complete",
            ),
        ]

    def __str__(self) -> str:
        return f"destruction {self.year}/{self.number}"

    @property
    def label(self) -> str:
        return f"{self.year}/{self.number}"


class DestructionVial(models.Model):
    """One vial of a destruction record: to destroy when it is added, destroyed when the record
    completes. Added with the record in its transaction, never changed (the trigger). A vial is
    in one valid record at most: a record entered in error before its confirmation lets its
    vials take a new one."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    # No index of its own: the unique (record, vial) leads with it.
    record = models.ForeignKey(
        DestructionRecord, on_delete=models.PROTECT, related_name="vials", db_index=False
    )
    vial = models.ForeignKey(Vial, on_delete=models.PROTECT, related_name="destructions")

    objects = LabScopedQuerySet["DestructionVial"].as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["record", "vial"], name=DESTRUCTION_VIAL_UNIQUE),
        ]

    def __str__(self) -> str:
        return f"{self.vial_id} in {self.record_id}"


# --- The VRAT and RAT register (#171) --------------------------------------------------------

# The books a workplace keeps: one for VRAT and one for RAT on one workplace (SÚJB, "Vedení
# evidence": "budou na pracovišti vedeny dvě evidenční knihy, jedna pro vysoce riziková agens a
# druhá pro riziková agens"; decree 474/2002 Sb., § 4 odst. 2).
REGISTER_BOOKS: tuple[str, ...] = (RestrictionKind.CZ_VRAT, RestrictionKind.CZ_RAT)
REGISTER_BOOK_OPEN_UNIQUE = "lineage_registerbook_one_open"
REGISTER_BOOK_NUMBER_UNIQUE = "lineage_registerbook_number_uniq"
REGISTER_BOOK_KEEPER_UNIQUE = "lineage_registerbookkeeper_once"
# Decree 474/2002 Sb., § 6a: "Uzavřenou evidenční knihu ... uchovávat po dobu 10 let od data jejího
# uzavření."
REGISTER_BOOK_KEEP_YEARS = 10


class RegisterBook(PublicModel):
    """A register book (#355): one of a workplace and a group, VRAT or RAT (SÚJB, "Vedení
    evidence": two books on a workplace that handles both; decree 474/2002 Sb., § 4 odst. 2), its
    sheets the agents it registers.

    Its opening page (§ 5 odst. 3 a)): the holder (name, seat, IČO), the day records start, the
    statutory body (name, permanent address) and the designated persons (RegisterBookKeeper, each
    with name, permanent address and a signature). The persons' names and addresses are stored on
    the book as they were and outlast an erasure (Mirek's decision of 2026-12-06, GDPR Art.
    6(1)(c), 17(3)(b)). A designated person closes the book (§ 5 odst. 3 a) 3, the day of the
    last record; § 5 odst. 5, no further record); it is kept ten years from the close (§ 6a), and
    when the permit ends the whole register is handed to SÚJB (act 281/2002 Sb., § 16 odst. 3):
    the day and reference of the handover. Never deleted (a trigger).
    """

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    workplace = models.ForeignKey(Workplace, on_delete=models.PROTECT, related_name="+")
    book = models.CharField(max_length=20, choices=RestrictionKind.choices)
    # The books of one workplace and group, numbered from 1: a new one opens after a close.
    number = models.PositiveIntegerField()
    # The opening page (§ 5 odst. 3 a) 1, 2, 4).
    holder_name = models.CharField(max_length=200, blank=True, db_default="")
    holder_seat = models.CharField(max_length=300, blank=True, db_default="")
    holder_ico = models.CharField(max_length=8, blank=True, db_default="")
    records_from = models.DateField(null=True, blank=True)
    statutory_name = models.CharField(max_length=301, blank=True, db_default="")
    statutory_address = models.CharField(max_length=300, blank=True, db_default="")
    # The statutory representative who signed the opening page with a fresh second factor
    # (Mirek's decision of 2026-12-07): their name and address above, kept through an erasure.
    statutory_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    statutory_signed_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    recorded_by_name = models.CharField(max_length=301, blank=True, db_default="")
    # The close (§ 5 odst. 3 a) 3, odst. 5; § 6a).
    closed_on = models.DateField(null=True, blank=True)
    close_reason = models.TextField(blank=True, db_default="")
    last_record_on = models.DateField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    closed_by_name = models.CharField(max_length=301, blank=True, db_default="")
    keep_until = models.DateField(null=True, blank=True)
    # The handover to SÚJB when the permit ends (act 281/2002 Sb., § 16 odst. 3).
    handed_over_on = models.DateField(null=True, blank=True)
    handover_reference = models.CharField(max_length=100, blank=True, db_default="")
    handed_over_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    handed_over_by_name = models.CharField(max_length=301, blank=True, db_default="")

    objects = LabScopedQuerySet["RegisterBook"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["lab", "workplace", "book"],
                condition=Q(closed_on__isnull=True),
                name=REGISTER_BOOK_OPEN_UNIQUE,
            ),
            models.UniqueConstraint(
                fields=["lab", "workplace", "book", "number"], name=REGISTER_BOOK_NUMBER_UNIQUE
            ),
            models.CheckConstraint(
                condition=Q(book__in=REGISTER_BOOKS), name="lineage_registerbook_book_valid"
            ),
            models.CheckConstraint(
                condition=Q(number__gte=1), name="lineage_registerbook_number_positive"
            ),
            # A close is whole: its day, reason, last record day, who and keep-until together.
            models.CheckConstraint(
                condition=Q(closed_on__isnull=True, closed_by__isnull=True, keep_until__isnull=True)
                | Q(closed_on__isnull=False, closed_by__isnull=False, keep_until__isnull=False),
                name="lineage_registerbook_close_complete",
            ),
            # A statutory signature is whole: who, when, name and address together.
            models.CheckConstraint(
                condition=Q(statutory_by__isnull=True, statutory_signed_at__isnull=True)
                | Q(statutory_by__isnull=False, statutory_signed_at__isnull=False)
                & ~Q(statutory_name="")
                & ~Q(statutory_address=""),
                name="lineage_registerbook_statutory_complete",
            ),
            # A handover follows a close and names its reference.
            models.CheckConstraint(
                condition=Q(handed_over_on__isnull=True, handed_over_by__isnull=True)
                | Q(
                    handed_over_on__isnull=False,
                    handed_over_by__isnull=False,
                    closed_on__isnull=False,
                ),
                name="lineage_registerbook_handover_after_close",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.book} book {self.number} of workplace {self.workplace_id}"

    @property
    def opening_complete(self) -> bool:
        """The holder and the day records start are recorded and the statutory representative
        signed; the designated persons who signed are counted by the caller."""
        return bool(
            self.holder_name
            and self.holder_seat
            and self.holder_ico
            and self.records_from
            and self.statutory_signed_at
        )


STATUTORY_OPEN_UNIQUE = "lineage_statutoryrepresentative_open"


class StatutoryRepresentative(PublicModel):
    """A user of the app who represents the lab's statutory body for its register books (#355,
    Mirek's decision of 2026-12-07; decree 474/2002 Sb., § 5 odst. 3 a) 4: "podpis statutárního
    orgánu nebo jeho zástupce"). Recorded by an administrator with a reason, ended once, never
    deleted (a trigger), like a register keeper. A lab, not an institution: the app knows no
    institution, and each lab's books are its own."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    designated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    reason = models.TextField()
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    end_reason = models.TextField(blank=True)

    objects = LabScopedQuerySet["StatutoryRepresentative"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["lab", "user"],
                condition=Q(ended_at__isnull=True),
                name=STATUTORY_OPEN_UNIQUE,
            ),
            models.CheckConstraint(
                condition=Q(reason__regex=r"\S"), name="lineage_statutoryrepresentative_reason"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} for lab {self.lab_id}"


class RegisterBookKeeper(PublicModel):
    """A designated person on a book's opening page (decree 474/2002 Sb., § 4 odst. 1, § 5
    odst. 3 a) 5): a register keeper of the lab who signed it with a fresh second factor, with
    the first and last name and the permanent address as they were then. Never changed or
    deleted (a trigger)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    # No index of its own: the unique (book, user) leads with it.
    register_book = models.ForeignKey(
        RegisterBook, on_delete=models.PROTECT, related_name="keepers", db_index=False
    )
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=301)
    address = models.CharField(max_length=300)
    signed_at = models.DateTimeField()

    objects = LabScopedQuerySet["RegisterBookKeeper"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["register_book", "user"], name=REGISTER_BOOK_KEEPER_UNIQUE
            ),
            models.CheckConstraint(
                condition=~Q(name="") & ~Q(address=""),
                name="lineage_registerbookkeeper_named",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} on book {self.register_book_id}"


REGISTER_SHEET_UNIQUE = "lineage_registersheet_one_per_agent"
REGISTER_SHEET_ORDINAL_UNIQUE = "lineage_registersheet_ordinal_uniq"
REGISTER_LINE_NUMBER_UNIQUE = "lineage_registerline_number_uniq"


class RegisterSheet(PublicModel):
    """One sheet of the register: one agent of one book of one workplace (decree 474/2002 Sb.,
    § 5 odst. 3 c): "alespoň jeden samostatný evidenční list pro každé jednotlivé biologické
    agens nebo toxin"), with its unit and its ordinal on the book's first page ("Seznam
    evidovaných ... agens": pořadové číslo). Opened by the first line, never changed or deleted
    (a trigger).

    `agent_key` names the agent across readings of its list ("<list>:<code>"), or the
    restriction's reference for a restriction recorded before #169 without a list entry.
    A sheet is always of a workplace (Mirek's decision of 2026-12-01): a VRAT or RAT vial with
    no workplace is refused (services.register).
    """

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    workplace = models.ForeignKey(Workplace, on_delete=models.PROTECT, related_name="+")
    book = models.CharField(max_length=20, choices=RestrictionKind.choices)
    # The book the sheet is in (#355), of the same workplace and group; its ordinal counts within
    # it ("Seznam evidovaných ... agens": pořadové číslo).
    register_book = models.ForeignKey(
        RegisterBook, on_delete=models.PROTECT, related_name="sheets", db_index=False
    )
    list_entry = models.ForeignKey(
        "biosafety.RegulatoryListEntry",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        db_index=False,
    )
    agent_key = models.CharField(max_length=140)
    # The agent's name as its list writes it, printed in the sheet's head.
    agent_name = models.TextField()
    # The unit of the permit that covers the agent (#170), pieces of vials for RAT.
    unit = models.CharField(max_length=20, choices=QuantityUnit.choices)
    ordinal = models.PositiveIntegerField()
    # Closed when the permit's unit for the agent changed (Mirek's decision of 2026-12-01): the
    # next movement opens a new sheet in the new unit; this one stays readable and takes no new
    # line but a correction past an unsigned issue (#526). Set once (the trigger).
    closed_at = models.DateTimeField(null=True, blank=True)

    objects = LabScopedQuerySet["RegisterSheet"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["register_book", "agent_key"],
                condition=Q(closed_at__isnull=True),
                name=REGISTER_SHEET_UNIQUE,
            ),
            models.UniqueConstraint(
                fields=["register_book", "ordinal"], name=REGISTER_SHEET_ORDINAL_UNIQUE
            ),
            models.CheckConstraint(
                condition=Q(book__in=REGISTER_BOOKS), name="lineage_registersheet_book_valid"
            ),
            models.CheckConstraint(
                condition=Q(unit__in=QuantityUnit.values), name="lineage_registersheet_unit_valid"
            ),
            models.CheckConstraint(
                condition=Q(ordinal__gte=1), name="lineage_registersheet_ordinal_positive"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.book} sheet {self.ordinal}: {self.agent_key}"


class RegisterLineKind(models.TextChoices):
    OPENING = "opening", "Opening stock"
    RECEIPT = "receipt", "Receipt"
    ISSUE = "issue", "Issue"
    CORRECTION = "correction", "Correction"


class RegisterLine(PublicModel):
    """One record of a register sheet (decree 474/2002 Sb., Annex 3: číslo záznamu, datum
    zápisu, příjem, výdej, zásoba, dodavatel - příjemce, druh a číslo dokladu, podpis určené
    osoby, poznámka). Numbered continuously per sheet (§ 5 odst. 2 c)), never changed or deleted
    (§ 5 odst. 2 a), a trigger): a mistake is corrected by a new line that names it (§ 5
    odst. 4). The one later write is the signature of a register keeper, once, and with it the
    quantity of a unit the app does not measure.

    Written by the movement (`written_by` is who moved the vials). Quantities are exact and in
    the sheet's unit; in a counted unit they are the vials, one vial one piece. In a measured
    unit (mg, ml, CFU) received, issued and stock stay empty until the keeper signs and enters
    the quantity (decision of 2026-11-30).
    """

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    # No index of its own: the unique (sheet, number) leads with it.
    sheet = models.ForeignKey(
        RegisterSheet, on_delete=models.PROTECT, related_name="lines", db_index=False
    )
    number = models.PositiveIntegerField()
    kind = models.CharField(max_length=20, choices=RegisterLineKind.choices)
    # The Czech day of the movement (permit_today()).
    entered_on = models.DateField()
    received = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    issued = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    stock = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    # The vials the movement moved; the opening's vials held.
    vials = models.PositiveIntegerField()
    # Supplier or recipient: name, seat, company number (IČO).
    counterparty = models.TextField(blank=True)
    # The kind and number of the document: a delivery note, a destruction record.
    document = models.TextField(blank=True)
    note = models.TextField(blank=True)
    corrects = models.ForeignKey(
        "self", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    written_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    signed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    signed_at = models.DateTimeField(null=True, blank=True)
    # The first and last name of who wrote and who signed, kept as they were (#351, decree
    # 474/2002 Sb. § 5(3) a) 5, § 5(4)): an erasure clears the user's names, never these.
    written_by_name = models.CharField(max_length=301, blank=True, db_default="")
    signed_by_name = models.CharField(max_length=301, blank=True, db_default="")

    objects = LabScopedQuerySet["RegisterLine"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(fields=["sheet", "number"], name=REGISTER_LINE_NUMBER_UNIQUE),
            models.CheckConstraint(
                condition=Q(number__gte=1), name="lineage_registerline_number_positive"
            ),
            models.CheckConstraint(
                condition=Q(kind__in=RegisterLineKind.values),
                name="lineage_registerline_kind_valid",
            ),
            # The opening is line 1 and moves nothing; a receipt only receives, an issue only
            # issues; a correction names the line it corrects, and only a correction does.
            models.CheckConstraint(
                condition=(
                    Q(
                        kind=RegisterLineKind.OPENING,
                        number=1,
                        received__isnull=True,
                        issued__isnull=True,
                    )
                    | Q(kind=RegisterLineKind.RECEIPT, issued__isnull=True)
                    | Q(kind=RegisterLineKind.ISSUE, received__isnull=True)
                    | Q(kind=RegisterLineKind.CORRECTION)
                ),
                name="lineage_registerline_columns_of_kind",
            ),
            models.CheckConstraint(
                condition=Q(kind=RegisterLineKind.CORRECTION, corrects__isnull=False)
                | (~Q(kind=RegisterLineKind.CORRECTION) & Q(corrects__isnull=True)),
                name="lineage_registerline_correction_names_line",
            ),
            models.CheckConstraint(
                condition=Q(signed_by__isnull=True, signed_at__isnull=True)
                | Q(signed_by__isnull=False, signed_at__isnull=False),
                name="lineage_registerline_signature_complete",
            ),
            models.CheckConstraint(
                condition=(Q(received__isnull=True) | Q(received__gte=0))
                & (Q(issued__isnull=True) | Q(issued__gte=0))
                & (Q(stock__isnull=True) | Q(stock__gte=0)),
                name="lineage_registerline_quantities_not_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"register line {self.number} of {self.sheet_id}"


# The GMO operating diary (#183): decree 209/2004 Sb., § 8 odst. 3, act 78/2004 Sb., § 19 b).
GMO_DIARY_ENTRY_NUMBER_UNIQUE = "lineage_gmodiaryentry_number_uniq"
# The documentation of contained use is kept at least 5 years after the use ends (act 78/2004
# Sb., § 19 b)).
GMO_DIARY_KEEP_YEARS = 5


class GmoDiary(PublicModel):
    """The operating diary of one GMO authorisation (#182), so of one workplace (decree 209/2004
    Sb., § 8 odst. 3: "Provozní deník, který se vede v průběhu nakládání s geneticky
    modifikovanými organismy"; one per authorisation, Mirek's decision of 2026-12-05). Opened by
    its first entry or by staff; its description of the handling (§ 8 odst. 3 a)) is set once;
    it closes once with the final report the expert adviser assessed positively (§ 8 odst. 8),
    and the app keeps it to `keep_until`. Never deleted (a trigger)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    authorisation = models.OneToOneField(
        "biosafety.GmoAuthorisation", on_delete=models.PROTECT, related_name="diary"
    )
    description = models.TextField(blank=True, db_default="")
    described_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    # Names as they were when written, kept on the record: erasing a person (user_erase) clears
    # the user's names, the diary keeps them five years (Mirek's decision of 2026-12-05; GDPR
    # Art. 6(1)(c), 17(3)(b)).
    described_by_name = models.CharField(max_length=301, blank=True, db_default="")
    closed_on = models.DateField(null=True, blank=True)
    final_report = models.CharField(max_length=100, blank=True, db_default="")
    assessment = models.TextField(blank=True, db_default="")
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    closed_by_name = models.CharField(max_length=301, blank=True, db_default="")
    keep_until = models.DateField(null=True, blank=True)

    objects = LabScopedQuerySet["GmoDiary"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.CheckConstraint(
                condition=Q(
                    closed_on__isnull=True,
                    final_report="",
                    assessment="",
                    closed_by__isnull=True,
                    keep_until__isnull=True,
                )
                | (
                    Q(closed_on__isnull=False, closed_by__isnull=False, keep_until__isnull=False)
                    & ~Q(final_report="")
                    & ~Q(assessment="")
                ),
                name="lineage_gmodiary_close_complete",
            ),
            models.CheckConstraint(
                condition=Q(description="", described_by__isnull=True)
                | (~Q(description="") & Q(described_by__isnull=False)),
                name="lineage_gmodiary_description_complete",
            ),
        ]

    def __str__(self) -> str:
        return f"GMO diary of {self.authorisation_id}"


class GmoDiaryEntryKind(models.TextChoices):
    """What an entry records (decree 209/2004 Sb., § 8 odst. 3 b) to e))."""

    MOVEMENT = "movement", "Movement of material"
    INSPECTION = "inspection", "Inspection or check"
    INCIDENT = "incident", "Incident or accident"
    DEVIATION = "deviation", "Deviation from the description"
    DATA = "data", "Primary data or note"
    CORRECTION = "correction", "Correction"


MANUAL_DIARY_KINDS: tuple[str, ...] = (
    GmoDiaryEntryKind.INSPECTION,
    GmoDiaryEntryKind.INCIDENT,
    GmoDiaryEntryKind.DEVIATION,
    GmoDiaryEntryKind.DATA,
)


class GmoDiaryEntry(PublicModel):
    """One entry of a GMO diary, numbered per diary, never changed or deleted (a trigger): a
    mistake is corrected by a new entry that names it, the original readable, with the reason and
    who decided (decree 209/2004 Sb., § 8 odst. 6). A movement of a GMO strain's vials writes its
    entry itself; people write the others. The one later write is the signature of a register
    keeper of the lab, once (Mirek's decision of 2026-12-05: signed like the SÚJB register)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    # No index of its own: the unique (diary, number) leads with it.
    diary = models.ForeignKey(
        GmoDiary, on_delete=models.PROTECT, related_name="entries", db_index=False
    )
    number = models.PositiveIntegerField()
    kind = models.CharField(max_length=20, choices=GmoDiaryEntryKind.choices)
    # The Czech day of the entry (§ 8 odst. 3 f)).
    entered_on = models.DateField()
    text = models.TextField()
    # An inspection's result (§ 8 odst. 3 d)).
    result = models.TextField(blank=True, db_default="")
    # A deviation's or a correction's reason (§ 8 odst. 5, 6).
    reason = models.TextField(blank=True, db_default="")
    # The day a deviation was decided or happened (§ 8 odst. 5).
    occurred_on = models.DateField(null=True, blank=True)
    # A movement: the strain, its GMO, the vials and their direction.
    strain = models.ForeignKey(
        Strain, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    gmo = models.ForeignKey(
        "biosafety.LabGmo", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    vials = models.PositiveIntegerField(null=True, blank=True)
    received = models.BooleanField(null=True, blank=True)
    corrects = models.ForeignKey(
        "self", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    # Who decided the correction (§ 8 odst. 6: "jméno a podpis osoby, která o změně rozhodla").
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    written_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    signed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    signed_at = models.DateTimeField(null=True, blank=True)
    # The names of who decided, wrote and signed, as they were then, kept on the entry (§ 8 odst.
    # 3 f), 6: "jméno a podpis"; Mirek's decision of 2026-12-05): erasing a person clears the
    # user's names, never these. The user keys stay for the access checks.
    decided_by_name = models.CharField(max_length=301, blank=True, db_default="")
    written_by_name = models.CharField(max_length=301, blank=True, db_default="")
    signed_by_name = models.CharField(max_length=301, blank=True, db_default="")

    objects = LabScopedQuerySet["GmoDiaryEntry"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(fields=["diary", "number"], name=GMO_DIARY_ENTRY_NUMBER_UNIQUE),
            models.CheckConstraint(
                condition=Q(number__gte=1), name="lineage_gmodiaryentry_number_positive"
            ),
            models.CheckConstraint(
                condition=Q(kind__in=GmoDiaryEntryKind.values),
                name="lineage_gmodiaryentry_kind_valid",
            ),
            models.CheckConstraint(condition=~Q(text=""), name="lineage_gmodiaryentry_text"),
            models.CheckConstraint(
                condition=~Q(kind=GmoDiaryEntryKind.INSPECTION) | ~Q(result=""),
                name="lineage_gmodiaryentry_inspection_result",
            ),
            models.CheckConstraint(
                condition=~Q(kind=GmoDiaryEntryKind.DEVIATION)
                | (~Q(reason="") & Q(occurred_on__isnull=False)),
                name="lineage_gmodiaryentry_deviation_reason_day",
            ),
            models.CheckConstraint(
                condition=Q(
                    kind=GmoDiaryEntryKind.CORRECTION,
                    corrects__isnull=False,
                    decided_by__isnull=False,
                )
                & ~Q(reason="")
                | (~Q(kind=GmoDiaryEntryKind.CORRECTION) & Q(corrects__isnull=True)),
                name="lineage_gmodiaryentry_correction_names_entry",
            ),
            models.CheckConstraint(
                condition=~Q(kind=GmoDiaryEntryKind.MOVEMENT)
                | Q(strain__isnull=False, vials__isnull=False, received__isnull=False),
                name="lineage_gmodiaryentry_movement_material",
            ),
            models.CheckConstraint(
                condition=Q(signed_by__isnull=True, signed_at__isnull=True, signed_by_name="")
                | (Q(signed_by__isnull=False, signed_at__isnull=False) & ~Q(signed_by_name="")),
                name="lineage_gmodiaryentry_signature_complete",
            ),
        ]

    def __str__(self) -> str:
        return f"GMO diary entry {self.number} of {self.diary_id}"
