"""A location grant ends when its user is deactivated, in the table as in the service (R-MASK-03,
#508, ADR 0009 addendum of 2026-12-26).

- labs_locationgrant_holder_deactivated, at commit (a deferred constraint trigger, as
  labs_vrataccess_holder_deactivated of 0006): an account that became inactive holds no open
  grant, proposed or confirmed. The services end the grants before they deactivate the account.
  A constraint trigger fires only for rows written after it exists.
- The fill: a grant still open for an account that is inactive now ends here, with the reason a
  deactivation gives and one location_grant_revoked event each, inside the migration's audit
  context, as user_deactivate ends them now. Nothing else changes, and the guard of 0008 lets an
  open grant be revoked.

The function pins its search_path and reaches the grants through TG_TABLE_SCHEMA. Backwards the
trigger goes; the ended grants stay ended, as a revocation is never undone.
"""

from typing import Any

from django.db import connection, migrations

from cultures.audit.context import migration_audit
from cultures.audit.events import Change, record_event
from cultures.audit.registry import LOCATION_GRANT_REVOKED

DEACTIVATED = "The account was deactivated."

END = """
UPDATE labs_locationgrant g SET revoked_at = now(), revoked_by_id = NULL, revoke_reason = %s,
       updated_at = now()
FROM users_user u
WHERE u.id = g.user_id AND NOT u.is_active AND g.revoked_at IS NULL
RETURNING g.public_id, g.lab_id, u.public_id
"""

FUNCTION = r"""
CREATE FUNCTION labs_locationgrant_holder_deactivated() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    left_open boolean;
BEGIN
    -- The rows as committed now, not as this queued event saw them.
    EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.users_user u'
        ' JOIN %1$I.labs_locationgrant g ON g.user_id = u.id'
        ' WHERE u.id = $1 AND NOT u.is_active AND g.revoked_at IS NULL)', TG_TABLE_SCHEMA)
        INTO left_open USING NEW.id;
    IF left_open THEN
        RAISE EXCEPTION 'an inactive account holds no open location grant (user %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$;

REVOKE ALL ON FUNCTION labs_locationgrant_holder_deactivated() FROM PUBLIC;

CREATE CONSTRAINT TRIGGER labs_locationgrant_holder_deactivated
    AFTER UPDATE OF is_active ON users_user DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (OLD.is_active AND NOT NEW.is_active)
    EXECUTE FUNCTION labs_locationgrant_holder_deactivated();
"""

REVERSE = """
DROP TRIGGER labs_locationgrant_holder_deactivated ON users_user;
DROP FUNCTION labs_locationgrant_holder_deactivated();
"""


def end_open_grants(apps: Any, schema_editor: Any) -> None:
    """Each grant the fill ends gets its event in the same transaction, so audit_reconcile reads
    the row changes as the migration's."""
    with (
        migration_audit(
            "labs_0018_locationgrant_holder_deactivated",
            reason="A location grant ends when its user is deactivated (#508).",
        ),
        connection.cursor() as cursor,
    ):
        cursor.execute(END, [DEACTIVATED])
        for grant, lab_id, user in sorted(cursor.fetchall(), key=lambda row: str(row[0])):
            record_event(
                LOCATION_GRANT_REVOKED,
                Change(
                    "location_grant",
                    grant,
                    {"user": [str(user), str(user)], "revoked": [False, True]},
                    lab_id=lab_id,
                ),
                reason=DEACTIVATED,
            )


class Migration(migrations.Migration):
    dependencies = [
        ("labs", "0017_training_rat_security_kind"),
        ("users", "0012_key_use_out_of_row_audit"),
    ]

    operations = [
        migrations.RunSQL(FUNCTION, REVERSE),
        migrations.RunPython(end_open_grants, migrations.RunPython.noop, elidable=False),
    ]
