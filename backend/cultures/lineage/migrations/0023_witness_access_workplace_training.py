"""The witness of a VRAT destruction, at the database: on the access list of a workplace of the
lab and with a VRAT security training that counts on the day (#329, #330; act 281/2002 Sb.,
section 14a(4) to (6)). The guard of lineage 0022, with that one check changed; which workplace
(the vials') the service checks (lineage.services.destructions._witness_had_access).
"""

from django.db import migrations

GUARD = r"""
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
        -- The VRAT access list of a workplace of the lab (act 281/2002 Sb., § 14a(4), (5), #329)
        -- as it was at the end of the Czech day of the destruction, the moment the service reads
        -- too (lineage.services.destructions._end_of_czech_day, labs.selectors.has_vrat_access),
        -- and a VRAT security training of the lab that counts on that day (§ 14a(6), #330): taken
        -- on or before it, a year by the calendar, not withdrawn. Which workplace (the vials')
        -- the service checks; the guard holds the floor: some workplace and the training.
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
    ELSIF NEW.authorisation_id IS NOT NULL THEN
        RAISE EXCEPTION 'only a quarantine pest''s record names a permit (record %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""

GUARD_BACK = r"""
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


class Migration(migrations.Migration):
    dependencies = [
        ("lineage", "0022_names_on_records_fill_and_guards"),
        ("labs", "0016_vrat_access_workplace_training_guards"),
    ]

    operations = [migrations.RunSQL(GUARD, GUARD_BACK)]
