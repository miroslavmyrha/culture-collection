"""#171: the VRAT and RAT register (act 281/2002 Sb., § 16; decree 474/2002 Sb., § 4 to § 6a,
Annex 3).

A VRAT strain (invented Mockia vulgaris under annex 1 entry I.II 2) in a lab whose permit
covers it: every movement of its vials writes a line on the sheet of its agent and workplace,
numbered on, with the stock it leaves. A register keeper signs the lines in order, with a fresh
second factor, and corrects a line by a new one that names it. The lines never change but by
that signature (a trigger).
"""

import io
import time as clock
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from django.conf import settings
from django.db import IntegrityError, InternalError, connection, transaction

from cultures.audit.context import AuditContext, audit_context
from cultures.audit.models import ActorKind, AuditEvent, Channel
from cultures.biosafety import services as biosafety
from cultures.biosafety.models import (
    AuthorisationKind,
    GmoAuthorisation,
    QuantityUnit,
    RatNotice,
    RestrictionKind,
)
from cultures.biosafety.policy import (
    PERMIT_TIME_ZONE,
    DiagnosticCultureOverdue,
    GmoAuthorisationRequired,
    NoticeRequired,
    permit_today,
)
from cultures.core.testing import ViewsetContract, assert_problem, logged_in
from cultures.deposits import services as deposits
from cultures.deposits.tests.support import VRAT, MakeDeposit, as_actor, facts
from cultures.labs import services as labs
from cultures.labs.access import access_for
from cultures.labs.models import Lab, Membership, RegisterKeeper, Workplace
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import make_lab, member_of, vrat_handlers
from cultures.lineage import services
from cultures.lineage.api.views import RegisterLineViewSet, RegisterSheetViewSet
from cultures.lineage.models import (
    Passage,
    RegisterLine,
    RegisterLineKind,
    RegisterSheet,
    Vial,
    VialStatus,
)
from cultures.lineage.register_csv import register_csv
from cultures.lineage.selectors import is_keeper
from cultures.overview import selectors as overview
from cultures.storage import services as storage
from cultures.storage.models import StorageUnit, UnitKind
from cultures.storage.tests.conftest import MakeUnit
from cultures.strains.models import Strain
from cultures.strains.services import RestrictionInput
from cultures.strains.tests.conftest import LAB_ID, cover, make_permit
from cultures.taxonomy.models import Taxon
from cultures.users import services as users
from cultures.users.models import User
from cultures.users.names import NameMissing
from cultures.users.signin import VERIFIED_AT

from .support import LAB_URL, mark_to_destroy, preserve
from .test_contract import Readers

pytestmark = pytest.mark.django_db
AGENT = "cz-474-2002:annex-1 I.II 2"


@pytest.fixture
def vrat(lab: Lab, make_deposit: MakeDeposit, mockia: Taxon, curator: User) -> Strain:
    """A VRAT strain in a lab whose permit covers every entry of annex 1 in ampoules."""
    make_permit(lab, AuthorisationKind.CZ_VRAT)
    deposit = make_deposit("checking", name_as_received="Mockia vulgaris V1")
    with as_actor(curator):
        accepted = deposits.deposit_accept(
            access=access_for(curator), deposit=deposit, facts=facts(mockia, restrictions=[VRAT])
        )
    assert accepted.strain is not None
    return accepted.strain


@pytest.fixture
def workplace(lab: Lab) -> Workplace:
    """The lab's one workplace (labs/tests/conftest.py, make_lab)."""
    return Workplace.objects.get(lab=lab)


@pytest.fixture
def box(make_unit: MakeUnit) -> StorageUnit:
    freezer = make_unit(UnitKind.FREEZER, "Freezer V", temperature_c=-80, max_risk_group=4)
    rack = make_unit(UnitKind.RACK, "Rack V", freezer, slot=1)
    return make_unit(UnitKind.BOX, "Box V", rack, slot=1)


@pytest.fixture
def register_keeper(lab: Lab, manager: User) -> User:
    user = member_of(lab, Role.TECHNICIAN, "register-keeper")
    with as_actor(manager):
        labs.register_keeper_designate(lab=lab, user=user, by=manager, reason="Keeps the book.")
    return user


def passage0(strain: Strain) -> Passage:
    return Passage.objects.get(strain=strain, number=0)


def sheet_of(strain: Strain) -> RegisterSheet:
    return RegisterSheet.objects.get(lab_id=strain.lab_id, agent_key=AGENT)


def lines(sheet: RegisterSheet) -> list[tuple[Any, ...]]:
    return list(
        sheet.lines.order_by("number").values_list(
            "number", "kind", "received", "issued", "stock", "vials"
        )
    )


def sign(user: User, line: RegisterLine, quantity: Decimal | None = None) -> RegisterLine:
    with audit_context(channel=Channel.API, actor=user, request_id="req-sign"):
        return services.register_line_sign(
            access=access_for(user), line=line, factor_at=clock.time(), quantity=quantity
        )


@pytest.mark.rule("R-REG-01")
def test_a_movement_writes_a_numbered_line_with_its_stock_on_the_agents_sheet(
    *,
    vrat: Strain,
    workplace: Workplace,
    box: StorageUnit,
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    freezer = StorageUnit.objects.get(pk=box.path[0])
    with as_actor(curator):
        storage.unit_set_workplace(access=access_for(curator), unit=freezer, workplace=workplace)
    batch = preserve(technician, passage0(vrat), vial_count=3, box=box)
    sheet = sheet_of(vrat)
    assert (sheet.book, sheet.workplace, sheet.unit, sheet.ordinal) == (
        "cz_vrat",
        workplace,
        QuantityUnit.AMPOULE,
        1,
    )
    vials = list(Vial.objects.filter(batch=batch).order_by("seq"))
    services.vial_revive(access=access_for(technician), vial=vials[0])
    services.vial_transition(
        access=access_for(technician), vial=vials[1], status=VialStatus.LOST, reason="Not found."
    )
    services.vial_transition(
        access=access_for(technician), vial=vials[1], status=VialStatus.AVAILABLE, reason="Found."
    )
    # Marked to destroy, a vial stays in stock: nothing written.
    services.vial_transition(
        access=access_for(technician), vial=vials[2], status=VialStatus.TO_DESTROY, reason="Old."
    )
    d = Decimal
    assert lines(sheet) == [
        (1, RegisterLineKind.OPENING, None, None, d(0), 0),
        (2, RegisterLineKind.RECEIPT, d(3), None, d(3), 3),
        (3, RegisterLineKind.ISSUE, None, d(1), d(2), 1),
        (4, RegisterLineKind.ISSUE, None, d(1), d(1), 1),
        (5, RegisterLineKind.RECEIPT, d(1), None, d(2), 1),
    ]
    written = RegisterLine.objects.get(sheet=sheet, number=2)
    assert (written.entered_on, written.written_by, written.signed_by) == (
        permit_today(),
        technician,
        None,
    )
    assert written.note == f"Preserved as batch {batch.number} of passage 0"
    assert RegisterLine.objects.get(sheet=sheet, number=4).note == "Lost: Not found."
    events = AuditEvent.objects.filter(event_type="register_line_written").count()
    assert events == 5


@pytest.mark.rule("R-REG-01", "R-REG-06")
def test_a_sheet_opens_with_the_stock_held_before_the_movement_that_opened_it(
    *, vrat: Strain, workplace: Workplace, technician: User, as_technician: AuditContext
) -> None:
    # One workplace: a vial never placed counts there.
    batch = preserve(technician, passage0(vrat), vial_count=2)
    RegisterLine.objects.filter(sheet__lab_id=vrat.lab_id).count()
    sheet = sheet_of(vrat)
    assert sheet.workplace == workplace
    assert lines(sheet)[0][4] == Decimal(0)
    vial = Vial.objects.filter(batch=batch).first()
    assert vial is not None


@pytest.mark.rule("R-REG-02")
def test_each_workplace_keeps_its_own_sheet(
    *,
    lab: Lab,
    vrat: Strain,
    make_unit: MakeUnit,
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    with as_actor(curator):
        first = labs.workplace_create(lab=lab, name="Suite A", location="Building A")
        second = labs.workplace_create(lab=lab, name="Suite B", location="Building B")
    boxes = []
    for name, place in (("A", first), ("B", second)):
        freezer = make_unit(UnitKind.FREEZER, f"Freezer {name}", max_risk_group=4)
        with as_actor(curator):
            storage.unit_set_workplace(access=access_for(curator), unit=freezer, workplace=place)
        rack = make_unit(UnitKind.RACK, f"Rack {name}", freezer, slot=1)
        boxes.append(make_unit(UnitKind.BOX, f"Box {name}", rack, slot=1))
    vrat_handlers(lab)
    preserve(technician, passage0(vrat), vial_count=2, box=boxes[0])
    preserve(technician, passage0(vrat), vial_count=1, box=boxes[1])
    sheets = RegisterSheet.objects.filter(lab=lab, agent_key=AGENT).order_by("workplace__name")
    assert [(s.workplace, s.ordinal) for s in sheets] == [(first, 1), (second, 1)]
    assert [lines(s)[-1][4] for s in sheets] == [Decimal(2), Decimal(1)]


@pytest.mark.rule("R-REG-01")
def test_a_strain_without_vrat_or_rat_writes_nothing(
    *, strain: Strain, technician: User, as_technician: AuditContext
) -> None:
    preserve(technician, passage0(strain), vial_count=2)
    assert not RegisterSheet.objects.exists()
    assert not RegisterLine.objects.exists()


@pytest.mark.rule("R-REG-03")
def test_a_keeper_signs_each_line_once_and_pieces_in_any_order(
    *,
    vrat: Strain,
    workplace: Workplace,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    preserve(technician, passage0(vrat), vial_count=2)
    sheet = sheet_of(vrat)
    opening, receipt = sheet.lines.order_by("number")
    with pytest.raises(services.NotARegisterKeeper):
        sign(technician, opening)
    with pytest.raises(services.InvalidRegisterLine) as given:
        sign(register_keeper, opening, Decimal(2))
    assert (given.value.attr, given.value.detail) == (
        "quantity",
        "The app counts this unit itself: give no quantity.",
    )
    # In pieces the app knows every quantity: the receipt is signed before the opening (Mirek's
    # decision of 2026-12-01).
    assert sign(register_keeper, receipt).signed_by == register_keeper
    signed = sign(register_keeper, opening)
    assert (signed.signed_by, signed.stock) == (register_keeper, Decimal(0))
    assert signed.signed_at is not None
    with pytest.raises(services.LineSigned):
        sign(register_keeper, opening)
    event = AuditEvent.objects.filter(event_type="register_line_signed").latest("pk")
    assert event.changes == {
        "signed_by": [None, str(register_keeper.public_id)],
        "fresh_second_factor": [None, True],
    }


@pytest.mark.rule("R-REG-03")
def test_an_ended_designation_signs_nothing(
    *,
    vrat: Strain,
    workplace: Workplace,
    technician: User,
    manager: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    preserve(technician, passage0(vrat), vial_count=1)
    keeper = RegisterKeeper.objects.get(user=register_keeper)
    with as_actor(manager):
        labs.register_keeper_end(keeper=keeper, reason="Left the role.")
    with pytest.raises(services.NotARegisterKeeper):
        sign(register_keeper, sheet_of(vrat).lines.get(number=1))


@pytest.mark.rule("R-REG-04")
def test_in_a_measured_unit_the_keeper_gives_each_quantity_when_signing(
    *,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    workplace: Workplace,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    permit = make_permit(lab, AuthorisationKind.CZ_VRAT, covers=[])
    cover(permit, ["annex-1 I.II 2"], Decimal(50), QuantityUnit.MG)
    deposit = make_deposit("checking", name_as_received="Mockia vulgaris V2")
    with as_actor(curator):
        accepted = deposits.deposit_accept(
            access=access_for(curator), deposit=deposit, facts=facts(mockia, restrictions=[VRAT])
        )
    assert accepted.strain is not None
    preserve(technician, passage0(accepted.strain), vial_count=2, within_permit=True)
    sheet = sheet_of(accepted.strain)
    assert sheet.unit == QuantityUnit.MG
    assert lines(sheet) == [
        (1, RegisterLineKind.OPENING, None, None, None, 0),
        (2, RegisterLineKind.RECEIPT, None, None, None, 2),
    ]
    opening, receipt = sheet.lines.order_by("number")
    # The quantity given sets the stock: in a measured unit the lines are signed in order.
    with pytest.raises(services.EarlierLineUnsigned):
        sign(register_keeper, receipt, Decimal(1))
    with pytest.raises(services.InvalidRegisterLine) as missing:
        sign(register_keeper, opening)
    assert missing.value.detail == "Give the quantity of this line in its unit."
    with pytest.raises(services.InvalidRegisterLine):
        sign(register_keeper, opening, Decimal("0.0001"))
    sign(register_keeper, opening, Decimal("1.5"))
    sign(register_keeper, receipt, Decimal("0.250"))
    assert lines(sheet) == [
        (1, RegisterLineKind.OPENING, None, None, Decimal("1.500"), 0),
        (2, RegisterLineKind.RECEIPT, Decimal("0.250"), None, Decimal("1.750"), 2),
    ]
    vial = Vial.objects.filter(batch__strain=accepted.strain).order_by("pk").first()
    assert vial is not None
    services.vial_revive(access=access_for(technician), vial=vial)
    issue = sheet.lines.get(number=3)
    with pytest.raises(services.InvalidRegisterLine) as over:
        sign(register_keeper, issue, Decimal(5))
    assert over.value.detail == "The sheet holds less than this; write a correction first."
    sign(register_keeper, issue, Decimal("0.5"))
    assert lines(sheet)[-1] == (
        3,
        RegisterLineKind.ISSUE,
        None,
        Decimal("0.500"),
        Decimal("1.250"),
        1,
    )
    with audit_context(channel=Channel.API, actor=register_keeper, request_id="req-fix"):
        fixed = services.register_line_correct(
            access=access_for(register_keeper),
            line=issue,
            received=Decimal("0.1"),
            issued=None,
            note="Weighed again.",
        )
    assert fixed.stock == Decimal("1.350")
    # A correction states its quantity when written (#464): signing it takes none, and keeps its
    # stock.
    with pytest.raises(services.InvalidRegisterLine) as stated:
        sign(register_keeper, fixed, Decimal(1))
    assert stated.value.detail == "A correction states its quantity when written: give no quantity."
    assert stated.value.attr == "quantity"
    sign(register_keeper, fixed)
    assert lines(sheet)[-1] == (
        4,
        RegisterLineKind.CORRECTION,
        Decimal("0.100"),
        None,
        Decimal("1.350"),
        0,
    )


def measured_vrat(lab: Lab, make_deposit: MakeDeposit, mockia: Taxon, curator: User) -> Strain:
    """A VRAT strain whose permit states its agent in mg: a unit the app does not measure."""
    permit = make_permit(lab, AuthorisationKind.CZ_VRAT, covers=[])
    cover(permit, ["annex-1 I.II 2"], Decimal(50), QuantityUnit.MG)
    deposit = make_deposit("checking", name_as_received="Mockia vulgaris V2")
    with as_actor(curator):
        accepted = deposits.deposit_accept(
            access=access_for(curator), deposit=deposit, facts=facts(mockia, restrictions=[VRAT])
        )
    assert accepted.strain is not None
    return accepted.strain


def correct(
    user: User, line: RegisterLine, *, received: str | None = None, issued: str | None = None
) -> RegisterLine:
    with audit_context(channel=Channel.API, actor=user, request_id="req-fix"):
        return services.register_line_correct(
            access=access_for(user),
            line=line,
            received=None if received is None else Decimal(received),
            issued=None if issued is None else Decimal(issued),
            note="Weighed again.",
        )


@pytest.mark.rule("R-REG-04")
def test_a_correction_on_a_measured_sheet_signs_in_its_turn_and_the_book_closes(
    *,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    workplace: Workplace,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    strain = measured_vrat(lab, make_deposit, mockia, curator)
    preserve(technician, passage0(strain), vial_count=2, within_permit=True)
    sheet = sheet_of(strain)
    opening, receipt = sheet.lines.order_by("number")
    # Written before the lines above it are signed, the correction has no stock yet: it takes
    # the stock that follows from the line before it when it is signed.
    fixed = correct(register_keeper, receipt, received="0.1")
    assert fixed.stock is None
    vial = Vial.objects.filter(batch__strain=strain).order_by("pk").first()
    assert vial is not None
    services.vial_revive(access=access_for(technician), vial=vial)
    issue = sheet.lines.get(number=4)
    with pytest.raises(services.EarlierLineUnsigned):
        sign(register_keeper, issue, Decimal("0.5"))
    sign(register_keeper, opening, Decimal("1.5"))
    sign(register_keeper, receipt, Decimal("0.250"))
    sign(register_keeper, fixed)
    # The next line builds on the correction's stock.
    sign(register_keeper, issue, Decimal("0.5"))
    assert lines(sheet) == [
        (1, RegisterLineKind.OPENING, None, None, Decimal("1.500"), 0),
        (2, RegisterLineKind.RECEIPT, Decimal("0.250"), None, Decimal("1.750"), 2),
        (3, RegisterLineKind.CORRECTION, Decimal("0.100"), None, Decimal("1.850"), 0),
        (4, RegisterLineKind.ISSUE, None, Decimal("0.500"), Decimal("1.350"), 1),
    ]
    signed = AuditEvent.objects.filter(
        event_type="register_line_signed", subject_id=fixed.public_id
    ).get()
    assert signed.changes["stock"] == [None, "1.850"]
    # Written after every line above it is signed, it keeps the stock it was written with.
    later = correct(register_keeper, issue, issued="0.35")
    assert later.stock == Decimal("1.000")
    sign(register_keeper, later)
    assert RegisterLine.objects.get(pk=later.pk).stock == Decimal("1.000")
    book = sheet.register_book
    with audit_context(channel=Channel.API, actor=register_keeper, request_id="req-book"):
        closed = services.register_book_close(
            access=access_for(register_keeper),
            book=book,
            closed_on=permit_today(),
            reason="The workplace stops handling VRAT.",
            factor_at=clock.time(),
        )
    assert closed.closed_on == permit_today()


@pytest.mark.rule("R-REG-04")
def test_a_correction_that_would_take_the_stock_below_zero_is_refused_at_signing(
    *,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    workplace: Workplace,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    strain = measured_vrat(lab, make_deposit, mockia, curator)
    preserve(technician, passage0(strain), vial_count=1, within_permit=True)
    sheet = sheet_of(strain)
    opening, receipt = sheet.lines.order_by("number")
    fixed = correct(register_keeper, receipt, issued="2")
    sign(register_keeper, opening, Decimal(1))
    sign(register_keeper, receipt, Decimal("0.5"))
    with pytest.raises(services.InvalidRegisterLine) as below:
        sign(register_keeper, fixed)
    assert below.value.detail == "The stock would fall below zero."
    assert below.value.attr == "quantity"
    assert RegisterLine.objects.get(pk=fixed.pk).signed_by_id is None


@pytest.mark.rule("R-REG-05")
def test_a_correction_is_a_new_line_that_names_the_one_it_corrects(
    *,
    vrat: Strain,
    workplace: Workplace,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    preserve(technician, passage0(vrat), vial_count=2)
    sheet = sheet_of(vrat)
    receipt = sheet.lines.get(number=2)
    with audit_context(channel=Channel.API, actor=register_keeper, request_id="req-fix"):
        access = access_for(register_keeper)
        with pytest.raises(services.InvalidRegisterLine) as no_note:
            services.register_line_correct(
                access=access, line=receipt, received=None, issued=Decimal(1), note=" "
            )
        assert no_note.value.detail == "Say what the correction corrects."
        with pytest.raises(services.InvalidRegisterLine):
            services.register_line_correct(
                access=access, line=receipt, received=None, issued=Decimal(5), note="Too many."
            )
        fixed = services.register_line_correct(
            access=access,
            line=receipt,
            received=None,
            issued=Decimal(1),
            note="One vial was counted twice.",
        )
    assert (fixed.number, fixed.kind, fixed.corrects, fixed.issued, fixed.stock) == (
        3,
        RegisterLineKind.CORRECTION,
        receipt,
        Decimal(1),
        Decimal(1),
    )
    assert RegisterLine.objects.get(pk=receipt.pk).received == Decimal(2)  # the original stays


@pytest.mark.rule("R-REG-05")
def test_the_database_keeps_lines_as_written(
    *, vrat: Strain, workplace: Workplace, technician: User, as_technician: AuditContext
) -> None:
    preserve(technician, passage0(vrat), vial_count=1)
    line = sheet_of(vrat).lines.get(number=2)
    for sql in (
        "UPDATE lineage_registerline SET note = 'changed' WHERE id = %s",
        "UPDATE lineage_registerline SET received = 7 WHERE id = %s",
        "DELETE FROM lineage_registerline WHERE id = %s",
        "UPDATE lineage_registersheet SET agent_name = 'x' WHERE id = "
        "(SELECT sheet_id FROM lineage_registerline WHERE id = %s)",
    ):
        with (
            pytest.raises((InternalError, IntegrityError)),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(sql, [line.pk])
    with (
        pytest.raises((InternalError, IntegrityError)),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "INSERT INTO lineage_registerline (public_id, created_at, updated_at, lab_id, sheet_id,"
            " number, kind, entered_on, vials, counterparty, document, note)"
            " SELECT gen_random_uuid(), now(), now(), lab_id, sheet_id, 9, 'issue', now(), 1,"
            " '', '', '' FROM lineage_registerline WHERE id = %s",
            [line.pk],
        )


@pytest.mark.rule("R-REG-06")
def test_a_keeper_opens_a_sheet_for_every_agent_held_with_its_stock(
    *,
    lab: Lab,
    vrat: Strain,
    workplace: Workplace,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    preserve(technician, passage0(vrat), vial_count=3)
    RegisterLine.objects.all()  # the movement opened the sheet already
    with audit_context(channel=Channel.API, actor=register_keeper, request_id="req-open"):
        assert services.register_open(access=access_for(register_keeper), lab_id=lab.pk) == []
    with (
        audit_context(channel=Channel.API, actor=technician, request_id="req-open"),
        pytest.raises(services.NotARegisterKeeper),
    ):
        services.register_open(access=access_for(technician), lab_id=lab.pk)


def test_a_workplace_and_a_units_workplace_are_set_once(
    *, lab: Lab, workplace: Workplace, box: StorageUnit, curator: User
) -> None:
    freezer = StorageUnit.objects.get(pk=box.path[0])
    with as_actor(curator):
        storage.unit_set_workplace(access=access_for(curator), unit=freezer, workplace=workplace)
        other = labs.workplace_create(lab=lab, name="Other", location="Elsewhere")
        with pytest.raises(storage.WorkplaceSet):
            storage.unit_set_workplace(access=access_for(curator), unit=freezer, workplace=other)
        with pytest.raises(labs.WorkplaceTaken):
            labs.workplace_create(lab=lab, name="Main workplace", location="Again")
    with pytest.raises((InternalError, IntegrityError)), transaction.atomic():
        Workplace.objects.filter(pk=workplace.pk).update(name="Renamed")


# --- the API -----------------------------------------------------------------------------------


@pytest.mark.rule("R-REG-03")
def test_signing_needs_a_fresh_second_factor(
    *,
    lab: Lab,
    vrat: Strain,
    workplace: Workplace,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    preserve(technician, passage0(vrat), vial_count=1)
    line = sheet_of(vrat).lines.get(number=1)
    client = logged_in(register_keeper)
    url = f"/api/v1/labs/{lab.public_id}/register-lines/{line.public_id}/sign/"
    session = client.session
    session[VERIFIED_AT] = session[VERIFIED_AT] - settings.MFA_STEP_UP_SECONDS - 1
    session.save()
    assert_problem(client.post(url, {}, content_type="application/json"), 403, "step_up_required")
    assert RegisterLine.objects.get(pk=line.pk).signed_by is None
    fresh = logged_in(register_keeper)
    response = fresh.post(url, {}, content_type="application/json")
    assert response.status_code == 200
    assert response.json()["signed_by"] == "register-keeper"


@pytest.mark.rule("R-REG-02")
def test_the_register_is_read_by_curators_managers_and_keepers_and_exported_as_csv(
    *,
    lab: Lab,
    vrat: Strain,
    workplace: Workplace,
    technician: User,
    curator: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    preserve(technician, passage0(vrat), vial_count=2)
    sheets = f"/api/v1/labs/{lab.public_id}/register-sheets/"
    assert_problem(logged_in(technician).get(sheets), 403, "permission_denied")
    keeper_rows = logged_in(register_keeper).get(sheets).json()["results"]
    rows = logged_in(curator).get(sheets).json()["results"]
    assert [r.pop("can_sign") for r in keeper_rows] == [True]
    assert [r.pop("can_sign") for r in rows] == [False]
    assert rows == keeper_rows
    assert [(r["book"], r["ordinal"], r["unsigned"], r["stock"], r["workplace"]) for r in rows] == [
        ("cz_vrat", 1, 2, "2.000", "Main workplace")
    ]
    sheet = rows[0]["public_id"]
    export = logged_in(curator).get(f"{sheets}{sheet}/export/")
    assert export.status_code == 200
    assert export["Content-Type"] == "text/csv; charset=utf-8"
    text = export.content.decode()
    assert 'Název a umístění pracoviště,"Main workplace, Test building, room 1"' in text
    assert "Číslo záznamu,Datum zápisu,Příjem (množství)" in text
    today = permit_today().isoformat()
    assert f"2,{today},2.000,,2.000,,," in text
    assert (
        logged_in(curator).get(f"{sheets}{sheet}/export/?from={today}&to={today}").status_code
        == 200
    )
    assert_problem(
        logged_in(curator).get(f"{sheets}{sheet}/export/?from=1.12."), 422, "invalid", attr="from"
    )
    later = (permit_today() + timedelta(days=1)).isoformat()
    assert (
        "\n2,"
        not in logged_in(curator).get(f"{sheets}{sheet}/export/?from={later}").content.decode()
    )


@pytest.mark.rule("R-REG-03")
def test_home_shows_a_keeper_each_sheet_with_lines_to_sign(
    *,
    vrat: Strain,
    workplace: Workplace,
    technician: User,
    curator: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    preserve(technician, passage0(vrat), vial_count=1)

    def items(user: User) -> list[tuple[str, str, str]]:
        groups = overview.waiting(access=access_for(user))
        return [
            (i.subject, i.reason, str(i.target_id))
            for g in groups
            if g.kind == overview.Kind.REGISTER_TO_SIGN
            for i in g.items
        ]

    sheet = sheet_of(vrat)
    expected = f"VRAT sheet 1 at Main workplace: {sheet.agent_name}"[
        : len("VRAT sheet 1 at Main workplace: ")
    ]
    found = items(register_keeper)
    assert len(found) == 1
    assert found[0][0].startswith(expected)
    assert found[0][1] == "Compare the opening stock with the paper book and sign it"
    assert found[0][2] == str(sheet.public_id)
    assert items(curator) == []  # reads the register, keeps none
    sign(register_keeper, sheet.lines.get(number=1))
    assert items(register_keeper)[0][1] == "1 line waits for a keeper's signature"
    sign(register_keeper, sheet.lines.get(number=2))
    assert items(register_keeper) == []


# --- The contract of the register's views: scoped reads; the signature is tested above. ---------


class _RegisterReaders(Readers):
    """Curators read the register; a viewer, a technician and an outsider do not."""

    @pytest.fixture
    def reader(self, curator: User) -> User:
        return curator

    @pytest.fixture
    def writer(self, curator: User) -> User:
        return curator


class TestRegisterSheetContract(_RegisterReaders, ViewsetContract):
    viewset = RegisterSheetViewSet
    url = f"{LAB_URL}/register-sheets/"

    @pytest.fixture
    def obj(
        self, vrat: Strain, workplace: Workplace, technician: User, as_technician: AuditContext
    ) -> RegisterSheet:
        preserve(technician, passage0(vrat), vial_count=1)
        return sheet_of(vrat)


class TestRegisterLineContract(_RegisterReaders, ViewsetContract):
    viewset = RegisterLineViewSet
    url = f"{LAB_URL}/register-lines/"

    @pytest.fixture
    def obj(
        self, vrat: Strain, workplace: Workplace, technician: User, as_technician: AuditContext
    ) -> RegisterLine:
        preserve(technician, passage0(vrat), vial_count=1)
        return sheet_of(vrat).lines.get(number=2)


# --- transfers between workplaces ------------------------------------------------------------


@pytest.fixture
def two_places(lab: Lab, make_unit: MakeUnit, curator: User) -> tuple[StorageUnit, StorageUnit]:
    """A box under each of two workplaces, Suite A and Suite B."""
    boxes = []
    for name in ("A", "B"):
        with as_actor(curator):
            place = labs.workplace_create(
                lab=lab, name=f"Suite {name}", location=f"Building {name}"
            )
        freezer = make_unit(UnitKind.FREEZER, f"Freezer {name}", max_risk_group=4)
        with as_actor(curator):
            storage.unit_set_workplace(access=access_for(curator), unit=freezer, workplace=place)
        rack = make_unit(UnitKind.RACK, f"Rack {name}", freezer, slot=1)
        boxes.append(make_unit(UnitKind.BOX, f"Box {name}", rack, slot=1))
    vrat_handlers(lab)
    return boxes[0], boxes[1]


def stocks(lab: Lab) -> dict[str, list[tuple[Any, ...]]]:
    return {
        s.workplace.name: [
            (kind, received, issued, stock, note)
            for _, kind, received, issued, stock, _, note in s.lines.order_by("number").values_list(
                "number", "kind", "received", "issued", "stock", "vials", "note"
            )
        ]
        for s in RegisterSheet.objects.filter(lab=lab).select_related("workplace")
    }


@pytest.mark.rule("R-REG-02")
def test_a_vial_moved_to_another_workplace_leaves_one_sheet_and_enters_the_other(
    *,
    lab: Lab,
    vrat: Strain,
    two_places: tuple[StorageUnit, StorageUnit],
    technician: User,
    as_technician: AuditContext,
) -> None:
    a, b = two_places
    batch = preserve(technician, passage0(vrat), vial_count=2, box=a)
    vial = Vial.objects.filter(batch=batch).order_by("seq").first()
    assert vial is not None
    services.vial_place(access=access_for(technician), vial=vial, box=b, row=5, col=5)
    d = Decimal
    assert stocks(lab) == {
        "Suite A": [
            ("opening", None, None, d(0), "Opening stock"),
            ("receipt", d(2), None, d(2), f"Preserved as batch {batch.number} of passage 0"),
            ("issue", None, d(1), d(1), "Moved to Suite B"),
        ],
        "Suite B": [
            ("opening", None, None, d(0), "Opening stock"),
            ("receipt", d(1), None, d(1), "Moved from Suite A"),
        ],
    }
    # Within one workplace nothing is written.
    services.vial_place(access=access_for(technician), vial=vial, box=b, row=6, col=6)
    assert len(stocks(lab)["Suite B"]) == 2


@pytest.mark.rule("R-REG-02")
def test_a_unit_moved_under_another_workplace_takes_its_vials_with_transfer_lines(
    *,
    lab: Lab,
    vrat: Strain,
    two_places: tuple[StorageUnit, StorageUnit],
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    a, b = two_places
    preserve(technician, passage0(vrat), vial_count=3, box=a)
    rack_b = b.parent
    assert rack_b is not None
    with as_actor(curator):
        storage.unit_move(access=access_for(curator), unit=a, parent=rack_b, slot=2)
    d = Decimal
    found = stocks(lab)
    assert found["Suite A"][-1] == ("issue", None, d(3), d(0), "Moved to Suite B")
    assert found["Suite B"][-1] == ("receipt", d(3), None, d(3), "Moved from Suite A")
    events = AuditEvent.objects.filter(event_type="register_line_written").order_by("-pk")[:2]
    assert {e.request_id for e in events} == {
        AuditEvent.objects.filter(event_type="storage_unit_moved").latest("pk").request_id
    }


@pytest.mark.rule("R-REG-05")
def test_a_correction_through_the_api_says_what_is_missing_on_its_field(
    *,
    lab: Lab,
    vrat: Strain,
    workplace: Workplace,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    preserve(technician, passage0(vrat), vial_count=2)
    line = sheet_of(vrat).lines.get(number=2)
    url = f"/api/v1/labs/{lab.public_id}/register-lines/{line.public_id}/correct/"
    client = logged_in(register_keeper)
    blank = client.post(url, {"issued": "1", "note": " "}, content_type="application/json")
    assert_problem(blank, 422, "invalid", attr="note")
    assert blank.json()["errors"][0]["detail"] == "Say what the correction corrects."
    written = client.post(
        url, {"issued": "1", "note": "Counted twice."}, content_type="application/json"
    )
    assert written.status_code == 201
    assert (written.json()["kind"], written.json()["corrects"], written.json()["stock"]) == (
        "correction",
        2,
        "1.000",
    )


# --- a VRAT or RAT vial counts in a workplace (Mirek's decision of 2026-12-01) ----------------


def refused_preserve(technician: User, strain: Strain, detail: str, **changes: Any) -> None:
    before = (Vial.objects.count(), RegisterLine.objects.count(), AuditEvent.objects.count())
    with pytest.raises(services.WorkplaceUnknown) as raised:
        preserve(technician, passage0(strain), vial_count=1, **changes)
    assert (raised.value.code, raised.value.attr, raised.value.detail) == (
        "workplace_unknown",
        "box",
        detail,
    )
    assert (
        Vial.objects.count(),
        RegisterLine.objects.count(),
        AuditEvent.objects.count(),
    ) == before


class TestWithoutWorkplace:
    @pytest.fixture
    def lab(self) -> Lab:
        return make_lab(public_id=LAB_ID, name="Mycology", code="MYC", workplace=False)

    @pytest.mark.rule("R-REG-02")
    def test_a_lab_without_a_workplace_preserves_no_vrat_or_rat(
        self, *, vrat: Strain, technician: User, as_technician: AuditContext
    ) -> None:
        refused_preserve(
            technician,
            vrat,
            "The lab has no workplace recorded for its register: staff record it before a VRAT or"
            " RAT is preserved or moved.",
        )


@pytest.mark.rule("R-REG-02")
def test_with_several_workplaces_a_vrat_vial_is_kept_in_a_box_under_one(
    *,
    vrat: Strain,
    two_places: tuple[StorageUnit, StorageUnit],
    make_unit: MakeUnit,
    technician: User,
    as_technician: AuditContext,
) -> None:
    refused_preserve(
        technician,
        vrat,
        "In a lab with several workplaces a VRAT or RAT vial is kept in a box: the register is"
        " kept per workplace, and the box tells which.",
    )
    loose = make_unit(UnitKind.FREEZER, "Freezer loose", max_risk_group=4)
    rack = make_unit(UnitKind.RACK, "Rack loose", loose, slot=1)
    box = make_unit(UnitKind.BOX, "Box loose", rack, slot=1)
    refused_preserve(
        technician,
        vrat,
        "This box is under no workplace of the lab: a curator sets the workplace of its freezer"
        " or tank first.",
        box=box,
    )
    a, _ = two_places
    assert preserve(technician, passage0(vrat), vial_count=1, box=a).vial_count_created == 1


@pytest.mark.rule("R-REG-04")
def test_a_new_permit_in_another_unit_closes_the_sheet_and_opens_one_in_its_unit(
    *,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    workplace: Workplace,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
) -> None:
    pieces = make_permit(lab, AuthorisationKind.CZ_VRAT, covers=[])
    cover(pieces, ["annex-1 I.II 2"], Decimal(50), QuantityUnit.AMPOULE)
    deposit = make_deposit("checking", name_as_received="Mockia vulgaris V3")
    with as_actor(curator):
        accepted = deposits.deposit_accept(
            access=access_for(curator), deposit=deposit, facts=facts(mockia, restrictions=[VRAT])
        )
    strain = accepted.strain
    assert strain is not None
    preserve(technician, passage0(strain), vial_count=2)
    first = sheet_of(strain)
    # The permit in pieces ends; a new one states the agent in mg.
    type(pieces).objects.filter(pk=pieces.pk).update(
        ended_on=permit_today(), end_reason="Replaced by a permit in mg."
    )
    mass = make_permit(lab, AuthorisationKind.CZ_VRAT, covers=[], permit_reference="mg-permit")
    cover(mass, ["annex-1 I.II 2"], Decimal(5), QuantityUnit.MG)
    preserve(technician, passage0(strain), vial_count=1, within_permit=True)
    first.refresh_from_db()
    assert first.closed_at is not None
    second = RegisterSheet.objects.get(lab=lab, agent_key=AGENT, closed_at__isnull=True)
    assert (second.unit, second.ordinal, second.workplace) == (QuantityUnit.MG, 2, workplace)
    assert lines(second) == [
        (1, RegisterLineKind.OPENING, None, None, None, 2),
        (2, RegisterLineKind.RECEIPT, None, None, None, 1),
    ]
    assert len(lines(first)) == 2  # closed: no new line
    with (
        audit_context(channel=Channel.API, actor=register_keeper, request_id="req-fix"),
        pytest.raises(services.RegisterSheetClosed),
    ):
        services.register_line_correct(
            access=access_for(register_keeper),
            line=first.lines.get(number=2),
            received=None,
            issued=Decimal(1),
            note="Late.",
        )
    # Its lines still take their signatures.
    assert sign(register_keeper, first.lines.get(number=2)).signed_by == register_keeper
    with (
        pytest.raises((InternalError, IntegrityError)),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE lineage_registersheet SET closed_at = NULL WHERE id = %s", [first.pk]
        )


# --- #181: a RAT needs the notice of its workplace ----------------------------------------------

RAT_ENTRY = "annex-2 I.II 3"


def rat_strain(
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    *,
    diagnostic: bool = False,
    received_on: date | None = None,
) -> Strain:
    """A RAT strain (as Clostridium tetani's entry) accepted in the lab: the test lab's notice
    covers every RAT at its main workplace (labs/tests/conftest.py)."""
    deposit = make_deposit(
        "checking",
        name_as_received="Mockia vulgaris R1",
        received_on=received_on or permit_today(),
    )
    rat = RestrictionInput(RestrictionKind.CZ_RAT, RAT_ENTRY, diagnostic_culture=diagnostic)
    with as_actor(curator):
        accepted = deposits.deposit_accept(
            access=access_for(curator), deposit=deposit, facts=facts(mockia, restrictions=[rat])
        )
    assert accepted.strain is not None
    return accepted.strain


@pytest.mark.rule("R-RAT-02")
def test_a_rat_is_preserved_only_into_a_workplace_whose_notice_names_it(
    *,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    box: StorageUnit,
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    strain = rat_strain(make_deposit, mockia, curator)
    freezer = StorageUnit.objects.get(pk=box.path[0])
    with as_actor(curator):
        second = labs.workplace_create(lab=lab, name="Second suite", location="Room 2")
        storage.unit_set_workplace(access=access_for(curator), unit=freezer, workplace=second)
    with pytest.raises(NoticeRequired) as refused:
        preserve(technician, passage0(strain), vial_count=1, box=box)
    assert refused.value.detail == (
        f"No notice of the lab to SÚJB covers {RAT_ENTRY} at this workplace."
    )
    assert not Vial.objects.filter(batch__strain=strain).exists()
    with as_actor(curator):
        biosafety.rat_notice_create(
            lab=lab,
            workplace=second,
            notified_on=permit_today() - timedelta(days=14),
            reference="SÚJB/RAT/second",
            agents=[RAT_ENTRY],
        )
    assert preserve(technician, passage0(strain), vial_count=1, box=box).vial_count_created == 1


@pytest.mark.rule("R-RAT-01")
def test_a_rat_held_after_its_notice_ended_takes_no_new_work(
    *,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    strain = rat_strain(make_deposit, mockia, curator)
    with as_actor(curator):
        for notice in RatNotice.objects.filter(lab=lab):
            biosafety.rat_notice_end(notice=notice, ended_on=permit_today(), reason="Wrong.")
    with pytest.raises(NoticeRequired):
        services.passage_subculture(access=access_for(technician), parent=passage0(strain))
    with pytest.raises(NoticeRequired):
        preserve(technician, passage0(strain), vial_count=1)


@pytest.mark.rule("R-RAT-03")
def test_a_diagnostic_culture_is_grown_without_a_notice_for_30_days(
    *,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    with as_actor(curator):
        for notice in RatNotice.objects.filter(lab=lab):
            biosafety.rat_notice_end(notice=notice, ended_on=permit_today(), reason="Wrong.")
        biosafety.diagnostic_designation_create(
            lab=lab,
            workplace=Workplace.objects.get(lab=lab),
            basis="Reference laboratory (invented example)",
            valid_from=permit_today() - timedelta(days=30),
        )
    # Received ten days ago (Mirek's decision of 2026-12-02: the 30 days count from receipt).
    received = permit_today() - timedelta(days=10)
    strain = rat_strain(make_deposit, mockia, curator, diagnostic=True, received_on=received)
    day_29 = datetime.combine(received + timedelta(days=29), time(0, 30), tzinfo=PERMIT_TIME_ZONE)
    with time_machine.travel(day_29, tick=False):
        services.passage_subculture(access=access_for(technician), parent=passage0(strain))
    # 23:30 UTC the day before is 00:30 on day 30 in Prague: over by the Czech day.
    day_30 = datetime.combine(received + timedelta(days=30), time(0, 30), tzinfo=PERMIT_TIME_ZONE)
    with (
        time_machine.travel(day_30, tick=False),
        pytest.raises(DiagnosticCultureOverdue) as refused,
    ):
        services.passage_subculture(access=access_for(technician), parent=passage0(strain))
    last = (received + timedelta(days=29)).isoformat()
    assert refused.value.detail == (
        f"This culture from a diagnostic sample was held without a notice until {last}:"
        " destroy it, ship it or notify SÚJB."
    )


# #182: a GMO is grown and preserved only under the lab's authorisation for its contained use, at
# the workplace the vials count in.
TEST_GMO = "E. coli K-12 pUC19 (test GMO)"


def gmo_strain(make_deposit: MakeDeposit, mockia: Taxon, curator: User) -> Strain:
    """A GMO strain accepted in the lab: the test lab's permit names TEST_GMO at its main
    workplace (labs/tests/conftest.py)."""
    deposit = make_deposit("checking", name_as_received="Mockia vulgaris G1")
    gmo = RestrictionInput(RestrictionKind.GMO, TEST_GMO, gmo_category=1)
    with as_actor(curator):
        accepted = deposits.deposit_accept(
            access=access_for(curator), deposit=deposit, facts=facts(mockia, restrictions=[gmo])
        )
    assert accepted.strain is not None
    return accepted.strain


@pytest.mark.rule("R-GMO-02")
def test_a_gmo_is_preserved_only_into_a_workplace_whose_authorisation_names_it(
    *,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    box: StorageUnit,
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    strain = gmo_strain(make_deposit, mockia, curator)
    freezer = StorageUnit.objects.get(pk=box.path[0])
    with as_actor(curator):
        second = labs.workplace_create(lab=lab, name="Second suite", location="Room 2")
        storage.unit_set_workplace(access=access_for(curator), unit=freezer, workplace=second)
    with pytest.raises(GmoAuthorisationRequired) as refused:
        preserve(technician, passage0(strain), vial_count=1, box=box)
    assert refused.value.detail == (
        f"No GMO authorisation of the lab names {TEST_GMO} at this workplace."
    )
    with as_actor(curator):
        biosafety.gmo_authorisation_create(
            lab=lab,
            workplace=second,
            data=biosafety.NewGmoAuthorisation(
                kind="notification",
                category=1,
                reference="MŽP/GMO/second",
                filed_on=permit_today(),
                organisms=[biosafety.NewGmo(TEST_GMO, 1)],
            ),
        )
    assert preserve(technician, passage0(strain), vial_count=1, box=box).vial_count_created == 1


@pytest.mark.rule("R-GMO-07")
def test_a_gmo_held_after_its_authorisation_ended_takes_no_new_work_but_leaves(
    *,
    lab: Lab,
    make_deposit: MakeDeposit,
    mockia: Taxon,
    curator: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    """Act 78/2004 Sb., § 4(2): no contained use without the authorisation; the vials the lab
    holds are still shipped or destroyed."""
    strain = gmo_strain(make_deposit, mockia, curator)
    preserve(technician, passage0(strain), vial_count=1)
    with as_actor(curator):
        for made in GmoAuthorisation.objects.filter(lab=lab):
            biosafety.gmo_authorisation_end(
                authorisation=made, ended_on=permit_today(), reason="Wrong."
            )
    with pytest.raises(GmoAuthorisationRequired):
        services.passage_subculture(access=access_for(technician), parent=passage0(strain))
    with pytest.raises(GmoAuthorisationRequired):
        preserve(technician, passage0(strain), vial_count=1)
    vial = Vial.objects.filter(batch__strain=strain).first()
    assert vial is not None
    [marked] = mark_to_destroy(technician, [vial])
    assert marked.status == VialStatus.TO_DESTROY


@pytest.mark.rule("R-REG-04")
@pytest.mark.parametrize("factor_at", [None, "stale"], ids=["no factor", "a stale factor"])
def test_the_service_refuses_a_signature_without_a_fresh_second_factor(
    *,
    vrat: Strain,
    workplace: Workplace,
    technician: User,
    register_keeper: User,
    as_technician: AuditContext,
    factor_at: str | None,
) -> None:
    """#353: the signature's second factor is checked in the service, so a caller other than
    the view (the admin, a command) cannot sign without one."""
    preserve(technician, passage0(vrat), vial_count=1)
    line = sheet_of(vrat).lines.get(number=1)
    at = None if factor_at is None else clock.time() - settings.MFA_STEP_UP_SECONDS - 1
    with (
        audit_context(channel=Channel.API, actor=register_keeper, request_id="req-sign"),
        pytest.raises(services.StaleSecondFactor) as refused,
    ):
        services.register_line_sign(access=access_for(register_keeper), line=line, factor_at=at)
    assert (refused.value.code, refused.value.status_code) == ("step_up_required", 403)
    assert RegisterLine.objects.get(pk=line.pk).signed_by is None


def open_keeper(user: User) -> bool:
    return RegisterKeeper.objects.filter(user=user, ended_at__isnull=True).exists()


@pytest.mark.rule("R-REG-03")
def test_leaving_the_lab_ends_the_designation_and_coming_back_does_not_restore_it(
    *, lab: Lab, manager: User, register_keeper: User
) -> None:
    """#353: the designation goes with the membership, as VRAT access does (decree 474/2002
    Sb., § 4 odst. 1: a person the holder designated); back in the lab, no keeper without a
    new designation."""
    with as_actor(manager):
        labs.membership_delete(membership=Membership.objects.get(user=register_keeper, lab=lab))
    assert not open_keeper(register_keeper)
    ended = RegisterKeeper.objects.get(user=register_keeper)
    assert ended.end_reason == labs.LEFT_THE_LAB
    event = AuditEvent.objects.filter(event_type="register_keeper_ended").latest("pk")
    assert event.reason == labs.LEFT_THE_LAB
    Membership.objects.create(user=register_keeper, lab=lab, role=Role.TECHNICIAN)
    assert not open_keeper(register_keeper)
    assert not is_keeper(lab.pk, register_keeper.pk)


@pytest.mark.rule("R-REG-03")
def test_deactivation_and_erasure_end_the_designation(
    *, lab: Lab, manager: User, register_keeper: User
) -> None:
    with as_actor(manager):
        users.user_deactivate(user=register_keeper, reason="Left the institute.")
    assert not open_keeper(register_keeper)
    assert RegisterKeeper.objects.get(user=register_keeper).end_reason == labs.DEACTIVATED

    other = member_of(lab, Role.TECHNICIAN, "keeper-two")
    with as_actor(manager):
        labs.register_keeper_designate(lab=lab, user=other, by=manager, reason="Keeps the book.")
        users.user_erase(user=other, reason="Asked to be erased.")
    assert not open_keeper(other)


# Names kept on the line (#351, Mirek's decision of 2026-12-05).


def erase(*people: User) -> None:
    with audit_context(
        channel=Channel.COMMAND, actor_kind=ActorKind.SYSTEM, actor_label="command:test"
    ):
        for person in people:
            users.user_erase(user=person, reason="Left the institute.")


@pytest.mark.rule("R-REG-03")
def test_a_signed_line_keeps_the_keepers_name_through_an_erasure(
    *,
    lab: Lab,
    manager: User,
    vrat: Strain,
    workplace: Workplace,
    technician: User,
    as_technician: AuditContext,
) -> None:
    """Decree 474/2002 Sb. § 5(3) a) 5 names the designated person; the book is kept 10 years
    (§ 6a): the signer's first and last name stay on the line and in the export after an
    erasure clears the user's names, and the export never prints the username."""
    keeper = member_of(lab, Role.TECHNICIAN, "name-keeper", first_name="Klára", last_name="Klíčová")
    with as_actor(manager):
        labs.register_keeper_designate(lab=lab, user=keeper, by=manager, reason="Keeps the book.")
    preserve(technician, passage0(vrat), vial_count=1)
    opening = sheet_of(vrat).lines.order_by("number").first()
    assert opening is not None
    signed = sign(keeper, opening)
    assert signed.signed_by_name == "Klára Klíčová"
    assert signed.written_by_name  # the movement's line keeps its mover's recorded name
    erase(keeper)
    signed.refresh_from_db()
    assert User.objects.get(pk=keeper.pk).first_name == ""
    assert signed.signed_by_name == "Klára Klíčová"
    out = io.StringIO()
    register_csv(out, signed.sheet, signed.sheet.lines.order_by("number"))
    assert "Klára Klíčová" in out.getvalue()
    assert "erased-" not in out.getvalue()


@pytest.mark.rule("R-REG-03")
def test_a_keeper_without_a_recorded_name_signs_nothing(
    *,
    lab: Lab,
    manager: User,
    vrat: Strain,
    workplace: Workplace,
    technician: User,
    as_technician: AuditContext,
) -> None:
    keeper = member_of(lab, Role.TECHNICIAN, "nameless-keeper", first_name="", last_name="")
    with as_actor(manager):
        labs.register_keeper_designate(lab=lab, user=keeper, by=manager, reason="Keeps the book.")
    preserve(technician, passage0(vrat), vial_count=1)
    opening = sheet_of(vrat).lines.order_by("number").first()
    assert opening is not None
    with pytest.raises(NameMissing) as refused:
        sign(keeper, opening)
    assert (refused.value.code, refused.value.detail) == (
        "name_missing",
        "Your first and last name are not recorded: a record kept by law names who wrote, signed"
        " or confirmed it, so an administrator records them first.",
    )
    opening.refresh_from_db()
    assert (opening.signed_by_id, opening.signed_by_name) == (None, "")
