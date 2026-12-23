"""A VRAT, a RAT and a quarantine pest name the entry of their list, in the table as in the
service (R-KIND-10, #419).

A permit covers a VRAT and a quarantine pest by their entry (#170) and a notice to SÚJB covers a
RAT by its entry (#181), so the services write none of them without the entry whose code is the
reference. strains_restriction_list_entry asked that of a dual-use restriction only. Decided
2026-12-15 in ADR 0010: the table asks it of all four. The rest of the function is as migration
0016 left it.

The guard reads only a row being inserted. A restriction recorded before in the words of its
annex stays, and it can still end. ADR 0010 holds the query that lists them.
"""

from importlib import import_module

from django.db import migrations

FUNCTION = r"""
-- From 0016, with the entry asked of a VRAT, a RAT and a quarantine pest too (#419).
CREATE OR REPLACE FUNCTION strains_restriction_list_entry() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    entry_code text;
    entry_kind text;
    entry_list text;
    list_current boolean;
BEGIN
    IF NEW.list_entry_id IS NOT NULL THEN
        EXECUTE format('SELECT e.code, e.restriction_kind, l.code, l.is_current'
            ' FROM %1$I.biosafety_regulatorylistentry e'
            ' JOIN %1$I.biosafety_regulatorylist l ON l.id = e.list_id'
            ' WHERE e.id = $1', TG_TABLE_SCHEMA)
            INTO entry_code, entry_kind, entry_list, list_current USING NEW.list_entry_id;
        IF NOT list_current OR entry_kind IS DISTINCT FROM NEW.kind THEN
            RAISE EXCEPTION 'a restriction points at an entry of the current reading of its own list (restriction %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF NEW.kind = 'dual_use' THEN
        IF NEW.list_entry_id IS NULL OR entry_list <> 'eu-2021-821-annex-i'
           OR entry_code IS DISTINCT FROM NEW.reference THEN
            RAISE EXCEPTION 'a dual-use restriction names an entry Annex I of Regulation (EU) 2021/821 holds (restriction %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.kind IN ('cz_vrat', 'cz_rat', 'quarantine_pest')
          AND entry_code IS DISTINCT FROM NEW.reference THEN  -- no entry has no code: refused too
        RAISE EXCEPTION 'a VRAT, a RAT and a quarantine pest name the entry of their list (restriction %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    ELSIF NEW.kind = 'gmo' AND NEW.list_entry_id IS NOT NULL THEN
        RAISE EXCEPTION 'a GMO is on no official list and points at no entry (restriction %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""


def _from_0016() -> str:
    """The function as migration 0016 created it, as a replace: the reverse of this one."""
    source: str = import_module(
        "cultures.strains.migrations.0016_restriction_list_entry_guards"
    ).FUNCTIONS
    create = "CREATE FUNCTION strains_restriction_list_entry("
    start = source.index(create)
    end = source.index("$$;", start) + len("$$;")
    return source[start:end].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


class Migration(migrations.Migration):
    dependencies = [("strains", "0022_risk_group_1_to_3")]

    operations = [migrations.RunSQL(FUNCTION, _from_0016())]
