"""Strains change only through the services: numbering under the lab lock, the biosafety
gates, the identification history, one event per call that names its strain, and refusals
that change nothing and record nothing."""

import uuid
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import pytest
from django.db.models import Model
from django.utils import timezone
from model_bakery import baker

from cultures.audit.context import AuditContext, MissingAuditContext
from cultures.audit.models import AuditEvent, RowChange
from cultures.biosafety import services as biosafety_services
from cultures.biosafety.models import (
    AuthorisationKind,
    DiagnosticDesignation,
    GmoAuthorisation,
    GmoAuthorisationKind,
    GmoOrganism,
    HealthNotice,
    LabGmo,
    RatNotice,
    RestrictionKind,
)
from cultures.biosafety.policy import (
    AgentEntryRequired,
    AgentNotCovered,
    AuthorisationRequired,
    DiagnosticCultureOverdue,
    DiagnosticDesignationRequired,
    GmoAuthorisationRequired,
    HealthNoticeRequired,
    NoticeRequired,
    permit_today,
)
from cultures.core.exceptions import DomainError, Forbidden, RuleViolation
from cultures.deposits import services as deposits
from cultures.deposits.models import Condition, Deposit, DepositStatus
from cultures.deposits.tests.support import JANA
from cultures.growth.services import Growth
from cultures.labs.access import Access, access_for
from cultures.labs.models import Lab, Membership, Workplace
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import member_of
from cultures.labs.tests.test_lock_invariant import public_services
from cultures.strains import services
from cultures.strains.models import (
    DeaccessionCause,
    Pathogenicity,
    RestrictionEndProposal,
    RiskGroupProposal,
    Strain,
    StrainCounter,
    StrainDeaccessionProposal,
    StrainIdentification,
    StrainRestriction,
    StrainStatus,
)
from cultures.strains.services import RestrictionInput
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .conftest import (
    ACCESSION_BASIS,
    DUAL_USE,
    GMO,
    QUARANTINE,
    VRAT,
    MakeStrain,
    end_restriction,
    make_permit,
    new_strain,
)

pytestmark = pytest.mark.django_db
REASON = "16S sequence of the deposit differs"

TABLES: tuple[type[Model], ...] = (
    Strain,
    StrainCounter,
    StrainIdentification,
    StrainRestriction,
    RestrictionEndProposal,
    StrainDeaccessionProposal,
)


def snapshot() -> tuple[Any, ...]:
    """Every strain table, every event and every row change: a refusal leaves all as they were."""
    rows = tuple(list(model._default_manager.order_by("pk").values()) for model in TABLES)
    return (*rows, AuditEvent.objects.count(), RowChange.objects.count())


def refused(
    error: type[DomainError], code: str, call: Callable[[], object], attr: str | None = None
) -> DomainError:
    before = snapshot()
    with pytest.raises(error) as raised:
        call()
    assert (raised.value.code, raised.value.attr) == (code, attr)
    assert snapshot() == before
    return raised.value


def create(access: Access, lab: Lab, taxon: Taxon, **changes: Any) -> Strain:
    return services.strain_create(access=access, lab=lab, data=new_strain(taxon, **changes))


# Accession.


def test_a_curator_accessions_a_strain_with_its_first_identification(
    as_curator: AuditContext, curator: User, curator_access: Access, lab: Lab, exempli: Taxon
) -> None:
    strain = create(
        curator_access,
        lab,
        exempli,
        name_as_received="  Testella  exempli T1 ",
        risk_group=2,
        animal_pathogenicity=Pathogenicity.NONE_KNOWN,
        plant_pathogenicity=Pathogenicity.UNKNOWN,
        isolation_source="garden soil",
        country_of_origin="CZ",
        isolation_date="2019-05",
        restrictions=[DUAL_USE],
    )
    strain.refresh_from_db()
    assert (strain.accession_number, strain.accession_seq, strain.status) == (
        "MYC 1",
        1,
        StrainStatus.ACTIVE,
    )
    assert (strain.name_as_received, strain.taxon, strain.risk_group) == (
        "Testella exempli T1",
        exempli,
        2,
    )
    assert (strain.country_of_origin, strain.isolation_date, strain.isolation_source) == (
        "CZ",
        "2019-05",
        "garden soil",
    )
    (identification,) = StrainIdentification.objects.filter(strain=strain)
    assert (
        identification.taxon,
        identification.is_current,
        identification.method,
        identification.reason,
    ) == (
        exempli,
        True,
        "16S rRNA gene sequence",
        "Identification at accession",
    )
    assert identification.lab_id == lab.pk
    (restriction,) = StrainRestriction.objects.filter(strain=strain)
    assert (restriction.kind, restriction.reference, restriction.act, restriction.lab_id) == (
        "dual_use",
        "1C351.c",
        "(EU) 2025/2003",
        lab.pk,
    )
    event = AuditEvent.objects.get()
    assert (event.event_type, event.actor, event.lab, event.strain_id, event.subject_id) == (
        "strain_created",
        curator,
        lab,
        strain.public_id,
        strain.public_id,
    )
    assert event.changes == {
        "accession_number": [None, "MYC 1"],
        "status": [None, "active"],
        "name_as_received": [None, "Testella exempli T1"],
        "taxon": [None, str(exempli.public_id)],
        "risk_group": [None, 2],
        # #169: the accession says what the group rests on, and on no list entry here.
        "risk_group_basis": [None, ACCESSION_BASIS],
        "risk_group_entry": [None, None],
        "animal_pathogenicity": [None, "none_known"],
        "plant_pathogenicity": [None, "unknown"],
        "isolation_source": [None, "garden soil"],
        "country_of_origin": [None, "CZ"],
        "isolation_date": [None, "2019-05"],
        "former_number": [None, ""],
        "identification": [
            None,
            {
                "public_id": str(identification.public_id),
                "identified_on": "2026-01-10",
                "method": "16S rRNA gene sequence",
            },
        ],
        "restrictions": [
            None,
            [
                {
                    "kind": "dual_use",
                    "reference": "1C351.c",
                    "act": "(EU) 2025/2003",
                    "gmo_category": None,
                }
            ],
        ],
    }


def test_numbers_follow_each_other_per_lab_and_carry_the_lab_code(
    make_strain: MakeStrain, other_lab: Lab, outsider: User
) -> None:
    numbers = [make_strain().accession_number for _ in range(3)]
    assert numbers == ["MYC 1", "MYC 2", "MYC 3"]
    assert make_strain(lab=other_lab, actor=outsider).accession_number == "BAC 1"
    assert dict(StrainCounter.objects.values_list("lab__code", "last_seq")) == {"MYC": 3, "BAC": 1}


def test_a_number_is_never_given_again(make_strain: MakeStrain, lab: Lab) -> None:
    """Even after the counter row is gone (by SQL, say), the unique sequence refuses a reuse."""
    make_strain()
    StrainCounter.objects.filter(lab=lab).update(last_seq=0)
    before = snapshot()
    with pytest.raises(services.AccessionTaken):
        make_strain()
    assert snapshot() == before


def test_a_refused_accession_burns_no_number(
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    exempli: Taxon,
    make_strain: MakeStrain,
) -> None:
    with pytest.raises(AuthorisationRequired):
        create(curator_access, lab, exempli, restrictions=[VRAT])
    assert make_strain().accession_number == "MYC 1"


@pytest.mark.parametrize("risk_group", [4])
@pytest.mark.rule("R-RISK-02")
def test_a_risk_group_4_agent_is_refused_on_its_field(
    as_curator: AuditContext, curator_access: Access, lab: Lab, exempli: Taxon, risk_group: int
) -> None:
    error = refused(
        services.RiskGroupRefused,
        "risk_group_4_refused",
        lambda: create(curator_access, lab, exempli, risk_group=risk_group),
        attr="risk_group",
    )
    assert error.status_code == 400
    assert not StrainCounter.objects.exists()


@pytest.mark.parametrize(
    ("changes", "attr"),
    [
        ({"name_as_received": "   "}, "name_as_received"),
        ({"identification_method": ""}, "identification_method"),
        ({"risk_group": 0}, "risk_group"),
        ({"identified_on": date(2999, 1, 1)}, "identified_on"),
        ({"country_of_origin": "XK"}, "country_of_origin"),
        ({"isolation_date": "2019-13"}, "isolation_date"),
        ({"isolation_date": "2019-02-30"}, "isolation_date"),
        ({"isolation_date": "2999"}, "isolation_date"),
        (
            {"restrictions": [RestrictionInput(RestrictionKind.DUAL_USE, "1C351.c")]},
            "restrictions.0.act",
        ),
        (
            {
                "restrictions": [
                    DUAL_USE,
                    RestrictionInput(RestrictionKind.DUAL_USE, "2B352", act="(EU) 2025/2003"),
                ]
            },
            "restrictions.1.reference",
        ),
        (
            {
                "restrictions": [
                    RestrictionInput(RestrictionKind.GMO, "S. cerevisiae BY4741 (test GMO)")
                ]
            },
            "restrictions.0.gmo_category",
        ),
        (
            {"restrictions": [RestrictionInput(RestrictionKind.CZ_RAT, "x", gmo_category=2)]},
            "restrictions.0.gmo_category",
        ),
        (
            {"restrictions": [RestrictionInput(RestrictionKind.CZ_RAT, "x", act="(EU) 2025/2003")]},
            "restrictions.0.act",
        ),
        (
            {"restrictions": [RestrictionInput(RestrictionKind.CZ_RAT, "  ")]},
            "restrictions.0.reference",
        ),
        (
            {
                "restrictions": [
                    GMO,
                    RestrictionInput(
                        RestrictionKind.GMO, "e. coli k-12 PUC19 (TEST GMO)", gmo_category=2
                    ),
                ]
            },
            "restrictions.1.reference",
        ),
        ({"restrictions": [GMO] * 11}, "restrictions"),
        # #182: a GMO is picked from the lab's list.
        (
            {"restrictions": [RestrictionInput(RestrictionKind.GMO, "  ", gmo_category=1)]},
            "restrictions.0.gmo",
        ),
        (
            {
                "restrictions": [
                    RestrictionInput(RestrictionKind.GMO, "Not on the list", gmo_category=1)
                ]
            },
            "restrictions.0.gmo",
        ),
        (
            {
                "restrictions": [
                    RestrictionInput(RestrictionKind.GMO, "", gmo_category=1, gmo=uuid.UUID(int=7))
                ]
            },
            "restrictions.0.gmo",
        ),
    ],
)
def test_bad_input_is_a_field_error_and_changes_nothing(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    exempli: Taxon,
    changes: dict[str, Any],
    attr: str,
) -> None:
    refused(
        services.InvalidStrain,
        "invalid",
        lambda: create(curator_access, lab, exempli, **changes),
        attr=attr,
    )


# The permit gate (ADR 0009, Lab authorisation).


@pytest.mark.parametrize(
    ("restriction", "kind"),
    [(VRAT, AuthorisationKind.CZ_VRAT), (QUARANTINE, AuthorisationKind.QUARANTINE_PEST)],
)
@pytest.mark.rule("R-PERMIT-01", "R-PERMIT-02")
def test_a_vrat_or_quarantine_strain_enters_with_a_valid_permit(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    exempli: Taxon,
    restriction: RestrictionInput,
    kind: AuthorisationKind,
) -> None:
    make_permit(lab, kind)
    strain = create(curator_access, lab, exempli, restrictions=[restriction])
    assert StrainRestriction.objects.get(strain=strain).kind == kind


@pytest.mark.parametrize(
    "permit",
    [
        "none",
        "expired",
        "not_yet",
        "ended",
        "other_kind",
        "other_lab",
    ],
)
@pytest.mark.rule("R-PERMIT-02")
def test_without_a_valid_permit_of_its_kind_in_its_lab_the_strain_is_refused(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    other_lab: Lab,
    exempli: Taxon,
    permit: str,
) -> None:
    today = permit_today()
    match permit:
        case "expired":
            make_permit(lab, AuthorisationKind.CZ_VRAT, expires_on=today - timedelta(days=1))
        case "not_yet":
            make_permit(lab, AuthorisationKind.CZ_VRAT, valid_from=today + timedelta(days=1))
        case "ended":
            make_permit(lab, AuthorisationKind.CZ_VRAT, ended_on=today, end_reason="revoked")
        case "other_kind":
            make_permit(lab, AuthorisationKind.QUARANTINE_PEST)
        case "other_lab":
            make_permit(other_lab, AuthorisationKind.CZ_VRAT)
        case _:
            pass
    error = refused(
        AuthorisationRequired,
        "lab_authorisation_required",
        lambda: create(curator_access, lab, exempli, restrictions=[DUAL_USE, VRAT]),
        attr="restrictions.1.kind",
    )
    assert error.status_code == 422


@pytest.mark.rule("R-PERMIT-03")
def test_kinds_without_a_permit_need_none(
    as_curator: AuditContext, curator_access: Access, lab: Lab, exempli: Taxon
) -> None:
    rat = RestrictionInput(RestrictionKind.CZ_RAT, "annex-2 I.II 1")
    strain = create(curator_access, lab, exempli, restrictions=[rat, DUAL_USE, GMO])
    assert sorted(
        StrainRestriction.objects.filter(strain=strain).values_list("kind", flat=True)
    ) == [
        "cz_rat",
        "dual_use",
        "gmo",
    ]


# Who may write: the role in the lab as committed now, not as the request began.


@pytest.mark.parametrize("role", [Role.VIEWER, Role.TECHNICIAN])
def test_below_curator_nobody_accessions(
    *,
    as_curator: AuditContext,
    curator: User,
    curator_access: Access,
    lab: Lab,
    exempli: Taxon,
    role: Role,
) -> None:
    Membership.objects.filter(user=curator, lab=lab).update(role=role)
    refused(Forbidden, "permission_denied", lambda: create(curator_access, lab, exempli))


def test_a_curator_deactivated_meanwhile_is_refused(
    as_curator: AuditContext, curator: User, curator_access: Access, lab: Lab, exempli: Taxon
) -> None:
    User.objects.filter(pk=curator.pk).update(is_active=False)
    refused(Forbidden, "permission_denied", lambda: create(curator_access, lab, exempli))


def test_a_curator_of_another_lab_is_refused(
    as_curator: AuditContext, curator_access: Access, other_lab: Lab, exempli: Taxon
) -> None:
    refused(Forbidden, "permission_denied", lambda: create(curator_access, other_lab, exempli))


def test_the_services_need_an_audit_context(
    curator_access: Access, lab: Lab, exempli: Taxon
) -> None:
    with pytest.raises(MissingAuditContext):
        create(curator_access, lab, exempli)
    assert not Strain.objects.exists()


# Reclassification: a new identification, the old one stays as history.


def test_reclassification_adds_the_current_identification_and_moves_the_cached_taxon(
    make_strain: MakeStrain,
    as_curator: AuditContext,
    curator_access: Access,
    mockia: Taxon,
    exempli: Taxon,
) -> None:
    strain = make_strain()
    first = StrainIdentification.objects.get(strain=strain)
    services.strain_reclassify(
        access=curator_access,
        strain=strain,
        taxon=mockia,
        identified_on=date(2026, 3, 1),
        method=" MALDI-TOF  MS",
        reason=REASON,
    )
    strain.refresh_from_db()
    assert strain.taxon == mockia
    rows = list(
        StrainIdentification.objects.filter(strain=strain)
        .order_by("pk")
        .values_list("taxon", "is_current", "method", "reason")
    )
    assert rows == [
        (exempli.pk, False, "16S rRNA gene sequence", "Identification at accession"),
        (mockia.pk, True, "MALDI-TOF MS", REASON),
    ]
    event = AuditEvent.objects.filter(event_type="strain_reclassified").get()
    assert (event.strain_id, event.lab_id, event.reason) == (
        strain.public_id,
        strain.lab_id,
        REASON,
    )
    second = StrainIdentification.objects.get(strain=strain, is_current=True)
    assert event.changes == {
        "taxon": [str(exempli.public_id), str(mockia.public_id)],
        "identification": [str(first.public_id), str(second.public_id)],
        "identified_on": [None, "2026-03-01"],
        "method": [None, "MALDI-TOF MS"],
    }


def test_after_two_reclassifications_one_identification_is_current(
    make_strain: MakeStrain,
    as_curator: AuditContext,
    curator_access: Access,
    mockia: Taxon,
    exempli: Taxon,
) -> None:
    strain = make_strain()
    for taxon in (mockia, exempli):
        services.strain_reclassify(
            access=curator_access,
            strain=strain,
            taxon=taxon,
            identified_on=date(2026, 3, 1),
            method="m",
            reason=REASON,
        )
    assert StrainIdentification.objects.filter(strain=strain).count() == 3
    assert list(
        StrainIdentification.objects.filter(strain=strain, is_current=True).values_list(
            "taxon", flat=True
        )
    ) == [exempli.pk]


@pytest.mark.parametrize(
    ("changes", "error", "code", "attr"),
    [
        ({"reason": "  "}, RuleViolation, "reason_required", "reason"),
        ({"method": " "}, services.InvalidStrain, "invalid", "method"),
        ({"identified_on": date(2999, 1, 1)}, services.InvalidStrain, "invalid", "identified_on"),
    ],
)
def test_a_reclassification_needs_a_reason_a_method_and_a_past_date(
    *,
    make_strain: MakeStrain,
    as_curator: AuditContext,
    curator_access: Access,
    mockia: Taxon,
    changes: dict[str, Any],
    error: type[DomainError],
    code: str,
    attr: str,
) -> None:
    strain = make_strain()
    values: dict[str, Any] = {
        "taxon": mockia,
        "identified_on": date(2026, 3, 1),
        "method": "m",
        "reason": REASON,
        **changes,
    }
    refused(
        error,
        code,
        lambda: services.strain_reclassify(access=curator_access, strain=strain, **values),
        attr=attr,
    )


# Risk group.


@pytest.mark.rule("R-RISK-03")
def test_a_risk_group_change_records_old_new_and_the_reason(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access
) -> None:
    strain = make_strain()
    services.strain_set_risk_group(
        access=curator_access,
        strain=strain,
        risk_group=2,
        basis="NV 361/2007 Sb., Příloha 7, part A, table 1",
        reason="reassessed under 361/2007",
    )
    strain.refresh_from_db()
    assert strain.risk_group == 2
    # #174: the basis of the group now stands on the strain, with the time of the change.
    assert strain.risk_group_basis == "NV 361/2007 Sb., Příloha 7, part A, table 1"
    assert strain.risk_group_set_at is not None
    event = AuditEvent.objects.filter(event_type="strain_risk_group_changed").get()
    assert (event.changes, event.reason, event.strain_id) == (
        {
            "risk_group": [1, 2],
            "basis": [
                ACCESSION_BASIS,
                "NV 361/2007 Sb., Příloha 7, part A, table 1",
            ],
            # #169: this change rests on no list entry, and neither did the one before it.
            "basis_entry": [None, None],
        },
        "reassessed under 361/2007",
        strain.public_id,
    )


@pytest.mark.rule("R-RISK-03")
def test_the_same_risk_group_again_records_nothing(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access
) -> None:
    strain = make_strain()
    before = snapshot()
    services.strain_set_risk_group(
        access=curator_access, strain=strain, risk_group=1, basis="The same entry", reason="checked"
    )
    assert snapshot() == before


@pytest.mark.rule("R-RISK-02")
def test_a_change_to_risk_group_4_is_refused(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access
) -> None:
    strain = make_strain()
    refused(
        services.RiskGroupRefused,
        "risk_group_4_refused",
        lambda: services.strain_set_risk_group(
            access=curator_access, strain=strain, risk_group=4, basis="b", reason="x"
        ),
        attr="risk_group",
    )


@pytest.mark.rule("R-RISK-03")
def test_a_risk_group_change_needs_a_reason(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access
) -> None:
    strain = make_strain()
    refused(
        RuleViolation,
        "reason_required",
        lambda: services.strain_set_risk_group(
            access=curator_access, strain=strain, risk_group=2, basis="b", reason=" "
        ),
        attr="reason",
    )


@pytest.mark.rule("R-RISK-07")
def test_a_risk_group_change_needs_a_basis(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access
) -> None:
    """Government order 361/2007 Sb., Annex 7, Part A: an agent that is in none of the groups 2
    to 4 of the list is not thereby in group 1, so no group follows from a list alone (#174)."""
    strain = make_strain()
    refused(
        RuleViolation,
        "basis_required",
        lambda: services.strain_set_risk_group(
            access=curator_access, strain=strain, risk_group=2, basis="  ", reason="reassessed"
        ),
        attr="basis",
    )


# Restrictions after accession.


@pytest.mark.rule("R-KIND-08")
def test_a_curator_adds_a_restriction_and_it_ends_by_two_people(
    make_strain: MakeStrain,
    as_curator: AuditContext,
    curator: User,
    manager: User,
    curator_access: Access,
) -> None:
    strain = make_strain()
    added = services.strain_restriction_add(
        access=curator_access, strain=strain, restriction=DUAL_USE, reason="Annex I 2025"
    )
    ended = end_restriction(added, proposer=curator, confirmer=manager, reason="no longer listed")
    assert ended.ended_at is not None
    assert ended.end_reason == "no longer listed"
    events = list(
        AuditEvent.objects.filter(strain_id=strain.public_id)
        .order_by("pk")
        .values_list("event_type", "reason")
    )
    assert events == [
        ("strain_created", ""),
        ("strain_restriction_added", "Annex I 2025"),
        ("strain_restriction_end_proposed", "no longer listed"),
        ("strain_restriction_ended", "no longer listed"),
    ]


@pytest.mark.rule("R-PERMIT-01")
def test_an_added_vrat_restriction_needs_the_permit_too(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access, lab: Lab
) -> None:
    strain = make_strain()
    refused(
        AuthorisationRequired,
        "lab_authorisation_required",
        lambda: services.strain_restriction_add(
            access=curator_access, strain=strain, restriction=VRAT, reason="listed"
        ),
        attr="kind",
    )
    make_permit(lab, AuthorisationKind.CZ_VRAT)
    services.strain_restriction_add(
        access=curator_access, strain=strain, restriction=VRAT, reason="listed"
    )


@pytest.mark.rule("R-KIND-05")
def test_a_restriction_twice_is_a_field_error(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access
) -> None:
    strain = make_strain(restrictions=[GMO])
    same = RestrictionInput(RestrictionKind.GMO, "E. coli K-12 pUC19 (test GMO)", gmo_category=2)
    refused(
        services.InvalidStrain,
        "unique",
        lambda: services.strain_restriction_add(
            access=curator_access, strain=strain, restriction=same, reason="again"
        ),
        attr="reference",
    )


@pytest.mark.rule("R-KIND-06")
def test_a_restriction_ends_once(
    make_strain: MakeStrain,
    as_curator: AuditContext,
    curator: User,
    manager: User,
    curator_access: Access,
) -> None:
    strain = make_strain(restrictions=[GMO])
    restriction = StrainRestriction.objects.get(strain=strain)
    end_restriction(restriction, proposer=curator, confirmer=manager, reason="destroyed")
    refused(
        services.RestrictionEnded,
        "restriction_ended",
        lambda: services.strain_restriction_end_propose(
            access=curator_access, restriction=restriction, reason="again"
        ),
    )


# Every event of every strain service names its strain (ADR 0008, D13).

Scenario = Callable[[Strain, Access, Taxon], object]
LEFT = services.Deaccession(DeaccessionCause.NON_VIABLE, "no growth")
SCENARIOS: dict[str, Scenario] = {
    "strain_create": lambda strain, access, taxon: None,  # the fixture's own accession
    "strain_reclassify": lambda strain, access, taxon: services.strain_reclassify(
        access=access,
        strain=strain,
        taxon=taxon,
        identified_on=date(2026, 3, 1),
        method="m",
        reason=REASON,
    ),
    "strain_set_risk_group": lambda strain, access, taxon: services.strain_set_risk_group(
        access=access, strain=strain, risk_group=2, basis="b", reason="reassessed"
    ),
    # #174: the fixture's strain is risk group 1, so a lowering follows a raise to 2.
    "strain_risk_group_lower_propose": lambda strain, access, taxon: (
        services.strain_risk_group_lower_propose(
            access=access, strain=raised(strain, access), risk_group=1, basis="b", reason="r"
        )
    ),
    "strain_risk_group_lower_confirm": lambda strain, access, taxon: (
        services.strain_risk_group_lower_confirm(
            access=access_for(member_of(strain.lab, Role.MANAGER, "risk-confirmer")),
            strain=strain,
            proposal=lowering(strain, access).public_id,
        )
    ),
    "strain_risk_group_lower_withdraw": lambda strain, access, taxon: (
        services.strain_risk_group_lower_withdraw(
            access=access,
            strain=strain,
            proposal=lowering(strain, access).public_id,
            reason="still group 2",
        )
    ),
    "strain_set_growth": lambda strain, access, taxon: services.strain_set_growth(
        access=access, strain=strain, growth=Growth(temperature_low_c=30), reason="refined"
    ),
    "strain_restriction_add": lambda strain, access, taxon: services.strain_restriction_add(
        access=access, strain=strain, restriction=DUAL_USE, reason="listed"
    ),
    "strain_restriction_end_propose": lambda strain, access, taxon: (
        services.strain_restriction_end_propose(
            access=access, restriction=StrainRestriction.objects.get(strain=strain), reason="gone"
        )
    ),
    "strain_restriction_end_confirm": lambda strain, access, taxon: (
        services.strain_restriction_end_confirm(
            access=access_for(member_of(strain.lab, Role.MANAGER, "confirmer")),
            restriction=StrainRestriction.objects.get(strain=strain),
            proposal=proposed(strain, access).public_id,
        )
    ),
    "strain_restriction_end_withdraw": lambda strain, access, taxon: (
        services.strain_restriction_end_withdraw(
            access=access,
            restriction=StrainRestriction.objects.get(strain=strain),
            proposal=proposed(strain, access).public_id,
            reason="still listed",
        )
    ),
    # #20: the fixture's strain is regulated (GMO). One person deaccessions it once its
    # restriction ended by two people; otherwise two people deaccession it.
    "strain_deaccession": lambda strain, access, taxon: services.strain_deaccession(
        access=access,
        strain=end_restriction(
            StrainRestriction.objects.get(strain=strain),
            proposer=User.objects.get(pk=access.user.pk),
            confirmer=member_of(strain.lab, Role.MANAGER, "confirmer"),
        ).strain,
        data=LEFT,
    ),
    "strain_deaccession_propose": lambda strain, access, taxon: services.strain_deaccession_propose(
        access=access, strain=strain, data=LEFT
    ),
    "strain_deaccession_confirm": lambda strain, access, taxon: services.strain_deaccession_confirm(
        access=access_for(member_of(strain.lab, Role.MANAGER, "confirmer")),
        strain=strain,
        proposal=services.strain_deaccession_propose(
            access=access, strain=strain, data=LEFT
        ).public_id,
    ),
    "strain_deaccession_withdraw": lambda strain, access, taxon: (
        services.strain_deaccession_withdraw(
            access=access,
            strain=strain,
            proposal=services.strain_deaccession_propose(
                access=access, strain=strain, data=LEFT
            ).public_id,
            reason="it grew",
        )
    ),
}
# The scenarios that propose first: the proposal's event names the strain too.
EVENTS_OF = {
    # #183: the GMO strain's accession opens its authorisation's diary and writes an entry: two
    # events more in every scenario.
    "strain_create": 3,
    # #174: the raise to 2, then the proposal, then the service's own event.
    "strain_risk_group_lower_propose": 5,
    "strain_risk_group_lower_confirm": 6,
    "strain_risk_group_lower_withdraw": 6,
    "strain_restriction_end_confirm": 5,
    "strain_restriction_end_withdraw": 5,
    "strain_deaccession": 6,
    "strain_deaccession_confirm": 5,
    "strain_deaccession_withdraw": 5,
}


def proposed(strain: Strain, access: Access) -> RestrictionEndProposal:
    return services.strain_restriction_end_propose(
        access=access, restriction=StrainRestriction.objects.get(strain=strain), reason="gone"
    )


def raised(strain: Strain, access: Access) -> Strain:
    """The strain at risk group 2 (#174): a lowering needs a group above 1."""
    return services.strain_set_risk_group(
        access=access, strain=strain, risk_group=2, basis="b", reason="reassessed"
    )


def lowering(strain: Strain, access: Access) -> RiskGroupProposal:
    return services.strain_risk_group_lower_propose(
        access=access, strain=raised(strain, access), risk_group=1, basis="b", reason="r"
    )


def test_every_public_strain_service_has_a_strain_id_scenario() -> None:
    found = public_services(services)
    assert {"strain_create", "strain_reclassify"} <= found  # the walk found the services
    assert found - {"check_partial_date", "check_restriction", "normalised"} == set(SCENARIOS)


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_every_event_of_a_strain_service_names_its_strain(
    name: str,
    make_strain: MakeStrain,
    as_curator: AuditContext,
    curator_access: Access,
    mockia: Taxon,
) -> None:
    strain = make_strain(restrictions=[GMO])
    SCENARIOS[name](strain, curator_access, mockia)
    events = list(AuditEvent.objects.values_list("event_type", "strain_id", "lab_id"))
    assert len(events) == EVENTS_OF.get(name, 4)
    assert {(strain_id, lab_id) for _, strain_id, lab_id in events} == {
        (strain.public_id, strain.lab_id)
    }


def test_a_viewer_access_object_is_not_enough(
    make_strain: MakeStrain, viewer: User, as_curator: AuditContext, exempli: Taxon
) -> None:
    strain = make_strain()
    refused(
        Forbidden,
        "permission_denied",
        lambda: services.strain_set_risk_group(
            access=access_for(viewer), strain=strain, risk_group=2, basis="b", reason="x"
        ),
    )


# The mutation run's survivors (#308).


@pytest.mark.rule("R-KIND-05")
def test_a_restriction_twice_says_so(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access
) -> None:
    strain = make_strain(restrictions=[GMO])
    same = RestrictionInput(RestrictionKind.GMO, "E. coli K-12 pUC19 (test GMO)", gmo_category=2)
    error = refused(
        services.InvalidStrain,
        "unique",
        lambda: services.strain_restriction_add(
            access=curator_access, strain=strain, restriction=same, reason="again"
        ),
        attr="reference",
    )
    assert error.detail == "The strain has this restriction already."


@pytest.mark.rule("R-KIND-08")
def test_the_events_of_a_restriction_hold_it_whole(
    make_strain: MakeStrain,
    as_curator: AuditContext,
    curator: User,
    manager: User,
    curator_access: Access,
) -> None:
    strain = make_strain()
    added = services.strain_restriction_add(
        access=curator_access, strain=strain, restriction=DUAL_USE, reason="Annex I 2025"
    )
    values = {
        "public_id": str(added.public_id),
        "kind": "dual_use",
        "reference": "1C351.c",
        "act": "(EU) 2025/2003",
        "gmo_category": None,
    }
    event = AuditEvent.objects.get(event_type="strain_restriction_added")
    assert event.changes == {"restriction": [None, values]}
    end_restriction(added, proposer=curator, confirmer=manager, reason="no longer listed")
    ended = AuditEvent.objects.get(event_type="strain_restriction_ended")
    assert ended.changes["restriction"] == [values, None]


# #170: a permit covers the agents recorded with it.


@pytest.mark.parametrize(
    ("restriction", "kind", "other"),
    [
        (VRAT, AuthorisationKind.CZ_VRAT, "annex-1 I.II 20"),
        (QUARANTINE, AuthorisationKind.QUARANTINE_PEST, "B.2.3"),
    ],
)
@pytest.mark.rule("R-PERMIT-08")
def test_an_accession_is_refused_for_an_agent_its_lab_permit_does_not_cover(
    *,
    as_curator: AuditContext,
    curator_access: Access,
    lab: Lab,
    exempli: Taxon,
    restriction: RestrictionInput,
    kind: AuthorisationKind,
    other: str,
) -> None:
    make_permit(lab, kind, covers=[other])
    error = refused(
        AgentNotCovered,
        "agent_not_covered",
        lambda: create(curator_access, lab, exempli, restrictions=[restriction]),
        attr="restrictions.0.reference",
    )
    assert error.detail.endswith(f"of the lab covers {restriction.reference}.")
    make_permit(lab, kind, covers=[restriction.reference], permit_reference="the second")
    strain = create(curator_access, lab, exempli, restrictions=[restriction])
    assert StrainRestriction.objects.get(strain=strain).list_entry is not None


@pytest.mark.rule("R-PERMIT-08")
def test_an_added_restriction_is_refused_for_an_agent_the_permit_does_not_cover(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access, lab: Lab
) -> None:
    strain = make_strain()
    make_permit(lab, AuthorisationKind.CZ_VRAT, covers=[])
    refused(
        AgentNotCovered,
        "agent_not_covered",
        lambda: services.strain_restriction_add(
            access=curator_access, strain=strain, restriction=VRAT, reason="listed"
        ),
        attr="reference",
    )
    words = RestrictionInput(RestrictionKind.CZ_VRAT, "Příloha 1, bod 2")
    refused(
        AgentEntryRequired,
        "agent_entry_required",
        lambda: services.strain_restriction_add(
            access=curator_access, strain=strain, restriction=words, reason="listed"
        ),
        attr="reference",
    )


@pytest.mark.rule("R-GMO-01")
def test_a_gmo_restriction_points_to_the_gmo_picked_from_the_lab_list(
    as_curator: AuditContext, curator_access: Access, lab: Lab, exempli: Taxon
) -> None:
    """#182, Mirek's decision of 2026-12-03: the restriction points to the record, by its id."""
    gmo = LabGmo.objects.get(lab=lab, name="S. cerevisiae BY4741 (test GMO)")
    strain = create(
        curator_access,
        lab,
        exempli,
        restrictions=[RestrictionInput(RestrictionKind.GMO, "", gmo_category=2, gmo=gmo.public_id)],
    )
    restriction = strain.restrictions.get()
    assert (restriction.gmo_id, restriction.reference, restriction.gmo_category) == (
        gmo.pk,
        "S. cerevisiae BY4741 (test GMO)",
        2,
    )


# A restriction added after accession passes the RAT notice and the GMO authorisation gates
# (#181, #182), and the diagnostic culture's 30 days count from the deposit's received day.

TETANI = "annex-2 I.II 3"


def _without_rat_notice(lab: Lab) -> None:
    RatNotice.objects.filter(lab=lab).update(ended_on=permit_today(), end_reason="ended in test")


def _designated(lab: Lab) -> None:
    DiagnosticDesignation.objects.create(
        lab=lab,
        workplace=Workplace.objects.get(lab=lab),
        basis="Reference laboratory by decision (invented example).",
        valid_from=date(2020, 1, 1),
    )


def _received(access: Access, strain: Strain, days_ago: int) -> None:
    """The strain's deposit, received `days_ago` Czech days ago."""
    depositor = deposits.depositor_create(
        access=access, lab=strain.lab, contact=JANA, institution=""
    )
    baker.make(
        Deposit,
        lab=strain.lab,
        depositor=depositor,
        strain=strain,
        status=DepositStatus.ACCEPTED,
        condition=Condition.INTACT,
        decided_at=timezone.now(),
        received_on=permit_today() - timedelta(days=days_ago),
    )


def _rat(diagnostic: bool) -> RestrictionInput:
    return RestrictionInput(RestrictionKind.CZ_RAT, TETANI, diagnostic_culture=diagnostic)


def _add(access: Access, strain: Strain, restriction: RestrictionInput) -> StrainRestriction:
    return services.strain_restriction_add(
        access=access, strain=strain, restriction=restriction, reason="listed"
    )


@pytest.mark.rule("R-RAT-01")
def test_an_added_rat_needs_the_labs_notice(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access, lab: Lab
) -> None:
    strain = make_strain()
    _without_rat_notice(lab)
    _designated(lab)
    _received(curator_access, strain, 2)
    # Designated and received two days ago, but not a diagnostic culture: the notice is needed.
    refused(
        NoticeRequired,
        "rat_notice_required",
        lambda: _add(curator_access, strain, _rat(False)),
        "reference",
    )


@pytest.mark.rule("R-RAT-03")
def test_an_added_diagnostic_culture_needs_a_designated_workplace(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access, lab: Lab
) -> None:
    strain = make_strain()
    _without_rat_notice(lab)
    _received(curator_access, strain, 2)
    refused(
        DiagnosticDesignationRequired,
        "diagnostic_designation_required",
        lambda: _add(curator_access, strain, _rat(True)),
        "diagnostic_culture",
    )


@pytest.mark.rule("R-RAT-03")
def test_an_added_diagnostic_culture_counts_its_30_days_from_the_deposit(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access, lab: Lab
) -> None:
    _without_rat_notice(lab)
    _designated(lab)
    fresh = make_strain()
    _received(curator_access, fresh, 29)
    added = _add(curator_access, fresh, _rat(True))
    assert added.diagnostic_culture is True
    old = make_strain()
    _received(curator_access, old, 30)
    overdue = refused(
        DiagnosticCultureOverdue,
        "diagnostic_culture_overdue",
        lambda: _add(curator_access, old, _rat(True)),
        "reference",
    )
    until = (permit_today() - timedelta(days=1)).isoformat()
    assert overdue.detail == (
        f"This culture from a diagnostic sample was held without a notice until {until}:"
        " destroy it, ship it or notify SÚJB."
    )


@pytest.mark.rule("R-GMO-01")
def test_an_added_gmo_needs_an_authorisation_naming_it_and_keeps_its_gmo(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access, lab: Lab
) -> None:
    strain = make_strain()
    LabGmo.objects.create(lab=lab, name="Unlisted GMO (invented example)")
    unlisted = RestrictionInput(
        RestrictionKind.GMO, "Unlisted GMO (invented example)", gmo_category=1
    )
    error = refused(
        GmoAuthorisationRequired,
        "gmo_authorisation_required",
        lambda: _add(curator_access, strain, unlisted),
        "gmo",
    )
    assert error.detail == (
        "No GMO authorisation of the lab names Unlisted GMO (invented example) at any workplace."
    )
    added = _add(curator_access, strain, GMO)
    assert added.gmo_id == LabGmo.objects.get(lab=lab, name=GMO.reference).pk


@pytest.mark.rule("R-GMO-01")
def test_an_added_gmo_above_the_category_it_is_named_with_is_refused(
    make_strain: MakeStrain, as_curator: AuditContext, curator_access: Access, lab: Lab
) -> None:
    strain = make_strain()
    low = LabGmo.objects.create(lab=lab, name="Low GMO (invented example)")
    notice = GmoAuthorisation.objects.create(
        lab=lab,
        workplace=Workplace.objects.get(lab=lab),
        kind=GmoAuthorisationKind.NOTIFICATION,
        category=1,
        reference="MŽP low (invented example)",
        filed_on=date(2020, 1, 1),
    )
    GmoOrganism.objects.create(authorisation=notice, gmo=low, category=1, added_on=date(2020, 1, 1))
    above = RestrictionInput(RestrictionKind.GMO, low.name, gmo_category=2)
    error = refused(
        GmoAuthorisationRequired,
        "gmo_authorisation_required",
        lambda: _add(curator_access, strain, above),
        "gmo",
    )
    assert str(error.detail).startswith("Low GMO (invented example) is of risk category 2")


# #184: the notice to the public health authority (act 258/2000 Sb., § 41(1)).


@pytest.mark.rule("R-KHS-01")
def test_an_accession_of_group_2_needs_the_labs_health_notice(
    as_curator: AuditContext, curator_access: Access, lab: Lab, exempli: Taxon
) -> None:
    for notice in HealthNotice.objects.filter(lab=lab):
        biosafety_services.health_notice_end(
            notice=notice, ended_on=date(2020, 1, 1), reason="Entered in error."
        )
    error = refused(
        HealthNoticeRequired,
        "health_notice_required",
        lambda: create(curator_access, lab, exempli, risk_group=2),
        "risk_group",
    )
    assert error.detail == (
        "No notice of the lab to the public health authority covers risk group 2 at any workplace."
    )
    assert create(curator_access, lab, exempli, risk_group=1).risk_group == 1
