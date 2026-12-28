"""Labs and who belongs to them, with which role.

Labs are created by staff in Django admin; the API only reads them. Members are
managed by the lab's managers through the API (services.py has the rules).
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Upper

from cultures.core.models import PublicModel

from .permissions import Role
from .querysets import LabQuerySet, LabScopedQuerySet

# Services map a violation of these to a field error, so the names are constants.
LAB_NAME_UNIQUE = "labs_lab_name_uniq"
LAB_CODE_UNIQUE = "labs_lab_code_uniq"
MEMBERSHIP_UNIQUE = "labs_membership_user_lab_uniq"


class Lab(PublicModel):
    name = models.CharField(max_length=100)
    # Short, upper-case, used in labels and identifiers later (strain numbers).
    code = models.CharField(max_length=10)

    objects = LabQuerySet["Lab"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            # Case-insensitive: "Mycology" and "mycology" are the same lab to a person.
            models.UniqueConstraint(Upper("name"), name=LAB_NAME_UNIQUE),
            models.UniqueConstraint(fields=["code"], name=LAB_CODE_UNIQUE),
            models.CheckConstraint(condition=~Q(name=""), name="labs_lab_name_not_blank"),
            # Trimmed (#40): " Mycology" would pass as another lab past the unique name above.
            models.CheckConstraint(
                condition=Q(name__regex=r"^\S(.*\S)?$"), name="labs_lab_name_trimmed"
            ),
            models.CheckConstraint(
                condition=Q(code__regex=r"^[A-Z0-9]{2,10}$"), name="labs_lab_code_format"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class Membership(PublicModel):
    # PROTECT both ways: users are deactivated, never deleted, and a lab with members
    # cannot be deleted by accident. Audit events point at both.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="memberships"
    )
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="memberships")
    role = models.CharField(max_length=20, choices=Role.choices)

    objects = LabScopedQuerySet["Membership"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(fields=["user", "lab"], name=MEMBERSHIP_UNIQUE),
            models.CheckConstraint(
                condition=Q(role__in=Role.values), name="labs_membership_role_valid"
            ),
        ]
        indexes = [models.Index(fields=["lab", "role"], name="labs_membership_lab_role_idx")]

    def __str__(self) -> str:
        return f"{self.user_id} in {self.lab_id} as {self.role}"


LOCATION_GRANT_OPEN_UNIQUE = "labs_locationgrant_one_open"


class LocationGrant(PublicModel):
    """A person may see where a lab's regulated strains are stored (ADR 0009, amendments of
    2026-10-19 and 2026-11-16). Per person and lab, proposed by a manager with a reason and
    confirmed by another manager who is not the holder (#267); part of no role.

    Counts only while confirmed and open, the holder active and still a member. Confirmed once,
    revoked once (a proposal is withdrawn the same way), never reopened, never deleted (a
    trigger): a new grant is a new row.
    """

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    reason = models.TextField()
    confirmed_at = models.DateTimeField(null=True, blank=True)
    # No index: nothing looks grants up by their confirmer, and a lab holds a handful of them.
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        db_index=False,
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    revoke_reason = models.TextField(blank=True)

    objects = LabScopedQuerySet["LocationGrant"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["lab", "user"],
                condition=Q(revoked_at__isnull=True),
                name=LOCATION_GRANT_OPEN_UNIQUE,
            ),
            models.CheckConstraint(
                condition=Q(reason__regex=r"\S"), name="labs_locationgrant_reason_given"
            ),
            # isnull=False spelled out: a CHECK passes when its condition is NULL. revoked_by
            # stays null when the system revoked it with the membership (a command, admin).
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=True, revoked_by__isnull=True, revoke_reason="")
                | Q(revoked_at__isnull=False, revoke_reason__regex=r"\S"),
                name="labs_locationgrant_revocation_complete",
            ),
            # #267: confirmed whole or not at all, by a second manager who is not the holder.
            models.CheckConstraint(
                condition=Q(confirmed_at__isnull=True, confirmed_by__isnull=True)
                | Q(confirmed_at__isnull=False, confirmed_by__isnull=False),
                name="labs_locationgrant_confirmation_complete",
            ),
            models.CheckConstraint(
                condition=Q(confirmed_by__isnull=True)
                | (~Q(confirmed_by=F("granted_by")) & ~Q(confirmed_by=F("user"))),
                name="labs_locationgrant_second_person",
            ),
        ]
        indexes = [models.Index(fields=["lab", "user"], name="labs_locgrant_lab_user_idx")]

    def __str__(self) -> str:
        return f"{self.user_id} sees locations in {self.lab_id}"


VRAT_ACCESS_OPEN_UNIQUE = "labs_vrataccess_one_open_per_workplace"


class VratAccess(PublicModel):
    """A person on the lab's list of the people with access to its highly risky agents (VRAT):
    act 281/2002 Sb., § 14a(4) and (5), ADR 0009 amendments of 2026-11-03 and 2026-12-07. Per
    person and workplace (#329, Mirek's decision of 2026-12-06: the list is kept for each
    workplace of the lab), put on the list and taken off it by a manager with a reason; part of no
    role. The access counts only while the person holds a VRAT security training younger than a
    year (Training, § 14a(6), #330).

    On the list from created_at until ended_at. Only an active member of the lab is put on it
    (the service and the insert guard), and leaving the lab, a deactivation or an erasure ends
    the entry in the same transaction. A manager's own entry (user is granted_by) waits for
    another manager of the lab, who confirms it (#518, Mirek's decision of 2026-12-26): it counts
    from confirmed_at. An entry for another person counts from created_at, as before. Ended
    once, never reopened, never deleted (a trigger): a new entry is a new row, so the rows are
    the list's history. Separate from LocationGrant: seeing where a regulated strain is stored
    is not access to the agent.
    """

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    # The workplace whose list the entry is on (#329), one of the lab's; every new entry names one
    # (the guard of labs 0016). Empty only on an entry made before #329 in a lab that had no
    # workplace or several: it never counts, and Home asks its manager to enter it again.
    workplace = models.ForeignKey(
        "Workplace",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        db_index=False,
    )
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    reason = models.TextField()
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    end_reason = models.TextField(blank=True)
    # #518: the second manager who confirmed a manager's own entry; null on every other entry.
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        db_index=False,
    )
    # The first and last name of the person on the list and of who put them on and took them off,
    # kept as they were (#351, act 281/2002 Sb. § 14a(4)): an erasure clears the user's names,
    # never these.
    person_name = models.CharField(max_length=301, blank=True, db_default="")
    granted_by_name = models.CharField(max_length=301, blank=True, db_default="")
    ended_by_name = models.CharField(max_length=301, blank=True, db_default="")

    objects = LabScopedQuerySet["VratAccess"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["workplace", "user"],
                condition=Q(ended_at__isnull=True),
                name=VRAT_ACCESS_OPEN_UNIQUE,
            ),
            models.CheckConstraint(
                condition=Q(reason__regex=r"\S"), name="labs_vrataccess_reason_given"
            ),
            # isnull=False spelled out: a CHECK passes when its condition is NULL. ended_by stays
            # null when nobody signed in ended it (a command deactivated the account).
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True, ended_by__isnull=True, end_reason="")
                | Q(ended_at__isnull=False, end_reason__regex=r"\S"),
                name="labs_vrataccess_end_complete",
            ),
            # The interval has_vrat_access reads: never ends before it starts.
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=models.F("created_at")),
                name="labs_vrataccess_ends_after_start",
            ),
            # #518: confirmed whole or not at all, only an own entry, by another person.
            models.CheckConstraint(
                condition=Q(confirmed_at__isnull=True, confirmed_by__isnull=True)
                | Q(confirmed_at__isnull=False, confirmed_by__isnull=False),
                name="labs_vrataccess_confirmation_complete",
            ),
            models.CheckConstraint(
                condition=Q(confirmed_by__isnull=True)
                | (Q(user=F("granted_by")) & ~Q(confirmed_by=F("user"))),
                name="labs_vrataccess_second_person",
            ),
        ]
        indexes = [
            models.Index(fields=["lab", "user"], name="labs_vrataccess_lab_user_idx"),
            models.Index(fields=["workplace", "user"], name="labs_vrataccess_wp_user_idx"),
        ]

    @property
    def awaits_confirmation(self) -> bool:
        """A manager's own entry no second manager confirmed yet (#518): it counts for nothing."""
        return self.user_id == self.granted_by_id and self.confirmed_at is None

    def __str__(self) -> str:
        return f"{self.user_id} has VRAT access at workplace {self.workplace_id}"


WORKPLACE_NAME_UNIQUE = "labs_workplace_lab_name_uniq"


class Workplace(PublicModel):
    """A workplace of a lab where VRAT or RAT are handled, with its name and place as the permit
    or the notice names them (#171). The register is kept per workplace (act 281/2002 Sb., § 16
    odst. 2: "Evidence musí být vedena podle pracoviště, kde se evidovaná činnost provádí"), and
    a vial belongs to the workplace of the storage unit that holds it (storage.StorageUnit
    .workplace, decision of 2026-11-30). Never changed or deleted (a trigger): a register line
    names it for ten years after its book closes (decree 474/2002 Sb., § 6a)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    name = models.CharField(max_length=200)
    # The address and the rooms, as the permit writes them.
    location = models.CharField(max_length=300)

    objects = LabScopedQuerySet["Workplace"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(fields=["lab", "name"], name=WORKPLACE_NAME_UNIQUE),
            models.CheckConstraint(
                condition=Q(name__regex=r"^\S(.*\S)?$"), name="labs_workplace_name_trimmed"
            ),
            models.CheckConstraint(
                condition=Q(location__regex=r"\S"), name="labs_workplace_location_given"
            ),
        ]

    def __str__(self) -> str:
        return self.name


REGISTER_KEEPER_OPEN_UNIQUE = "labs_registerkeeper_one_open"


class RegisterKeeper(PublicModel):
    """A person the lab designated to keep its VRAT and RAT register (#171; decree 474/2002
    Sb., § 4 odst. 1 and the column "Podpis určené osoby" of the register sheet, Annex 3). Signs
    the lines the app writes. Designated from created_at until ended_at, with reasons; ended
    once, never reopened, never deleted (a trigger), like VratAccess."""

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

    objects = LabScopedQuerySet["RegisterKeeper"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.UniqueConstraint(
                fields=["lab", "user"],
                condition=Q(ended_at__isnull=True),
                name=REGISTER_KEEPER_OPEN_UNIQUE,
            ),
            models.CheckConstraint(
                condition=Q(reason__regex=r"\S"), name="labs_registerkeeper_reason_given"
            ),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True, ended_by__isnull=True, end_reason="")
                | Q(ended_at__isnull=False, end_reason__regex=r"\S"),
                name="labs_registerkeeper_end_complete",
            ),
        ]
        indexes = [models.Index(fields=["lab", "user"], name="labs_regkeeper_lab_user_idx")]

    def __str__(self) -> str:
        return f"{self.user_id} keeps the register of {self.lab_id}"


class TrainingKind(models.TextChoices):
    """What a training was about. VRAT security is the yearly training of act 281/2002 Sb.,
    § 14a(6) (#330); RAT security the one of § 17c(1) d) (#397); GMO the training of act 78/2004
    Sb., § 19 g) (#354 reads it)."""

    VRAT_SECURITY = "vrat_security", "Security of highly risky agents (VRAT)"
    RAT_SECURITY = "rat_security", "Security of risky agents (RAT)"
    GMO = "gmo", "Contained use of GMOs"
    OTHER = "other", "Other"


class Training(PublicModel):
    """A training a person of the lab took (#330): act 281/2002 Sb., § 14a(6): „Držitel povolení
    je povinen zajistit, aby všechny osoby, které mají přístup k vysoce rizikovému biologickému
    agens nebo toxinu, byly každoročně proškoleny ...“. Recorded by a manager with the day, the
    topic and the trainer; the names of the person and of who recorded it stay on the row through
    an erasure (#351). Never changed or deleted (a trigger); a record made in error is withdrawn
    once, with a reason, and never counts. A manager's own record (user is recorded_by) counts
    only once another manager of the lab confirmed it (#518, Mirek's decision of 2026-12-26)."""

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="+", db_index=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20, choices=TrainingKind.choices)
    trained_on = models.DateField()
    topic = models.TextField()
    # Who trained: a person of the lab or from outside, as the record names them.
    trainer = models.CharField(max_length=300)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    person_name = models.CharField(max_length=301, blank=True, db_default="")
    recorded_by_name = models.CharField(max_length=301, blank=True, db_default="")
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    withdrawn_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    withdrawn_by_name = models.CharField(max_length=301, blank=True, db_default="")
    withdraw_reason = models.TextField(blank=True)
    # #518: the second manager who confirmed a manager's own record; null on every other record.
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        db_index=False,
    )

    objects = LabScopedQuerySet["Training"].as_manager()

    class Meta(PublicModel.Meta):
        constraints = [
            *PublicModel.Meta.constraints,
            models.CheckConstraint(
                condition=Q(topic__regex=r"\S") & Q(trainer__regex=r"\S"),
                name="labs_training_topic_and_trainer_given",
            ),
            models.CheckConstraint(
                condition=Q(
                    withdrawn_at__isnull=True, withdrawn_by__isnull=True, withdraw_reason=""
                )
                | Q(withdrawn_at__isnull=False, withdraw_reason__regex=r"\S"),
                name="labs_training_withdrawal_complete",
            ),
            # #518: confirmed whole or not at all, only an own record, by another person.
            models.CheckConstraint(
                condition=Q(confirmed_at__isnull=True, confirmed_by__isnull=True)
                | Q(confirmed_at__isnull=False, confirmed_by__isnull=False),
                name="labs_training_confirmation_complete",
            ),
            models.CheckConstraint(
                condition=Q(confirmed_by__isnull=True)
                | (Q(user=F("recorded_by")) & ~Q(confirmed_by=F("user"))),
                name="labs_training_second_person",
            ),
        ]
        indexes = [models.Index(fields=["lab", "user", "kind"], name="labs_training_user_kind_idx")]

    @property
    def awaits_confirmation(self) -> bool:
        """A manager's own record no second manager confirmed yet (#518): it counts for nothing."""
        return self.user_id == self.recorded_by_id and self.confirmed_at is None

    def __str__(self) -> str:
        return f"{self.user_id} trained in {self.kind} on {self.trained_on}"
