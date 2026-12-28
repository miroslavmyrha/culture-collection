"""The witness of a VRAT destruction counts on the VRAT access list and with a training as the
service counts them since #518 (ADR 0010: Python is the source, labs.selectors.has_vrat_access
and valid_trainings): a manager's own entry counts from its confirmation by a second manager, an
entry for another person from when it was made, and a manager's own training record only once
confirmed (ADR 0009 addendum of 2026-12-27).

lineage_destructionrecord_guard as lineage 0031 left it and lineage_destructionvial_guard as
lineage 0030 left it, with those three reads, and nothing else changed. A guard reads only the
row being written, so the migration fails on no existing row. Going back restores both guards as
they were.
"""

from importlib import import_module

from django.db import migrations

# The entry counts at the moment $n when it was made for another person, or confirmed by then.
_ENTRY = "a.created_at <= ${n} AND"
_ENTRY_COUNTED = (
    "a.created_at <= ${n} AND (a.user_id <> a.granted_by_id OR a.confirmed_at <= ${n}) AND"
)
# The training counts when it was recorded for another person, or confirmed.
_TRAINING = "t.withdrawn_at IS NULL AND"
_TRAINING_COUNTED = (
    "t.withdrawn_at IS NULL AND (t.user_id <> t.recorded_by_id OR t.confirmed_at IS NOT NULL) AND"
)


def _replaced(source: str, changes: list[tuple[str, str]]) -> str:
    """`source` with each (old, new) applied; each old text must be there exactly once."""
    for old, new in changes:
        if source.count(old) != 1:
            raise RuntimeError(f"lineage 0032: {old!r} is in the guard {source.count(old)} times")
        source = source.replace(old, new)
    return source


RECORD_GUARD_BEFORE: str = import_module(
    "cultures.lineage.migrations.0031_destruction_confirmation_rules"
).RECORD_GUARD
VIAL_GUARD_BEFORE: str = import_module(
    "cultures.lineage.migrations.0030_destruction_witness_workplace_and_permit"
).VIAL_GUARD

RECORD_GUARD = _replaced(
    RECORD_GUARD_BEFORE,
    [
        (_ENTRY.format(n=3), _ENTRY_COUNTED.format(n=3)),
        (_TRAINING, _TRAINING_COUNTED),
        (_ENTRY.format(n=4), _ENTRY_COUNTED.format(n=4)),
    ],
)
VIAL_GUARD = _replaced(VIAL_GUARD_BEFORE, [(_ENTRY.format(n=4), _ENTRY_COUNTED.format(n=4))])


class Migration(migrations.Migration):
    dependencies = [
        ("lineage", "0031_destruction_confirmation_rules"),
        ("labs", "0019_vrataccess_training_confirmation"),
    ]

    operations = [
        migrations.RunSQL(RECORD_GUARD, RECORD_GUARD_BEFORE),
        migrations.RunSQL(VIAL_GUARD, VIAL_GUARD_BEFORE),
    ]
