"""A quarantine pest's permit states its last day of validity (#394), against every writer:
QuerySet.update(), raw SQL, psql.

ÚKZÚZ grants it for a limited period (Regulation (EU) 2016/2031, Art. 8(3); Delegated
Regulation (EU) 2019/829, Art. 5). The service refuses one without it first
(biosafety.services.QUARANTINE_EXPIRY_REQUIRED), so a person reads a sentence and not this error.

The trigger holds new rows: an insert without the day, and an update that clears it or turns a
permit into a quarantine one without it. A permit recorded before #394 without the day is not
touched and still takes its end (authorisation_end updates ended_on only); the system check
biosafety.W001 lists it (biosafety.checks) at every migrate and `manage.py check --database
default`, so a CHECK constraint, which would refuse the migration on such a row, is not used.
"""

from django.db import migrations

FUNCTIONS = r"""
CREATE FUNCTION biosafety_labauthorisation_quarantine_expiry() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.kind = 'quarantine_pest' AND NEW.expires_on IS NULL AND (
        TG_OP = 'INSERT' OR OLD.expires_on IS NOT NULL OR OLD.kind IS DISTINCT FROM NEW.kind
    ) THEN
        RAISE EXCEPTION 'a quarantine pest permit states its last day of validity (permit %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_labauthorisation_quarantine_expiry() FROM PUBLIC;

CREATE TRIGGER biosafety_labauthorisation_quarantine_expiry
    BEFORE INSERT OR UPDATE OF kind, expires_on ON biosafety_labauthorisation
    FOR EACH ROW EXECUTE FUNCTION biosafety_labauthorisation_quarantine_expiry();
"""

REVERSE = """
DROP TRIGGER biosafety_labauthorisation_quarantine_expiry ON biosafety_labauthorisation;
DROP FUNCTION biosafety_labauthorisation_quarantine_expiry();
"""


class Migration(migrations.Migration):
    dependencies = [("biosafety", "0016_gmo_final_report_audit_and_guard")]

    operations = [migrations.RunSQL(FUNCTIONS, REVERSE)]
