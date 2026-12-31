"""lineage 0033 (#521): corrections written on a measured sheet before it, while a line above them
was unsigned, keep their rows and are signed as #464 signed them, taking the stock that follows
from the lines signed before (register._corrected) or refused when it would fall below zero.
The same write is refused from then on. Going back restores the guard as lineage 0026 left it.
Lineage 0034 (#526): a closed sheet takes a correction past an unsigned issue, and going back
refuses it again and keeps the row."""

import time as clock
from collections.abc import Iterator
from decimal import Decimal

import pytest
from django.db import IntegrityError, InternalError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from cultures.audit.context import AuditContext, audit_context
from cultures.audit.models import Channel
from cultures.biosafety.models import AuthorisationKind, QuantityUnit
from cultures.biosafety.policy import permit_today
from cultures.deposits import services as deposits
from cultures.deposits.tests.support import VRAT, MakeDeposit, as_actor, facts
from cultures.labs import services as labs
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import member_of
from cultures.lineage import services
from cultures.lineage.models import Passage, RegisterLine, RegisterLineKind, RegisterSheet, Vial
from cultures.strains.tests.conftest import cover, make_permit
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .support import preserve

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow, pytest.mark.migrations]
BEFORE = [("lineage", "0032_witness_access_confirmed")]
GUARD = "lineage_registerline_guard"
DB_ERRORS = (IntegrityError, InternalError)


def migrate(targets: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(targets or executor.loader.graph.leaf_nodes())


def body() -> str:
    with connection.cursor() as cursor:
        cursor.execute("SELECT prosrc FROM pg_proc WHERE proname = %s", [GUARD])
        (text,) = cursor.fetchone()
        return str(text)


@pytest.fixture
def back_to_the_leaf() -> Iterator[None]:
    yield
    migrate()  # later tests need the current schema, whatever happened here


@pytest.fixture
def register_keeper(lab: Lab, manager: User) -> User:
    user = member_of(lab, Role.TECHNICIAN, "register-keeper")
    with as_actor(manager):
        labs.register_keeper_designate(lab=lab, user=user, by=manager, reason="Keeps the book.")
    return user


def sign(user: User, line: RegisterLine, quantity: Decimal | None = None) -> RegisterLine:
    with audit_context(channel=Channel.API, actor=user, request_id="req-sign"):
        return services.register_line_sign(
            access=access_for(user), line=line, factor_at=clock.time(), quantity=quantity
        )


def old_correction(
    sheet: RegisterSheet, keeper: User, corrects: RegisterLine, **quantity: Decimal
) -> RegisterLine:
    """A correction as register_line_correct wrote it before #521 below an unsigned line: no
    stock yet. Written past the service and committed."""
    with transaction.atomic():
        last = sheet.lines.order_by("-number").values_list("number", flat=True).first()
        return RegisterLine.objects.create(
            lab_id=sheet.lab_id,
            sheet=sheet,
            number=(last or 0) + 1,
            kind=RegisterLineKind.CORRECTION,
            entered_on=permit_today(),
            stock=None,
            vials=0,
            note="Weighed again.",
            corrects=corrects,
            written_by=keeper,
            **quantity,
        )


def measured_sheet(
    lab: Lab, make_deposit: MakeDeposit, mockia: Taxon, curator: User, technician: User
) -> RegisterSheet:
    """The sheet of a VRAT strain whose permit states mg, after one preservation of 2 vials."""
    permit = make_permit(lab, AuthorisationKind.CZ_VRAT, covers=[])
    cover(permit, ["annex-1 I.II 2"], Decimal(50), QuantityUnit.MG)
    deposit = make_deposit("checking", name_as_received="Mockia vulgaris V9")
    with as_actor(curator):
        accepted = deposits.deposit_accept(
            access=access_for(curator), deposit=deposit, facts=facts(mockia, restrictions=[VRAT])
        )
    strain = accepted.strain
    assert strain is not None
    preserve(
        technician, Passage.objects.get(strain=strain, number=0), vial_count=2, within_permit=True
    )
    return RegisterSheet.objects.get(lab=lab, unit=QuantityUnit.MG)


@pytest.mark.rule("R-REG-04")
@pytest.mark.usefixtures("back_to_the_leaf")
def test_older_corrections_sign_as_before_and_the_same_write_is_refused(
    *,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    sheet = measured_sheet(lab, make_deposit, mockia, curator, technician)
    opening, receipt = sheet.lines.order_by("number")

    now = body()
    migrate(BEFORE)
    before = body()
    assert before != now
    received = old_correction(sheet, register_keeper, receipt, received=Decimal("0.1"))
    issued = old_correction(sheet, register_keeper, receipt, issued=Decimal(5))
    migrate()
    assert body() == now

    # #464's cases still hold for these rows: the first takes the stock that follows from the line
    # above it, the second would fall below zero and stays unsigned.
    sign(register_keeper, opening, Decimal(1))
    sign(register_keeper, receipt, Decimal("0.5"))
    assert sign(register_keeper, received).stock == Decimal("1.600")
    with pytest.raises(services.InvalidRegisterLine) as below:
        sign(register_keeper, issued)
    assert (below.value.attr, below.value.detail) == (
        "quantity",
        "The stock would fall below zero.",
    )
    assert RegisterLine.objects.get(pk=issued.pk).signed_by_id is None
    # From now on the table refuses the same write, as the service does.
    with pytest.raises(DB_ERRORS, match="every line above it is signed"):
        old_correction(sheet, register_keeper, receipt, received=Decimal("0.1"))

    migrate(BEFORE)
    assert body() == before
    old_correction(sheet, register_keeper, receipt, received=Decimal("0.1"))
    migrate()
    assert body() == now


@pytest.mark.rule("R-REG-04")
@pytest.mark.usefixtures("back_to_the_leaf")
def test_a_closed_sheet_takes_a_correction_past_an_issue_since_lineage_0034(
    *,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    sheet = measured_sheet(lab, make_deposit, mockia, curator, technician)
    opening, receipt = sheet.lines.order_by("number")
    sign(register_keeper, opening, Decimal(1))
    sign(register_keeper, receipt, Decimal("0.5"))
    vial = Vial.objects.filter(batch__strain__lab=lab).first()
    assert vial is not None
    services.vial_revive(access=access_for(technician), vial=vial)
    RegisterSheet.objects.filter(pk=sheet.pk).update(closed_at=timezone.now())

    def past_the_issue() -> RegisterLine:
        with audit_context(channel=Channel.API, actor=register_keeper, request_id="req-fix"):
            return services.register_line_correct(
                access=access_for(register_keeper),
                line=receipt,
                received=Decimal("0.5"),
                issued=None,
                note="Weighed again.",
            )

    now = body()
    migrate([("lineage", "0033_register_correction_below_signed_lines")])
    before = body()
    assert before != now
    with pytest.raises(DB_ERRORS, match="a closed register sheet takes no new line"):
        past_the_issue()
    migrate()
    assert body() == now
    fixed = past_the_issue()
    # Going back keeps the row, and it is still signed, before its issue.
    migrate([("lineage", "0033_register_correction_below_signed_lines")])
    assert body() == before
    assert sign(register_keeper, fixed).stock == Decimal("2.000")
    assert sign(register_keeper, sheet.lines.get(number=3), Decimal(2)).stock == Decimal(0)
    migrate()
    assert body() == now
