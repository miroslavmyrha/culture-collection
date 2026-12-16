"""The tree lock: a box added under a rack while the rack moves gets the rack's new path.

Real threads and real transactions (core.testing.race), raw SQL on both sides, so no service and
no lab row lock is involved: only the path trigger's advisory lock per lab. The mover changes the
rack's parent and stops before its commit; the adder then inserts a box under the rack. With the
lock the insert waits until the move has committed and then reads the new path. Without it the
insert reads the rack's old path, the move's cascade cannot see the uncommitted box, and the box
keeps a path through the freezer it has left, on every run.
"""

from types import SimpleNamespace

import pytest
from django.db import connection, transaction

from cultures.core.testing import Raced, race
from cultures.storage.models import BoxType, StorageUnit, UnitKind

from .conftest import MakeUnit, Tree

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow]


def test_a_box_added_while_its_rack_moves_gets_the_new_path(
    tree: Tree, make_unit: MakeUnit, box_9x9: BoxType
) -> None:
    tank = make_unit(UnitKind.LN2_TANK, "Tank B")
    step = SimpleNamespace(moved=lambda: None)

    def mover() -> None:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "UPDATE storage_storageunit SET parent_id = %s WHERE id = %s",
                [tank.pk, tree.rack.pk],
            )
            step.moved()

    def adder() -> None:
        with transaction.atomic():
            StorageUnit.objects.create(
                lab=tree.rack.lab,
                kind=UnitKind.BOX,
                name="Box added meanwhile",
                parent=tree.rack,
                box_type=box_9x9,
                rows=9,
                cols=9,
            )

    raced = race(mover, adder, pause=(step, "moved"))
    assert raced == Raced(("done", "done"), waited_on="INSERT storage_storageunit")
    added = StorageUnit.objects.get(name="Box added meanwhile")
    assert list(added.path) == [tank.pk, tree.rack.pk, added.pk]
