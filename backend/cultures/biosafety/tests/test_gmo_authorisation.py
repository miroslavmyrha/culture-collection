"""A GMO is used only under the lab's authorisation for its contained use at the workplace, which
names it, of its risk category or higher, from the day it covers it (#182; act 78/2004 Sb.,
§ 4(2), § 15(2), § 16, § 16a, § 16c)."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
import time_machine
from django.db import IntegrityError, InternalError, ProgrammingError, connection, transaction

from cultures.audit.context import AuditContext
from cultures.audit.events import Change, record_event
from cultures.audit.models import AuditEvent
from cultures.audit.registry import GMO_AUTHORISATION_ENDED
from cultures.biosafety import services
from cultures.biosafety.models import GmoAuthorisation, GmoOrganism, GmoPermitRenewal, LabGmo
from cultures.biosafety.policy import (
    OPEN_END,
    GmoAgent,
    GmoAuthorisationRequired,
    gmo_last_day,
    gmo_start,
    require_contained,
)
from cultures.core.exceptions import Conflict, RuleViolation
from cultures.labs.models import Lab, Workplace
from cultures.labs.tests.conftest import make_lab

pytestmark = pytest.mark.django_db
TODAY = date(2026, 6, 15)
COLI = "E. coli K-12 pUC19-gfp"
YEAST = "S. cerevisiae BY4741 pYES2"


@pytest.fixture(autouse=True)
def midsummer() -> Iterator[object]:
    with time_machine.travel(datetime(2026, 6, 15, 10, tzinfo=UTC), tick=False) as traveller:
        yield traveller


@pytest.fixture
def bare() -> Lab:
    """A lab with one workplace and no GMO authorisation."""
    return make_lab(gmo_authorisation=False)


def place(lab: Lab, name: str = "Main workplace") -> Workplace:
    found: Workplace = Workplace.objects.get(lab=lab, name=name)
    return found


def notification(
    lab: Lab,
    filed_on: date,
    *,
    category: int = 1,
    gmos: tuple[tuple[str, int], ...] = ((COLI, 1),),
    where: Workplace | None = None,
    consent_on: date | None = None,
) -> GmoAuthorisation:
    made = GmoAuthorisation.objects.create(
        lab=lab,
        workplace=where or place(lab),
        kind="notification",
        category=category,
        reference=f"MŽP/{filed_on}/{category}/{where.pk if where else 0}",
        filed_on=filed_on,
        consent_on=consent_on,
    )
    for name, c in gmos:
        GmoOrganism.objects.create(
            authorisation=made, gmo=listed(lab, name), category=c, added_on=filed_on
        )
    return made


def permit(
    lab: Lab, effective_on: date, expires_on: date, *, category: int = 3
) -> GmoAuthorisation:
    made = GmoAuthorisation.objects.create(
        lab=lab,
        workplace=place(lab),
        kind="permit",
        category=category,
        reference=f"MŽP/permit/{effective_on}",
        filed_on=effective_on - timedelta(days=90),
        effective_on=effective_on,
        expires_on=expires_on,
    )
    GmoOrganism.objects.create(
        authorisation=made, gmo=listed(lab, COLI), category=category, added_on=made.filed_on
    )
    return made


def listed(lab: Lab, name: str) -> LabGmo:
    """The GMO of the lab's list with this name, put on the list when it is not."""
    found = LabGmo.objects.filter(lab=lab, name__iexact=" ".join(name.split())).first()
    return found or LabGmo.objects.create(lab=lab, name=" ".join(name.split()))


def agent(lab: Lab, name: str, category: int) -> GmoAgent:
    """A GMO restriction that picked this GMO of the lab's list."""
    return GmoAgent(listed(lab, name).pk, name, category, "gmo")


def refusal(lab: Lab, agent: GmoAgent, workplace_id: int | None = None) -> str | None:
    """The refusal's sentence, or None when the GMO passes."""
    try:
        require_contained(lab_id=lab.pk, agents=[agent], workplace_id=workplace_id)
    except GmoAuthorisationRequired as refused:
        return str(refused.detail)
    return None


# R-GMO-01: named GMOs, up to the category.


@pytest.mark.rule("R-GMO-01")
def test_no_authorisation_refuses_the_gmo_with_its_code_on_the_field(bare: Lab) -> None:
    with pytest.raises(GmoAuthorisationRequired) as refused:
        require_contained(
            lab_id=bare.pk, agents=[GmoAgent(listed(bare, COLI).pk, COLI, 1, "restrictions.0.gmo")]
        )
    assert (refused.value.code, refused.value.attr, refused.value.status_code) == (
        "gmo_authorisation_required",
        "restrictions.0.gmo",
        422,
    )
    assert refused.value.detail == f"No GMO authorisation of the lab names {COLI} at any workplace."


@pytest.mark.rule("R-GMO-01")
def test_an_authorisation_covers_only_the_gmos_it_names(bare: Lab) -> None:
    notification(bare, date(2026, 1, 1))
    assert refusal(bare, agent(bare, COLI, 1)) is None
    assert refusal(bare, agent(bare, "  e. COLI   k-12 pUC19-GFP ", 1)) is None
    assert refusal(bare, agent(bare, YEAST, 1)) == (
        f"No GMO authorisation of the lab names {YEAST} at any workplace."
    )


@pytest.mark.rule("R-GMO-01")
def test_a_gmo_above_the_category_it_is_named_with_is_refused(bare: Lab) -> None:
    """§ 15(2): the contained space meets the category of the use or a higher one."""
    notification(bare, date(2026, 1, 1), category=2, gmos=((COLI, 1),))
    assert refusal(bare, agent(bare, COLI, 1)) is None
    assert refusal(bare, agent(bare, COLI, 2)) == (
        f"{COLI} is of risk category 2: the lab's authorisation names it of category 1."
    )


# R-GMO-02: the workplace.


@pytest.mark.rule("R-GMO-02")
def test_with_a_place_only_the_authorisation_of_that_workplace_counts(bare: Lab) -> None:
    second = Workplace.objects.create(lab=bare, name="Second suite", location="Room 2")
    notification(bare, date(2026, 1, 1), where=second)
    assert refusal(bare, agent(bare, COLI, 1)) is None
    assert refusal(bare, agent(bare, COLI, 1), second.pk) is None
    assert refusal(bare, agent(bare, COLI, 1), place(bare).pk) == (
        f"No GMO authorisation of the lab names {COLI} at this workplace."
    )


@pytest.mark.rule("R-GMO-02")
def test_another_labs_authorisation_covers_nothing(bare: Lab, other_lab: Lab) -> None:
    assert refusal(other_lab, agent(other_lab, "E. coli K-12 pUC19 (test GMO)", 1)) is None
    assert refusal(bare, agent(bare, "E. coli K-12 pUC19 (test GMO)", 1)) is not None


# R-GMO-03: from when.


@pytest.mark.rule("R-GMO-03")
def test_category_1_starts_on_its_filing_day(bare: Lab) -> None:
    notification(bare, TODAY)
    assert refusal(bare, agent(bare, COLI, 1)) is None


@pytest.mark.rule("R-GMO-03")
def test_category_2_starts_the_day_after_its_45_days(bare: Lab) -> None:
    """Mirek's decision of 2026-12-03 (Q-MZP-1): the 45 days run from the day after filing, by
    the administrative code; filed on 1 October, used from 16 November."""
    made = notification(bare, date(2025, 10, 1), category=2, gmos=((COLI, 2),))
    assert gmo_start(made) == date(2025, 11, 16)
    filed = TODAY - timedelta(days=45)  # today is the 45th day after filing, the last refused
    waiting = notification(bare, filed, category=2, gmos=((YEAST, 2),))
    assert refusal(bare, agent(bare, YEAST, 2)) == (
        f"The authorisation {waiting.reference} covers {YEAST} from"
        f" {(TODAY + timedelta(days=1)).isoformat()}."
    )
    notification(bare, filed - timedelta(days=1), category=2, gmos=((YEAST, 2),))
    assert refusal(bare, agent(bare, YEAST, 2)) is None  # the day after the 45th


@pytest.mark.rule("R-GMO-03")
def test_the_45_days_count_in_czech_days(bare: Lab) -> None:
    notification(bare, date(2026, 4, 30), category=2, gmos=((COLI, 2),))  # from 15 June
    with time_machine.travel(datetime(2026, 6, 14, 22, 30, tzinfo=UTC), tick=False):
        assert refusal(bare, agent(bare, COLI, 2)) is None  # 00:30 on 15 June in Prague
    with time_machine.travel(datetime(2026, 6, 14, 21, 30, tzinfo=UTC), tick=False):
        assert refusal(bare, agent(bare, COLI, 2)) is not None  # 23:30 on 14 June


@pytest.mark.rule("R-GMO-03")
def test_the_ministrys_consent_starts_category_2_earlier(bare: Lab, as_staff: AuditContext) -> None:
    """The consent comes with the notification, never later (decision of 2026-12-03)."""
    waiting = notification(bare, TODAY - timedelta(days=10), category=2, gmos=((COLI, 2),))
    assert gmo_start(waiting) == TODAY + timedelta(days=36)
    services.gmo_authorisation_create(
        lab=bare,
        workplace=place(bare),
        data=services.NewGmoAuthorisation(
            kind="notification",
            category=2,
            reference="MŽP/consented",
            filed_on=TODAY - timedelta(days=10),
            consent_on=TODAY - timedelta(days=3),
            organisms=[services.NewGmo(YEAST, 2)],
        ),
    )
    assert refusal(bare, agent(bare, YEAST, 2)) is None
    event = AuditEvent.objects.get(event_type="gmo_authorisation_added")
    assert event.changes["consent_on"] == [None, (TODAY - timedelta(days=3)).isoformat()]
    write_refused(
        "UPDATE biosafety_gmoauthorisation SET consent_on = %s WHERE id = %s", TODAY, waiting.pk
    )


@pytest.mark.rule("R-GMO-03")
def test_a_permit_covers_from_its_legal_effect(bare: Lab) -> None:
    permit(bare, TODAY + timedelta(days=1), date(2030, 1, 1))
    assert refusal(bare, agent(bare, COLI, 3)) == (
        f"The authorisation MŽP/permit/{TODAY + timedelta(days=1)} covers {COLI} from"
        f" {(TODAY + timedelta(days=1)).isoformat()}."
    )


# R-GMO-04: a permit's last day and its renewal.


@pytest.mark.rule("R-GMO-04")
def test_a_permit_covers_to_its_last_day(bare: Lab) -> None:
    made = permit(bare, date(2025, 1, 1), TODAY)
    assert refusal(bare, agent(bare, COLI, 3)) is None
    with time_machine.travel(datetime(2026, 6, 16, 10, tzinfo=UTC), tick=False):
        assert refusal(bare, agent(bare, COLI, 3)) == (
            f"The permit {made.reference} for {COLI} ran out on {TODAY.isoformat()}."
        )


@pytest.mark.rule("R-GMO-04")
def test_a_renewal_asked_in_time_keeps_the_permit_until_the_decision(bare: Lab) -> None:
    """§ 16c(4): asked at least 60 days before the last day, the use goes on until the decision."""
    made = permit(bare, date(2025, 1, 1), TODAY - timedelta(days=1))
    GmoPermitRenewal.objects.create(authorisation=made, requested_on=TODAY - timedelta(days=61))
    assert gmo_last_day(made, made.renewals.all()) == OPEN_END
    assert refusal(bare, agent(bare, COLI, 3)) is None


@pytest.mark.rule("R-GMO-04")
def test_a_renewal_asked_late_keeps_nothing(bare: Lab) -> None:
    made = permit(bare, date(2025, 1, 1), TODAY - timedelta(days=1))
    GmoPermitRenewal.objects.create(authorisation=made, requested_on=TODAY - timedelta(days=60))
    assert gmo_last_day(made, made.renewals.all()) == TODAY - timedelta(days=1)
    assert refusal(bare, agent(bare, COLI, 3)) is not None


@pytest.mark.rule("R-GMO-04")
def test_a_decision_moves_the_last_day_or_ends_the_wait(bare: Lab, as_staff: AuditContext) -> None:
    made = permit(bare, date(2025, 1, 1), date(2026, 5, 31))
    asked = services.gmo_permit_renewal_request(authorisation=made, requested_on=date(2026, 3, 1))
    services.gmo_permit_renewal_decide(
        renewal=asked, decided_on=date(2026, 6, 10), renewed_until=date(2031, 5, 31)
    )
    assert gmo_last_day(made, made.renewals.all()) == date(2031, 5, 31)
    refused = permit(bare, date(2025, 1, 2), date(2026, 5, 31))
    again = services.gmo_permit_renewal_request(
        authorisation=refused, requested_on=date(2026, 3, 1)
    )
    services.gmo_permit_renewal_decide(renewal=again, decided_on=TODAY, renewed_until=None)
    assert gmo_last_day(refused, refused.renewals.all()) == TODAY - timedelta(days=1)
    assert (
        list(
            AuditEvent.objects.filter(event_type__startswith="gmo_permit_renewal")
            .order_by("pk")
            .values_list("event_type", flat=True)
        )
        == ["gmo_permit_renewal_requested", "gmo_permit_renewal_decided"] * 2
    )


@pytest.mark.rule("R-GMO-04")
def test_a_permit_takes_one_renewal_request(bare: Lab, as_staff: AuditContext) -> None:
    """Mirek's decision of 2026-12-03: one request a permit, waiting or decided."""
    made = permit(bare, date(2025, 1, 1), date(2027, 1, 1))
    asked = services.gmo_permit_renewal_request(authorisation=made, requested_on=TODAY)
    text = (
        "This permit's renewal request is recorded already, one a permit: a new scope or term is"
        " a new permit."
    )
    with pytest.raises(services.RenewalRecorded) as waiting:
        services.gmo_permit_renewal_request(authorisation=made, requested_on=TODAY)
    assert (waiting.value.code, waiting.value.detail) == ("gmo_renewal_recorded", text)
    services.gmo_permit_renewal_decide(renewal=asked, decided_on=TODAY, renewed_until=None)
    with pytest.raises(services.RenewalRecorded) as decided:
        services.gmo_permit_renewal_request(authorisation=made, requested_on=TODAY)
    assert decided.value.detail == text


# R-GMO-05: a new GMO at a notified workplace.


@pytest.mark.rule("R-GMO-05")
def test_a_risk_assessment_adds_a_category_1_gmo_usable_at_once(
    bare: Lab, as_staff: AuditContext
) -> None:
    """§ 16a(4): a new GMO of category 1 by the risk assessment, referring to the notification."""
    made = notification(bare, date(2026, 1, 1))
    services.gmo_organism_add(
        authorisation=made, name=f" {YEAST} ", risk_assessment="RA/2026/7", added_on=TODAY
    )
    assert refusal(bare, agent(bare, YEAST, 1)) is None
    assert refusal(bare, agent(bare, YEAST, 2)) is not None
    event = AuditEvent.objects.get(event_type="gmo_organism_added")
    assert event.changes == {
        "organism": [None, YEAST],
        "category": [None, 1],
        "risk_assessment": [None, "RA/2026/7"],
        "added_on": [None, TODAY.isoformat()],
    }


@pytest.mark.rule("R-GMO-05")
def test_a_gmo_added_later_is_not_used_before_its_risk_assessment(bare: Lab) -> None:
    made = notification(bare, date(2026, 1, 1))
    GmoOrganism.objects.create(
        authorisation=made,
        gmo=listed(bare, YEAST),
        category=1,
        added_on=TODAY + timedelta(days=1),
        risk_assessment="RA/2026/8",
    )
    assert refusal(bare, agent(bare, YEAST, 1)) == (
        f"The authorisation {made.reference} covers {YEAST} from"
        f" {(TODAY + timedelta(days=1)).isoformat()}."
    )


@pytest.mark.rule("R-GMO-05")
def test_a_permit_takes_no_gmo_by_a_risk_assessment(bare: Lab, as_staff: AuditContext) -> None:
    made = permit(bare, date(2025, 1, 1), date(2030, 1, 1))
    with pytest.raises(services.InvalidGmoAuthorisation) as refused:
        services.gmo_organism_add(
            authorisation=made, name=YEAST, risk_assessment="RA/1", added_on=TODAY
        )
    assert refused.value.detail == (
        "A permit covers only the GMOs it names: a new GMO needs a new permit."
    )


@pytest.mark.rule("R-GMO-05")
def test_the_database_adds_by_a_risk_assessment_only_category_1_to_a_notification(
    bare: Lab,
) -> None:
    made = notification(bare, date(2026, 1, 1), category=2, gmos=((COLI, 2),))
    sql = (
        "INSERT INTO biosafety_gmoorganism (public_id, created_at, updated_at, authorisation_id,"
        " gmo_id, category, added_on, risk_assessment) VALUES (gen_random_uuid(), now(), now(),"
        " %s, %s, %s, %s, %s)"
    )
    yeast = listed(bare, YEAST).pk
    write_refused(sql, made.pk, yeast, 2, TODAY, "RA/1")
    write_refused(sql, made.pk, yeast, 3, date(2026, 1, 1), "")
    held = permit(bare, date(2025, 1, 1), date(2030, 1, 1))
    write_refused(sql, held.pk, yeast, 1, TODAY, "RA/1")


# The services and the guards.


def test_an_authorisation_is_recorded_with_its_gmos_and_one_event(
    bare: Lab, as_staff: AuditContext
) -> None:
    made = services.gmo_authorisation_create(
        lab=bare,
        workplace=place(bare),
        data=services.NewGmoAuthorisation(
            kind="notification",
            category=2,
            reference="  MŽP/GMO/2026/9  ",
            filed_on=date(2026, 6, 1),
            organisms=[services.NewGmo(f" {COLI} ", 2), services.NewGmo(YEAST, 1)],
        ),
    )
    assert made.reference == "MŽP/GMO/2026/9"
    assert [(o.gmo.name, o.category, o.added_on) for o in made.organisms.order_by("pk")] == [
        (COLI, 2, date(2026, 6, 1)),
        (YEAST, 1, date(2026, 6, 1)),
    ]
    event = AuditEvent.objects.get(event_type="gmo_authorisation_added")
    assert event.lab_id == bare.pk
    assert event.changes == {
        "workplace": [None, "Main workplace"],
        "kind": [None, "notification"],
        "category": [None, 2],
        "reference": [None, "MŽP/GMO/2026/9"],
        "filed_on": [None, "2026-06-01"],
        "organisms": [None, [[COLI, 2], [YEAST, 1]]],
    }


NOTIFIED = {
    "kind": "notification",
    "category": 1,
    "reference": "MŽP/GMO/2026/9",
    "filed_on": date(2026, 6, 1),
    "organisms": [services.NewGmo(COLI, 1)],
}


@pytest.mark.parametrize(
    ("change", "attr", "detail"),
    [
        ({"kind": "release"}, "kind", "Choose a notification or a permit."),
        (
            {"category": 3},
            "category",
            "A notification is of category 1 or 2 (act 78/2004 Sb., § 16(2)).",
        ),
        (
            {"kind": "permit", "category": 2},
            "category",
            "A permit is of category 3 or 4 (act 78/2004 Sb., § 16(2)).",
        ),
        ({"reference": "  "}, "reference", "Enter the ministry's reference."),
        ({"filed_on": TODAY + timedelta(days=1)}, "filed_on", "This date is in the future."),
        ({"organisms": []}, "organisms", "Enter the GMOs the authorisation covers."),
        ({"organisms": [services.NewGmo(" ", 1)]}, "organisms.0.name", "Enter the GMO's name."),
        (
            {"organisms": [services.NewGmo(COLI, 5)]},
            "organisms.0.category",
            "Choose the category, 1 to 4.",
        ),
        (
            {"organisms": [services.NewGmo(COLI, 2)]},
            "organisms.0.category",
            "A GMO of category 2 is above this authorisation's category 1.",
        ),
        (
            {"organisms": [services.NewGmo(COLI, 1), services.NewGmo(COLI.upper(), 1)]},
            "organisms.1.name",
            "This GMO is listed twice.",
        ),
        (
            {"consent_on": date(2026, 6, 2)},
            "consent_on",
            "Only a category 2 notification takes the ministry's consent.",
        ),
        (
            {"category": 2, "consent_on": date(2026, 5, 31)},
            "consent_on",
            "The consent comes after the notification.",
        ),
        ({"effective_on": date(2026, 6, 2)}, "effective_on", "A notification has no permit dates."),
        ({"expires_on": date(2030, 1, 1)}, "expires_on", "A notification has no permit dates."),
        (
            {
                "kind": "permit",
                "category": 3,
                "effective_on": date(2026, 6, 2),
                "expires_on": date(2030, 1, 1),
                "consent_on": date(2026, 6, 3),
            },
            "consent_on",
            "Only a category 2 notification takes the ministry's consent.",
        ),
        (
            {"kind": "permit", "category": 3, "expires_on": date(2030, 1, 1)},
            "effective_on",
            "Enter the day the permit took legal effect.",
        ),
        (
            {"kind": "permit", "category": 3, "effective_on": date(2026, 6, 2)},
            "expires_on",
            "Enter the permit's last day: a permit is always limited in time.",
        ),
        (
            {
                "kind": "permit",
                "category": 3,
                "effective_on": date(2026, 5, 31),
                "expires_on": date(2030, 1, 1),
            },
            "effective_on",
            "The permit takes effect after its application.",
        ),
        (
            {
                "kind": "permit",
                "category": 3,
                "effective_on": date(2026, 6, 2),
                "expires_on": date(2026, 6, 1),
            },
            "expires_on",
            "The permit ends after it takes effect.",
        ),
    ],
)
def test_a_wrong_authorisation_is_refused_on_its_field(
    bare: Lab, as_staff: AuditContext, change: dict[str, object], attr: str, detail: str
) -> None:
    data = services.NewGmoAuthorisation(**{**NOTIFIED, **change})  # type: ignore[arg-type]
    with pytest.raises(services.InvalidGmoAuthorisation) as refused:
        services.gmo_authorisation_create(lab=bare, workplace=place(bare), data=data)
    assert (refused.value.attr, refused.value.detail) == (attr, detail)
    assert not GmoAuthorisation.objects.filter(lab=bare).exists()


def test_an_authorisation_names_a_workplace_of_its_own_lab(
    bare: Lab, other_lab: Lab, as_staff: AuditContext
) -> None:
    with pytest.raises(services.InvalidGmoAuthorisation) as refused:
        services.gmo_authorisation_create(
            lab=bare,
            workplace=place(other_lab),
            data=services.NewGmoAuthorisation(**NOTIFIED),  # type: ignore[arg-type]
        )
    assert (refused.value.attr, refused.value.detail) == (
        "workplace",
        "Choose a workplace of this lab.",
    )


def test_the_same_reference_is_recorded_once(bare: Lab, as_staff: AuditContext) -> None:
    data = services.NewGmoAuthorisation(**NOTIFIED)  # type: ignore[arg-type]
    services.gmo_authorisation_create(lab=bare, workplace=place(bare), data=data)
    with pytest.raises(services.InvalidGmoAuthorisation) as refused:
        services.gmo_authorisation_create(lab=bare, workplace=place(bare), data=data)
    assert (refused.value.code, refused.value.attr) == ("unique", "reference")


@pytest.mark.rule("R-GMO-06")
def test_an_authorisation_ends_once_with_its_reason(bare: Lab, as_staff: AuditContext) -> None:
    made = notification(bare, date(2026, 6, 1))
    with pytest.raises(services.InvalidGmoAuthorisation) as blank:
        services.gmo_authorisation_end(authorisation=made, ended_on=TODAY, reason="  ")
    assert (blank.value.attr, blank.value.detail) == (
        "end_reason",
        "Say why the authorisation ended.",
    )
    with pytest.raises(services.InvalidGmoAuthorisation) as early:
        services.gmo_authorisation_end(
            authorisation=made, ended_on=date(2026, 5, 31), reason="Wrong."
        )
    assert early.value.detail == "The end comes before the filing."
    ended = services.gmo_authorisation_end(
        authorisation=made, ended_on=TODAY, reason=" Entered in error. "
    )
    assert (ended.ended_on, ended.end_reason) == (TODAY, "Entered in error.")
    assert AuditEvent.objects.get(event_type="gmo_authorisation_ended").reason == (
        "Entered in error."
    )
    assert refusal(bare, agent(bare, COLI, 1)) == (
        f"The authorisation {made.reference} for {COLI} ended on {TODAY.isoformat()}."
    )
    with pytest.raises(services.AlreadyEnded):
        services.gmo_authorisation_end(authorisation=made, ended_on=TODAY, reason="Again.")
    # The audit catalogue asks it of the event (registry, audit 0051): no writer records it
    # without a reason.
    with pytest.raises(RuleViolation) as catalogue:
        record_event(
            GMO_AUTHORISATION_ENDED,
            Change("gmo_authorisation", made.public_id, {}, lab_id=bare.pk),
            reason="",
        )
    assert (catalogue.value.code, catalogue.value.attr) == ("reason_required", "reason")


def write_refused(sql: str, *args: int | str | date) -> None:
    with (
        pytest.raises((IntegrityError, InternalError, ProgrammingError)),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(sql, args)


@pytest.mark.rule("R-GMO-06")
def test_the_database_keeps_an_authorisation_its_gmos_and_renewals(bare: Lab) -> None:
    made = permit(bare, date(2025, 1, 1), date(2030, 1, 1))
    organism = made.organisms.get()
    renewal = GmoPermitRenewal.objects.create(authorisation=made, requested_on=TODAY)
    write_refused("DELETE FROM biosafety_gmoorganism WHERE id = %s", organism.pk)
    write_refused("UPDATE biosafety_gmoorganism SET category = 1 WHERE id = %s", organism.pk)
    write_refused("DELETE FROM biosafety_gmoauthorisation WHERE id = %s", made.pk)
    write_refused(
        "UPDATE biosafety_gmoauthorisation SET expires_on = %s WHERE id = %s",
        date(2040, 1, 1),
        made.pk,
    )
    write_refused("DELETE FROM biosafety_gmopermitrenewal WHERE id = %s", renewal.pk)
    write_refused(
        "UPDATE biosafety_gmopermitrenewal SET requested_on = %s WHERE id = %s",
        date(2025, 6, 1),
        renewal.pk,
    )
    notified = notification(bare, date(2026, 1, 1))
    write_refused(
        "INSERT INTO biosafety_gmopermitrenewal (public_id, created_at, updated_at,"
        " authorisation_id, requested_on) VALUES (gen_random_uuid(), now(), now(), %s, %s)",
        notified.pk,
        TODAY,
    )


def test_an_authorisation_names_a_workplace_of_its_lab_in_the_database(
    bare: Lab, other_lab: Lab
) -> None:
    write_refused(
        "INSERT INTO biosafety_gmoauthorisation (public_id, created_at, updated_at, lab_id,"
        " workplace_id, kind, category, reference, filed_on, end_reason) VALUES"
        " (gen_random_uuid(), now(), now(), %s, %s, 'notification', 1, 'X', %s, '')",
        bare.pk,
        place(other_lab).pk,
        TODAY,
    )


@pytest.mark.rule("R-GMO-04")
def test_a_wrong_renewal_request_or_decision_is_refused(bare: Lab, as_staff: AuditContext) -> None:
    made = permit(bare, date(2025, 1, 1), date(2027, 1, 1))
    for requested_on, detail in [
        (TODAY + timedelta(days=1), "This date is in the future."),
        (date(2024, 12, 31), "The request comes after the permit took effect."),
    ]:
        with pytest.raises(services.InvalidGmoAuthorisation) as refused:
            services.gmo_permit_renewal_request(authorisation=made, requested_on=requested_on)
        assert refused.value.detail == detail
    asked = services.gmo_permit_renewal_request(authorisation=made, requested_on=date(2026, 6, 1))
    for decided_on, renewed_until, detail in [
        (TODAY + timedelta(days=1), None, "This date is in the future."),
        (date(2026, 5, 31), None, "The decision comes after the request."),
        (TODAY, date(2027, 1, 1), "A renewal moves the last day later."),
    ]:
        with pytest.raises(services.InvalidGmoAuthorisation) as refused:
            services.gmo_permit_renewal_decide(
                renewal=asked, decided_on=decided_on, renewed_until=renewed_until
            )
        assert refused.value.detail == detail
    services.gmo_permit_renewal_decide(renewal=asked, decided_on=TODAY, renewed_until=None)
    with pytest.raises(Conflict):
        services.gmo_permit_renewal_decide(renewal=asked, decided_on=TODAY, renewed_until=None)
    notified = notification(bare, date(2026, 1, 1))
    with pytest.raises(services.InvalidGmoAuthorisation) as refused:
        services.gmo_permit_renewal_request(authorisation=notified, requested_on=TODAY)
    assert refused.value.detail == "Only a permit is renewed."


# The lab's list of GMOs (decision of 2026-12-03).


@pytest.mark.rule("R-GMO-01")
def test_a_restriction_without_a_gmo_of_the_list_is_refused(bare: Lab) -> None:
    """A GMO restriction recorded before #182 names its GMO as text: it is covered by nothing
    until a curator records it again with the GMO picked from the list."""
    notification(bare, date(2026, 1, 1))
    assert refusal(bare, GmoAgent(None, "MŽP/2025/3", 1)) == (
        "The restriction names MŽP/2025/3 as text, not a GMO of the lab's list: a curator"
        " records it again with the GMO picked from the list."
    )


@pytest.mark.rule("R-GMO-01")
def test_two_authorisations_name_one_gmo_of_the_list(bare: Lab, as_staff: AuditContext) -> None:
    for reference in ("MŽP/1", "MŽP/2"):
        services.gmo_authorisation_create(
            lab=bare,
            workplace=place(bare),
            data=services.NewGmoAuthorisation(
                kind="notification",
                category=1,
                reference=reference,
                filed_on=date(2026, 1, 1),
                organisms=[services.NewGmo(COLI if reference == "MŽP/1" else COLI.upper(), 1)],
            ),
        )
    assert list(LabGmo.objects.filter(lab=bare).values_list("name", flat=True)) == [COLI]
    assert GmoOrganism.objects.filter(gmo__lab=bare).count() == 2


@pytest.mark.rule("R-GMO-06")
def test_the_database_keeps_the_lab_gmo_list(bare: Lab, other_lab: Lab) -> None:
    gmo = listed(bare, COLI)
    write_refused("UPDATE biosafety_labgmo SET name = 'Other' WHERE id = %s", gmo.pk)
    write_refused("DELETE FROM biosafety_labgmo WHERE id = %s", gmo.pk)
    made = notification(bare, date(2026, 1, 1))
    write_refused(
        "INSERT INTO biosafety_gmoorganism (public_id, created_at, updated_at, authorisation_id,"
        " gmo_id, category, added_on, risk_assessment) VALUES (gen_random_uuid(), now(), now(),"
        " %s, %s, 1, %s, '')",
        made.pk,
        listed(other_lab, YEAST).pk,
        date(2026, 1, 1),
    )
