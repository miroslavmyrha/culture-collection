"""The table asks of a new receipt what deposits.services.deposit_receive asks (#455, ADR 0010;
R-PERMIT-08): act 281/2002 Sb., § 13 a), the holder handles the agents only within the permit.

- A receipt that names the country it was sent from records what the depositor states. A row of
  the former catalogue names none (#70, #172), and nobody asked its depositor.
- A stated entry is of the current reading of its own list, as a restriction's is
  (strains 0023).
- A permit of the lab, valid on the Czech day of the write, covers it
  (biosafety.policy.require_agents). deposits_permit_covers is policy.covering in SQL, and is
  not revoked from PUBLIC: the guard calls it as the role that writes the row.

The guard reads only a row being inserted. Deposits received before stay as they are; the
addendum of 2026-12-31 to ADR 0009 holds the query that lists them. The release before this one
records no statement, so while it runs on this schema its receipts are refused.
"""

from django.db import migrations

FUNCTIONS = r"""
-- Whether a permit of `lab` valid on `day` names `entry`: the same list and code, in whatever
-- reading of the list each was recorded.
CREATE FUNCTION deposits_permit_covers(schema_name text, lab bigint, entry bigint, day date)
    RETURNS boolean
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    covered boolean;
BEGIN
    EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.biosafety_permitagent a'
        ' JOIN %1$I.biosafety_labauthorisation p ON p.id = a.authorisation_id'
        ' JOIN %1$I.biosafety_regulatorylistentry n ON n.id = a.list_entry_id'
        ' JOIN %1$I.biosafety_regulatorylist nl ON nl.id = n.list_id'
        ' JOIN %1$I.biosafety_regulatorylistentry e ON e.id = $2'
        ' JOIN %1$I.biosafety_regulatorylist el ON el.id = e.list_id'
        ' WHERE p.lab_id = $1 AND p.kind = e.restriction_kind'
        ' AND nl.code = el.code AND n.code = e.code'
        ' AND p.valid_from <= $3 AND (p.expires_on IS NULL OR p.expires_on >= $3)'
        ' AND (p.ended_on IS NULL OR p.ended_on > $3))', schema_name)
        INTO covered USING lab, entry, day;
    RETURN covered;
END;
$$;

CREATE FUNCTION deposits_deposit_statement() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    wanted text;
    entry bigint;
    own boolean;
    covered boolean;
BEGIN
    IF NOT NEW.restrictions_stated AND NEW.sent_from <> '' THEN
        RAISE EXCEPTION 'a receipt records whether the depositor states a VRAT or a quarantine pest (deposit %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    FOR wanted, entry IN
        VALUES ('cz_vrat', NEW.stated_vrat_id), ('quarantine_pest', NEW.stated_quarantine_pest_id)
    LOOP
        CONTINUE WHEN entry IS NULL;
        EXECUTE format('SELECT l.is_current AND e.restriction_kind = $2'
            ' FROM %1$I.biosafety_regulatorylistentry e'
            ' JOIN %1$I.biosafety_regulatorylist l ON l.id = e.list_id'
            ' WHERE e.id = $1', TG_TABLE_SCHEMA)
            INTO own USING entry, wanted;
        IF own IS NOT TRUE THEN
            RAISE EXCEPTION 'a depositor states an entry of the current reading of its own list (deposit %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        EXECUTE format('SELECT %I.deposits_permit_covers($1, $2, $3, $4)', TG_TABLE_SCHEMA)
            INTO covered USING TG_TABLE_SCHEMA::text, NEW.lab_id, entry,
                (now() AT TIME ZONE 'Europe/Prague')::date;
        IF covered IS NOT TRUE THEN
            RAISE EXCEPTION 'no valid permit of the lab covers what the depositor states (deposit %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    END LOOP;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION deposits_deposit_statement() FROM PUBLIC;

CREATE TRIGGER deposits_deposit_statement BEFORE INSERT ON deposits_deposit
    FOR EACH ROW EXECUTE FUNCTION deposits_deposit_statement();
"""

REVERSE = """
DROP TRIGGER deposits_deposit_statement ON deposits_deposit;
DROP FUNCTION deposits_deposit_statement();
DROP FUNCTION deposits_permit_covers(text, bigint, bigint, date);
"""


class Migration(migrations.Migration):
    dependencies = [("deposits", "0007_deposit_statement")]

    operations = [migrations.RunSQL(FUNCTIONS, REVERSE)]
