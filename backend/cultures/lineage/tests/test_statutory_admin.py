"""#355: staff record a member as a representative of the lab's statutory body in Django admin,
through the audited services, and end it once with a reason; it is never deleted."""

import pytest
from django.test import Client
from django.urls import reverse
from model_bakery import baker

from cultures.audit.models import AuditEvent
from cultures.core.testing import logged_in
from cultures.labs.models import Lab
from cultures.lineage.models import StatutoryRepresentative
from cultures.users.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff() -> User:
    user: User = baker.make(User, username="staff", is_staff=True, is_superuser=True)
    return user


@pytest.fixture
def admin_client(staff: User) -> Client:
    return logged_in(staff)


@pytest.mark.rule("R-REG-07")
def test_staff_designate_a_statutory_representative_and_end_it_once(
    admin_client: Client, lab: Lab, manager: User, staff: User
) -> None:
    add = admin_client.get(reverse("admin:lineage_statutoryrepresentative_add"))
    assert b'name="end_reason"' not in add.content
    response = admin_client.post(
        reverse("admin:lineage_statutoryrepresentative_add"),
        {"lab": lab.pk, "user": manager.pk, "reason": "Director of the institute."},
    )
    assert response.status_code == 302, response.content
    made = StatutoryRepresentative.objects.get(lab=lab, user=manager)
    assert made.designated_by == staff
    url = reverse("admin:lineage_statutoryrepresentative_change", args=[made.pk])
    form = admin_client.get(url)
    assert b'name="end_reason"' in form.content
    assert b'name="reason"' not in form.content or b"disabled" in form.content
    response = admin_client.post(
        url, {"lab": lab.pk, "user": manager.pk, "reason": made.reason, "end_reason": "Left."}
    )
    assert response.status_code == 302, response.content
    made.refresh_from_db()
    assert (made.ended_at is not None, made.ended_by, made.end_reason) == (True, staff, "Left.")
    assert [e.event_type for e in AuditEvent.objects.order_by("pk")][-2:] == [
        "statutory_designated",
        "statutory_ended",
    ]
    # Ended, it changes no more; it is never deleted.
    assert admin_client.post(url, {"end_reason": "Again."}).status_code == 403
    delete = reverse("admin:lineage_statutoryrepresentative_delete", args=[made.pk])
    assert admin_client.post(delete, {"post": "yes"}).status_code == 403
    assert StatutoryRepresentative.objects.filter(pk=made.pk).exists()


def test_staff_cannot_designate_a_non_member(
    admin_client: Client, lab: Lab, outsider: User
) -> None:
    response = admin_client.post(
        reverse("admin:lineage_statutoryrepresentative_add"),
        {"lab": lab.pk, "user": outsider.pk, "reason": "Director."},
    )
    assert response.status_code == 200
    assert not StatutoryRepresentative.objects.exists()
