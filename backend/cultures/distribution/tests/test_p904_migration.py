"""distribution 0024 (#401) stops on a UN 3245 package recorded in another packing, and the query
of ADR 0009, addendum 2026-12-15, finds that package before the upgrade."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.db import IntegrityError, connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from cultures.deposits.models import Contact
from cultures.distribution.models import (
    ClassificationBasis,
    PackingInstruction,
    ShipmentPreparation,
    TransportClass,
)
from cultures.users.models import User

from .test_shipment import gmo_approved  # noqa: F401 (fixture)

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("distribution", "0023_un3245_for_a_gmo_only")]
ADDENDUM = (
    Path(settings.BASE_DIR).parent
    / "docs/decisions/0009/2026-12-15-401-category-a-by-the-adr-table.md"
)


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


def run(statement: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(statement)


def found() -> list[tuple[Any, ...]]:
    """The rows of the query as the addendum prints it."""
    block = re.search(r"```sql\n(.*?)```", ADDENDUM.read_text(encoding="utf-8"), re.DOTALL)
    assert block is not None
    with connection.cursor() as cursor:
        cursor.execute(block.group(1))
        return list(cursor.fetchall())


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    run("TRUNCATE distribution_shipmentpreparation CASCADE")  # the row 0024 refuses
    migrate()  # later tests need the current schema, whatever happened here


@pytest.mark.rule("R-SHIP-04")
@pytest.mark.usefixtures("back_to_the_leaf")
def test_the_migration_stops_on_un_3245_in_another_packing_and_the_query_finds_it(
    manager: User,
    gmo_approved: Any,  # noqa: F811 (the fixture)
) -> None:
    migrate(BEFORE)
    request = gmo_approved()
    assert found() == []
    row = ShipmentPreparation.objects.create(
        lab=request.lab,
        request=request,
        transport_class=TransportClass.UN3245,
        classification_basis=ClassificationBasis.GMO_NOT_INFECTIOUS,
        packing_instruction=PackingInstruction.TRIPLE,
        responsible=Contact.objects.create(lab=request.lab, name="Jan Odpovědný", phone="+420 555"),
        carrier="Example Courier",
        prepared_by=manager,
        prepared_at=timezone.now(),
    )
    assert found() == [("preparation", row.public_id, "triple_packaging")]
    with pytest.raises(IntegrityError, match="shipmentpreparation_un3245_in_p904"):
        migrate()
