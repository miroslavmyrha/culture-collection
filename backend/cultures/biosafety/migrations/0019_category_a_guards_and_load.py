"""The ADR table of Category A as an official list (#401): its guards, then its reading.

- biosafety_regulatorylistentry_guard is replaced from its only body (0005) with one change:
  an entry of the ADR table gives no restriction, like an entry of annex 7, and states no risk
  group. Everything else stays as 0005 wrote it.
- biosafety_categoryaentry: never updated, never deleted, and only for an entry of the ADR
  table.

Then the reading this version ships is loaded, with no audit event, as migration 0006 loaded
the other four (its own row is the record). Going back removes that list with its entries, since
the check on the list codes before 0018 refuses its row.
"""

from typing import Any

from django.db import migrations

from cultures.biosafety import lists

CATEGORY_A_LIST = "adr-2025-2-2-62-1-4-1"

ENTRY_GUARD = r"""
CREATE OR REPLACE FUNCTION biosafety_regulatorylistentry_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    list_code text;
    list_current boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'an entry of an official list is never deleted (entry %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'an entry of an official list is never edited (entry %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    EXECUTE format('SELECT code, is_current FROM %I.biosafety_regulatorylist WHERE id = $1',
        TG_TABLE_SCHEMA) INTO list_code, list_current USING NEW.list_id;
    IF NOT list_current THEN
        RAISE EXCEPTION 'an entry is added to the current reading of its list (entry %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.risk_group IS NOT NULL AND list_code <> 'cz-361-2007-annex-7' THEN
        RAISE EXCEPTION 'only annex 7 of government order 361/2007 Sb. states a risk group (entry %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.restriction_kind <> '' AND NOT (
           list_code = 'cz-474-2002' AND NEW.restriction_kind IN ('cz_vrat', 'cz_rat')
        OR list_code = 'eu-2021-821-annex-i' AND NEW.restriction_kind = 'dual_use'
        OR list_code = 'eu-2019-2072-annex-ii' AND NEW.restriction_kind = 'quarantine_pest')
       OR NEW.restriction_kind = ''
          AND list_code NOT IN ('cz-361-2007-annex-7', 'adr-2025-2-2-62-1-4-1') THEN
        RAISE EXCEPTION 'an entry gives the restriction its own list gives (entry %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""

ENTRY_GUARD_REVERSE = (
    ENTRY_GUARD.replace(
        "list_code NOT IN ('cz-361-2007-annex-7', 'adr-2025-2-2-62-1-4-1')",
        "list_code <> 'cz-361-2007-annex-7'",
    )
)

CATEGORY_A_GUARD = r"""
CREATE FUNCTION biosafety_categoryaentry_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    list_code text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'what the ADR table says of an entry is never deleted (%)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'what the ADR table says of an entry is never edited (%)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    EXECUTE format('SELECT l.code FROM %I.biosafety_regulatorylistentry e'
        ' JOIN %I.biosafety_regulatorylist l ON l.id = e.list_id WHERE e.id = $1',
        TG_TABLE_SCHEMA, TG_TABLE_SCHEMA) INTO list_code USING NEW.entry_id;
    IF list_code IS DISTINCT FROM 'adr-2025-2-2-62-1-4-1' THEN
        RAISE EXCEPTION 'a UN number is stated only by the ADR table of Category A (%)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION biosafety_categoryaentry_guard() FROM PUBLIC;

CREATE TRIGGER biosafety_categoryaentry_guard
    BEFORE INSERT OR UPDATE OR DELETE ON biosafety_categoryaentry
    FOR EACH ROW EXECUTE FUNCTION biosafety_categoryaentry_guard();
"""

CATEGORY_A_GUARD_REVERSE = """
DROP TRIGGER biosafety_categoryaentry_guard ON biosafety_categoryaentry;
DROP FUNCTION biosafety_categoryaentry_guard();
"""


def load(apps: Any, schema_editor: Any) -> None:
    lists.load(record=False, codes=(CATEGORY_A_LIST,))


# The guards refuse every delete, so they are off for these three statements only. The deferred
# foreign keys are checked before the triggers come back: ALTER TABLE refuses a table with
# pending trigger events.
UNLOAD = (
    "ALTER TABLE biosafety_categoryaentry DISABLE TRIGGER biosafety_categoryaentry_guard",
    "ALTER TABLE biosafety_regulatorylistentry"
    " DISABLE TRIGGER biosafety_regulatorylistentry_guard",
    "ALTER TABLE biosafety_regulatorylist DISABLE TRIGGER biosafety_regulatorylist_guard",
    "DELETE FROM biosafety_categoryaentry",
    "DELETE FROM biosafety_regulatorylistentry WHERE list_id IN"
    " (SELECT id FROM biosafety_regulatorylist WHERE code = 'adr-2025-2-2-62-1-4-1')",
    "DELETE FROM biosafety_regulatorylist WHERE code = 'adr-2025-2-2-62-1-4-1'",
    "SET CONSTRAINTS ALL IMMEDIATE",
    "ALTER TABLE biosafety_categoryaentry ENABLE TRIGGER biosafety_categoryaentry_guard",
    "ALTER TABLE biosafety_regulatorylistentry"
    " ENABLE TRIGGER biosafety_regulatorylistentry_guard",
    "ALTER TABLE biosafety_regulatorylist ENABLE TRIGGER biosafety_regulatorylist_guard",
)


def unload(apps: Any, schema_editor: Any) -> None:
    for statement in UNLOAD:
        schema_editor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [("biosafety", "0018_category_a_list")]

    operations = [
        migrations.RunSQL(ENTRY_GUARD, ENTRY_GUARD_REVERSE),
        migrations.RunSQL(CATEGORY_A_GUARD, CATEGORY_A_GUARD_REVERSE),
        migrations.RunPython(load, unload, elidable=False),
    ]
