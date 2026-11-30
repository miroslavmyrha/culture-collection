"""A cz_vrat or quarantine_pest strain needs a permit of that kind, valid today, in its own lab."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
import time_machine

from cultures.biosafety.models import AuthorisationKind, LabAuthorisation, RestrictionKind
from cultures.biosafety.policy import (
    AgentEntryRequired,
    AgentNotCovered,
    AuthorisationRequired,
    OverPermitQuantity,
    Within,
    WithinPermitUnconfirmed,
    permit_today,
    require_agents,
    require_authorisation,
    require_within,
)
from cultures.labs.models import Lab

from .support import entry, make_permit, with_agent

pytestmark = pytest.mark.django_db
VRAT = [(RestrictionKind.CZ_VRAT, "restrictions.0.kind")]


def held(lab: Lab, kind: RestrictionKind = RestrictionKind.CZ_VRAT) -> bool:
    try:
        require_authorisation(lab_id=lab.pk, kinds=[(kind, "kind")])
    except AuthorisationRequired:
        return False
    return True


@pytest.fixture(autouse=True)
def midsummer() -> object:
    with time_machine.travel(datetime(2026, 6, 15, 10, tzinfo=UTC), tick=False) as traveller:
        yield traveller


def test_a_valid_permit_of_the_kind_lets_the_strain_in(lab: Lab) -> None:
    make_permit(lab)
    assert held(lab)


@pytest.mark.rule("R-PERMIT-01")
def test_no_permit_refuses_with_the_field_and_the_kind(lab: Lab) -> None:
    with pytest.raises(AuthorisationRequired) as refused:
        require_authorisation(lab_id=lab.pk, kinds=VRAT)
    assert (refused.value.code, refused.value.attr, refused.value.kind) == (
        "lab_authorisation_required",
        "restrictions.0.kind",
        AuthorisationKind.CZ_VRAT,
    )
    assert refused.value.status_code == 422
    assert "SÚJB" in refused.value.detail


@pytest.mark.rule("R-PERMIT-01")
def test_a_permit_of_another_kind_does_not_count(lab: Lab) -> None:
    make_permit(lab, AuthorisationKind.QUARANTINE_PEST)
    assert not held(lab, RestrictionKind.CZ_VRAT)
    assert held(lab, RestrictionKind.QUARANTINE_PEST)


@pytest.mark.rule("R-PERMIT-01")
def test_a_permit_of_another_lab_does_not_count(lab: Lab, other_lab: Lab) -> None:
    make_permit(other_lab)
    assert not held(lab)


@pytest.mark.parametrize(
    ("fields", "valid"),
    [
        ({"expires_on": date(2026, 6, 14)}, False),  # expired yesterday
        ({"expires_on": date(2026, 6, 15)}, True),  # its last day
        ({"expires_on": None}, True),  # no expiry stated
        ({"valid_from": date(2026, 6, 16)}, False),  # not yet
        ({"valid_from": date(2026, 6, 15)}, True),  # its first day
        ({"ended_on": date(2026, 6, 15), "end_reason": "revoked"}, False),  # ended today
        ({"ended_on": date(2026, 6, 16), "end_reason": "surrendered"}, True),  # ends tomorrow
    ],
)
@pytest.mark.rule("R-PERMIT-05")
def test_validity_follows_the_dates(lab: Lab, fields: dict[str, Any], valid: bool) -> None:
    make_permit(lab, **fields)
    assert held(lab) is valid


def test_an_expired_permit_and_a_renewal_hold_together(lab: Lab) -> None:
    make_permit(
        lab, permit_reference="old", valid_from=date(2025, 1, 1), expires_on=date(2025, 12, 31)
    )
    assert not held(lab)
    make_permit(lab, permit_reference="new", valid_from=date(2026, 1, 1), expires_on=None)
    assert held(lab)


@pytest.mark.rule("R-PERMIT-03")
def test_kinds_without_a_permit_need_none(lab: Lab) -> None:
    for kind in (RestrictionKind.CZ_RAT, RestrictionKind.DUAL_USE, RestrictionKind.GMO):
        assert held(lab, kind)
    assert not LabAuthorisation.objects.exists()


@pytest.mark.rule("R-PERMIT-05")
def test_the_day_is_the_day_in_prague(lab: Lab) -> None:
    """22:30 UTC on the expiry day is 00:30 the next day in Prague: the permit has expired."""
    make_permit(lab, expires_on=date(2026, 6, 15))
    with time_machine.travel(datetime(2026, 6, 15, 21, 59, tzinfo=UTC), tick=False):
        assert permit_today() == date(2026, 6, 15)
        assert held(lab)
    with time_machine.travel(datetime(2026, 6, 15, 22, 30, tzinfo=UTC), tick=False):
        assert permit_today() == date(2026, 6, 16)
        assert not held(lab)


# #170: the agents a permit covers, and the quantity of each.

BRUCELLA, VIBRIO, PEST = "annex-1 I.II 2", "annex-1 I.II 20", "B.2.2"


def covered(lab: Lab, code: str, kind: str = RestrictionKind.CZ_VRAT) -> None:
    require_agents(lab_id=lab.pk, agents=[(kind, entry(code), "restrictions.0.reference")])


@pytest.mark.rule("R-PERMIT-08")
def test_a_valid_permit_covers_the_agents_it_names_and_no_other(lab: Lab) -> None:
    with_agent(make_permit(lab), BRUCELLA)
    covered(lab, BRUCELLA)
    with pytest.raises(AgentNotCovered) as refused:
        covered(lab, VIBRIO)
    assert (refused.value.code, refused.value.attr, refused.value.detail) == (
        "agent_not_covered",
        "restrictions.0.reference",
        f"No valid SÚJB permit for highly risky agents (VRAT) of the lab covers {VIBRIO}.",
    )


@pytest.mark.rule("R-PERMIT-08")
def test_a_permit_without_agents_covers_none(lab: Lab) -> None:
    """A permit recorded before #170 covers nothing until staff record its agents."""
    make_permit(lab)
    with pytest.raises(AgentNotCovered):
        covered(lab, BRUCELLA)


@pytest.mark.rule("R-PERMIT-08")
def test_an_agent_of_a_quarantine_permit_names_its_pest(lab: Lab) -> None:
    with_agent(make_permit(lab, AuthorisationKind.QUARANTINE_PEST), PEST)
    covered(lab, PEST, RestrictionKind.QUARANTINE_PEST)
    with pytest.raises(AgentNotCovered) as refused:
        covered(lab, "B.2.3", RestrictionKind.QUARANTINE_PEST)
    assert refused.value.detail == (
        "No valid ÚKZÚZ permit for quarantine pests of the lab covers B.2.3."
    )


@pytest.mark.rule("R-PERMIT-08", "R-PERMIT-10")
def test_the_agent_of_an_ended_expired_future_or_other_labs_permit_does_not_count(
    lab: Lab, other_lab: Lab
) -> None:
    """After its permit ends the agent is covered no more: no new use, only a handover or a
    destruction (act 281/2002 Sb., § 13 k)). A valid permit for another agent keeps the kind."""
    with_agent(make_permit(lab, permit_reference="W"), VIBRIO)
    with_agent(
        make_permit(lab, permit_reference="E", ended_on=date(2026, 6, 15), end_reason="x"), BRUCELLA
    )
    with_agent(make_permit(lab, permit_reference="X", expires_on=date(2026, 6, 14)), BRUCELLA)
    with_agent(make_permit(lab, permit_reference="F", valid_from=date(2026, 6, 16)), BRUCELLA)
    with_agent(make_permit(other_lab, permit_reference="O"), BRUCELLA)
    with pytest.raises(AgentNotCovered):
        covered(lab, BRUCELLA)
    with_agent(
        make_permit(lab, permit_reference="V", ended_on=date(2026, 6, 16), end_reason="x"), BRUCELLA
    )
    covered(lab, BRUCELLA)


@pytest.mark.rule("R-PERMIT-08")
def test_a_restriction_without_its_entry_is_asked_for_it(lab: Lab) -> None:
    with_agent(make_permit(lab), BRUCELLA)
    with pytest.raises(AgentEntryRequired) as refused:
        require_agents(lab_id=lab.pk, agents=[(RestrictionKind.CZ_VRAT, None, "reference")])
    assert (refused.value.code, refused.value.attr, refused.value.detail) == (
        "agent_entry_required",
        "reference",
        "A permit covers agents by their entry of the list: enter the entry, for example"
        " annex-1 I.II 2.",
    )
    with_agent(make_permit(lab, AuthorisationKind.QUARANTINE_PEST, permit_reference="Q"), PEST)
    with pytest.raises(AgentEntryRequired) as quarantine:
        require_agents(lab_id=lab.pk, agents=[(RestrictionKind.QUARANTINE_PEST, None, None)])
    assert quarantine.value.detail.endswith("for example B.2.2.")


@pytest.mark.rule("R-PERMIT-08")
def test_kinds_without_a_permit_need_no_agent(lab: Lab) -> None:
    require_agents(
        lab_id=lab.pk,
        agents=[(RestrictionKind.CZ_RAT, None, None), (RestrictionKind.GMO, None, None)],
    )


@pytest.mark.rule("R-PERMIT-08")
def test_without_any_valid_permit_the_kind_is_refused_first(lab: Lab) -> None:
    with pytest.raises(AuthorisationRequired) as refused:
        covered(lab, BRUCELLA)
    assert refused.value.attr == "restrictions.0.reference"


def within(lab: Lab, code: str, held: int, adding: int, confirmed: bool = False) -> list[Within]:
    return require_within(
        lab_id=lab.pk,
        entries=[entry(code)],
        held=lambda _: held,
        adding=adding,
        confirmed=confirmed,
    )


@pytest.mark.rule("R-PERMIT-09")
def test_vials_count_against_a_quantity_of_pieces(lab: Lab) -> None:
    """One vial is one piece (decision of 2026-11-30, Q-SUJB-7): the held vials and the new batch
    stay within the most the permit allows at one time."""
    with_agent(make_permit(lab), BRUCELLA, "10", "ampoule")
    assert within(lab, BRUCELLA, held=7, adding=3) == []
    with pytest.raises(OverPermitQuantity) as refused:
        within(lab, BRUCELLA, held=7, adding=4)
    assert (refused.value.code, refused.value.attr, refused.value.detail) == (
        "over_permit_quantity",
        "vial_count",
        f"The permit allows at most 10 ampule of {BRUCELLA} held at one time, counted as vials;"
        " the lab holds 7 and the batch adds 4.",
    )


@pytest.mark.rule("R-PERMIT-09")
def test_two_valid_permits_of_one_agent_add_up_in_the_same_unit(lab: Lab) -> None:
    """Mirek's decision of 2026-11-30: each permit sets the quantity the lab may hold under it,
    so the permits valid today add up. Eight vials pass where the larger permit alone (5) would
    refuse them, the ninth is over the sum."""
    with_agent(make_permit(lab, permit_reference="A"), BRUCELLA, "5", "ampoule")
    with_agent(make_permit(lab, permit_reference="B"), BRUCELLA, "3", "ampoule")
    assert within(lab, BRUCELLA, held=0, adding=8) == []
    assert within(lab, BRUCELLA, held=6, adding=2) == []
    with pytest.raises(OverPermitQuantity) as refused:
        within(lab, BRUCELLA, held=8, adding=1)
    assert refused.value.detail == (
        f"The lab's valid permits allow together at most 8 ampule of {BRUCELLA} held at one"
        " time, counted as vials; the lab holds 8 and the batch adds 1."
    )


@pytest.mark.rule("R-PERMIT-09")
def test_quantities_the_app_does_not_measure_add_up_in_their_unit_for_the_confirmation(
    lab: Lab,
) -> None:
    with_agent(make_permit(lab, permit_reference="A"), BRUCELLA, "0.5", "mg")
    with_agent(make_permit(lab, permit_reference="B"), BRUCELLA, "0.25", "mg")
    with_agent(make_permit(lab, permit_reference="C"), BRUCELLA, "2", "ml")
    with pytest.raises(WithinPermitUnconfirmed) as refused:
        within(lab, BRUCELLA, held=0, adding=1)
    assert refused.value.detail.startswith(
        f"The lab's valid permits allow together at most 0.75 mg of {BRUCELLA}"
    )
    confirmed = within(lab, BRUCELLA, held=0, adding=1, confirmed=True)
    assert [w.as_event() for w in confirmed] == [
        {"entry": BRUCELLA, "quantity": "0.75", "unit": "mg"},
        {"entry": BRUCELLA, "quantity": "2", "unit": "ml"},
    ]


@pytest.mark.rule("R-PERMIT-09")
def test_pieces_of_different_units_do_not_add_up_and_the_largest_sum_applies(lab: Lab) -> None:
    """Ampule and slámka are not one unit: their sums stay apart, and a vial, one piece of
    either, is held to the larger of them. A mass asks nothing while pieces are counted."""
    with_agent(make_permit(lab, permit_reference="A"), BRUCELLA, "5", "straw")
    with_agent(make_permit(lab, permit_reference="B"), BRUCELLA, "8", "ampoule")
    with_agent(make_permit(lab, permit_reference="C"), BRUCELLA, "1", "mg")
    assert within(lab, BRUCELLA, held=0, adding=8) == []
    with pytest.raises(OverPermitQuantity) as refused:
        within(lab, BRUCELLA, held=0, adding=9)
    assert "at most 8 ampule" in refused.value.detail


@pytest.mark.rule("R-PERMIT-09")
def test_a_quantity_the_app_does_not_measure_is_confirmed_and_returned(lab: Lab) -> None:
    with_agent(make_permit(lab), BRUCELLA, "0.500", "mg")
    with pytest.raises(WithinPermitUnconfirmed) as refused:
        within(lab, BRUCELLA, held=1000, adding=1)
    assert (refused.value.code, refused.value.attr, refused.value.detail) == (
        "within_permit_unconfirmed",
        "within_permit",
        f"The permit allows at most 0.5 mg of {BRUCELLA} held at one time, a quantity the app"
        " does not measure. Confirm the lab stays within it.",
    )
    confirmed = within(lab, BRUCELLA, held=1000, adding=1, confirmed=True)
    assert [w.as_event() for w in confirmed] == [
        {"entry": BRUCELLA, "quantity": "0.5", "unit": "mg"}
    ]


@pytest.mark.rule("R-PERMIT-09")
def test_a_quantity_reads_only_valid_permits_of_the_lab(lab: Lab, other_lab: Lab) -> None:
    with_agent(make_permit(lab, permit_reference="A"), BRUCELLA, "2", "ampoule")
    with_agent(make_permit(other_lab, permit_reference="O"), BRUCELLA, "100", "ampoule")
    with_agent(
        make_permit(lab, permit_reference="E", ended_on=date(2026, 6, 1), end_reason="x"),
        BRUCELLA,
        "100",
        "ampoule",
    )
    with pytest.raises(OverPermitQuantity):
        within(lab, BRUCELLA, held=0, adding=3)
