"""Row audit and guards of the VRAT and RAT register (#171), against every writer:
QuerySet.update(), raw SQL, psql. Decree 474/2002 Sb., § 5 odst. 2: the book is kept so that "a)
údaje v ní evidované nemohly být odstraněny nebo změněny, s výjimkou oprav podle odstavce 4" and
"c) jednotlivé záznamy v evidenční knize byly průběžně číslovány".

- lineage_registersheet: never deleted. Starts open; its workplace is of its lab, and its agent
  an entry of the list of its book (annex 1 of decree 474/2002 Sb. for VRAT, annex 2 for RAT).
  One update, once: it closes (closed_at), when the permit's unit for the agent changed. A
  closed sheet takes no new line.
- lineage_registerline: never deleted. On insert: of its sheet's lab, numbered next on its sheet
  (one more than the last, 1 for the first), unsigned, and a correction names a line of its own
  sheet. One update, once: a register keeper signs it (signed_by, signed_at) and with it may
  give the received, issued and stock still empty (a unit the app does not measure). Nothing else
  ever changes.

The runtime role has SELECT, INSERT and UPDATE on sheets and lines (audit.roles).
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit

FUNCTIONS = r"""
CREATE FUNCTION lineage_registersheet_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    workplace_lab bigint;
    entry_kind text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a register sheet is never deleted (sheet %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF OLD.closed_at IS NOT NULL OR NEW.closed_at IS NULL
           OR (to_jsonb(NEW) - 'closed_at' - 'updated_at')
              IS DISTINCT FROM (to_jsonb(OLD) - 'closed_at' - 'updated_at') THEN
            RAISE EXCEPTION 'a register sheet changes only once, when it closes (sheet %)',
                OLD.public_id USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.closed_at IS NOT NULL THEN
        RAISE EXCEPTION 'a register sheet starts open (sheet %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    EXECUTE format('SELECT lab_id FROM %I.labs_workplace WHERE id = $1', TG_TABLE_SCHEMA)
        INTO workplace_lab USING NEW.workplace_id;
    IF workplace_lab IS DISTINCT FROM NEW.lab_id THEN
        RAISE EXCEPTION 'a register sheet''s workplace is of its lab (sheet %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.list_entry_id IS NOT NULL THEN
        EXECUTE format('SELECT restriction_kind FROM %I.biosafety_regulatorylistentry'
            ' WHERE id = $1', TG_TABLE_SCHEMA) INTO entry_kind USING NEW.list_entry_id;
        IF entry_kind IS DISTINCT FROM NEW.book THEN
            RAISE EXCEPTION 'a register sheet''s agent is of its book''s list (sheet %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION lineage_registerline_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    sheet_lab bigint;
    sheet_closed timestamptz;
    last_number integer;
    corrected_sheet bigint;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a register line is never deleted (line %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT lab_id, closed_at FROM %I.lineage_registersheet WHERE id = $1',
            TG_TABLE_SCHEMA) INTO sheet_lab, sheet_closed USING NEW.sheet_id;
        IF sheet_closed IS NOT NULL THEN
            RAISE EXCEPTION 'a closed register sheet takes no new line (line %)', NEW.public_id
                USING ERRCODE = 'check_violation';
        END IF;
        EXECUTE format('SELECT max(number) FROM %I.lineage_registerline WHERE sheet_id = $1',
            TG_TABLE_SCHEMA) INTO last_number USING NEW.sheet_id;
        IF sheet_lab IS DISTINCT FROM NEW.lab_id
           OR NEW.number <> coalesce(last_number, 0) + 1
           OR NEW.signed_by_id IS NOT NULL OR NEW.signed_at IS NOT NULL THEN
            RAISE EXCEPTION 'a register line is of its sheet''s lab, numbered next on its sheet and unsigned (line %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.corrects_id IS NOT NULL THEN
            EXECUTE format('SELECT sheet_id FROM %I.lineage_registerline WHERE id = $1',
                TG_TABLE_SCHEMA) INTO corrected_sheet USING NEW.corrects_id;
            IF corrected_sheet IS DISTINCT FROM NEW.sheet_id THEN
                RAISE EXCEPTION 'a correction names a line of its own sheet (line %)',
                    NEW.public_id USING ERRCODE = 'check_violation';
            END IF;
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.signed_by_id IS NOT NULL OR NEW.signed_by_id IS NULL
       OR (OLD.received IS NOT NULL AND NEW.received IS DISTINCT FROM OLD.received)
       OR (OLD.issued IS NOT NULL AND NEW.issued IS DISTINCT FROM OLD.issued)
       OR (OLD.stock IS NOT NULL AND NEW.stock IS DISTINCT FROM OLD.stock)
       OR (to_jsonb(NEW) - 'signed_by_id' - 'signed_at' - 'updated_at'
              - 'received' - 'issued' - 'stock')
          IS DISTINCT FROM
          (to_jsonb(OLD) - 'signed_by_id' - 'signed_at' - 'updated_at'
              - 'received' - 'issued' - 'stock') THEN
        RAISE EXCEPTION 'a register line changes only once, when a keeper signs it (line %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION lineage_registersheet_guard() FROM PUBLIC;
REVOKE ALL ON FUNCTION lineage_registerline_guard() FROM PUBLIC;

CREATE TRIGGER lineage_registersheet_guard
    BEFORE INSERT OR UPDATE OR DELETE ON lineage_registersheet
    FOR EACH ROW EXECUTE FUNCTION lineage_registersheet_guard();
CREATE TRIGGER lineage_registerline_guard
    BEFORE INSERT OR UPDATE OR DELETE ON lineage_registerline
    FOR EACH ROW EXECUTE FUNCTION lineage_registerline_guard();
"""

REVERSE = """
DROP TRIGGER lineage_registerline_guard ON lineage_registerline;
DROP TRIGGER lineage_registersheet_guard ON lineage_registersheet;
DROP FUNCTION lineage_registerline_guard();
DROP FUNCTION lineage_registersheet_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("lineage", "0015_register"),
        ("storage", "0005_unit_workplace_guard"),
        ("audit", "0048_validate_reason_required_catalogue"),
    ]

    operations = [
        attach_row_audit("lineage_registersheet", label="lineage.registersheet"),
        attach_row_audit(
            "lineage_registerline", label="lineage.registerline", personal=("counterparty",)
        ),
        migrations.RunSQL(FUNCTIONS, REVERSE),
    ]
