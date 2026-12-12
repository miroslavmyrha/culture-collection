"""Row audit and trigger of the notice of the end of the quarantine activity (#162), against
every writer: QuerySet.update(), raw SQL, psql.

lineage_quarantineendnotice: never changed or deleted. On insert: its permit is a quarantine
pest permit of its lab, and its strain (the last material's) is of its lab. The runtime role has
SELECT and INSERT (audit.roles). The recorder's name is personal in the row audit (#351).

lineage_quarantineendwatch: its one row is the Czech day this migration runs, the day the
reminders start (Mirek's decision of 2026-12-09: ends and destructions before it raise nothing).
Written here before its row audit is attached; the runtime role only reads it.
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit

FUNCTIONS = r"""
CREATE FUNCTION lineage_quarantineendnotice_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    permit_lab bigint;
    permit_kind text;
    strain_lab bigint;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a notice of the end of the quarantine activity never changes (notice %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    EXECUTE format('SELECT lab_id, kind FROM %I.biosafety_labauthorisation WHERE id = $1',
        TG_TABLE_SCHEMA) INTO permit_lab, permit_kind USING NEW.authorisation_id;
    IF permit_lab IS DISTINCT FROM NEW.lab_id OR permit_kind IS DISTINCT FROM 'quarantine_pest' THEN
        RAISE EXCEPTION 'a notice of the end of the quarantine activity names a quarantine pest permit of its lab (notice %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.strain_id IS NOT NULL THEN
        EXECUTE format('SELECT lab_id FROM %I.strains_strain WHERE id = $1', TG_TABLE_SCHEMA)
            INTO strain_lab USING NEW.strain_id;
        IF strain_lab IS DISTINCT FROM NEW.lab_id THEN
            RAISE EXCEPTION 'a notice of the end of the quarantine activity names a strain of its lab (notice %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION lineage_quarantineendnotice_guard() FROM PUBLIC;

CREATE TRIGGER lineage_quarantineendnotice_guard
    BEFORE INSERT OR UPDATE OR DELETE ON lineage_quarantineendnotice
    FOR EACH ROW EXECUTE FUNCTION lineage_quarantineendnotice_guard();
"""

REVERSE = """
DROP TRIGGER lineage_quarantineendnotice_guard ON lineage_quarantineendnotice;
DROP FUNCTION lineage_quarantineendnotice_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("lineage", "0027_quarantine_end_notice"),
        ("audit", "0060_validate_reason_required_quarantine_end"),
    ]

    operations = [
        migrations.RunSQL(
            "INSERT INTO lineage_quarantineendwatch (id, since)"
            " VALUES (1, (now() AT TIME ZONE 'Europe/Prague')::date)",
            "DELETE FROM lineage_quarantineendwatch",
        ),
        attach_row_audit("lineage_quarantineendwatch", label="lineage.quarantineendwatch"),
        attach_row_audit(
            "lineage_quarantineendnotice",
            label="lineage.quarantineendnotice",
            personal=("recorded_by_name",),
        ),
        migrations.RunSQL(FUNCTIONS, REVERSE),
    ]
