"""A storage unit's workplace (#171) is of the unit's lab, and set once: the register lines
already written name it. Against every writer (QuerySet.update(), raw SQL, psql)."""

from django.db import migrations

FUNCTIONS = r"""
CREATE FUNCTION storage_unit_workplace_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    workplace_lab bigint;
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.workplace_id IS NOT NULL
       AND NEW.workplace_id IS DISTINCT FROM OLD.workplace_id THEN
        RAISE EXCEPTION 'a storage unit''s workplace is set once (unit %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.workplace_id IS NOT NULL THEN
        EXECUTE format('SELECT lab_id FROM %I.labs_workplace WHERE id = $1', TG_TABLE_SCHEMA)
            INTO workplace_lab USING NEW.workplace_id;
        IF workplace_lab IS DISTINCT FROM NEW.lab_id THEN
            RAISE EXCEPTION 'a storage unit''s workplace is of its lab (unit %)', NEW.public_id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION storage_unit_workplace_guard() FROM PUBLIC;

CREATE TRIGGER storage_unit_workplace_guard
    BEFORE INSERT OR UPDATE OF workplace_id ON storage_storageunit
    FOR EACH ROW EXECUTE FUNCTION storage_unit_workplace_guard();
"""

REVERSE = """
DROP TRIGGER storage_unit_workplace_guard ON storage_storageunit;
DROP FUNCTION storage_unit_workplace_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("storage", "0004_unit_workplace"),
        ("labs", "0011_workplace_registerkeeper_audit_and_guards"),
    ]

    operations = [migrations.RunSQL(FUNCTIONS, REVERSE)]
