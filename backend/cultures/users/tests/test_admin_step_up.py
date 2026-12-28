"""A change of privileges or of a password in the Django admin takes a second factor of the last
MFA_STEP_UP_SECONDS (#518, Mirek's decision of 2026-12-26), as removing a factor does in the API.
Without one the save is refused with a link to the step-up, and nothing is recorded."""

import time
from typing import Any

import pytest
from django.conf import settings
from django.contrib.auth.models import Group
from django.forms import modelform_factory
from django.test import Client
from django.urls import reverse

from cultures.users.admin import STEP_UP_FIELDS, UserChangeForm
from cultures.users.admin_site import STEP_UP_PAGE
from cultures.users.models import User
from cultures.users.signin import VERIFIED_AT

from .conftest import PASSWORD, trail
from .test_admin import NEW_PASSWORD, password_url, post_change

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("behind_proxy")]
LINK = f'<a href="{STEP_UP_PAGE}">the Security page of your account</a>'
OWN_PASSWORD = reverse("admin:password_change")


def stale(client: Client) -> Client:
    """The session's second factor from before the step-up window."""
    session = client.session
    session[VERIFIED_AT] = time.time() - settings.MFA_STEP_UP_SECONDS - 1
    session.save()
    return client


def state(*users: User) -> tuple[Any, ...]:
    """The users' rows and the audit trail: a refused save changes none of them."""
    rows = [User.objects.filter(pk=user.pk).values().get() for user in users]
    return rows, trail()


@pytest.mark.rule("R-ACCESS-08")
@pytest.mark.parametrize("change", [{"is_staff": True}, {"is_superuser": True}])
def test_a_privilege_change_needs_a_fresh_second_factor(
    change: dict[str, Any], admin_client: Client, member: User
) -> None:
    before = state(member)
    refused = post_change(stale(admin_client), member, reason="Runs the lab now.", **change)
    assert refused.status_code == 200
    assert LINK in refused.content.decode()
    assert state(member) == before
    # The same save after a fresh second factor goes through.
    session = admin_client.session
    session[VERIFIED_AT] = time.time()
    session.save()
    saved = post_change(admin_client, member, reason="Runs the lab now.", **change)
    assert saved.status_code == 302, saved.content
    member.refresh_from_db()
    assert all(getattr(member, field) for field in change)


@pytest.mark.rule("R-ACCESS-08")
def test_a_profile_or_active_change_needs_no_fresh_second_factor(
    admin_client: Client, member: User
) -> None:
    client = stale(admin_client)
    assert post_change(client, member, email="ada@example.org").status_code == 302
    member.refresh_from_db()
    deactivated = post_change(client, member, is_active=False, reason="Left the institute.")
    assert deactivated.status_code == 302, deactivated.content
    member.refresh_from_db()
    assert (member.email, member.is_active) == ("ada@example.org", False)


@pytest.mark.rule("R-ACCESS-08")
def test_groups_and_permissions_are_privileges_too(member: User) -> None:
    """The admin offers neither (ADR 0006); a form that offers them keeps the rule."""
    assert set(STEP_UP_FIELDS) == {"is_staff", "is_superuser", "groups", "user_permissions"}

    with_groups = modelform_factory(User, form=UserChangeForm, fields=("username", "groups"))
    group = Group.objects.create(name="Lab admins")
    data = {"username": member.username, "groups": [group.pk]}
    stale_form = with_groups(data, instance=member)
    assert not stale_form.is_valid()
    assert LINK in str(stale_form.non_field_errors())
    fresh_form = type("Fresh", (with_groups,), {"fresh": True})(data, instance=member)
    assert fresh_form.is_valid(), fresh_form.errors


@pytest.mark.rule("R-ACCESS-08")
def test_another_users_password_needs_a_fresh_second_factor(
    admin_client: Client, member: User
) -> None:
    body = {"usable_password": "true", "password1": NEW_PASSWORD, "password2": NEW_PASSWORD}
    before = state(member)
    refused = stale(admin_client).post(password_url(member), body)
    assert refused.status_code == 403
    assert LINK in refused.content.decode()
    assert state(member) == before
    session = admin_client.session
    session[VERIFIED_AT] = time.time()
    session.save()
    assert admin_client.post(password_url(member), body).status_code == 302
    member.refresh_from_db()
    assert member.check_password(NEW_PASSWORD)


@pytest.mark.rule("R-ACCESS-08")
def test_the_own_password_needs_a_fresh_second_factor(admin_client: Client, staff: User) -> None:
    body = {"old_password": PASSWORD, "new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}
    before = state(staff)
    refused = stale(admin_client).post(OWN_PASSWORD, body)
    assert refused.status_code == 403
    assert LINK in refused.content.decode()
    assert state(staff) == before
    # Reading the form needs none: only a save changes the password.
    assert admin_client.get(OWN_PASSWORD).status_code == 200
    session = admin_client.session
    session[VERIFIED_AT] = time.time()
    session.save()
    assert admin_client.post(OWN_PASSWORD, body).status_code == 302
    staff.refresh_from_db()
    assert staff.check_password(NEW_PASSWORD)
