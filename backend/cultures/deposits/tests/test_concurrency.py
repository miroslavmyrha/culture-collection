"""Two decisions on one deposit at the same moment: one strain, one number, one decision.

Real threads and real transactions (core.testing.race). The first call stops once it has read
the deposit as still checking (_locked_deposit). The second then stands at the lab lock, and
after the first has committed it reads the decided deposit and is refused with deposit_state.
Without the lab lock it goes on to the deposit's own row, which the first holds too: the
refusal would stay, and `waited_on` names the lock that is missing.
"""

from collections.abc import Callable

import pytest

from cultures.audit.models import AuditEvent
from cultures.core.testing import Raced, acting_as, race
from cultures.deposits import services
from cultures.deposits.models import Deposit, DepositStatus
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.lineage.models import Passage
from cultures.strains.models import Strain, StrainCounter
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .support import MakeDeposit, facts

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow]
PAUSE = (services, "_locked_deposit")
REFUSED = Raced(("done", "deposit_state"), waited_on="labs_lab")


def test_two_acceptances_of_one_deposit_give_one_strain(
    *,
    lab: Lab,
    curator: User,
    manager: User,
    exempli: Taxon,
    make_deposit: MakeDeposit,
) -> None:
    deposit = make_deposit("checking")

    def accept(actor: User) -> Callable[[], object]:
        return acting_as(
            actor,
            lambda: services.deposit_accept(
                access=access_for(actor), deposit=deposit, facts=facts(exempli)
            ),
        )

    assert race(accept(curator), accept(manager), pause=PAUSE) == REFUSED
    deposit.refresh_from_db()
    assert deposit.status == DepositStatus.ACCEPTED
    assert Strain.objects.filter(lab=lab).count() == 1
    assert StrainCounter.objects.get(lab=lab).last_seq == 1
    assert Passage.objects.filter(source_deposit=deposit).count() == 1
    assert AuditEvent.objects.filter(event_type="deposit_accepted").count() == 1


@pytest.mark.parametrize("accepted_first", [True, False])
def test_an_acceptance_and_a_rejection_at_once_decide_once(
    *,
    accepted_first: bool,
    lab: Lab,
    curator: User,
    manager: User,
    exempli: Taxon,
    make_deposit: MakeDeposit,
) -> None:
    deposit = make_deposit("checking")
    accept = acting_as(
        curator,
        lambda: services.deposit_accept(
            access=access_for(curator), deposit=deposit, facts=facts(exempli)
        ),
    )
    reject = acting_as(
        manager,
        lambda: services.deposit_reject(
            access=access_for(manager), deposit=deposit, reason="mixed culture"
        ),
    )
    calls = (accept, reject) if accepted_first else (reject, accept)
    assert race(*calls, pause=PAUSE) == REFUSED
    decided = Deposit.objects.get(pk=deposit.pk)
    assert decided.status == (DepositStatus.ACCEPTED if accepted_first else DepositStatus.REJECTED)
    assert Strain.objects.filter(lab=lab).count() == accepted_first
