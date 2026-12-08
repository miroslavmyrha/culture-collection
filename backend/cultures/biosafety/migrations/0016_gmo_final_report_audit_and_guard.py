"""Row audit and trigger of the GMO final reports (#354), against every writer:
QuerySet.update(), raw SQL, psql.

biosafety_gmofinalreport: never changed or deleted; on insert its lab is its authorisation's.
The runtime role has SELECT and INSERT (audit.roles).
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit

FUNCTIONS = r"""
CREATE FUNCTION biosafety_gmofinalreport_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    authorisation_lab bigint;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a GMO final report is never changed or deleted (report %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    EXECUTE format('SELECT lab_id FROM %I.biosafety_gmoauthorisation WHERE id = $1',
                   TG_TABLE_SCHEMA)
        INTO authorisation_lab USING NEW.authorisation_id;
    IF authorisation_lab IS DISTINCT FROM NEW.lab_id THEN
        RAISE EXCEPTION 'a GMO final report belongs to its authorisation''s lab (report %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_gmofinalreport_guard() FROM PUBLIC;

CREATE TRIGGER biosafety_gmofinalreport_guard
    BEFORE INSERT OR UPDATE OR DELETE ON biosafety_gmofinalreport
    FOR EACH ROW EXECUTE FUNCTION biosafety_gmofinalreport_guard();
"""

REVERSE = """
DROP TRIGGER biosafety_gmofinalreport_guard ON biosafety_gmofinalreport;
DROP FUNCTION biosafety_gmofinalreport_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("biosafety", "0015_gmo_final_report")]

    operations = [
        attach_row_audit(
            "biosafety_gmofinalreport",
            label="biosafety.gmofinalreport",
            personal=("recorded_by_name",),
        ),
        migrations.RunSQL(FUNCTIONS, REVERSE),
    ]
