"""The destruction guards ask what the service asks of a VRAT's witness and of a quarantine
pest's permit (#420, ADR 0010, decision of 2026-12-15: the database refuses what Python refuses).

- lineage_destructionvial_guard: a vial of a VRAT strain joins a record only when its witness
  was on the VRAT access list of the workplace the vial counts in, at the end of the Czech day
  of the destruction (lineage.services.destructions._witness_had_access, #329). The record is
  written before its vials, so its own guard could only ask some workplace of the lab, and
  still does, with the training.
- lineage_destructionrecord_guard: a quarantine pest's record names the permit of the day, one
  in force on the day of the destruction or, when none was, the last one started before it
  (_permits_of_the_day; Regulation (EU) 2019/829, Art. 5 (d)). Before, any earlier permit of the
  lab with the record's method passed. The rest is lineage 0023's body with the hook of 0026.
- Two helpers, not revoked from PUBLIC: a guard calls them as the role that writes the row.
  lineage_vial_workplace is lineage.services.register._resolve in SQL; lineage_permit_of_the_day
  is _permits_of_the_day. The queries of ADR 0010 call them to list older rows.

The guards read only the rows being inserted: records written before this migration stay, and
ADR 0010 gives the queries that list those the new rule would refuse. A permit recorded before
#160 without a method still refuses every destruction, as before. Going back restores the
bodies of lineage 0014 and of 0023 with the hook of 0026, and drops the helpers.
"""

from importlib import import_module

from django.db import migrations

HELPERS = r"""
-- The workplace a vial counts in (lineage.services.register._resolve): the nearest unit up the
-- tree of its last box that names one; else the lab's only workplace; else none.
CREATE FUNCTION lineage_vial_workplace(schema_name text, vial bigint) RETURNS bigint
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    place bigint;
BEGIN
    EXECUTE format('SELECT u.workplace_id FROM %1$I.lineage_vialplacement p'
        ' JOIN %1$I.storage_storageunit b ON b.id = p.box_id'
        ' CROSS JOIN LATERAL unnest(array_append(b.path, b.id)) WITH ORDINALITY AS up(unit_id, depth)'
        ' JOIN %1$I.storage_storageunit u ON u.id = up.unit_id'
        ' WHERE p.id = (SELECT q.id FROM %1$I.lineage_vialplacement q WHERE q.vial_id = $1'
        ' ORDER BY q.placed_at DESC, q.id DESC LIMIT 1) AND u.workplace_id IS NOT NULL'
        ' ORDER BY up.depth DESC LIMIT 1', schema_name)
        INTO place USING vial;
    IF place IS NULL THEN
        EXECUTE format('SELECT CASE WHEN count(*) = 1 THEN min(w.id) END'
            ' FROM %1$I.labs_workplace w JOIN %1$I.lineage_vial v ON v.lab_id = w.lab_id'
            ' WHERE v.id = $1', schema_name)
            INTO place USING vial;
    END IF;
    RETURN place;
END;
$$;

-- Whether `permit` is a permit of the day for a quarantine pest's record of `lab` on `day`
-- (lineage.services.destructions._permits_of_the_day): the lab's ÚKZÚZ permits in force that
-- day, else the last one started by then (valid_from, then the later entered).
CREATE FUNCTION lineage_permit_of_the_day(schema_name text, permit bigint, lab bigint, day date)
    RETURNS boolean
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    named boolean;
BEGIN
    EXECUTE format('WITH held AS (SELECT id, valid_from,'
        ' (expires_on IS NULL OR expires_on >= $3) AND (ended_on IS NULL OR ended_on > $3) AS in_force'
        ' FROM %I.biosafety_labauthorisation'
        ' WHERE lab_id = $2 AND kind = ''quarantine_pest'' AND valid_from <= $3)'
        ' SELECT CASE WHEN EXISTS (SELECT FROM held WHERE in_force)'
        ' THEN EXISTS (SELECT FROM held WHERE in_force AND id = $1)'
        ' ELSE $1 = (SELECT id FROM held ORDER BY valid_from DESC, id DESC LIMIT 1) END', schema_name)
        INTO named USING permit, lab, day;
    RETURN coalesce(named, false);
END;
$$;
"""

DROP_HELPERS = """
DROP FUNCTION lineage_permit_of_the_day(text, bigint, bigint, date);
DROP FUNCTION lineage_vial_workplace(text, bigint);
"""

RECORD_GUARD = r"""
-- From lineage 0023 with the hook of 0026, and the permit of the day (#420).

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
    of_the_day boolean;
BEGIN
    -- #356: the anonymisation of a record whose keeping period is over (lineage 0026).
    IF TG_OP = 'UPDATE' THEN
        DECLARE
            anonymised boolean;
        BEGIN
            EXECUTE format('SELECT %I.lineage_anonymisation_only($1, $2, $3, $4)', TG_TABLE_SCHEMA)
                INTO anonymised USING TG_TABLE_SCHEMA, TG_TABLE_NAME, to_jsonb(OLD), to_jsonb(NEW);
            IF anonymised THEN
                RETURN NEW;
            END IF;
        END;
    END IF;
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
        -- The VRAT access list of a workplace of the lab (act 281/2002 Sb., § 14a(4), (5), #329)
        -- as it was at the end of the Czech day of the destruction, the moment the service reads
        -- too (lineage.services.destructions._end_of_czech_day, labs.selectors.has_vrat_access),
        -- and a VRAT security training of the lab that counts on that day (§ 14a(6), #330): taken
        -- on or before it, a year by the calendar, not withdrawn. The record is written before
        -- its vials: the list of each vial's workplace is asked by lineage_destructionvial_guard.
        EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.labs_vrataccess a'
            ' WHERE a.lab_id = $1 AND a.user_id = $2 AND a.workplace_id IS NOT NULL'
            ' AND a.created_at <= $3 AND (a.ended_at IS NULL OR a.ended_at > $3))'
            ' AND EXISTS (SELECT FROM %1$I.labs_training t'
            ' WHERE t.lab_id = $1 AND t.user_id = $2 AND t.kind = ''vrat_security'''
            ' AND t.withdrawn_at IS NULL AND t.trained_on <= $4'
            ' AND (t.trained_on + interval ''1 year'')::date >= $4)', TG_TABLE_SCHEMA)
            INTO witness_access USING NEW.lab_id, NEW.witness_id,
                ((NEW.destroyed_on + 1)::timestamp AT TIME ZONE 'Europe/Prague'), NEW.destroyed_on;
        IF NOT witness_access THEN
            RAISE EXCEPTION 'the witness of a VRAT destruction was on a VRAT access list of the lab, with a training, on that day (record %)',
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
        -- The permit of the day (lineage.services.destructions._permits_of_the_day, #420).
        EXECUTE format('SELECT %I.lineage_permit_of_the_day($1, $2, $3, $4)', TG_TABLE_SCHEMA)
            INTO of_the_day USING TG_TABLE_SCHEMA, NEW.authorisation_id, NEW.lab_id, NEW.destroyed_on;
        IF NOT of_the_day THEN
            RAISE EXCEPTION 'a quarantine pest is destroyed under the permit in force that day, else the last one started before it (record %)',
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

VIAL_GUARD = r"""
-- From lineage 0014, with the witness on the list of the vial's workplace (#420).
CREATE OR REPLACE FUNCTION lineage_destructionvial_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    record_lab bigint;
    record_strain bigint;
    record_status text;
    record_xmin bigint;
    vial_lab bigint;
    vial_strain bigint;
    vial_status text;
    elsewhere boolean;
    current_xid bigint := pg_current_xact_id()::text::bigint;
    candidate bigint;
    record_witness bigint;
    record_day date;
    vrat boolean;
    place bigint;
    listed boolean;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'the vials of a destruction record never change (vial %)', OLD.vial_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    EXECUTE format('SELECT lab_id, strain_id, status, xmin::text::bigint'
        ' FROM %I.lineage_destructionrecord WHERE id = $1', TG_TABLE_SCHEMA)
        INTO record_lab, record_strain, record_status, record_xmin USING NEW.record_id;
    EXECUTE format('SELECT v.lab_id, b.strain_id, v.status FROM %1$I.lineage_vial v'
        ' JOIN %1$I.lineage_batch b ON b.id = v.batch_id WHERE v.id = $1', TG_TABLE_SCHEMA)
        INTO vial_lab, vial_strain, vial_status USING NEW.vial_id;
    -- xmin is a 32-bit xid: give it the epoch of the current one (distribution 0010).
    candidate := (current_xid >> 32 << 32) + record_xmin;
    IF candidate > current_xid + (1::bigint << 31) THEN
        candidate := candidate - (1::bigint << 32);
    END IF;
    IF record_lab IS DISTINCT FROM NEW.lab_id OR vial_lab IS DISTINCT FROM NEW.lab_id
       OR vial_strain IS DISTINCT FROM record_strain OR vial_status IS DISTINCT FROM 'to_destroy'
       OR record_status IS DISTINCT FROM 'valid'
       OR candidate < 0 OR pg_xact_status(candidate::text::xid8) IS DISTINCT FROM 'in progress' THEN
        RAISE EXCEPTION 'a destruction record takes vials to destroy of its strain and lab, when it is made (vial %)',
            NEW.vial_id USING ERRCODE = 'check_violation';
    END IF;
    EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.lineage_destructionvial d'
        ' JOIN %1$I.lineage_destructionrecord r ON r.id = d.record_id'
        ' WHERE d.vial_id = $1 AND r.status = ''valid'' AND r.id <> $2)', TG_TABLE_SCHEMA)
        INTO elsewhere USING NEW.vial_id, NEW.record_id;
    IF elsewhere THEN
        RAISE EXCEPTION 'a vial is in one valid destruction record (vial %)', NEW.vial_id
            USING ERRCODE = 'check_violation';
    END IF;
    -- A VRAT's witness was on the VRAT access list of the workplace the vial counts in, at the
    -- end of the Czech day of the destruction (lineage.services.destructions._witness_had_access,
    -- #329, #420). A vial that counts in no workplace asks only the record's floor: some
    -- workplace of the lab and the training (lineage_destructionrecord_guard).
    EXECUTE format('SELECT r.witness_id, r.destroyed_on, EXISTS (SELECT FROM %1$I.strains_strainrestriction s'
        ' WHERE s.strain_id = r.strain_id AND s.ended_at IS NULL AND s.kind = ''cz_vrat'')'
        ' FROM %1$I.lineage_destructionrecord r WHERE r.id = $1', TG_TABLE_SCHEMA)
        INTO record_witness, record_day, vrat USING NEW.record_id;
    IF vrat THEN
        EXECUTE format('SELECT %I.lineage_vial_workplace($1, $2)', TG_TABLE_SCHEMA)
            INTO place USING TG_TABLE_SCHEMA, NEW.vial_id;
        IF place IS NOT NULL THEN
            EXECUTE format('SELECT EXISTS (SELECT FROM %I.labs_vrataccess a'
                ' WHERE a.lab_id = $1 AND a.user_id = $2 AND a.workplace_id = $3'
                ' AND a.created_at <= $4 AND (a.ended_at IS NULL OR a.ended_at > $4))', TG_TABLE_SCHEMA)
                INTO listed USING NEW.lab_id, record_witness, place,
                    ((record_day + 1)::timestamp AT TIME ZONE 'Europe/Prague');
            IF NOT listed THEN
                RAISE EXCEPTION 'the witness of a VRAT destruction was on the VRAT access list of the vial''s workplace on that day (vial %)',
                    NEW.vial_id USING ERRCODE = 'check_violation';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
"""


def _record_guard_before() -> str:
    """The record guard as it is live before this migration: 0023's text with 0026's hook after
    its first BEGIN, as 0026 put it there."""
    guard: str = import_module("cultures.lineage.migrations.0023_witness_access_workplace_training").GUARD
    hook: str = import_module("cultures.lineage.migrations.0026_anonymisation_path").HOOK
    return guard.replace("\nBEGIN\n", "\nBEGIN" + hook + "\n", 1)


def _vial_guard_before() -> str:
    """The vial guard as lineage 0014 made it, as a replace."""
    source: str = import_module("cultures.lineage.migrations.0014_destruction_audit_and_guards").FUNCTIONS
    start = source.index("CREATE FUNCTION lineage_destructionvial_guard(")
    end = source.index("$$;", source.index("$$", start) + 2) + len("$$;")
    return source[start:end].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


class Migration(migrations.Migration):
    dependencies = [("lineage", "0029_rat_escape_guard")]

    operations = [
        migrations.RunSQL(HELPERS, DROP_HELPERS),
        migrations.RunSQL(RECORD_GUARD, _record_guard_before()),
        migrations.RunSQL(VIAL_GUARD, _vial_guard_before()),
    ]
