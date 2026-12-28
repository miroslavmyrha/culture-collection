"""An enrolment code for a superuser, or for a manager of another lab than the code's, is issued
by superusers, in the table as in the service (R-ACCESS-05, #518, ADR 0009 addendum of
2026-12-27): the rule of the second factor reset since #508.

users_enrolmentcode_guard asks users_factorreset_by_superusers of users 0015 on an INSERT that
names a lab, and refuses such a code. A code that names no lab is issued by a superuser already
(users_factorreset_decider of users 0009). The rest of the guard is as users 0011 made it.

The guard reads only the row being written, so no existing code fails the migration. Going back
restores the guard of users 0011.
"""

from importlib import import_module

from django.db import migrations

GUARD = r"""
-- From users 0011, with a code for a superuser or a manager of another lab refused in a lab (#518).
CREATE OR REPLACE FUNCTION users_enrolmentcode_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    allowed boolean;
    needed boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'enrolment codes are used or expire, never deleted (code %)', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT %1$I.users_factorreset_decider($1, $2, $3, $4)', TG_TABLE_SCHEMA)
            INTO allowed USING TG_TABLE_SCHEMA::text, NEW.lab_id, NEW.issued_by_id, NEW.user_id;
        IF NEW.used_at IS NOT NULL OR NOT allowed THEN
            RAISE EXCEPTION 'an enrolment code is issued unused, by a manager of a lab of the'
                ' user or by a superuser' USING ERRCODE = 'restrict_violation';
        END IF;
        EXECUTE format('SELECT %1$I.users_factorreset_by_superusers($1, $2, $3)', TG_TABLE_SCHEMA)
            INTO needed USING TG_TABLE_SCHEMA::text, NEW.lab_id, NEW.user_id;
        IF needed THEN
            RAISE EXCEPTION 'an enrolment code of a superuser or of a manager of another lab is'
                ' issued by a superuser' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.used_at IS NOT NULL OR NEW.used_at IS NULL
       OR (to_jsonb(NEW) - 'used_at') IS DISTINCT FROM (to_jsonb(OLD) - 'used_at') THEN
        RAISE EXCEPTION 'an enrolment code is used once and changes nothing else (code %)', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.used_at > OLD.expires_at THEN
        RAISE EXCEPTION 'an enrolment code is used before it expires (code %)', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""


def _from_0011() -> str:
    """The guard as users 0011 created it, as a replace: the reverse."""
    source: str = import_module(
        "cultures.users.migrations.0011_enrolment_code_audit_and_guard"
    ).FUNCTIONS
    create = "CREATE FUNCTION users_enrolmentcode_guard("
    start = source.index(create)
    end = source.index("$$;", start) + len("$$;")
    return source[start:end].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


class Migration(migrations.Migration):
    dependencies = [("users", "0015_factorreset_by_superusers")]

    operations = [migrations.RunSQL(GUARD, _from_0011())]
