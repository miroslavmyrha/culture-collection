"""Strains of a lab: the registry entry, its identification history and its restrictions.

Identity (ADR 0008, D2): `accession_number` is the number as displayed,
unique per lab without regard to case; `accession_seq` is the number taken
from the lab's StrainCounter under the lab lock, unique per lab. Both are
written once and never change, and a number is never given to another strain:
strains are never deleted (a database trigger refuses both, migration 0003).
A strain waiting for acceptance (#12) is pending and has no number yet.

Taxonomy (D4): `name_as_received` is the depositor's name and never changes.
Every identification is a StrainIdentification row; exactly one is current,
and its taxon is cached on the strain for filters.

Biosafety (ADR 0009): a risk group 1 to 4, pathogenicity for animals and for
plants as separate fields, and any number of restrictions. A restriction ends only through a
proposal a second person confirms (#105): one person lifting it alone would take the strain out
of every rule that reads "regulated" from the active restrictions.

A risk group changes only with a stated basis, kept on the strain as `risk_group_basis` with the
time of the change (#174), and since #169 the accession states one too, so every group recorded
from then on says what it rests on. The basis may point at the entry of the official list it was
read in (`risk_group_entry`), which is then an entry of the current annex 7 of government order
361/2007 Sb. stating that very group. A lower group relaxes the rules the higher one brings, so
it takes two people as well: a RiskGroupProposal a manager other than the proposer confirms. A raise
goes one step at a time, by one person.

Deaccession (#20, ADR 0008, D8): a strain leaves the collection with a cause, a reason, who and
when, set if and only if its status is deaccessioned, which is terminal. The row stays, and so
does its number. A regulated strain leaves only through a proposal a second person confirms
(ADR 0009), like the end of a restriction.
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Upper

from cultures.biosafety.models import RestrictionKind
from cultures.core.models import PublicModel
from cultures.growth.models import GrowthConditions, growth_constraints, medium_index
from cultures.labs.models import Lab
from cultures.labs.querysets import LabScopedQuerySet
from cultures.taxonomy.models import Taxon

from .countries import COUNTRY_CODES

ACCESSION_NUMBER_UNIQUE = "strains_strain_accession_number_uniq"
ACCESSION_SEQ_UNIQUE = "strains_strain_lab_accession_seq_uniq"
ONE_CURRENT_IDENTIFICATION = "strains_identification_one_current"
ACTIVE_RESTRICTION_UNIQUE = "strains_restriction_active_uniq"
ONE_OPEN_END_PROPOSAL = "strains_endproposal_one_open"
ONE_OPEN_DEACCESSION_PROPOSAL = "strains_deaccessionproposal_one_open"
ONE_OPEN_RISK_GROUP_PROPOSAL = "strains_riskgroupproposal_one_open"

# ISO 8601 calendar dates of reduced precision: a year, a year and a month, or a full date
# (the precision Darwin Core's eventDate allows). An isolation date is often known to the
# year only, and a full date would invent the rest.
PARTIAL_DATE = r"^[0-9]{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12][0-9]|3[01]))?)?$"
# A dual-use item of the biological part of Annex I of Regulation (EU) 2021/821:
# 1C351 (pathogens and toxins), 1C353 (genetic elements, GMOs), 1C354 (plant pathogens),
# optionally down to a lettered and numbered sub-item (1C351.c, 1C351.a.1).
DUAL_USE_ENTRY = r"^1C35[134](\.[a-e](\.[0-9]{1,2})?)?$"
# The delegated act Annex I was read in, as the Official Journal cites it: (EU) 2025/2003.
EU_ACT = r"^\(EU\) [0-9]{4}/[0-9]{1,5}$"


class StrainStatus(models.TextChoices):
    """ADR 0008, D8: pending > active <> restricted > deaccessioned."""

    PENDING = "pending"
    ACTIVE = "active"
    RESTRICTED = "restricted"
    DEACCESSIONED = "deaccessioned"


class DeaccessionCause(models.TextChoices):
    """Why a strain leaves the collection (#20). The codes of the design study (s3, section 7);
    the reason says the rest in words."""

    NON_VIABLE = "non_viable", "No longer grows"
    CONTAMINATED = "contaminated", "Contaminated"
    MISIDENTIFIED = "misidentified", "Misidentified"
    DUPLICATE = "duplicate", "Duplicate of another strain"
    DEPOSITOR_REQUEST = "depositor_request", "The depositor asked for it"
    LEGAL = "legal", "Legal reason"
    LOST = "lost", "Lost"


class FinalUse(models.TextChoices):
    """What becomes of a quarantine pest's material when it leaves the collection: the final use
    the authorisation states, in the words of Regulation (EU) 2019/829, Annex I (h)
    ("destruction, collection or storage"). Recorded for a strain with an active quarantine pest
    restriction only."""

    DESTRUCTION = "destruction", "Destruction"
    COLLECTION = "collection", "Transfer to a collection"
    STORAGE = "storage", "Storage"


# The final uses that keep the material: its vials are not marked for destruction.
KEEPS_MATERIAL: frozenset[FinalUse] = frozenset({FinalUse.COLLECTION, FinalUse.STORAGE})


class Pathogenicity(models.TextChoices):
    """For animals and for plants, which the human risk group does not rate (ADR 0009).

    Three values, as CCM's accession form asks it (IF-7805, item 6: man, animal, plant,
    unknown): unknown is what most deposits state, and "none known" is a statement about
    the literature, not a proof that the strain is harmless.
    """

    UNKNOWN = "unknown", "Unknown"
    NONE_KNOWN = "none_known", "No pathogenicity known"
    PATHOGENIC = "pathogenic", "Pathogenic"


class StrainCounter(models.Model):
    """The last sequence number given in a lab. Read and raised only under the lab lock."""

    lab = models.OneToOneField(Lab, on_delete=models.PROTECT, primary_key=True, related_name="+")
    last_seq = models.PositiveIntegerField(default=0)

    objects = LabScopedQuerySet["StrainCounter"].as_manager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(last_seq__gte=0), name="strains_counter_seq_not_negative"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.lab_id}: {self.last_seq}"


class Strain(PublicModel, GrowthConditions):
    # No index of its own: the unique (lab, accession_seq) below leads with lab.
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="strains", db_index=False)
    # "MYC 42". Null only while pending (#12). Unique per lab ignoring case (see Meta).
    accession_number = models.CharField(max_length=40, null=True, blank=True)  # noqa: DJ001 (null: no number yet)
    accession_seq = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=StrainStatus.choices)
    name_as_received = models.CharField(max_length=200)
    # The taxon of the current identification, cached for filters (strains.services keeps it).
    taxon = models.ForeignKey(Taxon, on_delete=models.PROTECT, related_name="+")
    risk_group = models.PositiveSmallIntegerField()
    # #174: what the group rests on, in the person's words (a list entry, a catalogue, a
    # publication), and when it was last changed. Both are written by every change of the group
    # and by nothing else (the strain guard). Since #169 the accession states them too, so only
    # a strain accessioned before that has neither.
    risk_group_basis = models.TextField(blank=True, default="", db_default="")
    risk_group_set_at = models.DateTimeField(null=True, blank=True)
    # #169: the entry of the official list the basis rests on, where it rests on one. It is an
    # entry of the current reading of annex 7 of government order 361/2007 Sb. stating this very
    # group, and nothing else: the service and the guard of migration 0018 both ask that. Empty
    # where the group rests on something the lists do not say, which annex 7 itself requires
    # (R-RISK-07: an agent it does not list is not thereby group 1), and for every strain
    # accessioned before this. Written with the group and with nothing else. No index: the entry
    # is read from the strain, never the strain from the entry, and no entry is ever deleted.
    risk_group_entry = models.ForeignKey(
        "biosafety.RegulatoryListEntry",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        db_index=False,
    )
    animal_pathogenicity = models.CharField(max_length=20, choices=Pathogenicity.choices)
    plant_pathogenicity = models.CharField(max_length=20, choices=Pathogenicity.choices)
    # Origin (OECD BRC guidelines, General 10.2: source or host, date of isolation, at least
    # the country). Each may be unknown.
    isolation_source = models.CharField(max_length=200, blank=True)
    country_of_origin = models.CharField(max_length=2, blank=True)  # ISO 3166-1 alpha-2
    isolation_date = models.CharField(max_length=10, blank=True)  # PARTIAL_DATE
    # #70: the number a strain had in the catalogue it was imported from, when it was not of the
    # lab's own "<code> <seq>" form; it then got a new number and this stays searchable.
    former_number = models.CharField(max_length=60, blank=True, default="", db_default="")
    # Deaccession (#20): all set, or none, with the status deaccessioned (the check below). The
    # one who deaccessioned it, or for a regulated strain the manager who confirmed the proposal
    # (StrainDeaccessionProposal). No index: users are never deleted and nothing reads by it.
    deaccessioned_at = models.DateTimeField(null=True, blank=True)
    deaccessioned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        db_index=False,
    )
    deaccession_cause = models.CharField(
        max_length=20, choices=DeaccessionCause.choices, blank=True, default="", db_default=""
    )
    # Why, in words. Names nobody.
    deaccession_reason = models.TextField(blank=True, default="", db_default="")
    # A quarantine pest only (the strain guard, migration 0009).
    final_use = models.CharField(
        max_length=20, choices=FinalUse.choices, blank=True, default="", db_default=""
    )

    objects = LabScopedQuerySet["Strain"].as_manager()

    class Meta(PublicModel.Meta):
        indexes = [medium_index("strains_growth_medium_idx")]
        constraints = [
            *PublicModel.Meta.constraints,
            # One expression first and lab second: django-migration-linter 6.0.0 misreads
            # the table of an index whose definition has a second "(".
            *growth_constraints("strains_strain"),
            models.UniqueConstraint(Upper("accession_number"), "lab", name=ACCESSION_NUMBER_UNIQUE),
            models.UniqueConstraint(fields=["lab", "accession_seq"], name=ACCESSION_SEQ_UNIQUE),
            models.CheckConstraint(
                condition=Q(accession_seq__isnull=True) | Q(accession_seq__gte=1),
                name="strains_strain_accession_seq_positive",
            ),
            models.CheckConstraint(
                condition=Q(accession_number__isnull=True)
                | Q(accession_number__regex=r"^\S(.*\S)?$"),
                name="strains_strain_accession_number_trimmed",
            ),
            # A number from the counter comes with its text; a pending strain has neither.
            models.CheckConstraint(
                condition=Q(accession_seq__isnull=True) | Q(accession_number__isnull=False),
                name="strains_strain_seq_has_number",
            ),
            models.CheckConstraint(
                condition=Q(status=StrainStatus.PENDING, accession_number__isnull=True)
                | (
                    ~Q(status=StrainStatus.PENDING)
                    & Q(status__in=StrainStatus.values)
                    & Q(accession_number__isnull=False)
                ),
                name="strains_strain_numbered_unless_pending",
            ),
            models.CheckConstraint(
                condition=Q(name_as_received__regex=r"^\S(.*\S)?$"),
                name="strains_strain_name_as_received_trimmed",
            ),
            # Groups 1 to 3 (R-RISK-02, ADR 0010 decision of 2026-12-14): the services refuse
            # group 4, and so does the table, past them too.
            models.CheckConstraint(
                condition=Q(risk_group__gte=1, risk_group__lte=3),
                name="strains_strain_risk_group_1_to_3",
            ),
            # #169: an entry only where words say what the group rests on. Which entry may be
            # named is the guard of migration 0018: a CHECK reads no other table.
            models.CheckConstraint(
                condition=Q(risk_group_entry__isnull=True)
                | Q(risk_group_basis__regex=r"\S", risk_group_entry__isnull=False),
                name="strains_strain_risk_group_entry_with_basis",
            ),
            # #174: a changed group has both its basis and its time, an untouched one neither.
            models.CheckConstraint(
                condition=Q(risk_group_basis="", risk_group_set_at__isnull=True)
                | Q(risk_group_basis__regex=r"\S", risk_group_set_at__isnull=False),
                name="strains_strain_risk_group_basis_with_time",
            ),
            models.CheckConstraint(
                condition=Q(animal_pathogenicity__in=Pathogenicity.values)
                & Q(plant_pathogenicity__in=Pathogenicity.values),
                name="strains_strain_pathogenicity_valid",
            ),
            models.CheckConstraint(
                condition=Q(country_of_origin="") | Q(country_of_origin__in=sorted(COUNTRY_CODES)),
                name="strains_strain_country_iso_3166",
            ),
            models.CheckConstraint(
                condition=Q(isolation_date="") | Q(isolation_date__regex=PARTIAL_DATE),
                name="strains_strain_isolation_date_iso_8601",
            ),
            models.CheckConstraint(
                condition=Q(isolation_source="") | Q(isolation_source__regex=r"^\S(.*\S)?$"),
                name="strains_strain_isolation_source_trimmed",
            ),
            # isnull=False spelled out: a CHECK passes when its condition is NULL.
            models.CheckConstraint(
                condition=Q(
                    status=StrainStatus.DEACCESSIONED,
                    deaccessioned_at__isnull=False,
                    deaccessioned_by__isnull=False,
                    deaccession_cause__in=DeaccessionCause.values,
                    deaccession_reason__regex=r"\S",
                )
                | (
                    ~Q(status=StrainStatus.DEACCESSIONED)
                    & Q(
                        deaccessioned_at__isnull=True,
                        deaccessioned_by__isnull=True,
                        deaccession_cause="",
                        deaccession_reason="",
                        final_use="",
                    )
                ),
                name="strains_strain_deaccession_iff_status",
            ),
            models.CheckConstraint(
                condition=Q(final_use="") | Q(final_use__in=FinalUse.values),
                name="strains_strain_final_use_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.accession_number or f"pending {self.public_id}"


class StrainIdentification(PublicModel):
    """One identification of a strain: which taxon, when, how and why. Never changed but for
    `is_current`, which moves to the newer row on a reclassification."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    strain = models.ForeignKey(Strain, on_delete=models.PROTECT, related_name="identifications")
    taxon = models.ForeignKey(Taxon, on_delete=models.PROTECT, related_name="+")
    identified_on = models.DateField()
    # How it was identified, as the lab names it ("16S rRNA gene sequence"). Free text that
    # names no person.
    method = models.CharField(max_length=200)
    reason = models.TextField()
    is_current = models.BooleanField()

    objects = LabScopedQuerySet["StrainIdentification"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["strain"], condition=Q(is_current=True), name=ONE_CURRENT_IDENTIFICATION
            ),
            models.CheckConstraint(
                condition=Q(method__regex=r"^\S(.*\S)?$"),
                name="strains_identification_method_trimmed",
            ),
            models.CheckConstraint(
                condition=Q(reason__regex=r"\S"), name="strains_identification_reason_given"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.strain_id}: {self.taxon_id} on {self.identified_on}"


class StrainRestriction(PublicModel):
    """A strain on a regulatory list (ADR 0009, Restriction kinds). Ended, never deleted.

    `list_entry` points at the entry of the official list the reference names (#169). Every
    kind but a GMO must have one, so its reference is an entry its list really holds.
    """

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    strain = models.ForeignKey(Strain, on_delete=models.PROTECT, related_name="restrictions")
    kind = models.CharField(max_length=20, choices=RestrictionKind.choices)
    # The list entry it was read in: the annex item of decree 474/2002 Sb., the Annex I entry
    # of 2021/821 (DUAL_USE_ENTRY), the Annex II entry of 2019/2072, or for a GMO the
    # notification or permit reference under act 78/2004 Sb.
    reference = models.CharField(max_length=100)
    # The entry of the official list the reference names (#169), resolved by the service when
    # the list has it. Required for a dual-use item, whose reference is an Annex I entry code
    # and nothing else: the database refuses a reference the current reading of Annex I does not
    # hold (migration 0016). Required for a VRAT, a RAT and a quarantine pest since #419 (migration
    # 0023). Empty for a GMO, which is on no list, and for a restriction recorded before that. A
    # restriction never changes but by ending, so this is written once.
    # No index: every read goes from the strain to its restrictions, the triggers join on the
    # entry's own primary key, and no list entry is ever deleted (the guards of biosafety 0005),
    # so nothing looks a restriction up by it. An index here would also lock this table while
    # it is built (django-migration-linter).
    list_entry = models.ForeignKey(
        "biosafety.RegulatoryListEntry",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        db_index=False,
    )
    # dual_use only: the delegated act whose Annex I was read, because the annex is replaced
    # every year.
    act = models.CharField(max_length=30, blank=True)
    # gmo only: the GMO of the lab's list it is (#182, Mirek's decision of 2026-12-03), picked
    # from the list; an authorisation covers the strain through it. Empty for a GMO restriction
    # recorded before #182: such a strain takes no new work until a curator records it again.
    # No index: every read goes from the strain to its restrictions.
    gmo = models.ForeignKey(
        "biosafety.LabGmo",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        db_index=False,
    )
    # gmo only: the risk category of contained use, I to IV (act 78/2004 Sb., § 15).
    gmo_category = models.PositiveSmallIntegerField(null=True, blank=True)
    # cz_rat only: a culture obtained from a diagnostic sample in a reference or diagnostic
    # laboratory, held without a notice to SÚJB for less than 30 days from the day this
    # restriction was recorded (#181; act 281/2002 Sb., § 17a(4) b)). The service allows it
    # only to a lab with a valid biosafety.DiagnosticDesignation. Written once.
    diagnostic_culture = models.BooleanField(default=False, db_default=False)
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.TextField(blank=True)

    objects = LabScopedQuerySet["StrainRestriction"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                F("strain"),
                F("kind"),
                F("reference"),
                condition=Q(ended_at__isnull=True),
                name=ACTIVE_RESTRICTION_UNIQUE,
            ),
            models.CheckConstraint(
                condition=Q(kind__in=RestrictionKind.values), name="strains_restriction_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(reference__regex=r"^\S(.*\S)?$"),
                name="strains_restriction_reference_trimmed",
            ),
            models.CheckConstraint(
                condition=~Q(kind=RestrictionKind.DUAL_USE) | Q(reference__regex=DUAL_USE_ENTRY),
                name="strains_restriction_dual_use_entry",
            ),
            models.CheckConstraint(
                condition=Q(kind=RestrictionKind.DUAL_USE, act__regex=EU_ACT)
                | (~Q(kind=RestrictionKind.DUAL_USE) & Q(act="")),
                name="strains_restriction_act_iff_dual_use",
            ),
            models.CheckConstraint(
                condition=Q(kind=RestrictionKind.GMO) | Q(gmo__isnull=True),
                name="strains_restriction_gmo_record_of_gmo",
            ),
            models.CheckConstraint(
                # isnull=False spelled out: a CHECK passes when its condition is NULL.
                condition=Q(
                    kind=RestrictionKind.GMO,
                    gmo_category__isnull=False,
                    gmo_category__gte=1,
                    gmo_category__lte=4,
                )
                | (~Q(kind=RestrictionKind.GMO) & Q(gmo_category__isnull=True)),
                name="strains_restriction_category_iff_gmo",
            ),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True, end_reason="")
                | Q(ended_at__isnull=False, end_reason__regex=r"\S"),
                name="strains_restriction_end_has_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.reference}"


class RestrictionEndProposal(PublicModel):
    """A proposal to end a restriction, with the reason (#105, ADR 0009). A manager other than
    the proposer confirms it, which ends the restriction with this reason at the confirmation's
    time; or someone withdraws it with a reason of their own. Inserted open; the one later
    change is the confirmation or the withdrawal, written once (the trigger). Never deleted. At
    most one per restriction is not withdrawn (a partial unique index)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    restriction = models.ForeignKey(
        StrainRestriction, on_delete=models.PROTECT, related_name="end_proposals"
    )
    # Why the restriction should end (an annex no longer lists the agent). It becomes the
    # restriction's end_reason. Names nobody.
    reason = models.TextField()
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    proposed_at = models.DateTimeField()
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    withdrawn_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    # Why it was withdrawn. Names nobody.
    withdraw_reason = models.TextField(blank=True)

    objects = LabScopedQuerySet["RestrictionEndProposal"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            # One not withdrawn: the open one, or the one confirmed (an ended restriction takes
            # no proposal, the trigger). So at most one is open, and one ended the restriction.
            models.UniqueConstraint(
                fields=["restriction"],
                condition=Q(withdrawn_at__isnull=True),
                name=ONE_OPEN_END_PROPOSAL,
            ),
            models.CheckConstraint(
                condition=Q(reason__regex=r"\S"), name="strains_endproposal_reason_given"
            ),
            models.CheckConstraint(
                condition=Q(confirmed_at__isnull=True, confirmed_by__isnull=True)
                | Q(confirmed_at__isnull=False, confirmed_by__isnull=False),
                name="strains_endproposal_confirmation_complete",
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
                name="strains_endproposal_withdrawal_complete",
            ),
            models.CheckConstraint(
                condition=Q(confirmed_at__isnull=True) | Q(withdrawn_at__isnull=True),
                name="strains_endproposal_confirmed_or_withdrawn",
            ),
            models.CheckConstraint(
                # Spelled with isnull: a CHECK passes when its condition is NULL.
                condition=Q(confirmed_by__isnull=True) | ~Q(confirmed_by=F("proposed_by")),
                name="strains_endproposal_second_person",
            ),
            models.CheckConstraint(
                condition=(Q(confirmed_at__isnull=True) | Q(confirmed_at__gte=F("proposed_at")))
                & (Q(withdrawn_at__isnull=True) | Q(withdrawn_at__gte=F("proposed_at"))),
                name="strains_endproposal_outcome_after_proposal",
            ),
        ]

    def __str__(self) -> str:
        return f"end proposal {self.public_id}"


class RiskGroupProposal(PublicModel):
    """A proposal to lower a strain's risk group, with the group it lowers from, the basis and
    the reason (#174, ADR 0009). A manager other than the proposer confirms it, which sets the
    group with that basis at the confirmation's time; or someone withdraws it with a reason of
    their own. Inserted open; the one later change is the confirmation or the withdrawal, written
    once (the trigger). Never deleted. At most one per strain is open (a partial unique index):
    a strain's group may be lowered again later, so confirmed ones pile up, open ones do not."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    strain = models.ForeignKey(
        Strain, on_delete=models.PROTECT, related_name="risk_group_proposals"
    )
    # The group proposed, and the strain's group when the proposal was made: the confirmation is
    # refused when the strain no longer has that group (the basis was read against it).
    risk_group = models.PositiveSmallIntegerField()
    from_risk_group = models.PositiveSmallIntegerField()
    # What the lower group rests on, in the proposer's words. It becomes the strain's
    # risk_group_basis. Names nobody.
    basis = models.TextField()
    # #169: the list entry the basis rests on, where it rests on one. It becomes the strain's
    # risk_group_entry at the confirmation, so it must state the proposed group (the guard of
    # migration 0018 asks it here and there). No index, as on the strain.
    basis_entry = models.ForeignKey(
        "biosafety.RegulatoryListEntry",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        db_index=False,
    )
    # Why it should be lowered now. Names nobody.
    reason = models.TextField()
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    proposed_at = models.DateTimeField()
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    withdrawn_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    # Why it was withdrawn. Names nobody.
    withdraw_reason = models.TextField(blank=True)

    objects = LabScopedQuerySet["RiskGroupProposal"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["strain"],
                condition=Q(confirmed_at__isnull=True, withdrawn_at__isnull=True),
                name=ONE_OPEN_RISK_GROUP_PROPOSAL,
            ),
            # A proposal only lowers, and never to or from a group outside 1 to 4.
            models.CheckConstraint(
                condition=Q(risk_group__gte=1, from_risk_group__lte=4)
                & Q(risk_group__lt=F("from_risk_group")),
                name="strains_riskgroupproposal_lowers",
            ),
            models.CheckConstraint(
                condition=Q(basis__regex=r"\S"), name="strains_riskgroupproposal_basis_given"
            ),
            models.CheckConstraint(
                condition=Q(reason__regex=r"\S"), name="strains_riskgroupproposal_reason_given"
            ),
            models.CheckConstraint(
                condition=Q(confirmed_at__isnull=True, confirmed_by__isnull=True)
                | Q(confirmed_at__isnull=False, confirmed_by__isnull=False),
                name="strains_riskgroupproposal_confirmation_complete",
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
                name="strains_riskgroupproposal_withdrawal_complete",
            ),
            models.CheckConstraint(
                condition=Q(confirmed_at__isnull=True) | Q(withdrawn_at__isnull=True),
                name="strains_riskgroupproposal_confirmed_or_withdrawn",
            ),
            models.CheckConstraint(
                # Spelled with isnull: a CHECK passes when its condition is NULL.
                condition=Q(confirmed_by__isnull=True) | ~Q(confirmed_by=F("proposed_by")),
                name="strains_riskgroupproposal_second_person",
            ),
            models.CheckConstraint(
                condition=(Q(confirmed_at__isnull=True) | Q(confirmed_at__gte=F("proposed_at")))
                & (Q(withdrawn_at__isnull=True) | Q(withdrawn_at__gte=F("proposed_at"))),
                name="strains_riskgroupproposal_outcome_after_proposal",
            ),
        ]

    def __str__(self) -> str:
        return f"risk group proposal {self.public_id}"


class StrainDeaccessionProposal(PublicModel):
    """A proposal to deaccession a regulated strain, with the cause, the reason and for a
    quarantine pest the final use (#20, ADR 0009). A manager other than the proposer confirms it,
    which deaccessions the strain with these at the confirmation's time; or someone withdraws it
    with a reason of their own. Inserted open; the one later change is the confirmation or the
    withdrawal, written once (the trigger). Never deleted. At most one per strain is not
    withdrawn (a partial unique index): the open one, or the one that deaccessioned it."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+")
    strain = models.ForeignKey(
        Strain, on_delete=models.PROTECT, related_name="deaccession_proposals"
    )
    cause = models.CharField(max_length=20, choices=DeaccessionCause.choices)
    # Why, in words. It becomes the strain's deaccession_reason. Names nobody.
    reason = models.TextField()
    final_use = models.CharField(max_length=20, choices=FinalUse.choices, blank=True)
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    proposed_at = models.DateTimeField()
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    withdrawn_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    # Why it was withdrawn. Names nobody.
    withdraw_reason = models.TextField(blank=True)

    objects = LabScopedQuerySet["StrainDeaccessionProposal"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["strain"],
                condition=Q(withdrawn_at__isnull=True),
                name=ONE_OPEN_DEACCESSION_PROPOSAL,
            ),
            models.CheckConstraint(
                condition=Q(cause__in=DeaccessionCause.values),
                name="strains_deaccessionproposal_cause_valid",
            ),
            models.CheckConstraint(
                condition=Q(reason__regex=r"\S"),
                name="strains_deaccessionproposal_reason_given",
            ),
            models.CheckConstraint(
                condition=Q(final_use="") | Q(final_use__in=FinalUse.values),
                name="strains_deaccessionproposal_final_use_valid",
            ),
            models.CheckConstraint(
                condition=Q(confirmed_at__isnull=True, confirmed_by__isnull=True)
                | Q(confirmed_at__isnull=False, confirmed_by__isnull=False),
                name="strains_deaccessionproposal_confirmation_complete",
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
                name="strains_deaccessionproposal_withdrawal_complete",
            ),
            models.CheckConstraint(
                condition=Q(confirmed_at__isnull=True) | Q(withdrawn_at__isnull=True),
                name="strains_deaccessionproposal_confirmed_or_withdrawn",
            ),
            models.CheckConstraint(
                # Spelled with isnull: a CHECK passes when its condition is NULL.
                condition=Q(confirmed_by__isnull=True) | ~Q(confirmed_by=F("proposed_by")),
                name="strains_deaccessionproposal_second_person",
            ),
            models.CheckConstraint(
                condition=(Q(confirmed_at__isnull=True) | Q(confirmed_at__gte=F("proposed_at")))
                & (Q(withdrawn_at__isnull=True) | Q(withdrawn_at__gte=F("proposed_at"))),
                name="strains_deaccessionproposal_outcome_after_proposal",
            ),
        ]

    def __str__(self) -> str:
        return f"deaccession proposal {self.public_id}"
