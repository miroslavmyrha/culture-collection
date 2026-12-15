"""The escape notice's trigger takes RAT for SÚJB (#397): act 281/2002 Sb., § 17c(1) c) asks a
RAT escape be notified to SÚJB as § 13 l) asks a VRAT one, so a notice to SÚJB needs a VRAT or
RAT restriction in force at the loss. The body is lineage 0020's with that one change; the rule
is still written twice, here and in lineage.selectors.escape_due (ESCAPE_NOTIFIED_KINDS), and
tests/test_escape_notices.py asserts both agree for every restriction kind.
"""

from django.db import migrations

BODY = r"""
CREATE OR REPLACE FUNCTION lineage_vialescapenotice_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    vial_lab bigint;
    vial_status text;
    vial_changed timestamptz;
    vial_strain bigint;
    wanted text[];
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
    wanted := CASE NEW.authority
        WHEN 'sujb' THEN ARRAY['cz_vrat', 'cz_rat']
        WHEN 'ukzuz' THEN ARRAY['quarantine_pest']
    END;
    EXECUTE format('SELECT EXISTS (SELECT FROM %I.strains_strainrestriction r'
        ' WHERE r.strain_id = $1 AND r.kind = ANY ($3)'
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
"""

# lineage 0020's body: SÚJB for a VRAT only.
PREVIOUS = r"""
CREATE OR REPLACE FUNCTION lineage_vialescapenotice_guard() RETURNS trigger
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
"""


class Migration(migrations.Migration):
    dependencies = [("lineage", "0028_quarantine_end_notice_audit_and_guard")]

    operations = [migrations.RunSQL(BODY, PREVIOUS)]
