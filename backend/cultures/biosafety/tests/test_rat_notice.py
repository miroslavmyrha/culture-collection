"""A RAT is handled only after the lab's notice to SÚJB, 14 days before, at its workplace, or as a
diagnostic culture of a designated lab for less than 30 days (#181; act 281/2002 Sb., § 17a)."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
import time_machine
from django.db import IntegrityError, InternalError, ProgrammingError, connection, transaction

from cultures.audit.context import AuditContext
from cultures.audit.events import Change, record_event
from cultures.audit.models import AuditEvent
from cultures.audit.registry import DIAGNOSTIC_DESIGNATION_ENDED, RAT_NOTICE_ENDED
from cultures.biosafety import services
from cultures.biosafety.models import (
    DiagnosticDesignation,
    RatNotice,
    RatNoticeAgent,
)
from cultures.biosafety.policy import (
    AgentEntryRequired,
    DiagnosticCultureOverdue,
    DiagnosticDesignationRequired,
    NoticeRequired,
    RatAgent,
    designated,
    handled_from,
    period_end,
    require_designated_for,
    require_notified,
)
from cultures.core.exceptions import RuleViolation
from cultures.labs.models import Lab, Workplace
from cultures.labs.tests.conftest import make_lab

from .support import entry

pytestmark = pytest.mark.django_db
TETANI = "annex-2 I.II 3"
PERFRINGENS = "annex-2 I.II 2"
TODAY = date(2026, 6, 15)


@pytest.fixture(autouse=True)
def midsummer() -> Iterator[object]:
    with time_machine.travel(datetime(2026, 6, 15, 10, tzinfo=UTC), tick=False) as traveller:
        yield traveller


@pytest.fixture
def bare() -> Lab:
    """A lab with one workplace and no notice."""
    return make_lab(rat_notice=False)


def place(lab: Lab, name: str = "Main workplace") -> Workplace:
    found: Workplace = Workplace.objects.get(lab=lab, name=name)
    return found


def notice(
    lab: Lab, notified_on: date, codes: tuple[str, ...] = (TETANI,), where: Workplace | None = None
) -> RatNotice:
    made = RatNotice.objects.create(
        lab=lab,
        workplace=where or place(lab),
        notified_on=notified_on,
        reference=f"SÚJB/{notified_on}/{len(codes)}/{where.pk if where else 0}",
    )
    for code in codes:
        RatNoticeAgent.objects.create(notice=made, list_entry=entry(code))
    return made


def passes(lab: Lab, agent: RatAgent, workplace_id: int | None = None) -> bool:
    try:
        require_notified(lab_id=lab.pk, agents=[agent], workplace_id=workplace_id)
    except NoticeRequired:
        return False
    return True


@pytest.mark.rule("R-RAT-01")
def test_no_notice_refuses_the_rat_with_its_code_on_the_field(bare: Lab) -> None:
    with pytest.raises(NoticeRequired) as refused:
        require_notified(
            lab_id=bare.pk, agents=[RatAgent(entry(TETANI), "restrictions.0.reference")]
        )
    assert (refused.value.code, refused.value.attr, refused.value.status_code) == (
        "rat_notice_required",
        "restrictions.0.reference",
        422,
    )
    assert refused.value.detail == f"No notice of the lab to SÚJB covers {TETANI} at any workplace."


@pytest.mark.rule("R-RAT-01")
def test_a_notice_lets_its_agents_in_14_days_after_its_delivery(bare: Lab) -> None:
    """Counted by the administrative code, the delivery day not counted (Mirek's decision of
    2026-12-05, #352, Q-SUJB-10): delivered 13 days ago is refused, 14 days ago passes."""
    notice(bare, TODAY - timedelta(days=13))
    with pytest.raises(NoticeRequired) as refused:
        require_notified(lab_id=bare.pk, agents=[RatAgent(entry(TETANI))])
    assert refused.value.detail == (
        f"The lab notified SÚJB of {TETANI} on 2026-06-02: it may handle it from 2026-06-16."
    )
    notice(bare, TODAY - timedelta(days=14))
    assert passes(bare, RatAgent(entry(TETANI)))


@pytest.mark.rule("R-RAT-01")
def test_the_fourteen_days_count_in_czech_days(bare: Lab) -> None:
    notice(bare, date(2026, 6, 1))
    # Handled from 15 June. 22:30 UTC on the 14th is 00:30 on the 15th in Prague.
    with time_machine.travel(datetime(2026, 6, 14, 22, 30, tzinfo=UTC), tick=False):
        assert passes(bare, RatAgent(entry(TETANI)))
    with time_machine.travel(datetime(2026, 6, 14, 21, 30, tzinfo=UTC), tick=False):
        assert not passes(bare, RatAgent(entry(TETANI)))


def test_one_count_for_the_rat_notice_and_the_gmo_notification() -> None:
    """#352: delivered on 1 December, a RAT notice covers from 15 December; filed on 1 October,
    a category 2 GMO notification from 16 November ("po uplynutí 45 dnů")."""
    assert handled_from(date(2026, 12, 1)) == date(2026, 12, 15)
    assert period_end(date(2026, 10, 1), 45) == date(2026, 11, 15)


@pytest.mark.rule("R-RAT-01")
def test_a_notice_covers_only_its_agents(bare: Lab) -> None:
    notice(bare, date(2026, 1, 1), codes=(PERFRINGENS,))
    assert passes(bare, RatAgent(entry(PERFRINGENS)))
    assert not passes(bare, RatAgent(entry(TETANI)))


@pytest.mark.rule("R-RAT-02")
def test_with_a_place_only_the_notice_of_that_workplace_counts(bare: Lab) -> None:
    second = Workplace.objects.create(lab=bare, name="Second suite", location="Room 2")
    notice(bare, date(2026, 1, 1), where=second)
    assert passes(bare, RatAgent(entry(TETANI)))
    assert passes(bare, RatAgent(entry(TETANI)), workplace_id=second.pk)
    with pytest.raises(NoticeRequired) as refused:
        require_notified(
            lab_id=bare.pk, agents=[RatAgent(entry(TETANI))], workplace_id=place(bare).pk
        )
    assert refused.value.detail == (
        f"No notice of the lab to SÚJB covers {TETANI} at this workplace."
    )


@pytest.mark.rule("R-RAT-01")
def test_an_ended_notice_covers_nothing_from_its_end(bare: Lab) -> None:
    made = notice(bare, date(2026, 1, 1))
    made.ended_on, made.end_reason = TODAY, "Entered in error."
    made.save()
    assert not passes(bare, RatAgent(entry(TETANI)))
    made_later = notice(bare, date(2026, 2, 1))
    assert made_later.pk
    assert passes(bare, RatAgent(entry(TETANI)))


def test_another_labs_notice_covers_nothing(bare: Lab, other_lab: Lab) -> None:
    assert RatNotice.objects.filter(lab=other_lab).exists()
    assert not passes(bare, RatAgent(entry(TETANI)))


@pytest.mark.rule("R-RAT-01")
def test_a_rat_without_its_entry_is_refused_with_an_example(bare: Lab) -> None:
    with pytest.raises(AgentEntryRequired) as refused:
        require_notified(lab_id=bare.pk, agents=[RatAgent(None, "reference")])
    assert (refused.value.attr, refused.value.detail) == (
        "reference",
        "A notice covers agents by their entry of the list: enter the entry, for example"
        " annex-2 I.II 3.",
    )


def designate(
    lab: Lab, valid_from: date = date(2026, 1, 1), where: Workplace | None = None
) -> DiagnosticDesignation:
    made: DiagnosticDesignation = DiagnosticDesignation.objects.create(
        lab=lab,
        workplace=where or place(lab),
        basis="National reference laboratory (invented example)",
        valid_from=valid_from,
    )
    return made


@pytest.mark.rule("R-RAT-03")
def test_a_diagnostic_culture_of_a_designated_lab_is_held_for_less_than_30_days(bare: Lab) -> None:
    designate(bare)
    assert passes(bare, RatAgent(entry(TETANI), None, TODAY - timedelta(days=29)))
    with pytest.raises(DiagnosticCultureOverdue) as refused:
        require_notified(
            lab_id=bare.pk,
            agents=[RatAgent(entry(TETANI), "reference", TODAY - timedelta(days=30))],
        )
    assert (refused.value.code, refused.value.attr, refused.value.detail) == (
        "diagnostic_culture_overdue",
        "reference",
        "This culture from a diagnostic sample was held without a notice until 2026-06-14:"
        " destroy it, ship it or notify SÚJB.",
    )


@pytest.mark.rule("R-RAT-03")
def test_a_notice_covers_a_diagnostic_culture_after_its_30_days(bare: Lab) -> None:
    designate(bare)
    notice(bare, date(2026, 1, 1))
    assert passes(bare, RatAgent(entry(TETANI), None, TODAY - timedelta(days=60)))


@pytest.mark.rule("R-RAT-03")
def test_without_a_designation_a_diagnostic_culture_needs_a_notice(bare: Lab) -> None:
    assert not designated(bare.pk, TODAY)
    assert not passes(bare, RatAgent(entry(TETANI), None, TODAY))
    with pytest.raises(DiagnosticDesignationRequired) as refused:
        require_designated_for(bare.pk, attr="restrictions.0.diagnostic_culture")
    assert (refused.value.attr, refused.value.detail) == (
        "restrictions.0.diagnostic_culture",
        "Only a reference or diagnostic laboratory holds a culture from a diagnostic sample"
        " without a notice.",
    )


def test_a_designation_holds_from_its_start_to_its_end(bare: Lab) -> None:
    designate(bare, valid_from=TODAY + timedelta(days=1))
    assert not designated(bare.pk, TODAY)
    assert designated(bare.pk, TODAY + timedelta(days=1))
    ending = make_lab(rat_notice=False)
    made = designate(ending, valid_from=TODAY)
    made.ended_on, made.end_reason = TODAY + timedelta(days=1), "Designation withdrawn."
    made.save()
    assert designated(ending.pk, TODAY)
    assert not designated(ending.pk, TODAY + timedelta(days=1))


# The services and the guards.


def test_a_notice_is_recorded_with_its_agents_and_one_event(
    bare: Lab, as_staff: AuditContext
) -> None:
    made = services.rat_notice_create(
        lab=bare,
        workplace=place(bare),
        notified_on=date(2026, 6, 1),
        reference="  SÚJB/RAT/2026/9  ",
        agents=[TETANI, f" {PERFRINGENS} "],
    )
    assert made.reference == "SÚJB/RAT/2026/9"
    assert [a.list_entry.code for a in made.agents.order_by("pk")] == [TETANI, PERFRINGENS]
    event = AuditEvent.objects.get(event_type="rat_notice_added")
    assert event.lab_id == bare.pk
    assert event.changes == {
        "workplace": [None, "Main workplace"],
        "notified_on": [None, "2026-06-01"],
        "reference": [None, "SÚJB/RAT/2026/9"],
        "agents": [None, [TETANI, PERFRINGENS]],
    }


@pytest.mark.parametrize(
    ("change", "attr", "detail"),
    [
        ({"agents": []}, "agents", "Enter the agents the notice covers."),
        (
            {"agents": ["annex-1 I.II 2"]},
            "agents.0",
            "annex-1 I.II 2 is no RAT of annex 2 of decree 474/2002 Sb.",
        ),
        ({"agents": [TETANI, TETANI]}, "agents.1", "This entry is listed twice."),
        ({"reference": "  "}, "reference", "Enter SÚJB's reference of the notice."),
        ({"notified_on": TODAY + timedelta(days=1)}, "notified_on", "This date is in the future."),
    ],
)
def test_a_wrong_notice_is_refused_on_its_field(
    bare: Lab, as_staff: AuditContext, change: dict[str, object], attr: str, detail: str
) -> None:
    values: dict[str, object] = {
        "lab": bare,
        "workplace": place(bare),
        "notified_on": date(2026, 6, 1),
        "reference": "SÚJB/RAT/2026/9",
        "agents": [TETANI],
        **change,
    }
    with pytest.raises(services.InvalidNotice) as refused:
        services.rat_notice_create(**values)  # type: ignore[arg-type]
    assert (refused.value.attr, refused.value.detail) == (attr, detail)
    assert not RatNotice.objects.filter(lab=bare).exists()


def test_a_notice_names_a_workplace_of_its_own_lab(
    bare: Lab, other_lab: Lab, as_staff: AuditContext
) -> None:
    with pytest.raises(services.InvalidNotice) as refused:
        services.rat_notice_create(
            lab=bare,
            workplace=place(other_lab),
            notified_on=date(2026, 6, 1),
            reference="SÚJB/RAT/2026/9",
            agents=[TETANI],
        )
    assert (refused.value.attr, refused.value.detail) == (
        "workplace",
        "Choose a workplace of this lab.",
    )


def test_the_same_reference_is_recorded_once(bare: Lab, as_staff: AuditContext) -> None:
    values = {
        "lab": bare,
        "workplace": place(bare),
        "notified_on": date(2026, 6, 1),
        "reference": "SÚJB/RAT/2026/9",
        "agents": [TETANI],
    }
    services.rat_notice_create(**values)  # type: ignore[arg-type]
    with pytest.raises(services.InvalidNotice) as refused:
        services.rat_notice_create(**values)  # type: ignore[arg-type]
    assert (refused.value.code, refused.value.attr) == ("unique", "reference")


def test_a_notice_ends_once_with_its_reason(bare: Lab, as_staff: AuditContext) -> None:
    made = notice(bare, date(2026, 6, 1))
    with pytest.raises(services.InvalidNotice) as early:
        services.rat_notice_end(notice=made, ended_on=date(2026, 5, 31), reason="Wrong.")
    assert early.value.detail == "The end comes before the notice."
    ended = services.rat_notice_end(notice=made, ended_on=TODAY, reason=" Entered in error. ")
    assert (ended.ended_on, ended.end_reason) == (TODAY, "Entered in error.")
    assert AuditEvent.objects.get(event_type="rat_notice_ended").reason == "Entered in error."
    with pytest.raises(services.AlreadyEnded):
        services.rat_notice_end(notice=made, ended_on=TODAY, reason="Again.")


def test_a_designation_is_recorded_and_ended_with_events(bare: Lab, as_staff: AuditContext) -> None:
    made = services.diagnostic_designation_create(
        lab=bare,
        workplace=place(bare),
        basis=" National  reference laboratory ",
        valid_from=date(2026, 1, 1),
    )
    assert made.basis == "National reference laboratory"
    services.diagnostic_designation_end(designation=made, ended_on=TODAY, reason="Withdrawn.")
    assert list(
        AuditEvent.objects.filter(event_type__startswith="diagnostic_designation")
        .order_by("pk")
        .values_list("event_type", flat=True)
    ) == ["diagnostic_designation_added", "diagnostic_designation_ended"]


def write_refused(sql: str, *args: int | date) -> None:
    with (
        pytest.raises((IntegrityError, InternalError, ProgrammingError)),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(sql, args)


@pytest.mark.rule("R-RAT-04")
def test_the_database_keeps_a_notice_and_its_agents(bare: Lab) -> None:
    made = notice(bare, date(2026, 1, 1))
    agent = made.agents.get()
    write_refused("DELETE FROM biosafety_ratnoticeagent WHERE id = %s", agent.pk)
    write_refused(
        "UPDATE biosafety_ratnoticeagent SET list_entry_id = %s WHERE id = %s",
        entry(PERFRINGENS).pk,
        agent.pk,
    )
    write_refused("DELETE FROM biosafety_ratnotice WHERE id = %s", made.pk)
    write_refused(
        "UPDATE biosafety_ratnotice SET notified_on = %s WHERE id = %s", date(2025, 1, 1), made.pk
    )
    write_refused(
        "INSERT INTO biosafety_ratnoticeagent (public_id, created_at, updated_at, notice_id,"
        " list_entry_id) VALUES (gen_random_uuid(), now(), now(), %s, %s)",
        made.pk,
        entry("annex-1 I.II 2").pk,
    )


@pytest.mark.rule("R-RAT-03")
def test_a_designation_belongs_to_a_workplace(bare: Lab) -> None:
    """Mirek's decision of 2026-12-02: the exception holds at the designated workplace."""
    second = Workplace.objects.create(lab=bare, name="Second suite", location="Room 2")
    designate(bare, where=second)
    agent = RatAgent(entry(TETANI), None, TODAY)
    assert designated(bare.pk, TODAY)
    assert designated(bare.pk, TODAY, second.pk)
    assert not designated(bare.pk, TODAY, place(bare).pk)
    assert passes(bare, agent, workplace_id=second.pk)
    assert not passes(bare, agent, workplace_id=place(bare).pk)


def test_a_designation_names_a_workplace_of_its_lab(
    bare: Lab, other_lab: Lab, as_staff: AuditContext
) -> None:
    with pytest.raises(services.InvalidNotice) as refused:
        services.diagnostic_designation_create(
            lab=bare, workplace=place(other_lab), basis="Reference", valid_from=TODAY
        )
    assert (refused.value.attr, refused.value.detail) == (
        "workplace",
        "Choose a workplace of this lab.",
    )


@pytest.mark.rule("R-RAT-04")
def test_ending_a_notice_or_a_designation_takes_a_reason(bare: Lab, as_staff: AuditContext) -> None:
    made = notice(bare, date(2026, 6, 1))
    with pytest.raises(services.InvalidNotice) as refused:
        services.rat_notice_end(notice=made, ended_on=TODAY, reason="  ")
    assert (refused.value.attr, refused.value.detail) == ("end_reason", "Say why the notice ended.")
    designation = designate(bare)
    with pytest.raises(services.InvalidNotice) as refused:
        services.diagnostic_designation_end(designation=designation, ended_on=TODAY, reason="")
    assert (refused.value.attr, refused.value.detail) == (
        "end_reason",
        "Say why the designation ended.",
    )
    # The audit catalogue asks it of both events (registry, audit 0049): no writer records them
    # without a reason.
    for event in (RAT_NOTICE_ENDED, DIAGNOSTIC_DESIGNATION_ENDED):
        with pytest.raises(RuleViolation) as blank:
            record_event(event, Change("rat_notice", made.public_id, {}, lab_id=bare.pk), reason="")
        assert (blank.value.code, blank.value.attr) == ("reason_required", "reason")
