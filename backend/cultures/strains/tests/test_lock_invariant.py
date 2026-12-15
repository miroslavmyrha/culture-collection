"""Every public service of cultures.strains and cultures.biosafety takes the lab lock first.

Each one has a scenario here, run with the SQL captured, or a reviewed exemption. The
captured SQL must show the lab row locked (SELECT ... FROM "labs_lab" ... FOR UPDATE)
before the service reads the actor's role (labs_membership), the lab's permits
(biosafety_labauthorisation) or the counter (strains_straincounter), and before its
first write to a strains or biosafety table. A new service fails until someone puts it on
one side. SQL is text: the thread race in test_concurrency.py proves what PostgreSQL does.
"""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cultures.audit.context import AuditContext
from cultures.biosafety import services as biosafety
from cultures.biosafety.models import (
    AuthorisationKind,
    DiagnosticDesignation,
    GmoAuthorisation,
    GmoPermitRenewal,
    HealthNotice,
    QuantityUnit,
    RatNotice,
)
from cultures.growth.services import Growth
from cultures.labs.access import Access, access_for
from cultures.labs.models import Lab, Workplace
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import member_of
from cultures.labs.tests.test_lock_invariant import first, locks, public_services
from cultures.strains import services as strains
from cultures.strains.models import DeaccessionCause, Strain, StrainRestriction
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .conftest import DUAL_USE, GMO, MakeStrain, make_permit, new_strain

pytestmark = pytest.mark.django_db

Fixtures = tuple[Lab, Access, Taxon, MakeStrain]
Scenario = Callable[[Fixtures], Callable[[], object]]


def strain_create(f: Fixtures) -> Callable[[], object]:
    lab, access, taxon, _ = f
    return lambda: strains.strain_create(
        access=access, lab=lab, data=new_strain(taxon, restrictions=[DUAL_USE])
    )


def strain_reclassify(f: Fixtures) -> Callable[[], object]:
    _, access, taxon, make = f
    strain = make()
    return lambda: strains.strain_reclassify(
        access=access,
        strain=strain,
        taxon=taxon,
        identified_on=date(2026, 2, 1),
        method="m",
        reason="r",
    )


def strain_set_risk_group(f: Fixtures) -> Callable[[], object]:
    _, access, _, make = f
    strain = make()
    return lambda: strains.strain_set_risk_group(
        access=access, strain=strain, risk_group=2, basis="b", reason="r"
    )


def _raised(f: Fixtures) -> Strain:
    """A strain at risk group 2, so there is a group to lower (#174)."""
    _, access, _, make = f
    strain = make()
    return strains.strain_set_risk_group(
        access=access, strain=strain, risk_group=2, basis="b", reason="r"
    )


def strain_risk_group_lower_propose(f: Fixtures) -> Callable[[], object]:
    strain = _raised(f)
    return lambda: strains.strain_risk_group_lower_propose(
        access=f[1], strain=strain, risk_group=1, basis="b", reason="r"
    )


def _risk_group_proposed(f: Fixtures) -> tuple[Strain, UUID]:
    strain = _raised(f)
    proposal = strains.strain_risk_group_lower_propose(
        access=f[1], strain=strain, risk_group=1, basis="b", reason="r"
    )
    return strain, proposal.public_id


def strain_risk_group_lower_confirm(f: Fixtures) -> Callable[[], object]:
    strain, proposal = _risk_group_proposed(f)
    confirmer = access_for(member_of(f[0], Role.MANAGER, "risk-confirmer"))
    return lambda: strains.strain_risk_group_lower_confirm(
        access=confirmer, strain=strain, proposal=proposal
    )


def strain_risk_group_lower_withdraw(f: Fixtures) -> Callable[[], object]:
    strain, proposal = _risk_group_proposed(f)
    return lambda: strains.strain_risk_group_lower_withdraw(
        access=f[1], strain=strain, proposal=proposal, reason="r"
    )


def strain_set_growth(f: Fixtures) -> Callable[[], object]:
    _, access, _, make = f
    strain = make()
    return lambda: strains.strain_set_growth(
        access=access, strain=strain, growth=Growth(temperature_low_c=30), reason="r"
    )


def strain_restriction_add(f: Fixtures) -> Callable[[], object]:
    _, access, _, make = f
    strain = make()
    return lambda: strains.strain_restriction_add(
        access=access, strain=strain, restriction=GMO, reason="r"
    )


def strain_restriction_end_propose(f: Fixtures) -> Callable[[], object]:
    _, access, _, make = f
    restriction = StrainRestriction.objects.get(strain=make(restrictions=[GMO]))
    return lambda: strains.strain_restriction_end_propose(
        access=access, restriction=restriction, reason="r"
    )


def _proposed(f: Fixtures) -> tuple[StrainRestriction, UUID]:
    _, access, _, make = f
    restriction = StrainRestriction.objects.get(strain=make(restrictions=[GMO]))
    proposal = strains.strain_restriction_end_propose(
        access=access, restriction=restriction, reason="r"
    )
    return restriction, proposal.public_id


def strain_restriction_end_confirm(f: Fixtures) -> Callable[[], object]:
    restriction, proposal = _proposed(f)
    confirmer = access_for(member_of(f[0], Role.MANAGER, "confirmer"))
    return lambda: strains.strain_restriction_end_confirm(
        access=confirmer, restriction=restriction, proposal=proposal
    )


def strain_restriction_end_withdraw(f: Fixtures) -> Callable[[], object]:
    restriction, proposal = _proposed(f)
    return lambda: strains.strain_restriction_end_withdraw(
        access=f[1], restriction=restriction, proposal=proposal, reason="r"
    )


DEAD = strains.Deaccession(DeaccessionCause.NON_VIABLE, "r")


def strain_deaccession(f: Fixtures) -> Callable[[], object]:
    _, access, _, make = f
    strain = make()
    return lambda: strains.strain_deaccession(access=access, strain=strain, data=DEAD)


def strain_deaccession_propose(f: Fixtures) -> Callable[[], object]:
    _, access, _, make = f
    strain = make(restrictions=[GMO])
    return lambda: strains.strain_deaccession_propose(access=access, strain=strain, data=DEAD)


def _deaccession_proposed(f: Fixtures) -> tuple[Strain, UUID]:
    _, access, _, make = f
    strain = make(restrictions=[GMO])
    proposal = strains.strain_deaccession_propose(access=access, strain=strain, data=DEAD)
    return strain, proposal.public_id


def strain_deaccession_confirm(f: Fixtures) -> Callable[[], object]:
    strain, proposal = _deaccession_proposed(f)
    confirmer = access_for(member_of(f[0], Role.MANAGER, "confirmer"))
    return lambda: strains.strain_deaccession_confirm(
        access=confirmer, strain=strain, proposal=proposal
    )


def strain_deaccession_withdraw(f: Fixtures) -> Callable[[], object]:
    strain, proposal = _deaccession_proposed(f)
    return lambda: strains.strain_deaccession_withdraw(
        access=f[1], strain=strain, proposal=proposal, reason="r"
    )


def authorisation_create(f: Fixtures) -> Callable[[], object]:
    lab = f[0]
    return lambda: biosafety.authorisation_create(
        lab=lab,
        kind=AuthorisationKind.CZ_VRAT,
        permit_reference="P/1",
        valid_from=date(2026, 1, 1),
        expires_on=None,
    )


def authorisation_end(f: Fixtures) -> Callable[[], object]:
    permit = make_permit(f[0], AuthorisationKind.CZ_VRAT)
    return lambda: biosafety.authorisation_end(
        authorisation=permit, ended_on=date(2026, 5, 1), reason="r"
    )


def rat_notice_create(f: Fixtures) -> Callable[[], object]:
    lab = f[0]
    place = Workplace.objects.get(lab=lab)
    return lambda: biosafety.rat_notice_create(
        lab=lab,
        workplace=place,
        notified_on=date(2026, 1, 1),
        reference="RAT/1",
        agents=["annex-2 I.II 3"],
    )


def rat_notice_end(f: Fixtures) -> Callable[[], object]:
    notice = RatNotice.objects.filter(lab=f[0]).first()
    assert notice is not None
    return lambda: biosafety.rat_notice_end(notice=notice, ended_on=date(2026, 5, 1), reason="r")


def health_notice_create(f: Fixtures) -> Callable[[], object]:
    lab = f[0]
    place = Workplace.objects.get(lab=lab)
    return lambda: biosafety.health_notice_create(
        lab=lab,
        workplace=place,
        notified_on=date(2026, 1, 1),
        reference="KHS/1",
        authority="KHS",
        highest_group=2,
    )


def health_notice_end(f: Fixtures) -> Callable[[], object]:
    notice = HealthNotice.objects.filter(lab=f[0]).first()
    assert notice is not None
    return lambda: biosafety.health_notice_end(notice=notice, ended_on=date(2026, 5, 1), reason="r")


def diagnostic_designation_create(f: Fixtures) -> Callable[[], object]:
    lab = f[0]
    place = Workplace.objects.get(lab=lab)
    return lambda: biosafety.diagnostic_designation_create(
        lab=lab, workplace=place, basis="Reference laboratory", valid_from=date(2026, 1, 1)
    )


def diagnostic_designation_end(f: Fixtures) -> Callable[[], object]:
    made = DiagnosticDesignation.objects.create(
        lab=f[0],
        workplace=Workplace.objects.get(lab=f[0]),
        basis="Reference laboratory",
        valid_from=date(2026, 1, 1),
    )
    return lambda: biosafety.diagnostic_designation_end(
        designation=made, ended_on=date(2026, 5, 1), reason="r"
    )


def _gmo_notification(lab: Lab, category: int = 1) -> GmoAuthorisation:
    return biosafety.gmo_authorisation_create(
        lab=lab,
        workplace=Workplace.objects.get(lab=lab),
        data=biosafety.NewGmoAuthorisation(
            kind="notification",
            category=category,
            reference=f"MŽP/{category}",
            filed_on=date(2026, 1, 1),
            organisms=[biosafety.NewGmo("Lock GMO", category)],
        ),
    )


def gmo_authorisation_create(f: Fixtures) -> Callable[[], object]:
    return lambda: _gmo_notification(f[0])


def gmo_authorisation_end(f: Fixtures) -> Callable[[], object]:
    made = _gmo_notification(f[0])
    return lambda: biosafety.gmo_authorisation_end(
        authorisation=made, ended_on=date(2026, 5, 1), reason="r"
    )


def gmo_organism_add(f: Fixtures) -> Callable[[], object]:
    made = _gmo_notification(f[0])
    return lambda: biosafety.gmo_organism_add(
        authorisation=made, name="Added GMO", risk_assessment="RA/1", added_on=date(2026, 2, 1)
    )


def _gmo_permit(lab: Lab) -> GmoAuthorisation:
    permit = GmoAuthorisation.objects.filter(lab=lab, kind="permit").first()
    assert permit is not None  # the test lab's (labs.tests.conftest.authorise_test_gmos)
    return permit


def gmo_permit_renewal_request(f: Fixtures) -> Callable[[], object]:
    permit = _gmo_permit(f[0])
    return lambda: biosafety.gmo_permit_renewal_request(
        authorisation=permit, requested_on=date(2026, 1, 1)
    )


def gmo_permit_renewal_decide(f: Fixtures) -> Callable[[], object]:
    renewal = GmoPermitRenewal.objects.create(
        authorisation=_gmo_permit(f[0]), requested_on=date(2026, 1, 1)
    )
    return lambda: biosafety.gmo_permit_renewal_decide(
        renewal=renewal, decided_on=date(2026, 2, 1), renewed_until=None
    )


def gmo_final_report_record(f: Fixtures) -> Callable[[], object]:
    lab = f[0]
    made = _gmo_notification(lab)
    GmoAuthorisation.objects.filter(pk=made.pk).update(ended_on=date(2026, 1, 1), end_reason="r")
    # A manager records it (Perm.APPROVE_REGULATED); the access is built before the capture.
    access = access_for(member_of(lab, Role.MANAGER, "report-manager"))
    return lambda: biosafety.gmo_final_report_record(
        access=access, authorisation=made, sent_on=date(2026, 1, 2), reference="MŽP/1"
    )


def authorisation_agents_record(f: Fixtures) -> Callable[[], object]:
    permit = make_permit(f[0], AuthorisationKind.CZ_VRAT, covers=[])
    return lambda: biosafety.authorisation_agents_record(
        authorisation=permit,
        agents=[biosafety.NewAgent("annex-1 I.II 2", Decimal(5), QuantityUnit.AMPOULE)],
    )


SCENARIOS: dict[str, Scenario] = {
    s.__name__: s
    for s in (
        strain_create,
        strain_reclassify,
        strain_set_risk_group,
        strain_risk_group_lower_propose,
        strain_risk_group_lower_confirm,
        strain_risk_group_lower_withdraw,
        strain_set_growth,
        strain_restriction_add,
        strain_restriction_end_propose,
        strain_restriction_end_confirm,
        strain_restriction_end_withdraw,
        strain_deaccession,
        strain_deaccession_propose,
        strain_deaccession_confirm,
        strain_deaccession_withdraw,
        authorisation_create,
        authorisation_end,
        authorisation_agents_record,
        rat_notice_create,
        rat_notice_end,
        health_notice_create,
        health_notice_end,
        diagnostic_designation_create,
        diagnostic_designation_end,
        gmo_authorisation_create,
        gmo_authorisation_end,
        gmo_organism_add,
        gmo_permit_renewal_request,
        gmo_permit_renewal_decide,
        gmo_final_report_record,
    )
}

EXEMPT: dict[str, str] = {
    "check_partial_date": "a check on the input alone, no query",
    "check_restriction": "a check on the input alone, no query",
    "agents_check": "reads the current list to check the input, writes nothing (#170)",
    "rat_notice_check": "reads the current list to check the input, writes nothing (#181)",
    "gmo_authorisation_check": "a check on the input alone, no query (#182)",
    "authorisation_check": "a check on the input alone, no query (#394)",
    "normalised": "text normalisation, no query",
}


def test_every_public_service_has_a_scenario_or_a_reviewed_exemption() -> None:
    found = public_services(strains) | public_services(biosafety)
    assert len(found) >= len(SCENARIOS)  # the walk found the services
    assert sorted(found - set(SCENARIOS) - set(EXEMPT)) == []
    assert sorted((set(SCENARIOS) | set(EXEMPT)) - found) == []


def reads(table: str) -> Callable[[str], bool]:
    return lambda sql: sql.startswith("SELECT") and f'FROM "{table}"' in sql


def writes(sql: str) -> bool:
    return sql.startswith(("INSERT INTO", "UPDATE")) and (
        '"strains_' in sql.split("(", maxsplit=1)[0]
        or '"biosafety_' in sql.split("(", maxsplit=1)[0]
    )


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_the_lab_lock_comes_first(
    *,
    name: str,
    lab: Lab,
    curator: User,
    exempli: Taxon,
    make_strain: MakeStrain,
    as_curator: AuditContext,
) -> None:
    # The access object is built before the capture: the request does that before the service.
    call = SCENARIOS[name]((lab, access_for(curator), exempli, make_strain))
    with CaptureQueriesContext(connection) as captured:
        call()
    statements = [q["sql"] for q in captured.captured_queries]
    lock = first(statements, locks("labs_lab"))
    assert lock is not None, f"{name} never locks the lab:\n" + "\n".join(statements)
    for match in (
        reads("labs_membership"),
        reads("biosafety_labauthorisation"),
        reads("strains_straincounter"),
        writes,
    ):
        found = first(statements, match)
        assert found is None or found > lock, (
            f"{name}: statement {found} before the lab lock {lock}"
        )
    assert first(statements, writes) is not None, f"{name} writes nothing"


def test_the_counter_row_is_locked_too(
    lab: Lab, curator: User, exempli: Taxon, as_curator: AuditContext
) -> None:
    """Defence in depth: a later writer that skips the lab lock (an import) still waits on the
    counter row, so it never reads a number another transaction is about to hand out."""
    call = strain_create((lab, access_for(curator), exempli, lambda **_: None))  # type: ignore[arg-type]
    call()  # the counter row exists from here on
    with CaptureQueriesContext(connection) as captured:
        call()
    counter = [
        q["sql"] for q in captured.captured_queries if reads("strains_straincounter")(q["sql"])
    ]
    assert counter, "the second accession reads the counter"
    assert all(sql.rstrip().endswith("FOR UPDATE") for sql in counter), counter
