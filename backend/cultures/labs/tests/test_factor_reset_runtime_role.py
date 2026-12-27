"""A second-factor reset through the database as the API meets it: the runtime role (ADR 0005).

The guard of users_factorreset runs with the rights of whoever writes, so every function it calls
must be callable by the runtime role; the other tests write as the owner and would not see it.
"""

import pytest
from django.db.backends.utils import CursorWrapper

from cultures.audit.context import audit_context
from cultures.audit.models import Channel
from cultures.audit.tests.conftest import TEST_ROLES
from cultures.labs.models import Lab
from cultures.labs.permissions import Role
from cultures.users import factors
from cultures.users.models import FactorReset

from .conftest import member_of

pytestmark = pytest.mark.django_db


def test_the_runtime_role_proposes_and_confirms_a_reset(
    lab: Lab, runtime_role: CursorWrapper
) -> None:
    first = member_of(lab, Role.MANAGER, "first-manager")
    second = member_of(lab, Role.MANAGER, "second-manager")
    person = member_of(lab, Role.VIEWER, "lost-phone")
    runtime_role.execute("SELECT current_user")
    assert runtime_role.fetchone() == (TEST_ROLES.runtime,)
    with audit_context(channel=Channel.API, actor=first):
        reset = factors.factor_reset_propose(
            actor=first, user=person, lab=lab, reason="Lost the phone."
        )
    with audit_context(channel=Channel.API, actor=second):
        confirmed, code = factors.factor_reset_confirm(
            actor=second, reset=reset, reason="Checked in person."
        )
    assert confirmed.confirmed_by_id == second.pk
    assert code
    assert FactorReset.objects.filter(pk=reset.pk, confirmed_at__isnull=False).exists()
