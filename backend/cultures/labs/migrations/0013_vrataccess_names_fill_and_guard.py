"""The names on the VRAT access list (#351).

Mirek's decision of 2026-12-05: the list (act 281/2002 Sb. § 14a(4)) keeps the first and last name
of the person on it and of who put them on and took them off, as they were, on the entry; an
erasure clears the user's names, never the entry's (GDPR Art. 6(1)(c), 17(3)(b)). Until now an
erased person read as erased-<public_id>.

- The guard takes the new columns: the ender's name changes only when the entry ends.
- The row audit stores the names as personal columns.
- Existing entries get the names their users hold now, where the user has both; an entry whose user
  has no name recorded or was erased keeps it empty. The guard is off for that one UPDATE, inside
  the migration's audit context.
"""

from typing import Any

from django.db import connection, migrations

from cultures.audit.context import migration_audit
from cultures.audit.events import Change, record_event
from cultures.audit.operations import attach_row_audit, detach_row_audit
from cultures.audit.registry import RECORD_NAMES_KEPT

GUARD = r"""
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

GUARD_BACK = r"""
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
       OR (to_jsonb(NEW) - 'ended_at' - 'ended_by_id' - 'end_reason' - 'updated_at')
          IS DISTINCT FROM
          (to_jsonb(OLD) - 'ended_at' - 'ended_by_id' - 'end_reason' - 'updated_at') THEN
        RAISE EXCEPTION 'a VRAT access entry changes only once, when it ends (entry %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""

SUBJECT = {"labs_vrataccess": "vrat_access"}

FILL = [
    "ALTER TABLE labs_vrataccess DISABLE TRIGGER labs_vrataccess_guard",
    "UPDATE labs_vrataccess t SET person_name = trim(u.first_name) || ' ' || trim(u.last_name) FROM users_user u WHERE u.id = t.user_id AND trim(u.first_name) <> '' AND trim(u.last_name) <> '' RETURNING t.public_id, t.lab_id",
    "UPDATE labs_vrataccess t SET granted_by_name = trim(u.first_name) || ' ' || trim(u.last_name) FROM users_user u WHERE u.id = t.granted_by_id AND trim(u.first_name) <> '' AND trim(u.last_name) <> '' RETURNING t.public_id, t.lab_id",
    "UPDATE labs_vrataccess t SET ended_by_name = trim(u.first_name) || ' ' || trim(u.last_name) FROM users_user u WHERE u.id = t.ended_by_id AND trim(u.first_name) <> '' AND trim(u.last_name) <> '' RETURNING t.public_id, t.lab_id",
    # The deferred checks fire now: a table with pending trigger events takes no ALTER TABLE
    # (#365: without it the fill failed on any database whose rows it changed).
    "SET CONSTRAINTS ALL IMMEDIATE",
    "ALTER TABLE labs_vrataccess ENABLE TRIGGER labs_vrataccess_guard",
]


def fill(apps: Any, schema_editor: Any) -> None:
    """Each record the fill changes gets one event in the same transaction, so audit_reconcile
    reads its row changes as the migration's (#365)."""
    with (
        migration_audit(
            "labs_0013_vrataccess_names", reason="Keep the names on the VRAT access list (#351)."
        ),
        connection.cursor() as cursor,
    ):
        kept: dict[tuple[str, Any], Any] = {}
        for statement in FILL:
            cursor.execute(statement)
            if statement.startswith("UPDATE"):
                table = statement.split()[1]
                for public_id, lab_id in cursor.fetchall():
                    kept[(table, public_id)] = lab_id
        for (table, public_id), lab_id in sorted(kept.items(), key=lambda k: str(k[0])):
            record_event(
                RECORD_NAMES_KEPT,
                Change(SUBJECT[table], public_id, {"names": [None, "kept"]}, lab_id=lab_id),
            )


class Migration(migrations.Migration):
    dependencies = [("labs", "0012_vrataccess_names")]

    operations = [
        migrations.RunSQL(GUARD, GUARD_BACK),
        detach_row_audit("labs_vrataccess", label="labs.vrataccess"),
        attach_row_audit(
            "labs_vrataccess",
            label="labs.vrataccess",
            personal=("person_name", "granted_by_name", "ended_by_name"),
        ),
        migrations.RunPython(fill, migrations.RunPython.noop, elidable=False),
    ]
