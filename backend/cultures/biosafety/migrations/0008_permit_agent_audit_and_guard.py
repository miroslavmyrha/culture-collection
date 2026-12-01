"""Row audit and trigger of a permit's agents (#170), against every writer: QuerySet.update(),
raw SQL, psql.

- biosafety_permitagent: never changed or deleted, a permit with another scope is a new permit.
  On insert the entry gives the restriction the permit is of: a VRAT permit covers entries of
  annex 1 of decree 474/2002 Sb. (restriction cz_vrat), a quarantine pest's permit entries of
  Annex II of Regulation (EU) 2019/2072 (quarantine_pest). The service asks the same first
  (biosafety.services._agent), so a person reads a sentence and not this error.

The runtime role has SELECT and INSERT (audit.roles).
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit

FUNCTIONS = r"""
CREATE FUNCTION biosafety_permitagent_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    permit_kind text;
    entry_kind text;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a permit''s agent never changes (agent %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    EXECUTE format('SELECT kind FROM %I.biosafety_labauthorisation WHERE id = $1',
        TG_TABLE_SCHEMA) INTO permit_kind USING NEW.authorisation_id;
    EXECUTE format('SELECT restriction_kind FROM %I.biosafety_regulatorylistentry WHERE id = $1',
        TG_TABLE_SCHEMA) INTO entry_kind USING NEW.list_entry_id;
    IF entry_kind IS DISTINCT FROM permit_kind THEN
        RAISE EXCEPTION 'a permit covers entries of the list of its kind (agent %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_permitagent_guard() FROM PUBLIC;

CREATE TRIGGER biosafety_permitagent_guard
    BEFORE INSERT OR UPDATE OR DELETE ON biosafety_permitagent
    FOR EACH ROW EXECUTE FUNCTION biosafety_permitagent_guard();
"""

REVERSE = """
DROP TRIGGER biosafety_permitagent_guard ON biosafety_permitagent;
DROP FUNCTION biosafety_permitagent_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("biosafety", "0007_permit_agent"),
        ("audit", "0048_validate_reason_required_catalogue"),
    ]

    operations = [
        attach_row_audit("biosafety_permitagent", label="biosafety.permitagent"),
        migrations.RunSQL(FUNCTIONS, REVERSE),
    ]
