"""#183: the GMO operating diary (decree 209/2004 Sb., § 8 odst. 3 to 8; act 78/2004 Sb., § 19
b)).

A GMO strain (the test GMO E. coli K-12 pUC19, category 1) in a lab whose workplace holds the
test GMO permit of category 4 (labs/tests/conftest.py): its accession and every movement of its
vials write an entry in the diary of that authorisation; people write inspections, incidents,
deviations and primary data; a register keeper signs each entry with a fresh second factor; a
correction names the corrected entry; the diary closes once with the final report and is kept
five years. Nothing ever changes but by those writes (triggers).
"""

import time
from datetime import date, datetime, timedelta
from typing import Any

import pytest
import time_machine
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from cultures.audit.context import AuditContext, audit_context
from cultures.audit.models import ActorKind, AuditEvent, Channel
from cultures.biosafety import services as biosafety
from cultures.biosafety.models import GmoAuthorisation, GmoFinalReport
from cultures.biosafety.policy import PERMIT_TIME_ZONE, permit_today
from cultures.core.exceptions import Forbidden
from cultures.core.testing import ViewsetContract, assert_problem, logged_in
from cultures.deposits import services as deposits
from cultures.deposits.tests.support import GMO, MakeDeposit, as_actor, facts
from cultures.labs import services as labs
from cultures.labs.access import access_for
from cultures.labs.models import Lab, Membership, Training, TrainingKind, Workplace
from cultures.labs.permissions import Role
from cultures.labs.tests.conftest import member_of, train
from cultures.lineage import services
from cultures.lineage.api.views import GmoDiaryEntryViewSet, GmoDiaryViewSet
from cultures.lineage.models import (
    Batch,
    GmoDiary,
    GmoDiaryEntry,
    GmoDiaryEntryKind,
    Passage,
    VialStatus,
)
from cultures.overview import selectors as overview
from cultures.storage import services as storage
from cultures.storage.models import UnitKind
from cultures.storage.tests.conftest import MakeUnit
from cultures.strains.models import Strain
from cultures.taxonomy.models import Taxon
from cultures.users import services as user_services
from cultures.users.models import User
from cultures.users.signin import VERIFIED_AT

from .support import LAB_URL, preserve
from .test_contract import Readers

pytestmark = pytest.mark.django_db


@pytest.fixture
def gmo(lab: Lab, make_deposit: MakeDeposit, mockia: Taxon, curator: User) -> Strain:
    deposit = make_deposit("checking", name_as_received="E. coli K-12 pUC19 G1")
    with as_actor(curator):
        accepted = deposits.deposit_accept(
            access=access_for(curator), deposit=deposit, facts=facts(mockia, restrictions=[GMO])
        )
    assert accepted.strain is not None
    return accepted.strain


@pytest.fixture
def diary(gmo: Strain) -> GmoDiary:
    return GmoDiary.objects.get(lab_id=gmo.lab_id)


@pytest.fixture(autouse=True)
def named(technician: User, manager: User) -> None:
    """The diary keeps the names of who writes, decides and signs (Mirek's decision of
    2026-12-05): the members here have theirs recorded."""
    for user, first, last in ((technician, "Tomáš", "Vzorový"), (manager, "Marie", "Příkladná")):
        user.first_name, user.last_name = first, last
        user.save(update_fields=["first_name", "last_name"])


@pytest.fixture
def register_keeper(lab: Lab, manager: User) -> User:
    user = member_of(lab, Role.TECHNICIAN, "diary-keeper", first_name="Klára", last_name="Klíčová")
    with as_actor(manager):
        labs.register_keeper_designate(lab=lab, user=user, by=manager, reason="Keeps the books.")
    return user


def entries(diary: GmoDiary) -> list[tuple[Any, ...]]:
    return list(
        diary.entries.order_by("number").values_list("number", "kind", "text", "vials", "received")
    )


def write(user: User, diary: GmoDiary, **values: Any) -> GmoDiaryEntry:
    with audit_context(channel=Channel.API, actor=user, request_id="req-diary"):
        return services.gmo_diary_entry_write(
            access=access_for(user), diary=diary, entry=services.ManualEntry(**values)
        )


def sign(user: User, entry: GmoDiaryEntry) -> GmoDiaryEntry:
    with audit_context(channel=Channel.API, actor=user, request_id="req-sign"):
        return services.gmo_diary_entry_sign(
            access=access_for(user), entry=entry, factor_at=time.time()
        )


def close(user: User, diary: GmoDiary, closed_on: date | None = None) -> GmoDiary:
    with audit_context(channel=Channel.API, actor=user, request_id="req-close"):
        return services.gmo_diary_close(
            factor_at=time.time(),
            access=access_for(user),
            diary=diary,
            closed_on=closed_on or permit_today(),
            final_report="ZZ/2026/1",
            assessment="Assessed positively by the expert adviser on the day of the report.",
        )


def refused(error: type[Exception], code: str, attr: str | None, call: Any, detail: str) -> None:
    with pytest.raises(error) as raised:
        call()
    assert (raised.value.code, raised.value.attr, raised.value.detail) == (  # type: ignore[attr-defined]
        code,
        attr,
        detail,
    )


@pytest.mark.rule("R-GMO-08")
def test_an_accession_and_a_preservation_write_their_entries_in_the_authorisations_diary(
    *, gmo: Strain, diary: GmoDiary, technician: User, as_technician: AuditContext
) -> None:
    preserve(technician, Passage.objects.get(strain=gmo, number=0), vial_count=3)
    assert diary.authorisation == GmoAuthorisation.objects.get(lab_id=gmo.lab_id)
    assert entries(diary) == [
        (1, GmoDiaryEntryKind.MOVEMENT, f"Accessioned as {gmo.accession_number}", 0, True),
        (2, GmoDiaryEntryKind.MOVEMENT, entries(diary)[1][2], 3, True),
    ]
    second = diary.entries.get(number=2)
    assert second.gmo is not None
    assert (second.strain, second.gmo.name, second.written_by) == (gmo, GMO.reference, technician)
    assert second.entered_on == permit_today()
    assert AuditEvent.objects.filter(event_type="gmo_diary_opened").count() == 1


@pytest.mark.rule("R-GMO-08")
def test_material_leaving_writes_an_issue_entry(
    *, gmo: Strain, diary: GmoDiary, technician: User, as_technician: AuditContext
) -> None:
    batch = preserve(technician, Passage.objects.get(strain=gmo, number=0), vial_count=2)
    vial = batch.vials.order_by("pk").first()
    assert vial is not None
    services.vial_transition(
        access=access_for(technician), vial=vial, status=VialStatus.LOST, reason="dropped"
    )
    last = diary.entries.order_by("-number").first()
    assert last is not None
    assert (last.kind, last.vials, last.received, last.text) == (
        GmoDiaryEntryKind.MOVEMENT,
        1,
        False,
        "Lost: dropped",
    )


def test_a_strain_with_no_gmo_writes_no_diary(
    *, strain: Strain, technician: User, as_technician: AuditContext
) -> None:
    preserve(technician, Passage.objects.get(strain=strain, number=0), vial_count=1)
    assert not GmoDiaryEntry.objects.exists()


@pytest.mark.rule("R-GMO-09")
def test_people_write_inspections_incidents_deviations_and_data(
    *, diary: GmoDiary, technician: User
) -> None:
    write(technician, diary, kind="inspection", text="Monthly check of the room.", result="Sealed.")
    write(technician, diary, kind="incident", text="A tube cracked in the centrifuge.")
    write(
        technician,
        diary,
        kind="deviation",
        text="Grown at 30 °C, not 37 °C.",
        reason="The incubator failed.",
        occurred_on=permit_today() - timedelta(days=1),
    )
    write(technician, diary, kind="data", text="OD600 0.82 after 16 h.")
    assert [e[1] for e in entries(diary)[1:]] == ["inspection", "incident", "deviation", "data"]
    inspection = diary.entries.get(kind="inspection")
    assert (inspection.result, inspection.written_by) == ("Sealed.", technician)


@pytest.mark.rule("R-GMO-09")
@pytest.mark.parametrize(
    ("values", "attr", "detail"),
    [
        (
            {"kind": "movement", "text": "x"},
            "kind",
            "Choose an inspection, an incident, a deviation or primary data.",
        ),
        ({"kind": "data", "text": " "}, "text", "Say what happened."),
        ({"kind": "inspection", "text": "x"}, "result", "Give the inspection's result."),
        (
            {"kind": "data", "text": "x", "result": "y"},
            "result",
            "Only an inspection has a result.",
        ),
        (
            {"kind": "deviation", "text": "x", "occurred_on": date(2026, 1, 1)},
            "reason",
            "Say why the handling deviated.",
        ),
        (
            {"kind": "deviation", "text": "x", "reason": "y"},
            "occurred_on",
            "Give the day the deviation was decided or happened.",
        ),
        ({"kind": "data", "text": "x", "reason": "y"}, "reason", "Only a deviation has a reason."),
        (
            {"kind": "data", "text": "x", "occurred_on": date(2026, 1, 1)},
            "occurred_on",
            "Only a deviation has a day of its own.",
        ),
        ({"kind": "data", "text": "x" * 4001}, "text", "Use at most 4000 characters."),
    ],
)
def test_a_manual_entry_takes_the_fields_of_its_kind(
    *, diary: GmoDiary, technician: User, values: dict[str, Any], attr: str, detail: str
) -> None:
    refused(
        services.InvalidDiaryEntry,
        "invalid",
        attr,
        lambda: write(technician, diary, **values),
        detail,
    )
    assert diary.entries.count() == 1


def test_a_deviation_day_is_not_in_the_future(*, diary: GmoDiary, technician: User) -> None:
    refused(
        services.InvalidDiaryEntry,
        "invalid",
        "occurred_on",
        lambda: write(
            technician,
            diary,
            kind="deviation",
            text="x",
            reason="y",
            occurred_on=permit_today() + timedelta(days=1),
        ),
        "The day is not in the future.",
    )


def test_a_viewer_writes_nothing(*, lab: Lab, diary: GmoDiary) -> None:
    viewer = member_of(lab, Role.VIEWER, "diary-viewer")
    with pytest.raises(services.NotADiaryWriter):
        write(viewer, diary, kind="data", text="x")


@pytest.mark.rule("R-GMO-10")
def test_a_register_keeper_signs_each_entry_once_in_any_order(
    *, diary: GmoDiary, technician: User, register_keeper: User
) -> None:
    later = write(technician, diary, kind="data", text="x")
    with pytest.raises(services.NotADiaryKeeper):
        sign(technician, later)
    signed = sign(register_keeper, later)
    assert (signed.signed_by, signed.signed_at is not None) == (register_keeper, True)
    refused(
        services.EntrySigned,
        "gmo_diary_entry_signed",
        None,
        lambda: sign(register_keeper, later),
        "This entry is signed already.",
    )
    assert diary.entries.get(number=1).signed_by is None
    assert AuditEvent.objects.filter(event_type="gmo_diary_entry_signed").count() == 1


@pytest.mark.rule("R-GMO-10")
def test_a_correction_names_the_entry_and_keeps_it_readable(
    *, lab: Lab, diary: GmoDiary, technician: User, manager: User
) -> None:
    wrong = write(technician, diary, kind="data", text="OD600 0.28.")
    with audit_context(channel=Channel.API, actor=technician, request_id="req-correct"):
        fixed = services.gmo_diary_entry_correct(
            access=access_for(technician),
            entry=wrong,
            text="OD600 0.82.",
            reason="Digits swapped.",
            decided_by=manager,
        )
    assert (fixed.kind, fixed.corrects, fixed.decided_by, fixed.written_by) == (
        GmoDiaryEntryKind.CORRECTION,
        wrong,
        manager,
        technician,
    )
    assert GmoDiaryEntry.objects.get(pk=wrong.pk).text == "OD600 0.28."
    outsider = User.objects.create_user("diary-outsider", password="an outsider password 1")
    with audit_context(channel=Channel.API, actor=technician, request_id="req-correct-2"):
        refused(
            services.InvalidDiaryEntry,
            "invalid",
            "decided_by",
            lambda: services.gmo_diary_entry_correct(
                access=access_for(technician),
                entry=wrong,
                text="x",
                reason="y",
                decided_by=outsider,
            ),
            "Name the member of the lab who decided the correction.",
        )


@pytest.mark.rule("R-GMO-08")
def test_the_handling_is_described_once_by_a_keeper(
    *, diary: GmoDiary, technician: User, register_keeper: User
) -> None:
    def describe(user: User, text: str) -> GmoDiary:
        with audit_context(channel=Channel.API, actor=user, request_id="req-describe"):
            return services.gmo_diary_describe(
                factor_at=time.time(), access=access_for(user), diary=diary, description=text
            )

    with pytest.raises(services.NotADiaryKeeper):
        describe(technician, "Cloning in E. coli.")
    assert describe(register_keeper, " Cloning in E. coli. ").description == "Cloning in E. coli."
    refused(
        services.InvalidDiaryEntry,
        "invalid",
        "description",
        lambda: describe(register_keeper, "Another."),
        "The handling is described already: a change is a deviation entry.",
    )


@pytest.mark.rule("R-GMO-11")
def test_the_diary_closes_once_with_its_final_report_and_is_kept_five_years(
    *, diary: GmoDiary, technician: User, register_keeper: User
) -> None:
    refused(
        services.InvalidDiaryEntry,
        "invalid",
        "closed_on",
        lambda: close(register_keeper, diary),
        "Sign every entry before the diary closes.",
    )
    for entry in diary.entries.all():
        sign(register_keeper, entry)
    closed = close(register_keeper, diary, date(2026, 3, 2))
    assert (closed.closed_on, closed.keep_until, closed.closed_by) == (
        date(2026, 3, 2),
        date(2031, 3, 2),
        register_keeper,
    )
    refused(
        services.DiaryClosed,
        "gmo_diary_closed",
        None,
        lambda: write(technician, diary, kind="data", text="x"),
        "This GMO diary is closed with its final report: it takes no new entry.",
    )
    refused(
        services.DiaryClosed,
        "gmo_diary_closed",
        None,
        lambda: close(register_keeper, diary),
        "This GMO diary is closed with its final report: it takes no new entry.",
    )


def test_five_years_from_29_february_end_on_1_march() -> None:
    assert services.keep_until(date(2028, 2, 29)) == date(2033, 3, 1)


@pytest.mark.rule("R-GMO-11")
def test_the_database_keeps_every_entry_and_the_diary(*, diary: GmoDiary, technician: User) -> None:
    entry = diary.entries.get(number=1)
    for change in (
        lambda: GmoDiaryEntry.objects.filter(pk=entry.pk).update(text="rewritten"),
        lambda: GmoDiaryEntry.objects.filter(pk=entry.pk).delete(),
        lambda: GmoDiary.objects.filter(pk=diary.pk).delete(),
        lambda: GmoDiary.objects.filter(pk=diary.pk).update(final_report="ZZ"),
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            change()


def test_home_shows_a_keeper_the_diary_to_sign_and_to_describe(
    *, diary: GmoDiary, register_keeper: User, technician: User
) -> None:
    items = [
        item
        for group in overview.waiting(access=access_for(register_keeper))
        for item in group.items
        if item.kind == "gmo_diary_to_sign"
    ]
    assert [(i.subject, i.reason) for i in items] == [
        (
            f"GMO diary {diary.authorisation.reference} at {diary.authorisation.workplace.name}",
            "Describe the handling the diary records",
        )
    ]
    assert not [
        group
        for group in overview.waiting(access=access_for(technician))
        if group.kind == "gmo_diary_to_sign"
    ]


def test_signing_through_the_api_needs_a_fresh_second_factor(
    *, lab: Lab, diary: GmoDiary, register_keeper: User
) -> None:
    entry = diary.entries.get(number=1)
    client = logged_in(register_keeper)
    url = f"/api/v1/labs/{lab.public_id}/gmo-diary-entries/{entry.public_id}/sign/"
    session = client.session
    session[VERIFIED_AT] = session[VERIFIED_AT] - settings.MFA_STEP_UP_SECONDS - 1
    session.save()
    assert_problem(client.post(url, {}, content_type="application/json"), 403, "step_up_required")
    response = logged_in(register_keeper).post(url, {}, content_type="application/json")
    assert (response.status_code, response.json()["signed_by_name"]) == (200, "Klára Klíčová")


def test_a_technician_writes_and_reads_through_the_api(
    *, lab: Lab, diary: GmoDiary, technician: User
) -> None:
    client = logged_in(technician)
    base = f"/api/v1/labs/{lab.public_id}"
    created = client.post(
        f"{base}/gmo-diary-entries/",
        {
            "diary": str(diary.public_id),
            "kind": "inspection",
            "text": "Room check.",
            "result": "OK.",
        },
        content_type="application/json",
    )
    assert created.status_code == 201, created.content
    assert created.json()["number"] == 2
    listed = client.get(f"{base}/gmo-diary-entries/", {"diary": str(diary.public_id)})
    assert [row["number"] for row in listed.json()["results"]] == [1, 2]
    diaries = client.get(f"{base}/gmo-diaries/").json()["results"]
    assert [(d["reference"], d["entry_count"], d["unsigned"], d["can_sign"]) for d in diaries] == [
        (diary.authorisation.reference, 2, 2, False)
    ]


# --- The contract of the diary's views: scoped reads; the writes are tested above. -------------


class _DiaryReaders(Readers):
    """Technicians read the GMO diaries; a viewer and an outsider do not."""

    @pytest.fixture
    def reader(self, technician: User) -> User:
        return technician

    @pytest.fixture
    def writer(self, technician: User) -> User:
        return technician


class TestGmoDiaryContract(_DiaryReaders, ViewsetContract):
    viewset = GmoDiaryViewSet
    url = f"{LAB_URL}/gmo-diaries/"

    @pytest.fixture
    def obj(self, diary: GmoDiary) -> GmoDiary:
        return diary


class TestGmoDiaryEntryContract(_DiaryReaders, ViewsetContract):
    viewset = GmoDiaryEntryViewSet
    url = f"{LAB_URL}/gmo-diary-entries/"

    @pytest.fixture
    def obj(self, diary: GmoDiary) -> GmoDiaryEntry:
        return diary.entries.get(number=1)


@pytest.mark.rule("R-GMO-10")
def test_the_names_stay_on_the_entry_when_the_person_is_erased(
    *, lab: Lab, diary: GmoDiary, technician: User, manager: User, register_keeper: User
) -> None:
    """Act 78/2004 Sb., § 19 b) keeps the diary five years with "jméno a podpis" (decree 209/2004
    Sb., § 8 odst. 3 f), 6): erasing a person clears the user's names, never the entry's (GDPR
    Art. 17(3)(b))."""
    decider = member_of(lab, Role.CURATOR, "decider", first_name="Marie", last_name="Příkladná")
    entry = write(technician, diary, kind="data", text="OD600 0.82.")
    sign(register_keeper, entry)
    with audit_context(channel=Channel.API, actor=technician, request_id="req-correct"):
        fixed = services.gmo_diary_entry_correct(
            access=access_for(technician),
            entry=entry,
            text="OD600 0.83.",
            reason="Misread.",
            decided_by=decider,
        )
    with audit_context(
        channel=Channel.COMMAND, actor_kind=ActorKind.SYSTEM, actor_label="command:test"
    ):
        for user in (technician, decider, register_keeper):
            user_services.user_erase(user=user, reason="Left the institute.")
    entry.refresh_from_db()
    fixed.refresh_from_db()
    assert (entry.written_by_name, entry.signed_by_name) == ("Tomáš Vzorový", "Klára Klíčová")
    assert (fixed.written_by_name, fixed.decided_by_name) == ("Tomáš Vzorový", "Marie Příkladná")
    assert User.objects.get(pk=technician.pk).first_name == ""
    rows = (
        logged_in(member_of(lab, Role.CURATOR, "diary-reader"))
        .get(f"/api/v1/labs/{lab.public_id}/gmo-diary-entries/", {"diary": str(diary.public_id)})
        .json()["results"]
    )
    printed = {
        row["number"]: (row["written_by_name"], row["signed_by_name"], row["decided_by_name"])
        for row in rows
    }
    assert printed[entry.number] == ("Tomáš Vzorový", "Klára Klíčová", "")
    assert printed[fixed.number] == ("Tomáš Vzorový", "", "Marie Příkladná")


@pytest.mark.rule("R-GMO-10")
def test_signing_or_writing_by_hand_needs_a_recorded_name(
    *, lab: Lab, diary: GmoDiary, manager: User
) -> None:
    nameless = member_of(lab, Role.TECHNICIAN, "nameless", first_name="", last_name="")
    detail = (
        "Your first and last name are not recorded: the GMO diary keeps the name of who moves,"
        " writes and signs, so an administrator records them before you move a GMO or write in"
        " its diary."
    )
    refused(
        services.NameMissing,
        "name_missing",
        None,
        lambda: write(nameless, diary, kind="data", text="x"),
        detail,
    )
    with as_actor(manager):
        labs.register_keeper_designate(
            lab=lab, user=nameless, by=manager, reason="Keeps the books."
        )
    refused(
        services.NameMissing,
        "name_missing",
        None,
        lambda: sign(nameless, diary.entries.get(number=1)),
        detail,
    )


@pytest.mark.rule("R-GMO-10")
def test_a_signature_without_a_fresh_second_factor_is_refused(
    *, diary: GmoDiary, register_keeper: User
) -> None:
    """The service checks the factor itself, as the register's since #353."""
    stale = time.time() - 24 * 3600
    with audit_context(channel=Channel.API, actor=register_keeper, request_id="req-stale"):
        with pytest.raises(services.StaleSecondFactor):
            services.gmo_diary_entry_sign(
                access=access_for(register_keeper),
                entry=diary.entries.get(number=1),
                factor_at=stale,
            )
        with pytest.raises(services.StaleSecondFactor):
            services.gmo_diary_describe(
                access=access_for(register_keeper), diary=diary, description="x", factor_at=None
            )
    assert diary.entries.get(number=1).signed_by is None


@pytest.mark.rule("R-GMO-08")
def test_a_gmo_vial_moved_to_another_workplace_leaves_one_diary_and_enters_the_other(
    *,
    lab: Lab,
    gmo: Strain,
    diary: GmoDiary,
    make_unit: MakeUnit,
    curator: User,
    manager: User,
    technician: User,
    as_technician: AuditContext,
) -> None:
    """Another workplace is another contained space with its own authorisation: the move writes
    "moved to" in the old diary and "moved from" in the new one (Mirek's decision of 2026-12-06)."""
    home = Workplace.objects.get(lab=lab)
    with as_actor(curator):
        other = labs.workplace_create(lab=lab, name="Suite B", location="Building B")
    with as_actor(manager):
        biosafety.gmo_authorisation_create(
            lab=lab,
            workplace=other,
            data=biosafety.NewGmoAuthorisation(
                kind="notification",
                category=1,
                reference="MZP/B/1 (invented)",
                filed_on=date(2026, 1, 5),
                organisms=[biosafety.NewGmo(GMO.reference, 1)],
            ),
        )
    boxes = []
    for place, name in ((home, "A"), (other, "B")):
        freezer = make_unit(UnitKind.FREEZER, f"Freezer {name}", max_risk_group=4)
        with as_actor(curator):
            storage.unit_set_workplace(access=access_for(curator), unit=freezer, workplace=place)
        rack = make_unit(UnitKind.RACK, f"Rack {name}", freezer, slot=1)
        boxes.append(make_unit(UnitKind.BOX, f"Box {name}", rack, slot=1))
    batch = preserve(
        technician, Passage.objects.get(strain=gmo, number=0), vial_count=2, box=boxes[0]
    )
    vial = batch.vials.order_by("seq").first()
    assert vial is not None
    services.vial_place(access=access_for(technician), vial=vial, box=boxes[1], row=5, col=5)
    last = diary.entries.order_by("-number").first()
    assert last is not None
    assert (last.text, last.vials, last.received) == ("Moved to workplace Suite B", 1, False)
    new = GmoDiary.objects.get(authorisation__reference="MZP/B/1 (invented)")
    assert list(new.entries.values_list("text", "vials", "received")) == [
        ("Moved from workplace " + home.name, 1, True)
    ]
    # Within one workplace nothing is written.
    services.vial_place(access=access_for(technician), vial=vial, box=boxes[1], row=6, col=6)
    assert new.entries.count() == 1


@pytest.mark.rule("R-GMO-10")
def test_a_member_without_a_name_moves_no_gmo_and_home_tells_the_managers(
    *, lab: Lab, gmo: Strain, diary: GmoDiary, manager: User
) -> None:
    nameless = member_of(lab, Role.TECHNICIAN, "nameless-mover", first_name="", last_name="")
    with as_actor(nameless), pytest.raises(services.NameMissing):
        preserve(nameless, Passage.objects.get(strain=gmo, number=0), vial_count=1)
    assert not Batch.objects.filter(passage__strain=gmo).exists()
    items = [
        (item.subject, item.reason)
        for group in overview.waiting(access=access_for(manager))
        for item in group.items
        if item.kind == "gmo_handler_without_name"
    ]
    assert items == [
        (
            "nameless-mover",
            "No first and last name recorded: the GMO diary keeps the name of who moves, writes"
            " and signs, so this member moves none of the lab's GMO until an administrator"
            " records the name",
        )
    ]


# #354: the final report to the ministry and the GMO training.


def as_preserved(user: User, passage: Passage) -> Any:
    with as_actor(user):
        return preserve(user, passage, vial_count=1)


def end_use(authorisation: GmoAuthorisation, staff: User, ended_on: date) -> GmoAuthorisation:
    with audit_context(channel=Channel.COMMAND, actor=staff, request_id="cmd-end"):
        return biosafety.gmo_authorisation_end(
            authorisation=authorisation, ended_on=ended_on, reason="The lab gave the use up."
        )


def report(
    user: User, authorisation: GmoAuthorisation, sent_on: date, reference: str = " MŽP/77 "
) -> GmoFinalReport:
    with audit_context(channel=Channel.API, actor=user, request_id="req-report"):
        return biosafety.gmo_final_report_record(
            access=access_for(user),
            authorisation=authorisation,
            sent_on=sent_on,
            reference=reference,
        )


@pytest.mark.rule("R-GMO-12")
def test_the_final_report_is_due_60_days_after_the_use_ended_and_recorded_once(
    *, diary: GmoDiary, manager: User, curator: User, register_keeper: User
) -> None:
    authorisation = diary.authorisation
    today = permit_today()
    refused(
        biosafety.FinalReportNotDue,
        "gmo_final_report_not_due",
        None,
        lambda: report(manager, authorisation, today),
        "Contained use under this authorisation has not ended: the final report follows its end.",
    )
    end = today - timedelta(days=10)
    end_use(authorisation, manager, end)
    waiting = [i for g in overview.waiting(access=access_for(manager)) for i in g.items]
    due = [i for i in waiting if i.kind == "gmo_final_report_due"]
    assert [(i.since, i.due) for i in due] == [(end, end + timedelta(days=60))]
    assert due[0].reason == (
        f"Contained use ended on {end.isoformat()}: the final report to the ministry is due by"
        f" {(end + timedelta(days=60)).isoformat()} (act 78/2004 Sb., § 19 d))"
    )
    refused(
        biosafety.InvalidGmoAuthorisation,
        "invalid_gmo_authorisation",
        "sent_on",
        lambda: report(manager, authorisation, today),
        "Close the GMO diary of this authorisation with its final report first: that report is"
        " the one sent (decree 209/2004 Sb., § 8 odst. 8).",
    )
    for entry in diary.entries.all():
        sign(register_keeper, entry)
    close(register_keeper, diary, end)
    refused(
        biosafety.InvalidGmoAuthorisation,
        "invalid_gmo_authorisation",
        "sent_on",
        lambda: report(manager, authorisation, end - timedelta(days=1)),
        f"The report follows the end of the use on {end.isoformat()}.",
    )
    refused(
        biosafety.InvalidGmoAuthorisation,
        "invalid_gmo_authorisation",
        "sent_on",
        lambda: report(manager, authorisation, today + timedelta(days=1)),
        "This date is in the future.",
    )
    with pytest.raises(Forbidden):
        report(curator, authorisation, today)
    made = report(manager, authorisation, today)
    assert (made.sent_on, made.reference, made.recorded_by_name) == (
        today,
        "MŽP/77",
        "Marie Příkladná",
    )
    event = AuditEvent.objects.get(event_type="gmo_final_report_sent")
    assert event.changes["reference"] == [None, "MŽP/77"]
    refused(
        biosafety.FinalReportRecorded,
        "gmo_final_report_recorded",
        None,
        lambda: report(manager, authorisation, today),
        "The final report on this authorisation is recorded already.",
    )
    waiting = [i for g in overview.waiting(access=access_for(manager)) for i in g.items]
    assert not [i for i in waiting if i.kind == "gmo_final_report_due"]


@pytest.mark.rule("R-GMO-12")
def test_the_recorder_s_name_stays_on_the_report_through_an_erasure(
    *, diary: GmoDiary, lab: Lab, manager: User, register_keeper: User
) -> None:
    end = permit_today() - timedelta(days=3)
    end_use(diary.authorisation, manager, end)
    for entry in diary.entries.all():
        sign(register_keeper, entry)
    close(register_keeper, diary, end)
    deputy = member_of(lab, Role.MANAGER, "report-deputy", first_name="Pavla", last_name="Zástupná")
    made = report(deputy, diary.authorisation, permit_today())
    with audit_context(channel=Channel.COMMAND, actor=manager, request_id="cmd-erase"):
        user_services.user_erase(user=deputy, reason="The person asked.")
    made.refresh_from_db()
    assert made.recorded_by_name == "Pavla Zástupná"
    with pytest.raises(Exception, match="never changed or deleted"), transaction.atomic():
        GmoFinalReport.objects.filter(pk=made.pk).update(reference="other")


@pytest.mark.rule("R-GMO-13")
def test_a_member_without_a_gmo_training_moves_no_gmo_and_writes_nothing(
    *, gmo: Strain, diary: GmoDiary, lab: Lab
) -> None:
    technician = member_of(lab, Role.TECHNICIAN, "untrained-tech", gmo_trained=False)
    detail = (
        "You hold no GMO training of the lab from the last year: the lab records it before you"
        " move a GMO or write in its diary (act 78/2004 Sb., § 19 g))."
    )
    passage = Passage.objects.get(strain=gmo, number=0)
    refused(
        services.GmoTrainingRequired,
        "gmo_training_required",
        None,
        lambda: as_preserved(technician, passage),
        detail,
    )
    refused(
        services.GmoTrainingRequired,
        "gmo_training_required",
        None,
        lambda: write(technician, diary, kind="data", text="x"),
        detail,
    )
    trained_on = permit_today() - timedelta(days=20)
    train(lab, technician, trained_on, kind=TrainingKind.GMO)
    as_preserved(technician, passage)
    # A training counts through the same day a year later (#330's year), not the next.
    last = trained_on.replace(year=trained_on.year + 1)
    with time_machine.travel(
        datetime.combine(last, datetime.min.time(), PERMIT_TIME_ZONE) + timedelta(hours=12),
        tick=False,
    ):
        write(technician, diary, kind="data", text="The last day of the year.")
    with time_machine.travel(
        datetime.combine(last + timedelta(days=1), datetime.min.time(), PERMIT_TIME_ZONE)
        + timedelta(hours=12),
        tick=False,
    ):
        refused(
            services.GmoTrainingRequired,
            "gmo_training_required",
            None,
            lambda: write(technician, diary, kind="data", text="The day after."),
            detail,
        )


@pytest.mark.rule("R-GMO-13")
def test_home_warns_30_days_before_a_gmo_training_runs_out_and_lists_who_stopped(
    *, gmo: Strain, lab: Lab, manager: User
) -> None:
    for member in Membership.objects.filter(lab=lab).exclude(user=manager):
        member.delete()
    Training.objects.filter(kind=TrainingKind.GMO).update(
        withdrawn_at=timezone.now(), withdrawn_by=manager, withdraw_reason="Reset for the test."
    )
    technician = member_of(lab, Role.TECHNICIAN, "soon-tech", gmo_trained=False)
    curator = member_of(lab, Role.CURATOR, "later-curator", gmo_trained=False)
    today = permit_today()
    train(
        lab,
        technician,
        today.replace(year=today.year - 1) + timedelta(days=30),
        kind=TrainingKind.GMO,
    )
    train(
        lab, curator, today.replace(year=today.year - 1) + timedelta(days=31), kind=TrainingKind.GMO
    )
    train(lab, manager, today - timedelta(days=5), kind=TrainingKind.GMO)
    waiting = [i for g in overview.waiting(access=access_for(manager)) for i in g.items]
    soon = [(i.subject, i.due) for i in waiting if i.kind == "gmo_training_runs_out"]
    assert soon == [(technician.username, today + timedelta(days=30))]
    assert not [
        i for i in waiting if i.kind == "gmo_work_stopped" and i.subject == curator.username
    ]
    Training.objects.filter(user=technician, kind=TrainingKind.GMO).update(
        withdrawn_at=timezone.now(), withdrawn_by=manager, withdraw_reason="Entered in error."
    )
    waiting = [i for g in overview.waiting(access=access_for(manager)) for i in g.items]
    stopped = [i for i in waiting if i.kind == "gmo_work_stopped"]
    assert [i.subject for i in stopped] == [technician.username]
    assert stopped[0].reason == (
        "No GMO training from the last year: moves none of the lab's GMO and writes nothing in its"
        " diary until a training is recorded (act 78/2004 Sb., § 19 g))"
    )
