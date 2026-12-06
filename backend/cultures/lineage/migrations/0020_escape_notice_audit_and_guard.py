"""Row audit and trigger of the escape notice (#184), against every writer: QuerySet.update(),
raw SQL, psql.

- lineage_vialescapenotice: never changed or deleted. On insert: its vial is of its lab, lost,
  and went lost at `lost_at`; a restriction of the vial's strain of the authority's kind was in
  force at that moment (cz_vrat for SÚJB, quarantine_pest for ÚKZÚZ: every such loss is an
  escape, Mirek's decision of 2026-12-06); the notice is not dated before the Czech day of the
  loss. The rule is written twice: here, and in lineage.selectors.escape_due, which the service
  and Home read; tests/test_escape_notices.py asserts both agree.

The runtime role has SELECT and INSERT (audit.roles).
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit

FUNCTIONS = r"""
CREATE FUNCTION lineage_vialescapenotice_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    vial_lab bigint;
    vial_status text;
    vial_changed timestamptz;
    vial_strain bigint;
    wanted text;
    listed boolean;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'an escape notice never changes (notice %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    EXECUTE format('SELECT v.lab_id, v.status, v.status_changed_at, b.strain_id'
        ' FROM %1$I.lineage_vial v JOIN %1$I.lineage_batch b ON b.id = v.batch_id'
        ' WHERE v.id = $1', TG_TABLE_SCHEMA)
        INTO vial_lab, vial_status, vial_changed, vial_strain USING NEW.vial_id;
    IF vial_lab IS DISTINCT FROM NEW.lab_id OR vial_status IS DISTINCT FROM 'lost'
       OR vial_changed IS DISTINCT FROM NEW.lost_at THEN
        RAISE EXCEPTION 'an escape notice is of a lost vial of its lab, for the loss it is in (notice %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    wanted := CASE NEW.authority WHEN 'sujb' THEN 'cz_vrat' WHEN 'ukzuz' THEN 'quarantine_pest' END;
    EXECUTE format('SELECT EXISTS (SELECT FROM %I.strains_strainrestriction r'
        ' WHERE r.strain_id = $1 AND r.kind = $3'
        ' AND r.created_at <= $2 AND (r.ended_at IS NULL OR r.ended_at > $2))', TG_TABLE_SCHEMA)
        INTO listed USING vial_strain, NEW.lost_at, wanted;
    IF wanted IS NULL OR NOT listed THEN
        RAISE EXCEPTION 'an escape is notified only for a strain of the authority''s kind when the vial was lost (notice %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.notified_on < (NEW.lost_at AT TIME ZONE 'Europe/Prague')::date THEN
        RAISE EXCEPTION 'an escape notice is not dated before the loss (notice %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION lineage_vialescapenotice_guard() FROM PUBLIC;

CREATE TRIGGER lineage_vialescapenotice_guard
    BEFORE INSERT OR UPDATE OR DELETE ON lineage_vialescapenotice
    FOR EACH ROW EXECUTE FUNCTION lineage_vialescapenotice_guard();
"""

REVERSE = """
DROP TRIGGER lineage_vialescapenotice_guard ON lineage_vialescapenotice;
DROP FUNCTION lineage_vialescapenotice_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("lineage", "0019_escape_notice"),
        ("audit", "0054_validate_reason_required_health_and_escape_notices"),
    ]

    operations = [
        attach_row_audit("lineage_vialescapenotice", label="lineage.vialescapenotice"),
        migrations.RunSQL(FUNCTIONS, REVERSE),
    ]
