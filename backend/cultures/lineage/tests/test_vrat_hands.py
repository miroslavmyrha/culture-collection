"""#329, #330: a VRAT vial is handled only by a person on the access list of its workplace who
holds a security training from the last year (act 281/2002 Sb., § 14a(4) to (6); Mirek's decision
of 2026-12-06). A use without a place takes the list of any workplace of the lab."""

from datetime import UTC, datetime, timedelta

import pytest
import time_machine

from cultures.audit.context import AuditContext
from cultures.biosafety.models import AuthorisationKind
from cultures.deposits import services as deposits
from cultures.deposits.tests.support import VRAT, MakeDeposit, as_actor, facts
from cultures.labs import services as labs
from cultures.labs.access import access_for
from cultures.labs.models import Lab, Workplace
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import WORKPLACE, give_vrat_access, member_of
from cultures.lineage import services
from cultures.lineage.models import Passage, Vial, VialStatus
from cultures.lineage.services._shared import VratAccessRequired
from cultures.storage import services as storage
from cultures.storage.models import UnitKind
from cultures.storage.tests.conftest import MakeUnit
from cultures.strains.models import Strain
from cultures.strains.tests.conftest import make_permit
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .support import preserve

pytestmark = pytest.mark.django_db


@pytest.fixture
def vrat(lab: Lab, make_deposit: MakeDeposit, mockia: Taxon, curator: User) -> Strain:
    make_permit(lab, AuthorisationKind.CZ_VRAT)
    deposit = make_deposit("checking", name_as_received="Mockia vulgaris H1")
    with as_actor(curator):
        accepted = deposits.deposit_accept(
            access=access_for(curator), deposit=deposit, facts=facts(mockia, restrictions=[VRAT])
        )
    assert accepted.strain is not None
    return accepted.strain


def passage0(strain: Strain) -> Passage:
    return Passage.objects.get(strain=strain, number=0)


@pytest.mark.rule("R-ACCESS-06")
def test_a_vrat_vial_is_handled_only_from_its_workplaces_list(
    *, lab: Lab, vrat: Strain, curator: User, make_unit: MakeUnit, as_technician: AuditContext
) -> None:
    hands = member_of(lab, Role.TECHNICIAN, "new-hands", vrat_access=False)
    with pytest.raises(VratAccessRequired) as raised:
        preserve(hands, passage0(vrat), vial_count=1)
    assert (raised.value.code, raised.value.status_code) == ("vrat_access_required", 422)
    assert not Vial.objects.filter(batch__strain=vrat).exists()
    # On the list of the lab's workplace, with a training: the batch goes in.
    give_vrat_access(lab, hands)
    batch = preserve(hands, passage0(vrat), vial_count=1)
    vial = Vial.objects.get(batch=batch)
    # A second workplace with its own box: the vial goes there only by someone on its list too.
    with as_actor(curator):
        other = labs.workplace_create(lab=lab, name="Suite B", location="Building B")
    freezer = make_unit(UnitKind.FREEZER, "Freezer B", max_risk_group=4)
    with as_actor(curator):
        storage.unit_set_workplace(access=access_for(curator), unit=freezer, workplace=other)
    rack = make_unit(UnitKind.RACK, "Rack B", freezer, slot=1)
    box = make_unit(UnitKind.BOX, "Box B", rack, slot=1)
    with pytest.raises(VratAccessRequired):
        services.vial_place(access=access_for(hands), vial=vial, box=box, row=1, col=1)
    give_vrat_access(lab, hands, other)
    services.vial_place(access=access_for(hands), vial=vial, box=box, row=1, col=1)
    # The training runs out: the access stops counting, nothing more is done with the vial.
    later = datetime.now(UTC) + timedelta(days=400)
    with time_machine.travel(later, tick=False), pytest.raises(VratAccessRequired):
        services.vial_transition(
            access=access_for(hands), vial=vial, status=VialStatus.QUARANTINED, reason="checks"
        )


@pytest.mark.rule("R-ACCESS-06")
def test_a_strain_that_is_no_vrat_asks_no_list(
    *, lab: Lab, strain: Strain, as_technician: AuditContext
) -> None:
    hands = member_of(lab, Role.TECHNICIAN, "plain-hands", vrat_access=False)
    assert preserve(hands, passage0(strain), vial_count=1).vial_count_created == 1
    assert not Workplace.objects.filter(lab=lab).exclude(name=WORKPLACE).exists()
