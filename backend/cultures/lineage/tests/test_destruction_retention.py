"""#356: a destruction record ten years after its completion is anonymised (Mirek's decision of
2026-12-08: a destruction of VRAT or RAT is a register movement, so the register's ten years)."""

from datetime import datetime

import pytest
from model_bakery import baker

from cultures.lineage.models import DestructionRecord, DestructionVial, Passage
from cultures.lineage.services.retention import ANONYMISED, RetentionNotOver
from cultures.storage.tests.conftest import Tree
from cultures.users.models import User

from .support import MakeBatch
from .test_destructions import marked, record_as
from .test_retention import age, anonymise

pytestmark = pytest.mark.django_db


@pytest.mark.rule("R-RET-01")
def test_a_record_ten_years_after_its_completion_is_anonymised(
    *, passage0: Passage, make_batch: MakeBatch, technician: User, tree: Tree
) -> None:
    technician.first_name, technician.last_name = "Tomáš", "Vzorový"
    technician.save(update_fields=["first_name", "last_name"])
    made = record_as(technician, marked(make_batch, passage0, technician, box=tree.box))
    admin: User = baker.make(User, username="retention-admin", is_staff=True, is_superuser=True)
    with pytest.raises(RetentionNotOver):
        anonymise(admin, made.public_id, "destruction_record")
    then = datetime.fromisoformat("2016-02-29T10:00:00+00:00")
    age("lineage_destructionrecord", made.pk, completed_at=then, recorded_at=then)
    # Its vials were destroyed then too: the deferred check pairs them with the completion.
    for vial_id in DestructionVial.objects.filter(record=made).values_list("vial_id", flat=True):
        age("lineage_vial", vial_id, status_changed_at=then)
    # Ten years from 29 February 2016 end on 1 March 2026: past by today.
    assert anonymise(admin, made.public_id, "destruction_record") == 1
    kept = DestructionRecord.objects.get(pk=made.pk)
    assert kept.recorded_by_name == ANONYMISED
    assert kept.label == made.label  # the record itself stays
