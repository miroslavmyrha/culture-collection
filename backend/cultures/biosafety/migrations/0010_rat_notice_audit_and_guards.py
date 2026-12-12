"""Row audit and triggers of the RAT notices and the diagnostic designations (#181), against
every writer: QuerySet.update(), raw SQL, psql.

- biosafety_ratnotice: never deleted; its workplace is one of its lab's; once written only its
  end (ended_on with end_reason) may be set, once.
- biosafety_ratnoticeagent: never changed or deleted, another scope is another notice; the
  entry is a RAT, annex 2 of decree 474/2002 Sb. (restriction cz_rat). The service asks the
  same first (biosafety.services.rat_notice_create), so a person reads a sentence.
- biosafety_diagnosticdesignation: never deleted; its workplace is one of its lab's (decision of
  2026-12-02); once written only its end may be set, once.

The runtime role has SELECT and INSERT on the agents, SELECT, INSERT and UPDATE on the others
(audit.roles).
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit

FUNCTIONS = r"""
CREATE FUNCTION biosafety_ratnotice_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    workplace_lab bigint;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a RAT notice is never deleted (notice %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT lab_id FROM %I.labs_workplace WHERE id = $1', TG_TABLE_SCHEMA)
            INTO workplace_lab USING NEW.workplace_id;
        IF workplace_lab IS DISTINCT FROM NEW.lab_id THEN
            RAISE EXCEPTION 'a RAT notice names a workplace of its own lab (notice %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.ended_on IS NOT NULL
        OR NEW.id <> OLD.id OR NEW.public_id <> OLD.public_id OR NEW.lab_id <> OLD.lab_id
        OR NEW.workplace_id <> OLD.workplace_id OR NEW.notified_on <> OLD.notified_on
        OR NEW.reference <> OLD.reference OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'a RAT notice only gets its end, once (notice %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_ratnotice_guard() FROM PUBLIC;

CREATE TRIGGER biosafety_ratnotice_guard
    BEFORE INSERT OR UPDATE OR DELETE ON biosafety_ratnotice
    FOR EACH ROW EXECUTE FUNCTION biosafety_ratnotice_guard();

CREATE FUNCTION biosafety_ratnoticeagent_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    entry_kind text;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'an agent of a RAT notice never changes (agent %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    EXECUTE format('SELECT restriction_kind FROM %I.biosafety_regulatorylistentry WHERE id = $1',
        TG_TABLE_SCHEMA) INTO entry_kind USING NEW.list_entry_id;
    IF entry_kind IS DISTINCT FROM 'cz_rat' THEN
        RAISE EXCEPTION 'a RAT notice covers entries of annex 2 of decree 474/2002 (agent %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_ratnoticeagent_guard() FROM PUBLIC;

CREATE TRIGGER biosafety_ratnoticeagent_guard
    BEFORE INSERT OR UPDATE OR DELETE ON biosafety_ratnoticeagent
    FOR EACH ROW EXECUTE FUNCTION biosafety_ratnoticeagent_guard();

CREATE FUNCTION biosafety_diagnosticdesignation_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    workplace_lab bigint;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a diagnostic designation is never deleted (designation %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT lab_id FROM %I.labs_workplace WHERE id = $1', TG_TABLE_SCHEMA)
            INTO workplace_lab USING NEW.workplace_id;
        IF workplace_lab IS DISTINCT FROM NEW.lab_id THEN
            RAISE EXCEPTION 'a designation names a workplace of its own lab (designation %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.ended_on IS NOT NULL
        OR NEW.id <> OLD.id OR NEW.public_id <> OLD.public_id OR NEW.lab_id <> OLD.lab_id
        OR NEW.workplace_id <> OLD.workplace_id OR NEW.basis <> OLD.basis OR NEW.valid_from <> OLD.valid_from
        OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'a diagnostic designation only gets its end, once (designation %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_diagnosticdesignation_guard() FROM PUBLIC;

CREATE TRIGGER biosafety_diagnosticdesignation_guard
    BEFORE INSERT OR UPDATE OR DELETE ON biosafety_diagnosticdesignation
    FOR EACH ROW EXECUTE FUNCTION biosafety_diagnosticdesignation_guard();
"""

REVERSE = """
DROP TRIGGER biosafety_diagnosticdesignation_guard ON biosafety_diagnosticdesignation;
DROP FUNCTION biosafety_diagnosticdesignation_guard();
DROP TRIGGER biosafety_ratnoticeagent_guard ON biosafety_ratnoticeagent;
DROP FUNCTION biosafety_ratnoticeagent_guard();
DROP TRIGGER biosafety_ratnotice_guard ON biosafety_ratnotice;
DROP FUNCTION biosafety_ratnotice_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("biosafety", "0009_rat_notice"),
        ("labs", "0011_workplace_registerkeeper_audit_and_guards"),
        ("audit", "0050_validate_reason_required_rat_notice"),
    ]

    operations = [
        attach_row_audit("biosafety_ratnotice", label="biosafety.ratnotice"),
        attach_row_audit("biosafety_ratnoticeagent", label="biosafety.ratnoticeagent"),
        attach_row_audit(
            "biosafety_diagnosticdesignation", label="biosafety.diagnosticdesignation"
        ),
        migrations.RunSQL(FUNCTIONS, REVERSE),
    ]
