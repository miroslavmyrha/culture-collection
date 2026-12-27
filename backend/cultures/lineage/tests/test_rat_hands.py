"""#397: a RAT vial is handled only by a person who holds a RAT security training of the lab from
the last year (act 281/2002 Sb., § 17c(1) d)), gated like the VRAT security training of #330. RAT
has no access list, so the training is the whole gate; a strain that is no RAT asks none."""

from datetime import date, datetime, time, timedelta

import pytest
import time_machine

from cultures.audit.context import AuditContext
from cultures.biosafety.policy import PERMIT_TIME_ZONE, permit_today
from cultures.labs.access import access_for
from cultures.labs.models import Lab, TrainingKind
from cultures.labs.permissions import Role
from cultures.labs.selectors import training_valid_until
from cultures.labs.tests.conftest import member_of, train
from cultures.lineage import services
from cultures.lineage.models import Passage, Vial, VialStatus
from cultures.overview import selectors as overview
from cultures.strains.models import Strain
from cultures.users.models import User

from .support import MakeBatch, destroy, mark_to_destroy, preserve, record, snapshot, vials_of
from .test_loss_reports import restrict

pytestmark = pytest.mark.django_db


def noon(day: date) -> datetime:
    """Midday of a Czech day, so the moment is that day in Prague and in UTC."""
    return datetime.combine(day, time(12), tzinfo=PERMIT_TIME_ZONE)


def quarantine(vial: Vial, actor: User, status: VialStatus = VialStatus.QUARANTINED) -> Vial:
    return services.vial_transition(
        access=access_for(actor), vial=Vial.objects.get(pk=vial.pk), status=status, reason="checks"
    )


@pytest.mark.rule("R-RAT-05")
def test_a_rat_vial_is_handled_only_with_a_rat_training_of_the_last_year(
    *,
    lab: Lab,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    as_technician: AuditContext,
) -> None:
    restrict(strain, curator)
    [vial] = vials_of(make_batch(passage0, vial_count=1))
    hands = member_of(lab, Role.TECHNICIAN, "new-rat-hands", rat_trained=False)
    with pytest.raises(services.RatTrainingRequired) as raised:
        quarantine(vial, hands)
    assert (raised.value.code, raised.value.status_code) == ("rat_training_required", 422)
    assert Vial.objects.get(pk=vial.pk).status == VialStatus.AVAILABLE
    with pytest.raises(services.RatTrainingRequired):
        preserve(hands, passage0, vial_count=1)
    # A training of another kind does not count.
    train(lab, hands, kind=TrainingKind.VRAT_SECURITY)
    train(lab, hands, kind=TrainingKind.GMO)
    with pytest.raises(services.RatTrainingRequired):
        quarantine(vial, hands)
    # A RAT security training: the vial is handled.
    train(lab, hands, kind=TrainingKind.RAT_SECURITY)
    assert quarantine(vial, hands).status == VialStatus.QUARANTINED


@pytest.mark.rule("R-RAT-05")
def test_a_rat_training_counts_its_last_day_and_stops_the_next(
    *,
    lab: Lab,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    as_technician: AuditContext,
) -> None:
    restrict(strain, curator)
    [vial] = vials_of(make_batch(passage0, vial_count=1))
    hands = member_of(lab, Role.TECHNICIAN, "yearly-rat-hands", rat_trained=False)
    trained_on = date(2026, 12, 7)
    train(lab, hands, day=trained_on, kind=TrainingKind.RAT_SECURITY)
    last = training_valid_until(trained_on)
    assert last == date(2027, 12, 7)
    with time_machine.travel(noon(last), tick=False):
        assert quarantine(vial, hands).status == VialStatus.QUARANTINED
    with (
        time_machine.travel(noon(date(2027, 12, 8)), tick=False),
        pytest.raises(services.RatTrainingRequired),
    ):
        quarantine(vial, hands, VialStatus.AVAILABLE)
    assert Vial.objects.get(pk=vial.pk).status == VialStatus.QUARANTINED


@pytest.mark.rule("R-RAT-05")
def test_a_strain_that_is_no_rat_asks_no_rat_training(
    *, lab: Lab, passage0: Passage, as_technician: AuditContext
) -> None:
    hands = member_of(lab, Role.TECHNICIAN, "plain-rat-hands", rat_trained=False)
    assert preserve(hands, passage0, vial_count=1).vial_count_created == 1


@pytest.mark.rule("R-RAT-05")
def test_a_batch_check_that_uses_a_rat_vial_asks_the_hands_of_whoever_records_it(
    *,
    lab: Lab,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    as_technician: AuditContext,
) -> None:
    """A check consumes the vial it names, as a status change does: the person who records it
    needs the RAT training, and nothing is written without it."""
    restrict(strain, curator)
    batch = make_batch(passage0, vial_count=1)
    [vial] = vials_of(batch)
    hands = member_of(lab, Role.TECHNICIAN, "check-rat-hands", rat_trained=False)
    before = snapshot()
    with pytest.raises(services.RatTrainingRequired) as raised:
        record(hands, batch, vial=vial)
    assert (raised.value.code, raised.value.status_code) == ("rat_training_required", 422)
    assert snapshot() == before
    train(lab, hands, kind=TrainingKind.RAT_SECURITY)
    made = record(hands, batch, vial=vial)
    assert (made.vial, Vial.objects.get(pk=vial.pk).status) == (vial, VialStatus.CONSUMED)


@pytest.mark.rule("R-RAT-05")
def test_a_destruction_of_a_rat_vial_asks_the_hands_of_whoever_records_it(
    *,
    lab: Lab,
    strain: Strain,
    passage0: Passage,
    make_batch: MakeBatch,
    curator: User,
    technician: User,
) -> None:
    """Who records a destruction destroyed the material: the record asks the recorder's RAT
    training, as marking the vials to destroy did."""
    restrict(strain, curator)
    vials = mark_to_destroy(technician, vials_of(make_batch(passage0, vial_count=1)))
    hands = member_of(lab, Role.TECHNICIAN, "destroy-rat-hands", rat_trained=False)
    before = snapshot()
    with pytest.raises(services.RatTrainingRequired) as raised:
        destroy(hands, vials)
    assert raised.value.code == "rat_training_required"
    assert snapshot() == before
    train(lab, hands, kind=TrainingKind.RAT_SECURITY)
    made = destroy(hands, vials)
    assert (made.recorded_by, made.completed_at) == (hands, None)  # waits for a manager


def rat_items(manager: User, kind: str) -> list[overview.Item]:
    return [
        i for g in overview.waiting(access=access_for(manager)) for i in g.items if i.kind == kind
    ]


def trained_for(last: date) -> date:
    """The latest training day whose year ends on `last` (training_valid_until)."""
    day = last
    while training_valid_until(day) != last:
        day -= timedelta(days=1)
    return day


@pytest.mark.rule("R-RAT-05")
def test_home_warns_30_days_before_a_rat_training_runs_out_and_lists_who_stopped(
    *, lab: Lab, strain: Strain, curator: User, manager: User
) -> None:
    # A lab without a RAT strain: nobody is asked a RAT training.
    untrained = member_of(lab, Role.TECHNICIAN, "rat-untrained", rat_trained=False)
    assert rat_items(manager, "rat_work_stopped") == []
    restrict(strain, curator)
    soon = member_of(lab, Role.TECHNICIAN, "rat-soon", rat_trained=False)
    later = member_of(lab, Role.CURATOR, "rat-later", rat_trained=False)
    viewer = member_of(lab, Role.VIEWER, "rat-viewer", rat_trained=False)
    today = permit_today()
    # Counts through today + 30: warned. Through today + 31: not yet. The fixtures' members were
    # trained today and are not listed; a viewer handles no vials and is asked nothing.
    train(lab, soon, trained_for(today + timedelta(days=30)), kind=TrainingKind.RAT_SECURITY)
    train(lab, later, trained_for(today + timedelta(days=31)), kind=TrainingKind.RAT_SECURITY)
    warned = rat_items(manager, "rat_training_runs_out")
    assert [(i.subject, i.due) for i in warned] == [(soon.username, today + timedelta(days=30))]
    assert warned[0].reason == (
        f"The RAT security training counts through {(today + timedelta(days=30)).isoformat()}"
    )
    stopped = rat_items(manager, "rat_work_stopped")
    assert [i.subject for i in stopped] == [untrained.username]
    assert {later.username, viewer.username}.isdisjoint({i.subject for i in [*warned, *stopped]})
    assert stopped[0].reason == (
        "No RAT security training from the last year: handles none of the lab's RAT until a"
        " training is recorded (act 281/2002 Sb., § 17c(1) d))"
    )
