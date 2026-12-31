"""seed_dev: development data written through the services, refused outside development."""

import os
import re
import subprocess
import sys
from collections import Counter
from datetime import UTC, date, datetime
from io import StringIO
from typing import Any

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.models import F
from django.test import override_settings

from cultures.audit.context import audit_context
from cultures.audit.models import ActorKind, AuditEvent, Channel, RowChange
from cultures.audit.reconcile import reconcile
from cultures.biosafety import entry_seed
from cultures.biosafety.models import AuthorisationKind, LabAuthorisation, RestrictionKind
from cultures.biosafety.policy import NEEDS_PERMIT, AuthorisationRequired, permit_today, valid_on
from cultures.biosafety.selectors import states_risk_group
from cultures.core.tests.test_settings import BACKEND, GOOD_ENV, production_value
from cultures.deposits.models import Contact, Deposit, Depositor, DepositTerms, MtaTemplate
from cultures.distribution.documents import DUAL_USE_NOTICE
from cultures.distribution.models import (
    DistributionRequest,
    MtaAcceptance,
    RecipientPermit,
    Requester,
    Shipment,
    ShipmentDocument,
)
from cultures.distribution.policy import evaluate
from cultures.growth.models import GrowthMedium
from cultures.labs import services as labs
from cultures.labs.access import access_for
from cultures.labs.models import Lab, LocationGrant, Membership, TrainingKind
from cultures.labs.permissions import Role
from cultures.labs.selectors import is_trained
from cultures.lineage.models import Batch, BatchCheck, BatchStatus, Passage, Vial, VialPlacement
from cultures.lineage.quarantine_end import end_notices_due
from cultures.overview.selectors import waiting
from cultures.storage.models import KIND_SPEC, BoxType, StorageUnit, UnitKind, may_hold
from cultures.storage.policy import may_store
from cultures.strains import seeding as seed_strains
from cultures.strains import services as strains
from cultures.strains.countries import COUNTRY_CODES
from cultures.strains.management.commands.seed_dev import (
    ADMIN,
    EXTRA_MEMBERS,
    INACTIVE,
    LAB_ROLES,
    NO_LAB,
    TWO_LABS,
    final_taxon,
    lab_username,
    load,
)
from cultures.strains.models import (
    RiskGroupProposal,
    Strain,
    StrainCounter,
    StrainIdentification,
    StrainRestriction,
)
from cultures.taxonomy.models import Taxon, TaxonIdentifier
from cultures.users import services as users
from cultures.users.models import User

PASSWORD = "dev correct horse battery"  # noqa: S105 (a test value)
DATA = load()
TAXA: list[dict[str, Any]] = DATA["taxa"]
STRAINS: list[dict[str, Any]] = DATA["strains"]
DEPOSITS: list[dict[str, Any]] = DATA["deposits"]
ACCEPTED = [row for row in DEPOSITS if row["state"] == "accepted"]
LAB_CODES = [lab["code"] for lab in DATA["labs"]]
INVENTED_GENERA = ("Testella", "Mockia", "Fictivibrio")
EPOCH = datetime(2000, 1, 1, tzinfo=UTC)


def seed(*args: str) -> str:
    out = StringIO()
    with override_settings(DEBUG=True, DEV_DATA_ALLOWED=True):
        call_command("seed_dev", *args, stdout=out)
    return out.getvalue()


def entry(name: str) -> dict[str, Any]:
    return next(t for t in TAXA if t["name"] == name)


def names_of(row: dict[str, Any]) -> list[str]:
    """Every taxon a strain row is ever identified as."""
    later = [s["reclassify"]["taxon"] for s in row.get("history", []) if "reclassify" in s]
    return [row["taxon"], *later]


def restrictions_of(row: dict[str, Any]) -> list[dict[str, Any]]:
    added = [s["restriction_add"] for s in row.get("history", []) if "restriction_add" in s]
    return [*row.get("restrictions", []), *added]


def rows(model: Any, *fields: str) -> list[tuple[Any, ...]]:
    return list(model.objects.order_by("pk").values_list(*fields))


def state() -> dict[str, Any]:
    """Everything a run could change."""
    return {
        "events": AuditEvent.objects.count(),
        "row_changes": RowChange.objects.count(),
        "users": rows(User, "username", "is_active", "is_staff", "is_superuser", "password"),
        "memberships": rows(Membership, "user__username", "lab__code", "role"),
        "labs": rows(Lab, "code", "name"),
        "taxa": rows(Taxon, "name", "rank", "parent__name", "accepted__name", "updated_at"),
        "identifiers": rows(TaxonIdentifier, "system", "value"),
        "authorisations": rows(LabAuthorisation, "permit_reference", "ended_on"),
        "strains": rows(Strain, "accession_number", "taxon__name", "risk_group", "updated_at"),
        "identifications": rows(StrainIdentification, "taxon__name", "is_current"),
        "restrictions": rows(StrainRestriction, "reference", "ended_at"),
        "counters": rows(StrainCounter, "lab__code", "last_seq"),
        "contacts": rows(Contact, "name", "email", "updated_at"),
        "depositors": rows(Depositor, "institution", "updated_at"),
        "mta": rows(MtaTemplate, "code", "version"),
        "deposits": rows(Deposit, "name_as_received", "status", "updated_at"),
        "terms": rows(DepositTerms, "version", "is_active"),
        "box_types": rows(BoxType, "name", "rows", "cols"),
        "units": rows(StorageUnit, "lab__code", "name", "parent__name", "status", "updated_at"),
        "passages": rows(Passage, "strain__name_as_received", "number"),
        "batches": rows(Batch, "strain__name_as_received", "number", "status", "updated_at"),
        "checks": rows(BatchCheck, "batch__number", "kind", "result", "status"),
        "vials": rows(Vial, "batch__number", "seq", "status", "updated_at"),
        "placements": rows(VialPlacement, "box__name", "row", "col", "removed_at"),
        "grants": rows(LocationGrant, "user__username", "revoked_at"),
        "requesters": rows(Requester, "institution", "seat", "updated_at"),
        "permits": rows(RecipientPermit, "reference", "ended_on"),
        "requests": rows(DistributionRequest, "end_use", "status", "updated_at"),
        "acceptances": rows(MtaAcceptance, "request__end_use", "mta__version"),
        "documents": rows(ShipmentDocument, "kind", "text_sha256"),
    }


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEV_PASSWORD", PASSWORD)
    monkeypatch.delenv("DEV_PASSWORD_FILE", raising=False)


# The guard: development settings only.


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_it_refuses_without_debug() -> None:
    with (
        override_settings(DEBUG=False, DEV_DATA_ALLOWED=True),
        pytest.raises(CommandError, match="only with DEBUG on"),
    ):
        call_command("seed_dev", stdout=StringIO())
    assert not User.objects.exists()


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
@pytest.mark.parametrize("marker", [None, False, "yes"])
def test_it_refuses_settings_that_are_not_the_development_ones(marker: object) -> None:
    """The test settings themselves set no marker: only config.settings.local does."""
    overrides: dict[str, Any] = {"DEBUG": True}
    if marker is not None:
        overrides["DEV_DATA_ALLOWED"] = marker
    with (
        override_settings(**overrides),
        pytest.raises(CommandError, match="only with the development settings"),
    ):
        call_command("seed_dev", stdout=StringIO())
    assert not User.objects.exists()


def test_production_settings_refuse_it_in_a_fresh_process() -> None:
    """DEBUG asked for in the environment and a password given: refused before any query
    (the database address is unreachable, so a query would fail with another message)."""
    result = subprocess.run(
        [sys.executable, "manage.py", "seed_dev"],
        cwd=BACKEND,
        env={
            "PATH": os.environ["PATH"],
            "PYTHONDONTWRITEBYTECODE": "1",
            **GOOD_ENV,
            "DJANGO_SETTINGS_MODULE": "config.settings.production",
            "DJANGO_DEBUG": "true",
            "DEV_PASSWORD": PASSWORD,
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode != 0
    assert result.stderr.strip().splitlines()[-1] == (
        "CommandError: seed_dev creates users with a known password: it runs only with DEBUG on."
    )


def test_only_the_development_settings_allow_it() -> None:
    assert production_value({**GOOD_ENV, "DJANGO_DEBUG": "true"}, "s.DEV_DATA_ALLOWED") == "False"
    local = subprocess.run(
        [sys.executable, "-c", "import config.settings.local as s; print(s.DEV_DATA_ALLOWED)"],
        cwd=BACKEND,
        env={
            "PATH": os.environ["PATH"],
            "PYTHONDONTWRITEBYTECODE": "1",
            "DATABASE_URL": GOOD_ENV["DATABASE_URL"],
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert local.stdout.strip() == "True"


@pytest.mark.django_db
@pytest.mark.parametrize("value", [None, " "])
def test_it_refuses_without_a_password(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    monkeypatch.delenv("DEV_PASSWORD_FILE", raising=False)
    if value is None:
        monkeypatch.delenv("DEV_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("DEV_PASSWORD", value)
    with pytest.raises(CommandError, match="DEV_PASSWORD"):
        seed()
    assert not User.objects.exists()


@pytest.mark.django_db
def test_the_password_can_come_from_the_option(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEV_PASSWORD", raising=False)
    monkeypatch.delenv("DEV_PASSWORD_FILE", raising=False)
    seed("--password", "from the option")
    assert User.objects.get(username="bac-viewer").check_password("from the option")


# Someone's data.


def _lab_by_someone_else() -> Lab:
    with audit_context(
        channel=Channel.COMMAND, actor_kind=ActorKind.SYSTEM, actor_label="command:other"
    ):
        return labs.lab_create(name="Someone's lab", code="OWN")


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_it_refuses_a_database_with_labs_it_did_not_create() -> None:
    _lab_by_someone_else()
    before = state()
    with pytest.raises(CommandError, match=r"labs no seed command created \(OWN\)"):
        seed()
    assert state() == before


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_force_adds_the_data_next_to_them() -> None:
    own = _lab_by_someone_else()
    seed("--force")
    assert Strain.objects.count() == len(STRAINS) + len(ACCEPTED)
    assert not Membership.objects.filter(lab=own).exists()


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_the_e2e_seed_is_not_someone_elses_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("E2E_PASSWORD", PASSWORD)
    with override_settings(DEBUG=True):
        call_command("seed_e2e", stdout=StringIO())
    seed()
    # seed_e2e makes its genera roots. The tree puts them under their domain.
    assert Taxon.objects.get(name="Bacillus").parent == Taxon.objects.get(name="Bacteria")
    before = state()
    seed()
    with override_settings(DEBUG=True):
        call_command("seed_e2e", stdout=StringIO())
    assert state() == before


# What it creates.


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_it_creates_every_role_with_the_password() -> None:
    out = seed()
    for code in LAB_CODES:
        for role in LAB_ROLES:
            username = lab_username(code, role)
            assert Membership.objects.get(lab__code=code, user__username=username).role == role
            assert username in out
    memberships = Counter(Membership.objects.values_list("user__username", "lab__code", "role"))
    assert memberships[TWO_LABS, "BAC", "curator"] == memberships[TWO_LABS, "MYC", "viewer"] == 1
    assert Membership.objects.filter(user__username=TWO_LABS).count() == 2
    assert not Membership.objects.filter(user__username__in=[NO_LAB, ADMIN]).exists()
    admin = User.objects.get(username=ADMIN)
    assert (admin.is_staff, admin.is_superuser, admin.is_active) == (True, True, True)
    inactive = User.objects.get(username=INACTIVE)
    assert not inactive.is_active
    assert Membership.objects.get(user=inactive).role == Role.TECHNICIAN
    assert all(u.check_password(PASSWORD) for u in User.objects.all())
    assert User.objects.filter(is_superuser=True).count() == 1
    # The admin came through the superuser path, each privilege with the reason.
    granted = AuditEvent.objects.filter(subject_id=admin.public_id).order_by("pk")
    assert [(e.event_type, e.reason) for e in granted] == [
        ("user_created", "development data"),
        ("user_staff_changed", "development data"),
        ("user_superuser_changed", "development data"),
        # Its authenticator app (#176), recorded as factors.totp_enrol records it.
        ("second_factor_added", "development data"),
    ]


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_lab_roles_are_exact() -> None:
    seed()
    for code in LAB_CODES:
        by_role = Counter(Membership.objects.filter(lab__code=code).values_list("role", flat=True))
        extra = Counter(role for user, lab, role in _extra() if lab == code)
        assert by_role == Counter(LAB_ROLES) + extra, code


def _extra() -> list[tuple[str, str, str]]:
    return [(u, lab, str(role)) for u, lab, role in EXTRA_MEMBERS]


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_it_creates_the_labs_permits_taxa_and_strains() -> None:
    out = seed()
    assert sorted(Lab.objects.values_list("code", flat=True)) == sorted(LAB_CODES)
    assert Taxon.objects.count() == len(TAXA)
    assert Strain.objects.count() == len(STRAINS) + len(ACCEPTED)
    assert f"Strains: {len(STRAINS)} created, 0 found." in out
    per_lab = Counter(Strain.objects.values_list("lab__code", flat=True))
    assert per_lab == Counter(row["lab"] for row in [*STRAINS, *ACCEPTED])
    assert max(per_lab.values()) > 25  # more than one page of the strain list
    reclassified = Counter(
        StrainIdentification.objects.values_list("strain_id", flat=True)
    ).most_common(1)
    assert reclassified[0][1] == 2
    today = permit_today()
    valid = {
        (code, kind)
        for code, kind in LabAuthorisation.objects.filter(valid_on(today)).values_list(
            "lab__code", "kind"
        )
    }
    assert valid == {("MYC", "quarantine_pest"), ("REG", "cz_vrat")}
    assert LabAuthorisation.objects.filter(lab__code="ENV", expires_on__lt=today).exists()
    assert LabAuthorisation.objects.filter(lab__code="MYC", ended_on__isnull=False).exists()
    # #162: MYC's quarantine permit ends the day its renewal starts, so no day lacks one and no
    # notice of the end of the activity is owed.
    ended, renewed = LabAuthorisation.objects.filter(
        lab__code="MYC", kind="quarantine_pest"
    ).order_by("valid_from")
    assert ended.ended_on == renewed.valid_from
    assert end_notices_due(Lab.objects.filter(code="MYC").values_list("pk", flat=True), today) == []


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_a_second_run_changes_nothing() -> None:
    seed()
    before = state()
    out = seed()
    assert state() == before
    assert "Strains: 0 created" in out
    assert "Taxa: 0 created" in out
    assert "Storage units: 0 created" in out


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_a_second_run_restores_users_changed_by_hand() -> None:
    seed()
    with audit_context(channel=Channel.COMMAND, actor_kind=ActorKind.SYSTEM, reason="test"):
        viewer = User.objects.get(username="bac-viewer")
        users.user_set_password(user=viewer, raw_password="changed")
        users.user_deactivate(user=viewer)
        users.user_activate(user=User.objects.get(username=INACTIVE))
    seed()
    viewer.refresh_from_db()
    assert (viewer.is_active, viewer.check_password(PASSWORD)) == (True, True)
    assert not User.objects.get(username=INACTIVE).is_active


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_its_writes_are_audited_as_the_command() -> None:
    seed()
    events = list(AuditEvent.objects.order_by("pk"))
    assert {(e.channel, e.actor_kind, e.actor_label, e.actor_id) for e in events} == {
        (Channel.COMMAND, ActorKind.SYSTEM, "command:seed_dev", None)
    }
    assert set(RowChange.objects.values_list("request_id", flat=True)) == {events[0].request_id}
    assert [f for f in reconcile(EPOCH) if f.alarm] == []


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_every_strain_row_comes_from_a_strain_service() -> None:
    """A row written past the services has no event that explains it, and takes no number
    from the lab's counter."""
    seed()
    events = Counter(AuditEvent.objects.values_list("event_type", flat=True))
    created = AuditEvent.objects.filter(event_type="strain_created")
    assert set(created.values_list("strain_id", flat=True)) == set(
        Strain.objects.values_list("public_id", flat=True)
    )
    assert created.count() == Strain.objects.count()
    assert (
        StrainIdentification.objects.count()
        == events["strain_created"] + events["strain_reclassified"]
    )
    at_accession = sum(len(e.changes["restrictions"][1]) for e in created)
    assert StrainRestriction.objects.count() == at_accession + events["strain_restriction_added"]
    assert (
        StrainRestriction.objects.filter(ended_at__isnull=False).count()
        == events["strain_restriction_ended"]
    )
    assert events["strain_risk_group_changed"] == sum(
        1 for row in STRAINS for s in row.get("history", []) if "standard" in s
    )
    # #174: the seeded risk group step is a lowering, so it went through two people and left a
    # confirmed proposal; none is open and nobody confirmed their own.
    lowered = RiskGroupProposal.objects.all()
    assert lowered.count() == events["strain_risk_group_lower_proposed"] >= 1
    assert lowered.filter(confirmed_at__isnull=True).count() == 0
    assert not lowered.filter(confirmed_by=F("proposed_by")).exists()
    assert LabAuthorisation.objects.count() == events["lab_authorisation_added"]
    for counter in StrainCounter.objects.all():
        assert counter.last_seq == Strain.objects.filter(lab_id=counter.lab_id).count()
    assert events["taxon_created"] == Taxon.objects.count()


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_every_regulated_strain_lies_in_a_lab_that_holds_the_permit() -> None:
    seed()
    today = permit_today()
    regulated = StrainRestriction.objects.filter(ended_at__isnull=True, kind__in=NEEDS_PERMIT)
    assert regulated.filter(kind=RestrictionKind.CZ_VRAT).exists()
    for restriction in regulated:
        held = LabAuthorisation.objects.filter(
            valid_on(today), lab_id=restriction.lab_id, kind=restriction.kind
        )
        assert held.exists(), restriction


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_the_lab_with_the_expired_permit_refuses_a_vrat_strain() -> None:
    seed()
    env_lab = Lab.objects.get(code="ENV")
    curator = access_for(User.objects.get(username="env-curator"))
    row = next(r for r in STRAINS if r["lab"] == "REG" and r["taxon"] == "Brucella abortus")
    classified = entry_seed.classify(row["classification"], row["taxon"])
    resolved = seed_strains.resolve(
        row["name_as_received"],
        seed_strains.SeedFacts(
            taxon=row["taxon"],
            identified_on=date(2025, 1, 1),
            identification_method="Morphology",
            classified=classified,
        ),
    )
    data = strains.NewStrain(
        name_as_received="Brucella abortus held in the wrong lab",
        taxon=Taxon.objects.get(name="Brucella abortus"),
        identified_on=date(2025, 1, 1),
        identification_method="Morphology",
        risk_group=resolved.risk_group,
        risk_group_basis=resolved.basis,
        risk_group_entry=resolved.entry,
        restrictions=resolved.restrictions,
    )
    with (
        audit_context(channel=Channel.COMMAND, actor_kind=ActorKind.SYSTEM),
        pytest.raises(AuthorisationRequired) as refused,
    ):
        strains.strain_create(access=curator, lab=env_lab, data=data)
    assert refused.value.kind == AuthorisationKind.CZ_VRAT


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
@pytest.mark.rule("R-SEED-01")
def test_every_seeded_classification_comes_from_its_entry() -> None:
    """#211: a pointer names an annex 7 entry stating the strain's group, a strain without
    one says in words why the collection recorded the group, and nothing carries a group the
    lists do not give a reason for."""
    seed()
    pointed = 0
    for strain in Strain.objects.select_related("risk_group_entry"):
        assert strain.risk_group_basis.strip(), strain
        if strain.risk_group_entry is not None:
            pointed += 1
            assert states_risk_group(strain.risk_group_entry, strain.risk_group), strain
        else:
            assert strain.risk_group == 1, strain
            assert "annex 7" in strain.risk_group_basis.lower(), strain
    assert pointed > 20


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_it_creates_depositors_mta_versions_and_deposits_in_every_state() -> None:
    out = seed()
    assert f"Deposits: {len(DEPOSITS)} created, 0 found." in out
    assert Counter(Deposit.objects.values_list("status", flat=True)) == Counter(
        row["state"] for row in DEPOSITS
    )
    assert {"received", "checking", "accepted", "rejected"} == {r["state"] for r in DEPOSITS}
    assert Depositor.objects.count() == len(DATA["depositors"])
    assert sorted(MtaTemplate.objects.values_list("lab__code", "code", "version")) == [
        ("BAC", "STD", 1),
        ("BAC", "STD", 2),
        ("MYC", "STD", 1),
    ]
    for deposit in Deposit.objects.filter(status="accepted").select_related("strain"):
        assert deposit.strain is not None
        assert deposit.strain.name_as_received == deposit.name_as_received
        assert deposit.first_passage.number == 0
    # #455: every depositor was asked, and the one of the quarantine pest named it.
    assert not Deposit.objects.filter(restrictions_stated=False).exists()
    assert list(
        Deposit.objects.filter(stated_quarantine_pest__isnull=False).values_list(
            "name_as_received", "stated_quarantine_pest__code"
        )
    ) == [("Fusarium circinatum DEP-9", "B.2.2")]
    events = Counter(AuditEvent.objects.values_list("event_type", flat=True))
    assert events["deposit_received"] == len(DEPOSITS)
    assert events["deposit_accepted"] == len(ACCEPTED)
    assert out.count("Deposits:") == 1
    again = seed()
    assert f"Deposits: 0 created, {len(DEPOSITS)} found." in again


def test_requesters_and_their_permits_are_clearly_invented() -> None:
    for row in DATA["requesters"]:
        assert "(invented example)" in row["lab_evidence"], row["institution"]
        scientist = row["scientist"]
        assert scientist["email"].endswith("@example.org"), row["institution"]
        assert "(invented example)" in scientist["postal_address"], row["institution"]
        assert "(invented example)" in row["seat"], row["institution"]
        for permit in row["permits"]:
            assert re.search(r"invented example|/DEV/", permit["reference"]), permit


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_requesters_get_their_registered_office() -> None:
    seed()
    seats = dict(Requester.objects.values_list("institution", "seat"))
    assert seats == {row["institution"]: row["seat"] for row in DATA["requesters"]}
    assert all(seats.values())


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_the_requests_one_approvable_one_on_request_two_blocked_two_ready_three_shipped() -> None:
    seed()
    found = {
        r.end_use: {f.code: f.severity for f in evaluate(r, permit_today()).findings}
        for r in DistributionRequest.objects.all()
    }
    approvable, on_request, blocked, ready, regulated, shipped, confirmed, pest, no_facility = (
        row["end_use"] for row in DATA["requests"]
    )
    assert found[approvable] == {}
    # Commercial research on request to the depositor, no answer recorded yet (#144).
    assert found[on_request] == {"use_on_request": "block"}
    assert found[blocked]["rat_notice_missing"] == "block"
    # Approved, its vial reserved: the gates on the ship day find nothing, it is not regulated.
    assert found[ready] == {}
    # Regulated (dual-use): no blocker, the manager finding was decided by bac-manager, so its
    # shipment is prepared by one person and confirmed by another (#89).
    assert found[regulated] == {"regulated": "manager"}
    # A Union quarantine pest (#221): it went out to the recipient whose isolation facility is
    # recorded, and the same pest is refused, with no override, where none is (R-DIST-16).
    assert found[no_facility] == {"isolation_facility_missing": "block", "regulated": "manager"}
    statuses = dict(DistributionRequest.objects.values_list("end_use", "status"))
    assert statuses == {
        approvable: "submitted",
        on_request: "submitted",
        blocked: "submitted",
        ready: "approved",
        regulated: "approved",
        shipped: "shipped",
        confirmed: "shipped",
        pest: "shipped",
        no_facility: "submitted",
    }
    approver = DistributionRequest.objects.get(end_use=regulated).decided_by
    assert approver is not None and approver.username == "bac-manager"
    # Shipped through the services, so each has its documents (#90): one in one step, one
    # prepared by the manager and confirmed by the curator, the RAT one with its register entry.
    one_step = Shipment.objects.get(request__end_use=shipped)
    two_step = Shipment.objects.get(request__end_use=confirmed)
    assert one_step.preparation is None
    assert two_step.preparation is not None
    assert (two_step.classified_by.username, two_step.shipped_by.username) == (
        "bac-manager",
        "bac-curator",
    )
    assert list(one_step.documents.values_list("kind", flat=True)) == ["delivery_note"]
    assert sorted(two_step.documents.values_list("kind", flat=True)) == [
        "delivery_note",
        "register_entry",
    ]
    for shipment in (one_step, two_step):
        assert all(DUAL_USE_NOTICE not in d.text for d in shipment.documents.all())


def test_contacts_and_references_of_the_intake_are_clearly_invented() -> None:
    for person in DATA["depositors"]:
        assert person["email"] == "" or person["email"].endswith("@example.org"), person
        assert person["postal_address"] == "" or "(invented example)" in person["postal_address"]
    for template in DATA["mta_templates"]:
        assert "invented example" in template["text"].lower()
    for row in DEPOSITS:
        for name in ("pic_reference", "mat_reference", "permit_reference", "ircc"):
            value = row["terms"].get(name, "")
            assert value == "" or "/DEV/" in value, (row["name_as_received"], name)
        for note in (row.get("condition_note", ""), row.get("rejection_reason", "")):
            assert note == "" or "(Invented example.)" in note
    # A deposit's strain states no group of its own: strain_facts reads its entry codes.
    for row in ACCEPTED:
        assert not {"risk_group", "risk_group_basis"} & set(row["strain"]), row


def test_help_builds() -> None:
    with pytest.raises(SystemExit):
        call_command("seed_dev", "--help", stdout=StringIO())


# The data file, checked without a database: the facts it states about real organisms.

SOURCE = re.compile(r"^https://(lpsn\.dsmz\.de|www\.indexfungorum\.org|api\.gbif\.org)/")


@pytest.mark.parametrize("taxon", TAXA, ids=lambda t: t["name"])
def test_every_taxon_names_its_source(taxon: dict[str, Any]) -> None:
    sources = taxon["source"]
    assert any(SOURCE.match(s) for s in sources), sources
    if taxon["ncbi"]:
        assert f"https://www.ncbi.nlm.nih.gov/Taxonomy/Browser/wwwtax.cgi?id={taxon['ncbi']}" in (
            sources
        )


@pytest.mark.rule("R-SEED-01")
def test_the_data_file_holds_no_invented_taxon_and_no_typed_classification() -> None:
    """#211: invented names live in unit test fixtures only, and a taxon row states no group,
    no entry and no restriction: the classification of a strain names entry codes."""
    names = " ".join(t["name"] for t in TAXA)
    assert not any(genus in names for genus in INVENTED_GENERA)
    for taxon in TAXA:
        assert not {"invented", "risk_group", "risk_group_source"} & set(taxon), taxon
    for row in STRAINS:
        assert "classification" in row, row["name_as_received"]
        assert not {"risk_group", "risk_group_basis"} & set(row), row["name_as_received"]
        for step in row.get("history", []):
            assert "risk_group" not in step, row["name_as_received"]


@pytest.mark.rule("R-SEED-01")
def test_every_classification_resolves_to_entries_of_the_data_files() -> None:
    """The script reads each spec against the list data: a code that does not exist, or an
    entry of another taxon, is an error here and not in a seeded database."""
    rows = [(final_taxon(r), r["classification"]) for r in STRAINS]
    rows += [(r["strain"]["taxon"], r["strain"]["classification"]) for r in ACCEPTED]
    for taxon, spec in rows:
        made = entry_seed.classify(spec, taxon)
        assert made.risk_group in (1, 2, 3), (taxon, spec)
        assert made.basis.strip(), (taxon, spec)


@pytest.mark.rule("R-RISK-10")
def test_a_group_one_strain_uses_a_standard_organism_and_says_annex_7_does_not_list_it() -> None:
    for taxon, spec in [(final_taxon(r), r["classification"]) for r in STRAINS]:
        if "standard" in spec and taxon != "Escherichia coli":
            made = entry_seed.classify(spec, taxon)
            assert (made.risk_group, made.risk_group_entry) == (1, None)
            assert "does not list" in made.basis, spec


def test_references_and_permits_are_clearly_invented() -> None:
    for lab in DATA["labs"]:
        for permit in lab["authorisations"]:
            assert "/DEV/" in permit["permit_reference"]
            if permit.get("end_reason"):
                assert "invented example" in permit["end_reason"]
    for row in STRAINS:
        for restriction in restrictions_of(row):
            assert re.search(r"invented example|/DEV/", restriction["reference"]), restriction


def test_the_strain_rows_are_valid() -> None:
    names = {t["name"] for t in TAXA}
    seen: set[tuple[str, str]] = set()
    for row in STRAINS:
        assert row["lab"] in LAB_CODES
        assert set(names_of(row)) <= names
        assert row["country_of_origin"] in COUNTRY_CODES | {""}
        assert date.fromisoformat(row["identified_on"]) <= date(2026, 10, 1)
        key = (row["lab"], row["name_as_received"])
        assert key not in seen, key
        seen.add(key)
    assert 30 <= len(STRAINS) <= 60
    assert 10 <= len([t for t in TAXA if t["rank"] == "species" and not t["accepted"]]) <= 40


# Storage.


def walk(rows: list[dict[str, Any]], parent: dict[str, Any] | None = None) -> list[tuple[Any, ...]]:
    """(parent row, row) for every unit of a lab's storage in seed_dev.json."""
    found: list[tuple[Any, ...]] = []
    for row in rows:
        found.append((parent, row))
        found += walk(row.get("children", []), row)
    return found


UNITS = [(lab["code"], parent, row) for lab in DATA["labs"] for parent, row in walk(lab["storage"])]


def test_the_storage_data_keeps_the_kind_spec_and_names_known_box_types() -> None:
    box_types = {t["name"] for t in DATA["box_types"]}
    for code, parent, row in UNITS:
        kind = UnitKind(row["kind"])
        if parent is None:
            assert not KIND_SPEC[kind].held_by and row["max_risk_group"] in (1, 2, 3), row
        else:
            assert may_hold(UnitKind(parent["kind"]), kind), (code, row)
        assert (row.get("box_type") in box_types) == (kind == UnitKind.BOX), row
    for lab in DATA["labs"]:  # every lab has a freezer or tank with a rack with a box
        pairs = {(p["kind"], row["kind"]) for p, row in walk(lab["storage"]) if p}
        assert ("rack", "box") in pairs, lab["code"]


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_it_builds_a_storage_tree_per_lab_through_the_storage_services() -> None:
    out = seed()
    assert StorageUnit.objects.count() == len(UNITS)
    assert f"Storage units: {len(UNITS)} created, 0 found." in out
    assert Counter(StorageUnit.objects.values_list("lab__code", flat=True)) == Counter(
        code for code, _, _ in UNITS
    )
    events = Counter(AuditEvent.objects.values_list("event_type", flat=True))
    assert events["storage_unit_created"] == StorageUnit.objects.count()
    assert events["box_type_created"] == BoxType.objects.count() == len(DATA["box_types"])
    assert events["storage_unit_status_changed"] == 1
    old = StorageUnit.objects.get(name="Freezer -80 old")
    assert old.status == "out_of_service"
    capped = StorageUnit.objects.get(name="Box 2, group 2 at most")
    assert may_store(unit=capped, risk_group=3).code == "risk_group_above_cap"
    assert may_store(
        unit=StorageUnit.objects.get(lab__code="REG", name="Box 1"), risk_group=3
    ).allowed


BATCHES: list[dict[str, Any]] = DATA["batches"]


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_it_preserves_batches_and_places_their_vials_through_the_lineage_services() -> None:
    out = seed()
    assert f"Batches: {len(BATCHES)} created, 0 found." in out
    assert Batch.objects.count() == len(BATCHES)
    assert Vial.objects.count() == sum(row["vial_count"] for row in BATCHES)
    # Every vial of a batch with a box was placed; the checks used some up since, and the
    # shipped requests sent some (#90): those placements are closed.
    placed = VialPlacement.objects.all()
    assert placed.count() == sum(row["vial_count"] for row in BATCHES if row["box"])
    assert set(
        placed.filter(removed_at__isnull=False).values_list("removal_reason", flat=True)
    ) <= {"consumed", "distributed"}
    for row in BATCHES:
        if not row["box"]:
            continue
        box = StorageUnit.objects.get(
            lab__code=row["lab"], name=row["box"][-1], parent__name=row["box"][-2]
        )
        assert box.placements.filter(removed_at__isnull=True).exists(), row
    # A batch of passage 1 comes from a subculture, made through its service.
    assert Passage.objects.filter(number=1, source_passage__isnull=False).count() == len(
        {(row["lab"], row["deposit"]) for row in BATCHES if row["passage"] == 1}
    )
    events = Counter(AuditEvent.objects.values_list("event_type", flat=True))
    assert events["batch_created"] == len(BATCHES)
    assert events["vial_created"] == Vial.objects.count()
    assert events["vial_placed"] == placed.count()
    from_deposits = set(Deposit.objects.filter(status="accepted").values_list("strain", flat=True))
    assert set(Vial.objects.values_list("batch__strain", flat=True)) <= from_deposits
    again = seed()
    assert f"Batches: 0 created, {len(BATCHES)} found." in again


CHECKS: list[dict[str, Any]] = DATA["checks"]


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_it_records_checks_and_releases_through_the_lineage_services() -> None:
    out = seed()
    assert f"Checks: {len(CHECKS)} created, 0 found." in out
    assert BatchCheck.objects.count() == len(CHECKS)
    assert set(BatchCheck.objects.values_list("performed_by__username", flat=True)) == {
        "bac-technician",
        "myc-technician",
    }
    statuses = {
        (b.lab.code, b.strain.name_as_received, b.number): b.status
        for b in Batch.objects.filter(lab__code__in=["BAC", "MYC"]).select_related("strain")
    }
    assert statuses == {
        ("BAC", "Bacillus subtilis 168 DEP-1", 1): BatchStatus.RELEASED,
        ("BAC", "Bacillus subtilis 168 DEP-1", 2): BatchStatus.RELEASED,
        ("BAC", "Bacillus subtilis 168 DEP-1", 3): BatchStatus.PENDING_CHECK,
        ("BAC", "Clostridium perfringens DEP-8", 1): BatchStatus.RELEASED,
        ("MYC", "Saccharomyces cerevisiae DEP-5", 1): BatchStatus.ON_HOLD,
        ("MYC", "Saccharomyces cerevisiae DEP-5", 2): BatchStatus.PENDING_CHECK,
        ("MYC", "Fusarium circinatum DEP-9", 1): BatchStatus.PENDING_CHECK,
        ("MYC", "Fusarium circinatum DEP-9", 2): BatchStatus.RELEASED,
    }
    events = Counter(AuditEvent.objects.values_list("event_type", flat=True))
    assert events["batch_check_recorded"] == len(CHECKS)
    assert events["batch_status_changed"] == 5  # four releases and the hold by a failed check
    named = {(row["lab"], row["batch"], row["vial"]) for row in CHECKS if row["vial"]}
    used = set(
        BatchCheck.objects.filter(vial__isnull=False).values_list(
            "lab__code", "batch__number", "vial__seq"
        )
    )
    assert used == named
    assert set(Vial.objects.filter(checks__isnull=False).values_list("status", flat=True)) == {
        "consumed"
    }
    again = seed()
    assert f"Checks: 0 created, {len(CHECKS)} found." in again
    assert (
        Counter(AuditEvent.objects.values_list("event_type", flat=True))["batch_status_changed"]
        == 5
    )


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_it_seeds_media_and_growth_conditions_through_the_growth_services() -> None:
    out = seed()
    media = DATA["media"]
    assert f"Media: {len(media)} created, 0 found." in out
    assert GrowthMedium.objects.count() == len(media)
    retired = {row["name"] for row in media if row.get("retire_reason")}
    assert (
        set(GrowthMedium.objects.filter(retired_at__isnull=False).values_list("name", flat=True))
        == retired
    )
    # A strain is grown as its history says; its passage 0 predates that and records nothing.
    cerea = Strain.objects.get(name_as_received="Saccharomyces cerevisiae DEP-5")
    assert cerea.growth_medium is not None
    assert (cerea.growth_medium.name, cerea.growth_temperature_low_c, cerea.growth_atmosphere) == (
        "Malt extract agar",
        25,
        "aerobic",
    )
    zero, one = cerea.passages.order_by("number")
    assert zero.growth_medium is None
    # The subculture batch records its own conditions, not the strain's.
    assert one.growth_medium is not None
    assert (one.growth_medium.name, one.growth_temperature_low_c) == ("Potato dextrose agar", 22)
    # A real taxon gets none: no citable type-strain entry was checked for it.
    real = Strain.objects.get(name_as_received="Bacillus subtilis 168 DEP-1")
    assert real.growth_medium is None
    assert not any(
        row["lab"] == "BAC" and "growth" in row
        for row in DEPOSITS
        if row["name_as_received"].startswith("Bacillus")
    )
    assert AuditEvent.objects.filter(event_type="strain_growth_changed").exists()
    again = seed()
    assert f"Media: 0 created, {len(media)} found." in again


def test_every_check_names_a_listed_batch_and_a_vial_it_has() -> None:
    batches: dict[tuple[str, str], list[dict[str, Any]]] = {
        (row["lab"], row["deposit"]): [] for row in BATCHES
    }
    for row in BATCHES:
        batches[(row["lab"], row["deposit"])].append(row)
    for row in [*CHECKS, *DATA["releases"]]:
        listed = batches[(row["lab"], row["deposit"])]
        assert 1 <= row["batch"] <= len(listed), row
    for row in CHECKS:
        batch = batches[(row["lab"], row["deposit"])][row["batch"] - 1]
        assert row["checked_on"] >= batch["preserved_on"], row
        assert row["vial"] is None or 1 <= row["vial"] <= batch["vial_count"], row
        # A check names no real organism's result as a fact: a failure says it is invented.
        if row["result"] == "fail":
            assert "(Invented example.)" in row["note"], row


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_the_regulated_lab_has_masked_vials_and_one_holder_of_the_grant() -> None:
    seed()
    reg = Lab.objects.get(code="REG")
    regulated = Vial.objects.filter(lab=reg, batch__strain__restrictions__ended_at__isnull=True)
    assert regulated.exists()
    (grant,) = LocationGrant.objects.filter(lab=reg, revoked_at__isnull=True)
    assert grant.user.username == "reg-manager"
    assert "(invented example)" in grant.reason
    seed()
    assert LocationGrant.objects.filter(lab=reg).count() == 1


def test_every_batch_names_an_accepted_deposit_and_a_box_of_its_lab() -> None:
    accepted = {(row["lab"], row["name_as_received"]) for row in ACCEPTED}
    boxes = {(code, *path) for code, *path in _box_paths()}
    for row in BATCHES:
        assert (row["lab"], row["deposit"]) in accepted, row
        assert row["box"] is None or (row["lab"], *row["box"]) in boxes, row


def _box_paths() -> list[tuple[str, ...]]:
    found: list[tuple[str, ...]] = []

    def walk(code: str, units: list[dict[str, Any]], above: tuple[str, ...]) -> None:
        for unit in units:
            path = (*above, unit["name"])
            if unit["kind"] == "box":
                found.append((code, *path))
            walk(code, unit.get("children", []), path)

    for lab in DATA["labs"]:
        walk(lab["code"], lab["storage"], ())
    return found


@pytest.mark.django_db
@pytest.mark.usefixtures("env")
def test_every_handler_of_a_rat_lab_holds_a_rat_training() -> None:
    """#397: the people with access to a lab's RAT are its handlers, the extra members included
    (dev-two-labs in BAC, reg-deputy in REG): each holds a RAT security training that counts
    today, so no manager's Home lists one whose RAT work stopped."""
    seed()
    today = permit_today()
    labs_with_rat = set(
        StrainRestriction.objects.filter(
            ended_at__isnull=True, kind=RestrictionKind.CZ_RAT
        ).values_list("strain__lab__code", flat=True)
    )
    assert {"BAC", "REG"} <= labs_with_rat
    for username, code in ((TWO_LABS, "BAC"), ("reg-deputy", "REG")):
        lab = Lab.objects.get(code=code)
        user = User.objects.get(username=username)
        assert is_trained(user=user, lab_id=lab.pk, day=today, kind=TrainingKind.RAT_SECURITY)
    for code in labs_with_rat:
        manager = access_for(User.objects.get(username=lab_username(code, Role.MANAGER)))
        stopped = [
            item.subject
            for group in waiting(access=manager)
            if group.kind == "rat_work_stopped"
            for item in group.items
        ]
        assert stopped == [], code
