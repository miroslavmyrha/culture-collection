"""Row audit and guards of the GMO operating diary (#183), against every writer: QuerySet.update(),
raw SQL, psql. Decree 209/2004 Sb., § 8 odst. 6: "Jakékoli změny v původních údajích ... se
zapisují tak, aby byl čitelný původní záznam"; act 78/2004 Sb., § 19 b): the documentation is
kept at least 5 years after the contained use ends.

- lineage_gmodiary: never deleted. On insert: of its authorisation's lab, not described, not
  closed. Updates: once its description (from empty to a text, with who wrote it), and once its
  close (the day, the final report, the adviser's assessment, who closed it and the keep-until
  day). Nothing else ever changes.
- lineage_gmodiaryentry: never deleted. On insert: of its diary's lab, numbered next in its
  diary (one more than the last, 1 for the first), unsigned, the diary not closed, and a
  correction names an entry of its own diary. One update, once: a register keeper signs it
  (signed_by, signed_at, signed_by_name). Nothing else ever changes.

The runtime role has SELECT, INSERT and UPDATE on both (audit.roles).
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit

FUNCTIONS = r"""
CREATE FUNCTION lineage_gmodiary_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    authorisation_lab bigint;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a GMO diary is never deleted (diary %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT lab_id FROM %I.biosafety_gmoauthorisation WHERE id = $1',
            TG_TABLE_SCHEMA) INTO authorisation_lab USING NEW.authorisation_id;
        IF authorisation_lab IS DISTINCT FROM NEW.lab_id OR NEW.description <> ''
           OR NEW.closed_on IS NOT NULL THEN
            RAISE EXCEPTION 'a GMO diary is of its authorisation''s lab and starts undescribed and open (diary %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.closed_on IS NOT NULL THEN
        RAISE EXCEPTION 'a closed GMO diary never changes (diary %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (OLD.description <> '' AND (NEW.description IS DISTINCT FROM OLD.description
            OR NEW.described_by_id IS DISTINCT FROM OLD.described_by_id
            OR NEW.described_by_name IS DISTINCT FROM OLD.described_by_name))
       OR (to_jsonb(NEW) - 'description' - 'described_by_id' - 'described_by_name' - 'closed_on'
              - 'final_report' - 'assessment' - 'closed_by_id' - 'closed_by_name' - 'keep_until'
              - 'updated_at')
          IS DISTINCT FROM
          (to_jsonb(OLD) - 'description' - 'described_by_id' - 'described_by_name' - 'closed_on'
              - 'final_report' - 'assessment' - 'closed_by_id' - 'closed_by_name' - 'keep_until'
              - 'updated_at') THEN
        RAISE EXCEPTION 'a GMO diary changes only to set its description once and to close once (diary %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION lineage_gmodiaryentry_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    diary_lab bigint;
    diary_closed date;
    last_number integer;
    corrected_diary bigint;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a GMO diary entry is never deleted (entry %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT lab_id, closed_on FROM %I.lineage_gmodiary WHERE id = $1',
            TG_TABLE_SCHEMA) INTO diary_lab, diary_closed USING NEW.diary_id;
        IF diary_closed IS NOT NULL THEN
            RAISE EXCEPTION 'a closed GMO diary takes no new entry (entry %)', NEW.public_id
                USING ERRCODE = 'check_violation';
        END IF;
        EXECUTE format('SELECT max(number) FROM %I.lineage_gmodiaryentry WHERE diary_id = $1',
            TG_TABLE_SCHEMA) INTO last_number USING NEW.diary_id;
        IF diary_lab IS DISTINCT FROM NEW.lab_id
           OR NEW.number <> coalesce(last_number, 0) + 1
           OR NEW.signed_by_id IS NOT NULL OR NEW.signed_at IS NOT NULL THEN
            RAISE EXCEPTION 'a GMO diary entry is of its diary''s lab, numbered next in its diary and unsigned (entry %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.corrects_id IS NOT NULL THEN
            EXECUTE format('SELECT diary_id FROM %I.lineage_gmodiaryentry WHERE id = $1',
                TG_TABLE_SCHEMA) INTO corrected_diary USING NEW.corrects_id;
            IF corrected_diary IS DISTINCT FROM NEW.diary_id THEN
                RAISE EXCEPTION 'a correction names an entry of its own diary (entry %)',
                    NEW.public_id USING ERRCODE = 'check_violation';
            END IF;
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.signed_by_id IS NOT NULL OR NEW.signed_by_id IS NULL
       OR (to_jsonb(NEW) - 'signed_by_id' - 'signed_at' - 'signed_by_name' - 'updated_at')
          IS DISTINCT FROM
          (to_jsonb(OLD) - 'signed_by_id' - 'signed_at' - 'signed_by_name' - 'updated_at') THEN
        RAISE EXCEPTION 'a GMO diary entry changes only once, when a keeper signs it (entry %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION lineage_gmodiary_guard() FROM PUBLIC;
REVOKE ALL ON FUNCTION lineage_gmodiaryentry_guard() FROM PUBLIC;

CREATE TRIGGER lineage_gmodiary_guard
    BEFORE INSERT OR UPDATE OR DELETE ON lineage_gmodiary
    FOR EACH ROW EXECUTE FUNCTION lineage_gmodiary_guard();
CREATE TRIGGER lineage_gmodiaryentry_guard
    BEFORE INSERT OR UPDATE OR DELETE ON lineage_gmodiaryentry
    FOR EACH ROW EXECUTE FUNCTION lineage_gmodiaryentry_guard();
"""

REVERSE = """
DROP TRIGGER lineage_gmodiaryentry_guard ON lineage_gmodiaryentry;
DROP TRIGGER lineage_gmodiary_guard ON lineage_gmodiary;
DROP FUNCTION lineage_gmodiaryentry_guard();
DROP FUNCTION lineage_gmodiary_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("lineage", "0017_gmo_diary"),
        ("audit", "0052_validate_reason_required_gmo_authorisation"),
    ]

    operations = [
        attach_row_audit(
            "lineage_gmodiary",
            label="lineage.gmodiary",
            personal=("described_by_name", "closed_by_name"),
        ),
        attach_row_audit(
            "lineage_gmodiaryentry",
            label="lineage.gmodiaryentry",
            personal=("decided_by_name", "written_by_name", "signed_by_name"),
        ),
        migrations.RunSQL(FUNCTIONS, REVERSE),
    ]
