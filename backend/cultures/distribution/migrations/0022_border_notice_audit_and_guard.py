"""Row audit and trigger of the border notice (#172), against every writer: QuerySet.update(),
raw SQL, psql.

- distribution_bordernotice: never changed or deleted. On insert: its request or deposit is of
  its lab; a notice to SÚJB is not dated before the crossing day (a request's shipment day, a
  deposit's received_on); a notice to the ministry is recorded before its request's shipment
  (the notice is made at the latest 5 days before, act 78/2004 Sb., § 25(5)), and one of a GMO
  imported in a deposit while the deposit is not decided (its acceptance asks it, decision of
  2026-12-09). The lateness and
  the last day are the service's (distribution.services.border, policy.period_end); the check
  constraints hold that late agrees with the last day.

The runtime role has SELECT and INSERT (audit.roles).
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit

FUNCTIONS = r"""
CREATE FUNCTION distribution_bordernotice_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    target_lab bigint;
    crossed date;
    shipped boolean;
    undecided boolean;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a border notice never changes (notice %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.request_id IS NOT NULL THEN
        EXECUTE format('SELECT r.lab_id, (s.shipped_at AT TIME ZONE ''Europe/Prague'')::date,'
            ' s.id IS NOT NULL FROM %1$I.distribution_distributionrequest r'
            ' LEFT JOIN %1$I.distribution_shipment s ON s.request_id = r.id'
            ' WHERE r.id = $1', TG_TABLE_SCHEMA)
            INTO target_lab, crossed, shipped USING NEW.request_id;
    ELSE
        EXECUTE format('SELECT d.lab_id, d.received_on, true,'
            ' d.status IN (''received'', ''checking'') FROM %I.deposits_deposit d'
            ' WHERE d.id = $1', TG_TABLE_SCHEMA)
            INTO target_lab, crossed, shipped, undecided USING NEW.deposit_id;
    END IF;
    IF target_lab IS DISTINCT FROM NEW.lab_id THEN
        RAISE EXCEPTION 'a border notice is of a request or deposit of its lab (notice %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.kind = 'ministry_gmo' AND shipped THEN
        RAISE EXCEPTION 'the notice to the ministry is made before the GMO leaves (notice %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.kind = 'ministry_gmo_import' AND NOT undecided THEN
        RAISE EXCEPTION 'the notice of a GMO import is recorded before the deposit is decided'
            ' (notice %)', NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.kind IN ('sujb_export', 'sujb_import')
        AND (NOT shipped OR NEW.notified_on < crossed) THEN
        RAISE EXCEPTION 'a notice to SÚJB follows the crossing (notice %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION distribution_bordernotice_guard() FROM PUBLIC;

CREATE TRIGGER distribution_bordernotice_guard
    BEFORE INSERT OR UPDATE OR DELETE ON distribution_bordernotice
    FOR EACH ROW EXECUTE FUNCTION distribution_bordernotice_guard();
"""

REVERSE = """
DROP TRIGGER distribution_bordernotice_guard ON distribution_bordernotice;
DROP FUNCTION distribution_bordernotice_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("distribution", "0021_border_notices")]

    operations = [
        attach_row_audit(
            "distribution_bordernotice",
            label="distribution.bordernotice",
            personal=("recorded_by_name",),
        ),
        migrations.RunSQL(FUNCTIONS, REVERSE),
    ]
