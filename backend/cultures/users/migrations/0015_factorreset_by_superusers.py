"""A factor reset of a superuser, or of a manager of another lab, is proposed and confirmed by
superusers, in the table as in the service (R-ACCESS-04, #508, ADR 0009 addendum of 2026-12-26).

users_factorreset_by_superusers says whether a reset in a lab needs superusers instead: its
person is a superuser, or a manager of a lab other than the reset's. users_factorreset_guard
refuses such a reset when it names a lab, at the proposal and at the confirmation; a withdrawal
stays as it was. A reset that names no lab is decided by superusers already
(users_factorreset_decider of 0009, unchanged: the enrolment codes of 0011 read it too). The rest
of the guard is as migration 0009 left it.

The guard reads only the row being written: a reset proposed before stays open and can be
withdrawn by a manager of its lab, and the ADR addendum holds the query that lists them.
"""

from importlib import import_module

from django.db import migrations

FUNCTIONS = r"""
-- Does a reset of `member` in `lab` need superusers (#508): a superuser, a manager elsewhere.
CREATE FUNCTION users_factorreset_by_superusers(schema text, lab bigint, member bigint)
    RETURNS boolean
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    needed boolean;
BEGIN
    IF lab IS NULL THEN
        RETURN false;
    END IF;
    EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.users_user u'
        ' WHERE u.id = $2 AND u.is_superuser)'
        ' OR EXISTS (SELECT FROM %1$I.labs_membership m'
        ' WHERE m.user_id = $2 AND m.role = ''manager'' AND m.lab_id <> $1)', schema)
        INTO needed USING lab, member;
    RETURN needed;
END;
$$;
REVOKE ALL ON FUNCTION users_factorreset_by_superusers(text, bigint, bigint) FROM PUBLIC;

-- From 0009, with a reset of a superuser or of a manager of another lab refused in a lab (#508).
CREATE OR REPLACE FUNCTION users_factorreset_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    steps CONSTANT text[] := ARRAY['confirmed_by_id', 'confirmed_at', 'confirm_reason',
                                   'withdrawn_by_id', 'withdrawn_at', 'withdraw_reason',
                                   'updated_at'];
    decider CONSTANT text := format('SELECT %1$I.users_factorreset_decider($1, $2, $3, $4)',
                                    TG_TABLE_SCHEMA);
    by_superusers CONSTANT text := format('SELECT %1$I.users_factorreset_by_superusers($1, $2, $3)',
                                          TG_TABLE_SCHEMA);
    allowed boolean;
    needed boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'factor resets are confirmed or withdrawn, never deleted (reset %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE decider INTO allowed
            USING TG_TABLE_SCHEMA::text, NEW.lab_id, NEW.proposed_by_id, NEW.user_id;
        IF NEW.confirmed_at IS NOT NULL OR NEW.withdrawn_at IS NOT NULL OR NOT allowed THEN
            RAISE EXCEPTION 'a factor reset is proposed open, by a manager of a lab of the user'
                ' or by a superuser (reset %)', NEW.public_id USING ERRCODE = 'restrict_violation';
        END IF;
        EXECUTE by_superusers INTO needed USING TG_TABLE_SCHEMA::text, NEW.lab_id, NEW.user_id;
        IF needed THEN
            RAISE EXCEPTION 'a factor reset of a superuser or of a manager of another lab is'
                ' proposed by a superuser (reset %)', NEW.public_id
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.confirmed_at IS NOT NULL OR OLD.withdrawn_at IS NOT NULL
       OR (to_jsonb(NEW) - steps) IS DISTINCT FROM (to_jsonb(OLD) - steps) THEN
        RAISE EXCEPTION 'a factor reset ends once, confirmed or withdrawn (reset %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.confirmed_by_id IS NOT NULL THEN
        EXECUTE decider INTO allowed
            USING TG_TABLE_SCHEMA::text, NEW.lab_id, NEW.confirmed_by_id, NEW.user_id;
    END IF;
    IF NEW.confirmed_by_id IS NOT NULL AND NOT allowed THEN
        RAISE EXCEPTION 'a factor reset is confirmed by a manager of its lab, or a superuser'
            ' when it names none (reset %)', OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.confirmed_by_id IS NOT NULL THEN
        EXECUTE by_superusers INTO needed USING TG_TABLE_SCHEMA::text, NEW.lab_id, NEW.user_id;
        IF needed THEN
            RAISE EXCEPTION 'a factor reset of a superuser or of a manager of another lab is'
                ' confirmed by a superuser (reset %)', OLD.public_id
                USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    IF NEW.withdrawn_by_id IS NOT NULL THEN
        EXECUTE decider INTO allowed
            USING TG_TABLE_SCHEMA::text, NEW.lab_id, NEW.withdrawn_by_id, NEW.user_id;
    END IF;
    IF NEW.withdrawn_by_id IS NOT NULL AND NOT allowed THEN
        RAISE EXCEPTION 'a factor reset is withdrawn by a manager of its lab, or a superuser'
            ' when it names none (reset %)', OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""


def _from_0009() -> str:
    """The guard as migration 0009 created it, as a replace, and the helper gone: the reverse."""
    source: str = import_module(
        "cultures.users.migrations.0009_second_factor_audit_and_guards"
    ).FUNCTIONS
    create = "CREATE FUNCTION users_factorreset_guard("
    start = source.index(create)
    end = source.index("$$;", start) + len("$$;")
    guard = source[start:end].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    return guard + "\nDROP FUNCTION users_factorreset_by_superusers(text, bigint, bigint);\n"


class Migration(migrations.Migration):
    dependencies = [("users", "0014_old_sessions_end")]

    operations = [migrations.RunSQL(FUNCTIONS, _from_0009())]
