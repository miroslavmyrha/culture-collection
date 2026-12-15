"""Staff record and end permits in Django admin, through the services, and never delete them."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse

from cultures.audit.models import AuditEvent, Channel
from cultures.biosafety.models import (
    DiagnosticDesignation,
    GmoAuthorisation,
    GmoOrganism,
    GmoPermitRenewal,
    HealthNotice,
    Issuer,
    LabAuthorisation,
    RatNotice,
)
from cultures.core.testing import logged_in
from cultures.labs.models import Lab, Workplace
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


@pytest.mark.rule("R-PERMIT-11")
def test_a_quarantine_permit_without_its_last_day_is_refused_on_the_form(
    admin_client: Client, lab: Lab
) -> None:
    body = {
        "lab": lab.pk,
        "kind": "quarantine_pest",
        "permit_reference": "ÚKZÚZ/2026/8",
        "valid_from": "2026-01-01",
        "expires_on": "",
        "destruction_method": "autoclave",
        **agents(("B.2.2", "4", "ampoule")),
    }
    response = admin_client.post(reverse("admin:biosafety_labauthorisation_add"), body)
    assert response.status_code == 200
    assert response.context["adminform"].form.errors == {
        "expires_on": [
            "A permit to hold quarantine pests is granted for a limited period: enter its last"
            " day of validity."
        ]
    }
    assert not LabAuthorisation.objects.exists()
    assert AuditEvent.objects.count() == 0
    response = admin_client.post(
        reverse("admin:biosafety_labauthorisation_add"), body | {"expires_on": "2028-12-31"}
    )
    assert response.status_code == 302, response.content
    assert LabAuthorisation.objects.get().expires_on == date(2028, 12, 31)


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


# #181: staff record a lab's RAT notice to SÚJB and its designation as a diagnostic laboratory.


def test_staff_record_a_rat_notice_with_its_agents_and_end_it(
    admin_client: Client, staff: User, lab: Lab
) -> None:
    place = Workplace.objects.get(lab=lab)
    body = {
        "lab": lab.pk,
        "workplace": place.pk,
        "notified_on": "2026-01-05",
        "reference": "SÚJB/RAT/77",
        "agents": "annex-2 I.II 3\n\n annex-2 I.II 2 \n",
    }
    response = admin_client.post(reverse("admin:biosafety_ratnotice_add"), body)
    assert response.status_code == 302, response.content
    notice = RatNotice.objects.get(reference="SÚJB/RAT/77")
    assert [a.list_entry.code for a in notice.agents.order_by("pk")] == [
        "annex-2 I.II 3",
        "annex-2 I.II 2",
    ]
    added = AuditEvent.objects.get(event_type="rat_notice_added")
    assert (added.channel, added.actor_id) == (Channel.WEB, staff.pk)
    url = reverse("admin:biosafety_ratnotice_change", args=[notice.pk])
    page = admin_client.get(url)
    assert "annex-2 I.II 3, annex-2 I.II 2" in page.content.decode()
    ended = admin_client.post(url, {"ended_on": "2026-02-01", "end_reason": "Entered in error."})
    assert ended.status_code == 302, ended.content
    notice.refresh_from_db()
    assert (notice.ended_on, notice.end_reason) == (date(2026, 2, 1), "Entered in error.")
    # Ended, every field is read only: a post changes nothing.
    assert admin_client.post(url, {"ended_on": "2026-03-01", "end_reason": "x"}).status_code == 302
    notice.refresh_from_db()
    assert notice.ended_on == date(2026, 2, 1)
    assert (
        admin_client.get(reverse("admin:biosafety_ratnotice_delete", args=[notice.pk])).status_code
        == 403
    )


def test_a_notice_with_an_agent_that_is_no_rat_is_refused_on_its_field(
    admin_client: Client, lab: Lab
) -> None:
    body = {
        "lab": lab.pk,
        "workplace": Workplace.objects.get(lab=lab).pk,
        "notified_on": "2026-01-05",
        "reference": "SÚJB/RAT/78",
        "agents": "annex-1 I.II 2",
    }
    response = admin_client.post(reverse("admin:biosafety_ratnotice_add"), body)
    assert response.status_code == 200
    assert "annex-1 I.II 2 is no RAT of annex 2 of decree 474/2002 Sb." in response.content.decode()
    assert not RatNotice.objects.filter(reference="SÚJB/RAT/78").exists()


def test_staff_record_a_diagnostic_designation_and_end_it(
    admin_client: Client, staff: User, lab: Lab
) -> None:
    response = admin_client.post(
        reverse("admin:biosafety_diagnosticdesignation_add"),
        {
            "lab": lab.pk,
            "workplace": Workplace.objects.get(lab=lab).pk,
            "basis": "National reference laboratory",
            "valid_from": "2026-01-01",
        },
    )
    assert response.status_code == 302, response.content
    made = DiagnosticDesignation.objects.get(lab=lab)
    url = reverse("admin:biosafety_diagnosticdesignation_change", args=[made.pk])
    assert admin_client.get(url).status_code == 200
    ended = admin_client.post(url, {"ended_on": "2026-06-01", "end_reason": "Withdrawn."})
    assert ended.status_code == 302, ended.content
    made.refresh_from_db()
    assert (made.ended_on, made.end_reason) == (date(2026, 6, 1), "Withdrawn.")
    assert admin_client.get(url).status_code == 200
    assert list(
        AuditEvent.objects.filter(event_type__startswith="diagnostic_designation")
        .order_by("pk")
        .values_list("event_type", "actor")
    ) == [("diagnostic_designation_added", staff.pk), ("diagnostic_designation_ended", staff.pk)]
    delete = reverse("admin:biosafety_diagnosticdesignation_delete", args=[made.pk])
    assert admin_client.get(delete).status_code == 403


# #182: staff record a lab's GMO authorisation, a GMO added by a risk assessment, the ministry's
# consent, a permit's renewal and the end.


def test_staff_record_a_gmo_notification_with_its_gmos_and_consent_then_an_end(
    admin_client: Client, staff: User, lab: Lab
) -> None:
    body = {
        "lab": lab.pk,
        "workplace": Workplace.objects.get(lab=lab).pk,
        "kind": "notification",
        "category": "2",
        "reference": "MŽP/GMO/77",
        "filed_on": "2026-01-05",
        "consent_on": "2026-01-20",
        "organisms": "E. coli K-12 pUC19-gfp | 2\n\n S. cerevisiae BY4741 | 1 \n",
    }
    response = admin_client.post(reverse("admin:biosafety_gmoauthorisation_add"), body)
    assert response.status_code == 302, response.content
    made = GmoAuthorisation.objects.get(reference="MŽP/GMO/77")
    assert [(o.gmo.name, o.category) for o in made.organisms.order_by("pk")] == [
        ("E. coli K-12 pUC19-gfp", 2),
        ("S. cerevisiae BY4741", 1),
    ]
    added = AuditEvent.objects.get(event_type="gmo_authorisation_added")
    assert (added.channel, added.actor_id) == (Channel.WEB, staff.pk)
    url = reverse("admin:biosafety_gmoauthorisation_change", args=[made.pk])
    assert (
        "E. coli K-12 pUC19-gfp (2), S. cerevisiae BY4741 (1)"
        in admin_client.get(url).content.decode()
    )
    # The consent came with the notification; a later post does not change it.
    ended = admin_client.post(url, {"ended_on": "2026-02-01", "end_reason": "Entered in error."})
    assert ended.status_code == 302, ended.content
    made.refresh_from_db()
    assert (made.consent_on, made.ended_on, made.end_reason) == (
        date(2026, 1, 20),
        date(2026, 2, 1),
        "Entered in error.",
    )
    # Ended, every field is read only: a post changes nothing.
    assert admin_client.post(url, {"ended_on": "2026-03-01", "end_reason": "x"}).status_code == 302
    made.refresh_from_db()
    assert made.ended_on == date(2026, 2, 1)
    delete = reverse("admin:biosafety_gmoauthorisation_delete", args=[made.pk])
    assert admin_client.get(delete).status_code == 403


@pytest.mark.parametrize(
    ("organisms", "detail"),
    [
        ("E. coli K-12 pUC19-gfp", "Choose the category, 1 to 4."),
        (
            "E. coli K-12 pUC19-gfp | 3",
            "A GMO of category 3 is above this authorisation&#x27;s category 2.",
        ),
        ("", "Enter the GMOs the authorisation covers."),
    ],
)
def test_a_wrong_gmo_authorisation_is_refused_in_the_form(
    admin_client: Client, lab: Lab, organisms: str, detail: str
) -> None:
    body = {
        "lab": lab.pk,
        "workplace": Workplace.objects.get(lab=lab).pk,
        "kind": "notification",
        "category": "2",
        "reference": "MŽP/GMO/78",
        "filed_on": "2026-01-05",
        "organisms": organisms,
    }
    response = admin_client.post(reverse("admin:biosafety_gmoauthorisation_add"), body)
    assert response.status_code == 200
    assert detail in response.content.decode()
    assert not GmoAuthorisation.objects.filter(reference="MŽP/GMO/78").exists()


def test_staff_add_a_gmo_by_a_risk_assessment_and_record_a_renewal(
    admin_client: Client, staff: User, lab: Lab
) -> None:
    notified = GmoAuthorisation.objects.create(
        lab=lab,
        workplace=Workplace.objects.get(lab=lab),
        kind="notification",
        category=1,
        reference="MŽP/GMO/79",
        filed_on=date(2026, 1, 5),
    )
    added = admin_client.post(
        reverse("admin:biosafety_gmoorganism_add"),
        {
            "authorisation": notified.pk,
            "name": "B. subtilis 168 pHT01",
            "risk_assessment": "RA/2026/1",
            "added_on": "2026-02-01",
        },
    )
    assert added.status_code == 302, added.content
    organism = GmoOrganism.objects.get(authorisation=notified)
    assert (organism.category, organism.risk_assessment) == (1, "RA/2026/1")
    assert (
        admin_client.get(
            reverse("admin:biosafety_gmoorganism_change", args=[organism.pk])
        ).status_code
        == 200
    )
    permit = GmoAuthorisation.objects.get(lab=lab, kind="permit")
    asked = admin_client.post(
        reverse("admin:biosafety_gmopermitrenewal_add"),
        {"authorisation": permit.pk, "requested_on": "2026-01-10"},
    )
    assert asked.status_code == 302, asked.content
    renewal = GmoPermitRenewal.objects.get(authorisation=permit)
    url = reverse("admin:biosafety_gmopermitrenewal_change", args=[renewal.pk])
    decided = admin_client.post(url, {"decided_on": "2026-02-10", "renewed_until": "2100-12-31"})
    assert decided.status_code == 302, decided.content
    renewal.refresh_from_db()
    assert (renewal.decided_on, renewal.renewed_until) == (date(2026, 2, 10), date(2100, 12, 31))
    assert admin_client.get(url).status_code == 200
    assert list(
        AuditEvent.objects.filter(event_type__startswith="gmo_")
        .order_by("pk")
        .values_list("event_type", "actor")
    ) == [
        ("gmo_organism_added", staff.pk),
        ("gmo_permit_renewal_requested", staff.pk),
        ("gmo_permit_renewal_decided", staff.pk),
    ]


# #184: staff record a lab's notice to the public health authority and end it.


def test_staff_record_a_health_notice_and_end_it(
    admin_client: Client, staff: User, lab: Lab
) -> None:
    place = Workplace.objects.get(lab=lab)
    body = {
        "lab": lab.pk,
        "workplace": place.pk,
        "notified_on": "2026-01-05",
        "reference": "KHS/77",
        "authority": "KHS Jihomoravského kraje",
        "highest_group": 3,
    }
    response = admin_client.post(reverse("admin:biosafety_healthnotice_add"), body)
    assert response.status_code == 302, response.content
    notice = HealthNotice.objects.get(reference="KHS/77")
    assert (notice.authority, notice.highest_group) == ("KHS Jihomoravského kraje", 3)
    added = AuditEvent.objects.get(event_type="health_notice_added")
    assert (added.channel, added.actor_id) == (Channel.WEB, staff.pk)
    url = reverse("admin:biosafety_healthnotice_change", args=[notice.pk])
    assert admin_client.get(url).status_code == 200
    # Open, only its end may change: a post of the end alone is enough.
    unchanged = admin_client.post(url, {"ended_on": "", "end_reason": ""})
    assert unchanged.status_code == 302, unchanged.content
    assert HealthNotice.objects.get(pk=notice.pk).ended_on is None
    ended = admin_client.post(url, {"ended_on": "2026-02-01", "end_reason": "Entered in error."})
    assert ended.status_code == 302, ended.content
    notice.refresh_from_db()
    assert (notice.ended_on, notice.end_reason) == (date(2026, 2, 1), "Entered in error.")
    # Ended, every field is read only: a post changes nothing.
    assert admin_client.post(url, {"ended_on": "2026-03-01", "end_reason": "x"}).status_code == 302
    notice.refresh_from_db()
    assert notice.ended_on == date(2026, 2, 1)
    assert (
        admin_client.get(
            reverse("admin:biosafety_healthnotice_delete", args=[notice.pk])
        ).status_code
        == 403
    )


def test_a_health_notice_of_group_1_is_refused_on_its_field(admin_client: Client, lab: Lab) -> None:
    body = {
        "lab": lab.pk,
        "workplace": Workplace.objects.get(lab=lab).pk,
        "notified_on": "2026-01-05",
        "reference": "KHS/78",
        "authority": "KHS",
        "highest_group": 1,
    }
    response = admin_client.post(reverse("admin:biosafety_healthnotice_add"), body)
    assert response.status_code == 200
    assert not HealthNotice.objects.filter(reference="KHS/78").exists()
