"""Row audit and trigger of the public health notices (#184), against every writer:
QuerySet.update(), raw SQL, psql.

biosafety_healthnotice: never deleted; its workplace is one of its lab's; once written only its
end (ended_on with end_reason) may be set, once. The runtime role has SELECT, INSERT and UPDATE
(audit.roles).
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit

FUNCTIONS = r"""
CREATE FUNCTION biosafety_healthnotice_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    workplace_lab bigint;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a public health notice is never deleted (notice %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT lab_id FROM %I.labs_workplace WHERE id = $1', TG_TABLE_SCHEMA)
            INTO workplace_lab USING NEW.workplace_id;
        IF workplace_lab IS DISTINCT FROM NEW.lab_id THEN
            RAISE EXCEPTION 'a public health notice names a workplace of its own lab (notice %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.ended_on IS NOT NULL
        OR NEW.id <> OLD.id OR NEW.public_id <> OLD.public_id OR NEW.lab_id <> OLD.lab_id
        OR NEW.workplace_id <> OLD.workplace_id OR NEW.notified_on <> OLD.notified_on
        OR NEW.reference <> OLD.reference OR NEW.authority <> OLD.authority
        OR NEW.highest_group <> OLD.highest_group OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'a public health notice only gets its end, once (notice %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_healthnotice_guard() FROM PUBLIC;

CREATE TRIGGER biosafety_healthnotice_guard
    BEFORE INSERT OR UPDATE OR DELETE ON biosafety_healthnotice
    FOR EACH ROW EXECUTE FUNCTION biosafety_healthnotice_guard();
"""

REVERSE = """
DROP TRIGGER biosafety_healthnotice_guard ON biosafety_healthnotice;
DROP FUNCTION biosafety_healthnotice_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("biosafety", "0013_health_notice"),
        ("audit", "0054_validate_reason_required_health_and_escape_notices"),
    ]

    operations = [
        attach_row_audit("biosafety_healthnotice", label="biosafety.healthnotice"),
        migrations.RunSQL(FUNCTIONS, REVERSE),
    ]
