"""Row audit and triggers of the GMO authorisations (#182), against every writer:
QuerySet.update(), raw SQL, psql.

- biosafety_labgmo: the lab's list of GMOs; never renamed or deleted.
- biosafety_gmoauthorisation: never deleted; its workplace is one of its lab's; once written
  only its end (ended_on with end_reason) may be set, once. The ministry's consent comes with
  the notification (decision of 2026-12-03).
- biosafety_gmoorganism: never changed or deleted; its GMO is of the authorisation's lab; its
  category is at most its authorisation's
  (act 78/2004 Sb., § 15(2)); one that joins later by a risk assessment (§ 16a(4)) joins a
  notification, is of category 1 and joins on or after the filing day; one the authorisation
  itself names joins on its filing day.
- biosafety_gmopermitrenewal: never deleted; renews a permit, asked on or after the day it took
  effect; once written only its decision may be set, once.

The runtime role has SELECT and INSERT on the lab's GMOs and an authorisation's GMOs, SELECT,
INSERT and UPDATE on the others
(audit.roles).
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit

FUNCTIONS = r"""
CREATE FUNCTION biosafety_gmoauthorisation_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    workplace_lab bigint;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a GMO authorisation is never deleted (authorisation %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT lab_id FROM %I.labs_workplace WHERE id = $1', TG_TABLE_SCHEMA)
            INTO workplace_lab USING NEW.workplace_id;
        IF workplace_lab IS DISTINCT FROM NEW.lab_id THEN
            RAISE EXCEPTION 'a GMO authorisation names a workplace of its own lab (authorisation %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.ended_on IS NOT NULL
        OR NEW.id <> OLD.id OR NEW.public_id <> OLD.public_id OR NEW.lab_id <> OLD.lab_id
        OR NEW.workplace_id <> OLD.workplace_id OR NEW.kind <> OLD.kind
        OR NEW.category <> OLD.category OR NEW.reference <> OLD.reference
        OR NEW.filed_on <> OLD.filed_on OR NEW.consent_on IS DISTINCT FROM OLD.consent_on
        OR NEW.effective_on IS DISTINCT FROM OLD.effective_on
        OR NEW.expires_on IS DISTINCT FROM OLD.expires_on OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'a GMO authorisation only gets its end, once (authorisation %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_gmoauthorisation_guard() FROM PUBLIC;

CREATE TRIGGER biosafety_gmoauthorisation_guard
    BEFORE INSERT OR UPDATE OR DELETE ON biosafety_gmoauthorisation
    FOR EACH ROW EXECUTE FUNCTION biosafety_gmoauthorisation_guard();

CREATE FUNCTION biosafety_labgmo_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a GMO of the lab''s list is never renamed or deleted (GMO %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_labgmo_guard() FROM PUBLIC;

CREATE TRIGGER biosafety_labgmo_guard
    BEFORE INSERT OR UPDATE OR DELETE ON biosafety_labgmo
    FOR EACH ROW EXECUTE FUNCTION biosafety_labgmo_guard();

CREATE FUNCTION biosafety_gmoorganism_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    auth record;
    gmo_lab bigint;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a GMO of an authorisation never changes (GMO %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    EXECUTE format('SELECT lab_id, kind, category, filed_on FROM %I.biosafety_gmoauthorisation'
        ' WHERE id = $1', TG_TABLE_SCHEMA) INTO auth USING NEW.authorisation_id;
    EXECUTE format('SELECT lab_id FROM %I.biosafety_labgmo WHERE id = $1', TG_TABLE_SCHEMA)
        INTO gmo_lab USING NEW.gmo_id;
    IF gmo_lab IS DISTINCT FROM auth.lab_id THEN
        RAISE EXCEPTION 'a GMO of an authorisation is of its own lab''s list (GMO %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.category > auth.category THEN
        RAISE EXCEPTION 'a GMO is at most of its authorisation''s category (GMO %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.risk_assessment = '' AND NEW.added_on <> auth.filed_on THEN
        RAISE EXCEPTION 'a GMO the authorisation names joins on its filing day (GMO %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.risk_assessment <> '' AND (auth.kind <> 'notification' OR NEW.category <> 1
        OR NEW.added_on < auth.filed_on) THEN
        RAISE EXCEPTION 'a risk assessment adds a GMO of category 1 to a notification (GMO %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_gmoorganism_guard() FROM PUBLIC;

CREATE TRIGGER biosafety_gmoorganism_guard
    BEFORE INSERT OR UPDATE OR DELETE ON biosafety_gmoorganism
    FOR EACH ROW EXECUTE FUNCTION biosafety_gmoorganism_guard();

CREATE FUNCTION biosafety_gmopermitrenewal_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    auth record;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a GMO permit renewal is never deleted (renewal %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT kind, effective_on FROM %I.biosafety_gmoauthorisation'
            ' WHERE id = $1', TG_TABLE_SCHEMA) INTO auth USING NEW.authorisation_id;
        IF auth.kind <> 'permit' OR NEW.requested_on < auth.effective_on THEN
            RAISE EXCEPTION 'a renewal is asked of a permit in effect (renewal %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.decided_on IS NOT NULL
        OR NEW.id <> OLD.id OR NEW.public_id <> OLD.public_id
        OR NEW.authorisation_id <> OLD.authorisation_id OR NEW.requested_on <> OLD.requested_on
        OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'a GMO permit renewal only gets its decision, once (renewal %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_gmopermitrenewal_guard() FROM PUBLIC;

CREATE TRIGGER biosafety_gmopermitrenewal_guard
    BEFORE INSERT OR UPDATE OR DELETE ON biosafety_gmopermitrenewal
    FOR EACH ROW EXECUTE FUNCTION biosafety_gmopermitrenewal_guard();
"""

REVERSE = """
DROP TRIGGER biosafety_gmopermitrenewal_guard ON biosafety_gmopermitrenewal;
DROP FUNCTION biosafety_gmopermitrenewal_guard();
DROP TRIGGER biosafety_gmoorganism_guard ON biosafety_gmoorganism;
DROP FUNCTION biosafety_gmoorganism_guard();
DROP TRIGGER biosafety_gmoauthorisation_guard ON biosafety_gmoauthorisation;
DROP FUNCTION biosafety_gmoauthorisation_guard();
DROP TRIGGER biosafety_labgmo_guard ON biosafety_labgmo;
DROP FUNCTION biosafety_labgmo_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("biosafety", "0011_gmo_authorisation"),
        ("audit", "0052_validate_reason_required_gmo_authorisation"),
    ]

    operations = [
        attach_row_audit("biosafety_labgmo", label="biosafety.labgmo"),
        attach_row_audit("biosafety_gmoauthorisation", label="biosafety.gmoauthorisation"),
        attach_row_audit("biosafety_gmoorganism", label="biosafety.gmoorganism"),
        attach_row_audit("biosafety_gmopermitrenewal", label="biosafety.gmopermitrenewal"),
        migrations.RunSQL(FUNCTIONS, REVERSE),
    ]
