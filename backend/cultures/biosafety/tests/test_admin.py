"""Staff record and end permits in Django admin, through the services, and never delete them."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse

from cultures.audit.models import AuditEvent, Channel
from cultures.biosafety.models import Issuer, LabAuthorisation
from cultures.core.testing import logged_in
from cultures.labs.models import Lab
from cultures.users.models import User

from .support import make_permit

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_client(staff: User) -> Client:
    return logged_in(staff)


def agents(*rows: tuple[str, str, str], initial: int = 0) -> dict[str, Any]:
    """The inline of the permit's agents (#170) as the admin form posts it."""
    data: dict[str, Any] = {
        "agents-TOTAL_FORMS": str(len(rows)),
        "agents-INITIAL_FORMS": str(initial),
        "agents-MIN_NUM_FORMS": "0",
        "agents-MAX_NUM_FORMS": "1000",
    }
    for i, (code, quantity, unit) in enumerate(rows):
        data |= {
            f"agents-{i}-entry_code": code,
            f"agents-{i}-quantity": quantity,
            f"agents-{i}-unit": unit,
        }
    return data


def test_staff_record_a_permit(admin_client: Client, staff: User, lab: Lab) -> None:
    body = {
        "lab": lab.pk,
        "kind": "cz_vrat",
        "permit_reference": "SÚJB/2026/5",
        "valid_from": "2026-01-01",
        "expires_on": "",
        **agents(),
    }
    response = admin_client.post(reverse("admin:biosafety_labauthorisation_add"), body)
    assert response.status_code == 302, response.content
    permit = LabAuthorisation.objects.get()
    assert (permit.issuer, permit.expires_on) == (Issuer.SUJB, None)
    assert list(AuditEvent.objects.values_list("event_type", "channel", "actor")) == [
        ("lab_authorisation_added", Channel.WEB, staff.pk)
    ]


def test_staff_end_a_permit_and_then_it_is_read_only(admin_client: Client, lab: Lab) -> None:
    permit = make_permit(lab)
    url = reverse("admin:biosafety_labauthorisation_change", args=[permit.pk])
    response = admin_client.post(url, {"ended_on": "2026-05-01", "end_reason": "", **agents()})
    assert response.status_code == 200
    assert response.context["adminform"].form.errors == {
        "end_reason": ["Say why the permit ended."]
    }
    assert AuditEvent.objects.count() == 0
    response = admin_client.post(
        url, {"ended_on": "2026-05-01", "end_reason": "revoked by decision 2026-114", **agents()}
    )
    assert response.status_code == 302, response.content
    permit.refresh_from_db()
    assert permit.end_reason == "revoked by decision 2026-114"
    assert list(AuditEvent.objects.values_list("event_type", "reason")) == [
        ("lab_authorisation_ended", "revoked by decision 2026-114")
    ]
    # Ended: nothing is editable any more, a second post changes nothing.
    admin_client.post(url, {"ended_on": "2026-06-01", "end_reason": "again", **agents()})
    permit.refresh_from_db()
    assert permit.ended_on == date(2026, 5, 1)
    assert AuditEvent.objects.count() == 1


def test_a_recorded_permit_keeps_its_reference_and_dates(admin_client: Client, lab: Lab) -> None:
    permit = make_permit(lab)
    url = reverse("admin:biosafety_labauthorisation_change", args=[permit.pk])
    admin_client.post(
        url,
        {
            "permit_reference": "changed",
            "valid_from": "2020-01-01",
            "ended_on": "",
            "end_reason": "",
            **agents(),
        },
    )
    permit.refresh_from_db()
    assert (permit.permit_reference, permit.valid_from.isoformat()) == (
        "SÚJB/2026/001",
        "2026-01-01",
    )
    assert AuditEvent.objects.count() == 0


def test_the_admin_offers_no_delete(admin_client: Client, lab: Lab) -> None:
    permit = make_permit(lab)
    response = admin_client.post(
        reverse("admin:biosafety_labauthorisation_delete", args=[permit.pk]), {"post": "yes"}
    )
    assert response.status_code == 403
    assert LabAuthorisation.objects.filter(pk=permit.pk).exists()


@pytest.mark.rule("R-PERMIT-08")
def test_staff_record_a_permit_with_its_agents(admin_client: Client, staff: User, lab: Lab) -> None:
    body = {
        "lab": lab.pk,
        "kind": "cz_vrat",
        "permit_reference": "SÚJB/2026/6",
        "valid_from": "2026-01-01",
        "expires_on": "",
        **agents(("annex-1 I.II 2", "40", "ampoule"), ("annex-1 I.II 20", "0.5", "mg")),
    }
    response = admin_client.post(reverse("admin:biosafety_labauthorisation_add"), body)
    assert response.status_code == 302, response.content
    permit = LabAuthorisation.objects.get()
    assert list(
        permit.agents.order_by("pk").values_list("list_entry__code", "quantity", "unit")
    ) == [
        ("annex-1 I.II 2", Decimal("40.000"), "ampoule"),
        ("annex-1 I.II 20", Decimal("0.500"), "mg"),
    ]
    assert list(AuditEvent.objects.order_by("pk").values_list("event_type", "actor")) == [
        ("lab_authorisation_added", staff.pk),
        ("lab_authorisation_agents_recorded", staff.pk),
    ]


def test_an_agent_outside_the_list_of_the_kind_is_refused_on_the_form(
    admin_client: Client, lab: Lab
) -> None:
    body = {
        "lab": lab.pk,
        "kind": "cz_vrat",
        "permit_reference": "SÚJB/2026/7",
        "valid_from": "2026-01-01",
        "expires_on": "",
        **agents(("B.2.2", "4", "ampoule")),
    }
    response = admin_client.post(reverse("admin:biosafety_labauthorisation_add"), body)
    assert response.status_code == 200
    (formset,) = response.context["inline_admin_formsets"]
    assert formset.formset.non_form_errors() == ["B.2.2 is no entry of the list this permit is of."]
    assert not LabAuthorisation.objects.exists()
    assert AuditEvent.objects.count() == 0


@pytest.mark.rule("R-PERMIT-08")
def test_staff_record_the_agents_of_an_older_permit_once(admin_client: Client, lab: Lab) -> None:
    permit = make_permit(lab)
    url = reverse("admin:biosafety_labauthorisation_change", args=[permit.pk])
    response = admin_client.post(
        url, {"ended_on": "", "end_reason": "", **agents(("annex-1 I.II 2", "3", "straw"))}
    )
    assert response.status_code == 302, response.content
    assert list(permit.agents.values_list("list_entry__code", "unit")) == [
        ("annex-1 I.II 2", "straw")
    ]
    # Recorded: the inline is read only, a second post adds nothing.
    page = admin_client.get(url)
    (formset,) = page.context["inline_admin_formsets"]
    assert (formset.formset.extra, formset.has_add_permission) == (0, False)
    admin_client.post(
        url,
        {
            "ended_on": "",
            "end_reason": "",
            **agents(("annex-1 I.II 20", "3", "straw"), initial=1),
        },
    )
    assert permit.agents.count() == 1
    assert list(AuditEvent.objects.values_list("event_type", flat=True)) == [
        "lab_authorisation_agents_recorded"
    ]
