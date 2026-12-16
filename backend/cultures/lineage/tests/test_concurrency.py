"""Two placements into one position: exactly one wins.

The thread race runs two real transactions through the service (core.testing.race): while the
first holds the lab, the vial and the box, the second stands at the lab lock and then sees the
first's placement. Without the lab lock it would stand at the box's row instead. The injected
race puts a competing insert right before the service's own, past every lock, so the partial
unique index alone decides, and the service turns its violation into the same answer.
"""

from collections.abc import Callable

import pytest
from django.utils import timezone

from cultures.audit.context import AuditContext
from cultures.audit.models import AuditEvent
from cultures.core.testing import Raced, acting_as, race, run_before
from cultures.labs.access import access_for
from cultures.lineage import services
from cultures.lineage.models import Passage, Vial, VialPlacement
from cultures.storage.tests.conftest import Tree
from cultures.users.models import User

from .support import MakeBatch, vials_of

pytestmark = pytest.mark.django_db


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_two_placements_into_one_position_one_wins(
    technician: User, curator: User, passage0: Passage, make_batch: MakeBatch, tree: Tree
) -> None:
    first, second = vials_of(make_batch(passage0, vial_count=2))

    def place(actor: User, vial: Vial) -> Callable[[], object]:
        access = access_for(actor)
        return acting_as(
            actor,
            lambda: services.vial_place(access=access, vial=vial, box=tree.box, row=3, col=3),
        )

    raced = race(
        place(technician, first), place(curator, second), pause=(services.vials, "_locked_box")
    )
    assert raced == Raced(("done", "position_taken"), waited_on="labs_lab")
    (placement,) = VialPlacement.objects.filter(box=tree.box, row=3, col=3)
    assert placement.removed_at is None
    assert AuditEvent.objects.filter(event_type="vial_placed").count() == 1


def test_the_index_decides_when_a_writer_skipped_the_locks(
    *,
    as_technician: AuditContext,
    technician: User,
    curator: User,
    passage0: Passage,
    make_batch: MakeBatch,
    tree: Tree,
) -> None:
    first, second = vials_of(make_batch(passage0, vial_count=2))

    def competitor() -> None:
        VialPlacement.objects.create(
            lab_id=second.lab_id,
            vial=second,
            box=tree.box,
            row=3,
            col=3,
            placed_at=timezone.now(),
            placed_by=curator,
        )

    events = AuditEvent.objects.count()
    with (
        run_before(services.vials, "save_arbitrated", competitor),
        pytest.raises(services.PositionTaken),
    ):
        services.vial_place(access=access_for(technician), vial=first, box=tree.box, row=3, col=3)
    assert VialPlacement.objects.filter(vial=first).count() == 0
    assert AuditEvent.objects.count() == events
