"""#356: a VRAT access entry ten years after its end is anonymised (Mirek's decision of
2026-12-08: the list SÚJB checks keeps the register's ten years); an open one never is."""

from datetime import datetime

import pytest
from model_bakery import baker

from cultures.audit.context import AuditContext
from cultures.labs.models import Lab, VratAccess
from cultures.lineage.services.retention import ANONYMISED, RetentionNotOver
from cultures.lineage.tests.test_retention import age, anonymise
from cultures.users.models import User

from .test_vrat_access import end, grant

pytestmark = pytest.mark.django_db


@pytest.mark.rule("R-RET-01")
def test_an_entry_ten_years_after_its_end_is_anonymised_and_an_open_one_never(
    as_manager: AuditContext, manager: User, lab: Lab, viewer: User
) -> None:
    admin: User = baker.make(User, username="retention-admin", is_staff=True, is_superuser=True)
    entry = grant(manager, lab, viewer)
    with pytest.raises(RetentionNotOver):
        anonymise(admin, entry.public_id, "vrat_access")
    end(manager, entry)
    with pytest.raises(RetentionNotOver):
        anonymise(admin, entry.public_id, "vrat_access")
    age(
        "labs_vrataccess",
        entry.pk,
        created_at=datetime.fromisoformat("2014-01-06T08:00:00+00:00"),
        ended_at=datetime.fromisoformat("2015-06-30T12:00:00+00:00"),
    )
    assert anonymise(admin, entry.public_id, "vrat_access") == 1
    kept = VratAccess.objects.get(pk=entry.pk)
    assert {kept.person_name, kept.granted_by_name, kept.ended_by_name} <= {ANONYMISED, ""}
    assert kept.person_name == ANONYMISED
    assert kept.reason  # the entry itself stays
