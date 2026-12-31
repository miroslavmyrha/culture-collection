"""A closed measured register sheet takes a correction past an unsigned issue (#526, ADR 0010:
Python is the source). A sheet closes when the permit's unit for its agent changes, and since
lineage 0016 it took no line. An issue above its stock could then never be signed, and its book
never close. lineage.services.register.register_line_correct now writes a correction on it, and
nothing else, when its first unsigned line is an issue (_past_an_issue). lineage_registerline_guard
asks the same: every other line on a closed sheet is refused as before, and so is a correction on
a closed counted sheet. What the correction must hold (it only receives, one at a time, with the
stock that follows from the signed lines) is the block of lineage 0033, asked of it unchanged.

The refusal is replaced in the guard's current definition (pg_get_functiondef), so the hook of
lineage 0026 and the block of 0033 stay. Going back puts it back as lineage 0025 wrote it. Only an
INSERT is read, so the migration fails on no existing row in either direction.
"""

from typing import Any

from django.db import migrations

GUARD = "lineage_registerline_guard"

# The refusal of lineage 0025.
BEFORE = """        IF sheet_closed IS NOT NULL THEN
            RAISE EXCEPTION 'a closed register sheet takes no new line (line %)', NEW.public_id
                USING ERRCODE = 'check_violation';
        END IF;
"""

# COUNTED_UNITS of cultures.biosafety.models as a literal, as in lineage 0033: the parity test
# reads the constant and asks every unit.
AFTER = """        -- #526: but a correction on a measured sheet whose first unsigned line is an issue
        -- (lineage 0034). The rules of #521 below ask the rest.
        IF sheet_closed IS NOT NULL THEN
            DECLARE
                past_an_issue boolean;
            BEGIN
                EXECUTE format('SELECT s.unit <> ALL (ARRAY[''ampoule'', ''diagnostic_kit'','
                    ' ''gelatin_disc'', ''inoculation_loop'', ''isolate'', ''petri_dish'','
                    ' ''straw'']) AND (SELECT l.kind FROM %1$I.lineage_registerline l'
                    ' WHERE l.sheet_id = s.id AND l.signed_by_id IS NULL'
                    ' ORDER BY l.number LIMIT 1) = ''issue'''
                    ' FROM %1$I.lineage_registersheet s WHERE s.id = $1', TG_TABLE_SCHEMA)
                    INTO past_an_issue USING NEW.sheet_id;
                IF NEW.kind <> 'correction' OR past_an_issue IS NOT TRUE THEN
                    RAISE EXCEPTION 'a closed register sheet takes no new line (line %)', NEW.public_id
                        USING ERRCODE = 'check_violation';
                END IF;
            END;
        END IF;
"""


def _replace(schema_editor: Any, old: str, new: str) -> None:
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef(%s::regproc)", [GUARD])
        text = str(cursor.fetchone()[0])
        if text.count(old) != 1:
            raise RuntimeError(f"{GUARD}: its refusal on a closed sheet is not in it once")
        cursor.execute(text.replace(old, new, 1))


def allow_past_an_issue(apps: Any, schema_editor: Any) -> None:
    _replace(schema_editor, BEFORE, AFTER)


def refuse_every_line(apps: Any, schema_editor: Any) -> None:
    _replace(schema_editor, AFTER, BEFORE)


class Migration(migrations.Migration):
    dependencies = [("lineage", "0033_register_correction_below_signed_lines")]

    operations = [migrations.RunPython(allow_past_an_issue, refuse_every_line)]
