"""The names on the SÚJB register lines and the destruction records (#351).

Mirek's decision of 2026-12-05: a retained regulated record keeps the first and last name of who
wrote, signed, recorded, witnessed or confirmed it, as they were, on the record itself; an erasure
clears the user's names, never the record's (GDPR Art. 6(1)(c), 17(3)(b); decree 474/2002 Sb.
§ 5(3) a) 5, § 5(4), § 6a). The GMO diary does the same since #183.

- The guards take the new columns: a register line is inserted without a signer's name and gets it
  only with its signature; a destruction record's confirmer and entered-in-error names change only
  with their own people. Everything else they refused stays refused.
- The row audit stores the names as personal columns, like the diary's.
- Existing rows get the names their users hold now, where the user has both; a row whose user has
  no name recorded or was erased keeps it empty (the print says the name was not recorded then).
  The guards are off for that one UPDATE, inside the migration's audit context.
"""

from typing import Any

from django.db import connection, migrations

from cultures.audit.context import migration_audit
from cultures.audit.events import Change, record_event
from cultures.audit.operations import attach_row_audit, detach_row_audit
from cultures.audit.registry import RECORD_NAMES_KEPT

GUARDS = r"""
CREATE OR REPLACE FUNCTION lineage_registerline_guard() RETURNS trigger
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
           OR NEW.signed_by_id IS NOT NULL OR NEW.signed_at IS NOT NULL
           OR NEW.signed_by_name <> '' THEN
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
       OR (to_jsonb(NEW) - 'signed_by_id' - 'signed_at' - 'signed_by_name' - 'updated_at'
              - 'received' - 'issued' - 'stock')
          IS DISTINCT FROM
          (to_jsonb(OLD) - 'signed_by_id' - 'signed_at' - 'signed_by_name' - 'updated_at'
              - 'received' - 'issued' - 'stock') THEN
        RAISE EXCEPTION 'a register line changes only once, when a keeper signs it (line %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION lineage_destructionrecord_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    strain_lab bigint;
    kinds text[];
    permit_lab bigint;
    permit_kind text;
    permit_method text;
    permit_from date;
    witness_access boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a destruction record is never deleted: enter it in error (record %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF OLD.status <> 'valid'
           OR (to_jsonb(NEW) - 'confirmed_by_id' - 'confirmed_at' - 'completed_at' - 'status'
                   - 'error_reason' - 'entered_in_error_by_id' - 'entered_in_error_at'
                   - 'confirmed_by_name' - 'entered_in_error_by_name'
                   - 'updated_at')
              IS DISTINCT FROM
              (to_jsonb(OLD) - 'confirmed_by_id' - 'confirmed_at' - 'completed_at' - 'status'
                   - 'error_reason' - 'entered_in_error_by_id' - 'entered_in_error_at'
                   - 'confirmed_by_name' - 'entered_in_error_by_name'
                   - 'updated_at') THEN
            RAISE EXCEPTION 'a destruction record changes once, when it is confirmed or entered in error (record %)',
                OLD.public_id USING ERRCODE = 'restrict_violation';
        END IF;
        IF (NEW.confirmed_by_id, NEW.confirmed_at, NEW.completed_at, NEW.confirmed_by_name)
           IS DISTINCT FROM (OLD.confirmed_by_id, OLD.confirmed_at, OLD.completed_at, OLD.confirmed_by_name)
           AND (OLD.completed_at IS NOT NULL OR NEW.confirmed_at IS NULL OR NEW.status <> 'valid') THEN
            RAISE EXCEPTION 'a destruction record is confirmed once, while it waits for it (record %)',
                OLD.public_id USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    EXECUTE format('SELECT lab_id FROM %I.strains_strain WHERE id = $1', TG_TABLE_SCHEMA)
        INTO strain_lab USING NEW.strain_id;
    IF strain_lab IS DISTINCT FROM NEW.lab_id OR NEW.status <> 'valid'
       OR NEW.confirmed_at IS NOT NULL THEN
        RAISE EXCEPTION 'a destruction record is made valid and unconfirmed, for a strain of its lab (record %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    EXECUTE format('SELECT coalesce(array_agg(DISTINCT kind), ''{}'') FROM %I.strains_strainrestriction'
        ' WHERE strain_id = $1 AND ended_at IS NULL', TG_TABLE_SCHEMA) INTO kinds USING NEW.strain_id;
    IF cardinality(kinds) = 0 THEN
        IF NEW.completed_at IS DISTINCT FROM NEW.recorded_at THEN
            RAISE EXCEPTION 'a strain that is not regulated is destroyed when its record is made (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        IF NEW.completed_at IS NOT NULL THEN
            RAISE EXCEPTION 'a regulated strain is destroyed only when a second person confirms its record (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.verification = '' THEN
            RAISE EXCEPTION 'a regulated strain''s record says how the inactivation was verified (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF 'cz_vrat' = ANY (kinds) THEN
        IF NEW.witness_id IS NULL THEN
            RAISE EXCEPTION 'a VRAT record names the witness of the destruction (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        -- The lab's VRAT access list (act 281/2002 Sb., § 14a(4)) as it was at the end of the
        -- Czech day of the destruction, the moment the service reads too
        -- (lineage.services.destructions._end_of_czech_day, labs.selectors.has_vrat_access).
        EXECUTE format('SELECT EXISTS (SELECT FROM %I.labs_vrataccess a'
            ' WHERE a.lab_id = $1 AND a.user_id = $2 AND a.created_at <= $3'
            ' AND (a.ended_at IS NULL OR a.ended_at > $3))', TG_TABLE_SCHEMA)
            INTO witness_access USING NEW.lab_id, NEW.witness_id,
                ((NEW.destroyed_on + 1)::timestamp AT TIME ZONE 'Europe/Prague');
        IF NOT witness_access THEN
            RAISE EXCEPTION 'the witness of a VRAT destruction was on the lab''s VRAT access list on that day (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF kinds && ARRAY['cz_vrat', 'cz_rat'] AND NEW.contractor <> '' AND NOT NEW.inactivated_in_lab THEN
        RAISE EXCEPTION 'a VRAT or RAT is inactivated in the lab before an outside firm takes it (record %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF 'quarantine_pest' = ANY (kinds) THEN
        EXECUTE format('SELECT lab_id, kind, destruction_method, valid_from'
            ' FROM %I.biosafety_labauthorisation WHERE id = $1', TG_TABLE_SCHEMA)
            INTO permit_lab, permit_kind, permit_method, permit_from USING NEW.authorisation_id;
        IF permit_lab IS DISTINCT FROM NEW.lab_id OR permit_kind IS DISTINCT FROM 'quarantine_pest'
           OR permit_method IS DISTINCT FROM NEW.method OR permit_from > NEW.destroyed_on THEN
            RAISE EXCEPTION 'a quarantine pest is destroyed by the method the lab''s permit declares (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.authorisation_id IS NOT NULL THEN
        RAISE EXCEPTION 'only a quarantine pest''s record names a permit (record %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""

GUARDS_BACK = r"""
CREATE OR REPLACE FUNCTION lineage_registerline_guard() RETURNS trigger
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

CREATE OR REPLACE FUNCTION lineage_destructionrecord_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    strain_lab bigint;
    kinds text[];
    permit_lab bigint;
    permit_kind text;
    permit_method text;
    permit_from date;
    witness_access boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a destruction record is never deleted: enter it in error (record %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF OLD.status <> 'valid'
           OR (to_jsonb(NEW) - 'confirmed_by_id' - 'confirmed_at' - 'completed_at' - 'status'
                   - 'error_reason' - 'entered_in_error_by_id' - 'entered_in_error_at'
                   - 'updated_at')
              IS DISTINCT FROM
              (to_jsonb(OLD) - 'confirmed_by_id' - 'confirmed_at' - 'completed_at' - 'status'
                   - 'error_reason' - 'entered_in_error_by_id' - 'entered_in_error_at'
                   - 'updated_at') THEN
            RAISE EXCEPTION 'a destruction record changes once, when it is confirmed or entered in error (record %)',
                OLD.public_id USING ERRCODE = 'restrict_violation';
        END IF;
        IF (NEW.confirmed_by_id, NEW.confirmed_at, NEW.completed_at)
           IS DISTINCT FROM (OLD.confirmed_by_id, OLD.confirmed_at, OLD.completed_at)
           AND (OLD.completed_at IS NOT NULL OR NEW.confirmed_at IS NULL OR NEW.status <> 'valid') THEN
            RAISE EXCEPTION 'a destruction record is confirmed once, while it waits for it (record %)',
                OLD.public_id USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    EXECUTE format('SELECT lab_id FROM %I.strains_strain WHERE id = $1', TG_TABLE_SCHEMA)
        INTO strain_lab USING NEW.strain_id;
    IF strain_lab IS DISTINCT FROM NEW.lab_id OR NEW.status <> 'valid'
       OR NEW.confirmed_at IS NOT NULL THEN
        RAISE EXCEPTION 'a destruction record is made valid and unconfirmed, for a strain of its lab (record %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    EXECUTE format('SELECT coalesce(array_agg(DISTINCT kind), ''{}'') FROM %I.strains_strainrestriction'
        ' WHERE strain_id = $1 AND ended_at IS NULL', TG_TABLE_SCHEMA) INTO kinds USING NEW.strain_id;
    IF cardinality(kinds) = 0 THEN
        IF NEW.completed_at IS DISTINCT FROM NEW.recorded_at THEN
            RAISE EXCEPTION 'a strain that is not regulated is destroyed when its record is made (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        IF NEW.completed_at IS NOT NULL THEN
            RAISE EXCEPTION 'a regulated strain is destroyed only when a second person confirms its record (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.verification = '' THEN
            RAISE EXCEPTION 'a regulated strain''s record says how the inactivation was verified (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF 'cz_vrat' = ANY (kinds) THEN
        IF NEW.witness_id IS NULL THEN
            RAISE EXCEPTION 'a VRAT record names the witness of the destruction (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        -- The lab's VRAT access list (act 281/2002 Sb., § 14a(4)) as it was at the end of the
        -- Czech day of the destruction, the moment the service reads too
        -- (lineage.services.destructions._end_of_czech_day, labs.selectors.has_vrat_access).
        EXECUTE format('SELECT EXISTS (SELECT FROM %I.labs_vrataccess a'
            ' WHERE a.lab_id = $1 AND a.user_id = $2 AND a.created_at <= $3'
            ' AND (a.ended_at IS NULL OR a.ended_at > $3))', TG_TABLE_SCHEMA)
            INTO witness_access USING NEW.lab_id, NEW.witness_id,
                ((NEW.destroyed_on + 1)::timestamp AT TIME ZONE 'Europe/Prague');
        IF NOT witness_access THEN
            RAISE EXCEPTION 'the witness of a VRAT destruction was on the lab''s VRAT access list on that day (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF kinds && ARRAY['cz_vrat', 'cz_rat'] AND NEW.contractor <> '' AND NOT NEW.inactivated_in_lab THEN
        RAISE EXCEPTION 'a VRAT or RAT is inactivated in the lab before an outside firm takes it (record %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF 'quarantine_pest' = ANY (kinds) THEN
        EXECUTE format('SELECT lab_id, kind, destruction_method, valid_from'
            ' FROM %I.biosafety_labauthorisation WHERE id = $1', TG_TABLE_SCHEMA)
            INTO permit_lab, permit_kind, permit_method, permit_from USING NEW.authorisation_id;
        IF permit_lab IS DISTINCT FROM NEW.lab_id OR permit_kind IS DISTINCT FROM 'quarantine_pest'
           OR permit_method IS DISTINCT FROM NEW.method OR permit_from > NEW.destroyed_on THEN
            RAISE EXCEPTION 'a quarantine pest is destroyed by the method the lab''s permit declares (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.authorisation_id IS NOT NULL THEN
        RAISE EXCEPTION 'only a quarantine pest''s record names a permit (record %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""

SUBJECT = {
    "lineage_registerline": "register_line",
    "lineage_destructionrecord": "destruction_record",
}

FILL = [
    "ALTER TABLE lineage_registerline DISABLE TRIGGER lineage_registerline_guard",
    "ALTER TABLE lineage_destructionrecord DISABLE TRIGGER lineage_destructionrecord_guard",
    "UPDATE lineage_registerline t SET written_by_name = trim(u.first_name) || ' ' || trim(u.last_name) FROM users_user u WHERE u.id = t.written_by_id AND trim(u.first_name) <> '' AND trim(u.last_name) <> '' RETURNING t.public_id, t.lab_id",
    "UPDATE lineage_registerline t SET signed_by_name = trim(u.first_name) || ' ' || trim(u.last_name) FROM users_user u WHERE u.id = t.signed_by_id AND trim(u.first_name) <> '' AND trim(u.last_name) <> '' RETURNING t.public_id, t.lab_id",
    "UPDATE lineage_destructionrecord t SET recorded_by_name = trim(u.first_name) || ' ' || trim(u.last_name) FROM users_user u WHERE u.id = t.recorded_by_id AND trim(u.first_name) <> '' AND trim(u.last_name) <> '' RETURNING t.public_id, t.lab_id",
    "UPDATE lineage_destructionrecord t SET witness_name = trim(u.first_name) || ' ' || trim(u.last_name) FROM users_user u WHERE u.id = t.witness_id AND trim(u.first_name) <> '' AND trim(u.last_name) <> '' RETURNING t.public_id, t.lab_id",
    "UPDATE lineage_destructionrecord t SET confirmed_by_name = trim(u.first_name) || ' ' || trim(u.last_name) FROM users_user u WHERE u.id = t.confirmed_by_id AND trim(u.first_name) <> '' AND trim(u.last_name) <> '' RETURNING t.public_id, t.lab_id",
    "UPDATE lineage_destructionrecord t SET entered_in_error_by_name = trim(u.first_name) || ' ' || trim(u.last_name) FROM users_user u WHERE u.id = t.entered_in_error_by_id AND trim(u.first_name) <> '' AND trim(u.last_name) <> '' RETURNING t.public_id, t.lab_id",
    # The deferred checks fire now: a table with pending trigger events takes no ALTER TABLE
    # (#365: without it the fill failed on any database whose rows it changed).
    "SET CONSTRAINTS ALL IMMEDIATE",
    "ALTER TABLE lineage_destructionrecord ENABLE TRIGGER lineage_destructionrecord_guard",
    "ALTER TABLE lineage_registerline ENABLE TRIGGER lineage_registerline_guard",
]


def fill(apps: Any, schema_editor: Any) -> None:
    """Each record the fill changes gets one event in the same transaction, so audit_reconcile
    reads its row changes as the migration's (#365)."""
    with (
        migration_audit(
            "lineage_0022_names_on_records", reason="Keep the names on the retained records (#351)."
        ),
        connection.cursor() as cursor,
    ):
        kept: dict[tuple[str, Any], Any] = {}
        for statement in FILL:
            cursor.execute(statement)
            if statement.startswith("UPDATE"):
                table = statement.split()[1]
                for public_id, lab_id in cursor.fetchall():
                    kept[(table, public_id)] = lab_id
        for (table, public_id), lab_id in sorted(kept.items(), key=lambda k: str(k[0])):
            record_event(
                RECORD_NAMES_KEPT,
                Change(SUBJECT[table], public_id, {"names": [None, "kept"]}, lab_id=lab_id),
            )


class Migration(migrations.Migration):
    dependencies = [
        ("lineage", "0021_names_on_records"),
        ("users", "0012_key_use_out_of_row_audit"),
    ]

    operations = [
        migrations.RunSQL(GUARDS, GUARDS_BACK),
        detach_row_audit(
            "lineage_registerline", label="lineage.registerline", personal=("counterparty",)
        ),
        attach_row_audit(
            "lineage_registerline",
            label="lineage.registerline",
            personal=("counterparty", "written_by_name", "signed_by_name"),
        ),
        detach_row_audit(
            "lineage_destructionrecord", label="lineage.destructionrecord", personal=("contractor",)
        ),
        attach_row_audit(
            "lineage_destructionrecord",
            label="lineage.destructionrecord",
            personal=(
                "contractor",
                "recorded_by_name",
                "witness_name",
                "confirmed_by_name",
                "entered_in_error_by_name",
            ),
        ),
        migrations.RunPython(fill, migrations.RunPython.noop, elidable=False),
    ]
