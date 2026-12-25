"""strains 0023 (#419): a restriction recorded before in the words of its annex keeps its row and
still ends, the query of ADR 0010 lists it until then, and a new one is refused. Going back
restores the guard of 0016."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from cultures.biosafety.models import RestrictionKind
from cultures.biosafety.selectors import list_entry
from cultures.strains.models import Strain, StrainRestriction
from cultures.users.models import User

from .conftest import MakeStrain, end_restriction

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("strains", "0022_risk_group_1_to_3")]
ADR = Path(settings.BASE_DIR).parent / "docs/decisions/0010-rules-written-twice.md"
WORDS = "Annex 2, item 3"


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


def found() -> list[tuple[Any, ...]]:
    """The rows of the query as the ADR prints it."""
    blocks = re.findall(r"```sql\n(.*?)```", ADR.read_text(encoding="utf-8"), re.DOTALL)
    (query,) = [block for block in blocks if "biosafety_regulatorylistentry" in block]
    with connection.cursor() as cursor:
        cursor.execute(query)
        return list(cursor.fetchall())


def guard() -> str:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT prosrc FROM pg_proc WHERE proname = 'strains_restriction_list_entry'"
        )
        ((body,),) = cursor.fetchall()
    return str(body)


def row(strain: Strain, reference: str) -> StrainRestriction:
    kind = RestrictionKind.CZ_RAT
    return StrainRestriction.objects.create(
        lab=strain.lab,
        strain=strain,
        kind=kind,
        reference=reference,
        list_entry=list_entry(kind, reference),
    )


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()  # later tests need the current schema, whatever happened here


@pytest.mark.rule("R-KIND-10")
@pytest.mark.usefixtures("back_to_the_leaf")
def test_an_older_restriction_in_words_is_listed_until_it_ends(
    make_strain: MakeStrain, curator: User, manager: User
) -> None:
    strain = make_strain()
    now = guard()
    migrate(BEFORE)
    before = guard()
    assert before != now
    old = row(strain, WORDS)
    migrate()
    assert guard() == now

    assert found() == [(strain.accession_number, "cz_rat", WORDS, old.public_id)]
    with pytest.raises(IntegrityError, match="name the entry of their list"), transaction.atomic():
        row(make_strain(), WORDS)
    row(strain, "annex-2 I.II 3")  # recorded again with its entry, beside the old one
    end_restriction(old, proposer=curator, confirmer=manager)
    assert found() == []

    migrate(BEFORE)
    assert guard() == before
    migrate()
    assert guard() == now
