"""Row audit and guards of workplaces and register keepers (#171), against every writer:
QuerySet.update(), raw SQL, psql.

- labs_workplace: never changed or deleted. A register line names its workplace for ten years
  after its book closes (decree 474/2002 Sb., § 6a); another name or place is a new workplace.
- labs_registerkeeper: never deleted. Starts open, for an active member of its lab. Changes once,
  when it ends (ended_at, ended_by, end_reason; updated_at may change), like labs_vrataccess.

The runtime role has SELECT and INSERT on workplaces, and UPDATE on keepers (audit.roles).
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit

FUNCTIONS = r"""
CREATE FUNCTION labs_workplace_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    RAISE EXCEPTION 'a workplace never changes (workplace %)', OLD.public_id
        USING ERRCODE = 'restrict_violation';
END;
$$;

CREATE FUNCTION labs_registerkeeper_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    member boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'register keepers are ended, never deleted (keeper %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.users_user u'
            ' JOIN %1$I.labs_membership m ON m.user_id = u.id'
            ' WHERE u.id = $1 AND u.is_active AND m.lab_id = $2)', TG_TABLE_SCHEMA)
            INTO member USING NEW.user_id, NEW.lab_id;
        IF NEW.ended_at IS NOT NULL OR NOT member THEN
            RAISE EXCEPTION 'a register keeper starts open, an active member of its lab (keeper %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.ended_at IS NOT NULL
       OR (to_jsonb(NEW) - 'ended_at' - 'ended_by_id' - 'end_reason' - 'updated_at')
          IS DISTINCT FROM
          (to_jsonb(OLD) - 'ended_at' - 'ended_by_id' - 'end_reason' - 'updated_at') THEN
        RAISE EXCEPTION 'a register keeper changes only once, when it ends (keeper %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION labs_workplace_guard() FROM PUBLIC;
REVOKE ALL ON FUNCTION labs_registerkeeper_guard() FROM PUBLIC;

CREATE TRIGGER labs_workplace_guard BEFORE UPDATE OR DELETE ON labs_workplace
    FOR EACH ROW EXECUTE FUNCTION labs_workplace_guard();
CREATE TRIGGER labs_registerkeeper_guard BEFORE INSERT OR UPDATE OR DELETE ON labs_registerkeeper
    FOR EACH ROW EXECUTE FUNCTION labs_registerkeeper_guard();
"""

REVERSE = """
DROP TRIGGER labs_registerkeeper_guard ON labs_registerkeeper;
DROP TRIGGER labs_workplace_guard ON labs_workplace;
DROP FUNCTION labs_registerkeeper_guard();
DROP FUNCTION labs_workplace_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("labs", "0010_workplace_registerkeeper"),
        ("audit", "0048_validate_reason_required_catalogue"),
    ]

    operations = [
        attach_row_audit("labs_workplace", label="labs.workplace"),
        attach_row_audit("labs_registerkeeper", label="labs.registerkeeper"),
        migrations.RunSQL(FUNCTIONS, REVERSE),
    ]
