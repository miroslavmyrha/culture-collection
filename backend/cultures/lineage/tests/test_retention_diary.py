"""#356: a GMO diary past its five years (act 78/2004 Sb., § 19 b)) is anonymised with its
entries by one call and one event; before that the law keeps it as it is."""

from datetime import date

import pytest
from model_bakery import baker

from cultures.audit.models import AuditEvent
from cultures.lineage.models import GmoDiary, GmoDiaryEntry
from cultures.lineage.services.retention import ANONYMISED, RetentionNotOver
from cultures.users.models import User

from .test_gmo_diary import (  # noqa: F401
    close,
    diary,
    gmo,
    named,
    register_keeper,
    sign,
    write,
)
from .test_retention import PAST, age, anonymise

pytestmark = pytest.mark.django_db


@pytest.mark.rule("R-RET-01")
def test_a_diary_past_five_years_is_anonymised_with_its_entries(
    diary: GmoDiary,  # noqa: F811
    technician: User,
    register_keeper: User,  # noqa: F811
) -> None:
    write(technician, diary, kind="inspection", text="Room check.", result="Sealed.")
    for entry in diary.entries.all():
        sign(register_keeper, entry)
    closed = close(register_keeper, diary, date(2026, 3, 2))
    admin: User = baker.make(User, username="retention-admin", is_staff=True, is_superuser=True)
    with pytest.raises(RetentionNotOver):
        anonymise(admin, closed.public_id, "gmo_diary")
    age("lineage_gmodiary", closed.pk, keep_until=PAST)
    rows = anonymise(admin, closed.public_id, "gmo_diary")
    kept = GmoDiary.objects.get(pk=closed.pk)
    assert kept.closed_by_name == ANONYMISED
    entries = GmoDiaryEntry.objects.filter(diary=kept)
    assert {(e.written_by_name, e.signed_by_name) for e in entries} == {(ANONYMISED, ANONYMISED)}
    assert {e.text for e in entries} >= {"Room check."}  # the record itself stays
    assert rows == 1 + entries.count()
    assert AuditEvent.objects.get(event_type="record_anonymised").subject_type == "gmo_diary"
