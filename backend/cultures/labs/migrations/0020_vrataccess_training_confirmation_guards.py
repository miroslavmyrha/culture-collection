"""The guards of the VRAT access list and of the trainings with the confirmation of #518 (ADR 0009
addendum of 2026-12-27), against every writer: QuerySet.update(), raw SQL, psql.

- labs_vrataccess: an entry starts unconfirmed. It changes when it ends, as before, and an own
  entry (the checks of labs 0019 keep the confirmation to those) changes once more while it is
  open: confirmed, by an active manager of its lab. The rest is labs 0016's body with the hook of
  lineage 0026.
- labs_training: a record starts unconfirmed. It changes when it is withdrawn, as before, and an
  own record changes once more while it is not withdrawn: confirmed, by an active manager of its
  lab, while the person is an active member of it.

Rows written before keep their values: an own entry or record made before #518 waits for its
confirmation from now on, and the ADR addendum holds the query that lists them. Going back puts
the guards of labs 0016 back (the VRAT guard with the hook of lineage 0026).
"""

from importlib import import_module

from django.db import migrations

# The hook of lineage 0026, which the VRAT guard keeps right after its first BEGIN.
HOOK: str = import_module("cultures.lineage.migrations.0026_anonymisation_path").HOOK

_VRAT_GUARD = r"""
CREATE OR REPLACE FUNCTION labs_vrataccess_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    member boolean;
    own boolean;
    manager boolean;
    ends CONSTANT text[] := ARRAY['ended_at', 'ended_by_id', 'ended_by_name', 'end_reason',
                                  'updated_at'];
    confirms CONSTANT text[] := ARRAY['confirmed_at', 'confirmed_by_id', 'updated_at'];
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
        IF NEW.confirmed_at IS NOT NULL OR NEW.confirmed_by_id IS NOT NULL THEN
            RAISE EXCEPTION 'a VRAT access entry starts unconfirmed (entry %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.ended_at IS NULL
       AND (to_jsonb(NEW) - ends) IS NOT DISTINCT FROM (to_jsonb(OLD) - ends) THEN
        RETURN NEW;
    END IF;
    IF OLD.ended_at IS NOT NULL
       OR (to_jsonb(NEW) - confirms) IS DISTINCT FROM (to_jsonb(OLD) - confirms)
       OR OLD.confirmed_at IS NOT NULL OR NEW.confirmed_at IS NULL THEN
        RAISE EXCEPTION 'a VRAT access entry changes only once, when it ends, and an own entry'
            ' before that once more, when it is confirmed (entry %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    -- #518: the second manager, active, of the entry's lab. The checks of labs 0019 keep the
    -- confirmation to an own entry and to another person.
    EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.users_user u'
        ' JOIN %1$I.labs_membership m ON m.user_id = u.id'
        ' WHERE u.id = $1 AND u.is_active AND m.lab_id = $2 AND m.role = ''manager'')',
        TG_TABLE_SCHEMA)
        INTO manager USING NEW.confirmed_by_id, NEW.lab_id;
    IF NOT manager THEN
        RAISE EXCEPTION 'a VRAT access entry is confirmed by an active manager of its lab (entry %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""

VRAT_GUARD = _VRAT_GUARD.replace("\nBEGIN\n", "\nBEGIN" + HOOK + "\n", 1)


def _vrat_guard_before() -> str:
    """The VRAT guard as it is live before this migration: labs 0016's text with lineage 0026's
    hook after its first BEGIN, as 0026 put it there."""
    guard: str = import_module(
        "cultures.labs.migrations.0016_vrat_access_workplace_training_guards"
    ).VRAT_GUARD
    return guard.replace("\nBEGIN\n", "\nBEGIN" + HOOK + "\n", 1)


TRAINING_GUARD = r"""
CREATE OR REPLACE FUNCTION labs_training_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    member boolean;
    manager boolean;
    withdraws CONSTANT text[] := ARRAY['withdrawn_at', 'withdrawn_by_id', 'withdrawn_by_name',
                                       'withdraw_reason', 'updated_at'];
    confirms CONSTANT text[] := ARRAY['confirmed_at', 'confirmed_by_id', 'updated_at'];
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
        IF NEW.confirmed_at IS NOT NULL OR NEW.confirmed_by_id IS NOT NULL THEN
            RAISE EXCEPTION 'a training starts unconfirmed (training %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.withdrawn_at IS NULL
       AND (to_jsonb(NEW) - withdraws) IS NOT DISTINCT FROM (to_jsonb(OLD) - withdraws) THEN
        RETURN NEW;
    END IF;
    IF OLD.withdrawn_at IS NOT NULL
       OR (to_jsonb(NEW) - confirms) IS DISTINCT FROM (to_jsonb(OLD) - confirms)
       OR OLD.confirmed_at IS NOT NULL OR NEW.confirmed_at IS NULL THEN
        RAISE EXCEPTION 'a training changes only once, when withdrawn, and an own record before'
            ' that once more, when it is confirmed (training %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    -- #518: the second manager, active, of the record's lab, for an active member of it. The
    -- checks of labs 0019 keep the confirmation to an own record and to another person.
    EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.users_user u'
        ' JOIN %1$I.labs_membership m ON m.user_id = u.id'
        ' WHERE u.id = $1 AND u.is_active AND m.lab_id = $2 AND m.role = ''manager'')',
        TG_TABLE_SCHEMA)
        INTO manager USING NEW.confirmed_by_id, NEW.lab_id;
    EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.users_user u'
        ' JOIN %1$I.labs_membership m ON m.user_id = u.id'
        ' WHERE u.id = $1 AND u.is_active AND m.lab_id = $2)', TG_TABLE_SCHEMA)
        INTO member USING NEW.user_id, NEW.lab_id;
    IF NOT manager OR NOT member THEN
        RAISE EXCEPTION 'a training is confirmed by an active manager of its lab, for an active member of it (training %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""


def _training_guard_before() -> str:
    """The training guard as labs 0016 created it, as a replace."""
    source: str = import_module(
        "cultures.labs.migrations.0016_vrat_access_workplace_training_guards"
    ).TRAINING_GUARD
    create = "CREATE FUNCTION labs_training_guard("
    start = source.index(create)
    end = source.index("$$;", start) + len("$$;")
    return source[start:end].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


class Migration(migrations.Migration):
    dependencies = [
        ("labs", "0019_vrataccess_training_confirmation"),
        ("lineage", "0026_anonymisation_path"),
    ]

    operations = [
        migrations.RunSQL(VRAT_GUARD, _vrat_guard_before()),
        migrations.RunSQL(TRAINING_GUARD, _training_guard_before()),
    ]
