"""Guards, row audit and the move of the VRAT access list to workplaces (#329), and of trainings
(#330), against every writer: QuerySet.update(), raw SQL, psql.

- labs_vrataccess: a new entry names a workplace of its own lab (act 281/2002 Sb., § 14a(5):
  the list of the people with access to a workplace); the workplace never changes, like the rest
  of an entry but its end.
- Existing entries: an entry of a lab with exactly one workplace moves to it (Mirek's decision of
  2026-12-06). An entry of a lab with no workplace or several keeps none: it never counts again
  and Home asks the lab's manager to enter it for a workplace. The guard is off for that one
  UPDATE, inside the migration's audit context.
- labs_training: never deleted; starts not withdrawn, for an active member of its lab; changes
  once, when withdrawn (withdrawn_at, withdrawn_by, withdrawn_by_name, withdraw_reason,
  updated_at). The names are personal columns of the row audit (#351).

The runtime role has SELECT, INSERT and UPDATE on trainings (audit.roles).
"""

from typing import Any

from django.db import connection, migrations

from cultures.audit.context import migration_audit
from cultures.audit.events import Change, record_event
from cultures.audit.operations import attach_row_audit
from cultures.audit.registry import VRAT_ACCESS_PLACED

VRAT_GUARD = r"""
CREATE OR REPLACE FUNCTION labs_vrataccess_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    member boolean;
    own boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'VRAT access entries are ended, never deleted (entry %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.users_user u'
            ' JOIN %1$I.labs_membership m ON m.user_id = u.id'
            ' WHERE u.id = $1 AND u.is_active AND m.lab_id = $2)', TG_TABLE_SCHEMA)
            INTO member USING NEW.user_id, NEW.lab_id;
        EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.labs_workplace w'
            ' WHERE w.id = $1 AND w.lab_id = $2)', TG_TABLE_SCHEMA)
            INTO own USING NEW.workplace_id, NEW.lab_id;
        IF NEW.ended_at IS NOT NULL OR NOT member THEN
            RAISE EXCEPTION 'a VRAT access entry starts open, for an active member of its lab (entry %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.workplace_id IS NULL OR NOT own THEN
            RAISE EXCEPTION 'a VRAT access entry names a workplace of its lab (entry %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.ended_at IS NOT NULL
       OR (to_jsonb(NEW) - 'ended_at' - 'ended_by_id' - 'ended_by_name' - 'end_reason' - 'updated_at')
          IS DISTINCT FROM
          (to_jsonb(OLD) - 'ended_at' - 'ended_by_id' - 'ended_by_name' - 'end_reason' - 'updated_at') THEN
        RAISE EXCEPTION 'a VRAT access entry changes only once, when it ends (entry %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""

# The guard of labs 0013, put back by the reverse.
VRAT_GUARD_BACK = r"""
CREATE OR REPLACE FUNCTION labs_vrataccess_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    member boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'VRAT access entries are ended, never deleted (entry %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.users_user u'
            ' JOIN %1$I.labs_membership m ON m.user_id = u.id'
            ' WHERE u.id = $1 AND u.is_active AND m.lab_id = $2)', TG_TABLE_SCHEMA)
            INTO member USING NEW.user_id, NEW.lab_id;
        IF NEW.ended_at IS NOT NULL OR NOT member THEN
            RAISE EXCEPTION 'a VRAT access entry starts open, for an active member of its lab (entry %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.ended_at IS NOT NULL
       OR (to_jsonb(NEW) - 'ended_at' - 'ended_by_id' - 'ended_by_name' - 'end_reason' - 'updated_at')
          IS DISTINCT FROM
          (to_jsonb(OLD) - 'ended_at' - 'ended_by_id' - 'ended_by_name' - 'end_reason' - 'updated_at') THEN
        RAISE EXCEPTION 'a VRAT access entry changes only once, when it ends (entry %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""

TRAINING_GUARD = r"""
CREATE FUNCTION labs_training_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    member boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'trainings are withdrawn, never deleted (training %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.users_user u'
            ' JOIN %1$I.labs_membership m ON m.user_id = u.id'
            ' WHERE u.id = $1 AND u.is_active AND m.lab_id = $2)', TG_TABLE_SCHEMA)
            INTO member USING NEW.user_id, NEW.lab_id;
        IF NEW.withdrawn_at IS NOT NULL OR NOT member THEN
            RAISE EXCEPTION 'a training starts recorded, for an active member of its lab (training %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.withdrawn_at IS NOT NULL
       OR (to_jsonb(NEW) - 'withdrawn_at' - 'withdrawn_by_id' - 'withdrawn_by_name'
           - 'withdraw_reason' - 'updated_at')
          IS DISTINCT FROM
          (to_jsonb(OLD) - 'withdrawn_at' - 'withdrawn_by_id' - 'withdrawn_by_name'
           - 'withdraw_reason' - 'updated_at') THEN
        RAISE EXCEPTION 'a training changes only once, when withdrawn (training %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION labs_training_guard() FROM PUBLIC;

CREATE TRIGGER labs_training_guard BEFORE INSERT OR UPDATE OR DELETE ON labs_training
    FOR EACH ROW EXECUTE FUNCTION labs_training_guard();
"""

TRAINING_GUARD_BACK = """
DROP TRIGGER labs_training_guard ON labs_training;
DROP FUNCTION labs_training_guard();
"""

FILL = [
    "ALTER TABLE labs_vrataccess DISABLE TRIGGER labs_vrataccess_guard",
    "UPDATE labs_vrataccess t SET workplace_id = w.id FROM labs_workplace w, users_user u"
    " WHERE w.lab_id = t.lab_id AND u.id = t.user_id AND t.workplace_id IS NULL"
    " AND (SELECT count(*) FROM labs_workplace o WHERE o.lab_id = t.lab_id) = 1"
    " RETURNING t.public_id, t.lab_id, u.public_id, w.public_id",
    # The deferred checks fire now: a table with pending trigger events takes no ALTER TABLE.
    "SET CONSTRAINTS ALL IMMEDIATE",
    "ALTER TABLE labs_vrataccess ENABLE TRIGGER labs_vrataccess_guard",
]


def fill(apps: Any, schema_editor: Any) -> None:
    """Each moved entry gets its event in the same transaction, so audit_reconcile reads the
    row changes as the migration's (a system actor's event), not as a writer it cannot name."""
    with (
        migration_audit(
            "labs_0016_vrat_access_workplace",
            reason="Keep the VRAT access list per workplace (#329).",
        ),
        connection.cursor() as cursor,
    ):
        moved: list[tuple[Any, ...]] = []
        for statement in FILL:
            cursor.execute(statement)
            if statement.startswith("UPDATE"):
                moved = cursor.fetchall()
        for entry, lab_id, user, workplace in moved:
            record_event(
                VRAT_ACCESS_PLACED,
                Change(
                    "vrat_access",
                    entry,
                    {"user": [None, str(user)], "workplace": [None, str(workplace)]},
                    lab_id=lab_id,
                ),
            )


class Migration(migrations.Migration):
    dependencies = [("labs", "0015_vrat_access_per_workplace_indexes")]

    operations = [
        migrations.RunSQL(VRAT_GUARD, VRAT_GUARD_BACK),
        attach_row_audit(
            "labs_training",
            label="labs.training",
            personal=("person_name", "trainer", "recorded_by_name", "withdrawn_by_name"),
        ),
        migrations.RunSQL(TRAINING_GUARD, TRAINING_GUARD_BACK),
        migrations.RunPython(fill, migrations.RunPython.noop, elidable=False),
    ]
