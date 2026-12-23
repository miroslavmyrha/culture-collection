"""Two accessions in one lab at the same moment get two numbers, never the same one.

Real threads and real transactions (core.testing.race). The first call stops once it has taken
its number (_next_seq). The second then stands at the lab lock, and after the first has
committed it reads the new counter. Without the lab lock it goes on to the counter: where the
lab has no counter yet, both start one and the second accession fails; where it has one, the
counter's own row stops the second, and `waited_on` names the lock that is missing.
"""

from collections.abc import Callable

import pytest

from cultures.audit.context import audit_context
from cultures.audit.models import AuditEvent, Channel
from cultures.core.testing import Raced, acting_as, race
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.strains import services
from cultures.strains.models import Strain
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .conftest import new_strain

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow]


@pytest.mark.parametrize("earlier", [0, 3])
def test_two_accessions_at_once_get_two_numbers(
    *,
    earlier: int,
    lab: Lab,
    curator: User,
    manager: User,
    exempli: Taxon,
) -> None:
    """With no counter row yet (the lab's first strain) and with one that exists."""
    if earlier:
        for _ in range(earlier):
            with audit_context(channel=Channel.API, actor=curator):
                services.strain_create(
                    access=access_for(curator), lab=lab, data=new_strain(exempli)
                )

    def accession(actor: User) -> Callable[[], object]:
        return acting_as(
            actor,
            lambda: services.strain_create(
                access=access_for(actor),
                lab=lab,
                data=new_strain(exempli, name_as_received=f"by {actor.username}"),
            ),
        )

    raced = race(accession(curator), accession(manager), pause=(services.accession, "_next_seq"))
    assert raced == Raced(("done", "done"), waited_on="labs_lab")
    seqs = sorted(
        s for s in Strain.objects.filter(lab=lab).values_list("accession_seq", flat=True) if s
    )
    assert seqs == list(range(1, earlier + 3))
    assert AuditEvent.objects.filter(event_type="strain_created").count() == earlier + 2
