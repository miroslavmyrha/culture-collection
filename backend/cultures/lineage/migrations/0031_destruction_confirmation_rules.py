"""The record's guard asks at a confirmation what the service asks then (#509, ADR 0010: Python is
the source). lineage.services.destructions.destruction_confirm runs the kinds' rules again on the
record as it was recorded, with the strain's restrictions as they are now, and refuses a record
they no longer hold (DestructionOutdated). The UPDATE branch of lineage_destructionrecord_guard
checked only the shape of the confirmation. Now a confirmation meets the same rules as an INSERT:

- the verification of a regulated strain, the witness of a VRAT with its access at the end of the
  Czech day on a list of the lab, and the in-lab inactivation of a VRAT or RAT before a firm.
- the witness on the list of the workplace each vial of the record counts in at the confirmation
  (lineage_vial_workplace), as _witness_had_access reads it.
- a quarantine pest's record names the permit the service declares for its method and day
  (lineage_declaring_permit, _declaring_authorisation): the first of the permits of the day, the
  latest started first, that declares the record's method.

A record that is not regulated any more is confirmed as before, and a permit it names stays. An
entry in error is not asked these rules. The rest is lineage 0030's body with the hook of 0026.

Only a confirmation is read, so the migration fails on no existing row: a waiting record the rules
no longer hold was already refused by the service. Going back restores the guard of lineage 0030
and drops the helper.
"""

from importlib import import_module

from django.db import migrations

HELPER = r"""
-- The permit a quarantine pest's record of `lab` on `day` by `method` names
-- (lineage.services.destructions._declaring_authorisation): of the lab's ÚKZÚZ permits in force
-- that day, else of the last one started by then, the first by valid_from and then the later
-- entered that declares the method. Null when none does.
CREATE FUNCTION lineage_declaring_permit(schema_name text, lab bigint, day date, method text)
    RETURNS bigint
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    permit_id bigint;
BEGIN
    EXECUTE format('WITH held AS (SELECT id, valid_from, destruction_method,'
        ' (expires_on IS NULL OR expires_on >= $2) AND (ended_on IS NULL OR ended_on > $2) AS in_force'
        ' FROM %I.biosafety_labauthorisation'
        ' WHERE lab_id = $1 AND kind = ''quarantine_pest'' AND valid_from <= $2),'
        ' candidates AS (SELECT * FROM held WHERE in_force'
        ' UNION ALL (SELECT * FROM held WHERE NOT EXISTS (SELECT FROM held WHERE in_force)'
        ' ORDER BY valid_from DESC, id DESC LIMIT 1))'
        ' SELECT id FROM candidates WHERE destruction_method = $3'
        ' ORDER BY valid_from DESC, id DESC LIMIT 1', schema_name)
        INTO permit_id USING lab, day, method;
    RETURN permit_id;
END;
$$;
"""

DROP_HELPER = "DROP FUNCTION lineage_declaring_permit(text, bigint, date, text);"

RECORD_GUARD = r"""
-- From lineage 0030 with the hook of 0026, and a confirmation meets the kinds' rules (#509).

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
    confirming boolean := false;
    place bigint;
    listed boolean;
    declared bigint;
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
        -- An entry in error asks nothing more. A confirmation asks the kinds' rules again, with
        -- the strain's restrictions as they are now (destruction_confirm, DestructionOutdated).
        IF (NEW.confirmed_by_id, NEW.confirmed_at, NEW.completed_at, NEW.confirmed_by_name)
           IS NOT DISTINCT FROM (OLD.confirmed_by_id, OLD.confirmed_at, OLD.completed_at, OLD.confirmed_by_name) THEN
            RETURN NEW;
        END IF;
        confirming := true;
    END IF;
    IF NOT confirming THEN
        EXECUTE format('SELECT lab_id FROM %I.strains_strain WHERE id = $1', TG_TABLE_SCHEMA)
            INTO strain_lab USING NEW.strain_id;
        IF strain_lab IS DISTINCT FROM NEW.lab_id OR NEW.status <> 'valid'
           OR NEW.confirmed_at IS NOT NULL THEN
            RAISE EXCEPTION 'a destruction record is made valid and unconfirmed, for a strain of its lab (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    EXECUTE format('SELECT coalesce(array_agg(DISTINCT kind), ''{}'') FROM %I.strains_strainrestriction'
        ' WHERE strain_id = $1 AND ended_at IS NULL', TG_TABLE_SCHEMA) INTO kinds USING NEW.strain_id;
    IF cardinality(kinds) = 0 THEN
        IF NOT confirming AND NEW.completed_at IS DISTINCT FROM NEW.recorded_at THEN
            RAISE EXCEPTION 'a strain that is not regulated is destroyed when its record is made (record %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        IF NOT confirming AND NEW.completed_at IS NOT NULL THEN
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
        -- its vials: the list of each vial's workplace is asked by lineage_destructionvial_guard,
        -- and again here at a confirmation.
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
        IF confirming THEN
            -- Each vial's workplace as it counts now (_witness_had_access at the confirmation);
            -- a vial that counts in no workplace asks only the floor above.
            FOR place IN EXECUTE format('SELECT DISTINCT %1$I.lineage_vial_workplace($1, d.vial_id)'
                ' FROM %1$I.lineage_destructionvial d WHERE d.record_id = $2', TG_TABLE_SCHEMA)
                USING TG_TABLE_SCHEMA, NEW.id LOOP
                IF place IS NOT NULL THEN
                    EXECUTE format('SELECT EXISTS (SELECT FROM %I.labs_vrataccess a'
                        ' WHERE a.lab_id = $1 AND a.user_id = $2 AND a.workplace_id = $3'
                        ' AND a.created_at <= $4 AND (a.ended_at IS NULL OR a.ended_at > $4))', TG_TABLE_SCHEMA)
                        INTO listed USING NEW.lab_id, NEW.witness_id, place,
                            ((NEW.destroyed_on + 1)::timestamp AT TIME ZONE 'Europe/Prague');
                    IF NOT listed THEN
                        RAISE EXCEPTION 'the witness of a VRAT destruction was on the VRAT access list of each vial''s workplace on that day (record %)',
                            NEW.public_id USING ERRCODE = 'check_violation';
                    END IF;
                END IF;
            END LOOP;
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
        IF confirming THEN
            -- The permit the service declares now (_declaring_authorisation), as destruction_confirm
            -- compares it with the record's.
            EXECUTE format('SELECT %I.lineage_declaring_permit($1, $2, $3, $4)', TG_TABLE_SCHEMA)
                INTO declared USING TG_TABLE_SCHEMA, NEW.lab_id, NEW.destroyed_on, NEW.method;
            IF declared IS DISTINCT FROM NEW.authorisation_id THEN
                RAISE EXCEPTION 'a quarantine pest''s record names the permit that declares its method on that day (record %)',
                    NEW.public_id USING ERRCODE = 'check_violation';
            END IF;
        END IF;
    ELSIF NOT confirming AND NEW.authorisation_id IS NOT NULL THEN
        RAISE EXCEPTION 'only a quarantine pest''s record names a permit (record %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""


def _record_guard_before() -> str:
    """The record guard as lineage 0030 made it."""
    guard: str = import_module(
        "cultures.lineage.migrations.0030_destruction_witness_workplace_and_permit"
    ).RECORD_GUARD
    return guard


class Migration(migrations.Migration):
    dependencies = [("lineage", "0030_destruction_witness_workplace_and_permit")]

    operations = [
        migrations.RunSQL(HELPER, DROP_HELPER),
        migrations.RunSQL(RECORD_GUARD, _record_guard_before()),
    ]
