"""On a measured register sheet a correction is written below signed lines only (#521, ADR 0010:
Python is the source). lineage.services.register.register_line_correct refuses a correction on a
sheet in a unit outside COUNTED_UNITS while a line of the sheet is unsigned, but for one exception,
and writes it with the stock that follows from the signed lines, refusing one below zero. The INSERT branch of
lineage_registerline_guard now asks the same:

- every line of the sheet is signed when a correction joins a measured sheet, or the first
  unsigned line is an issue, whatever follows it (Mirek's decisions of 2026-12-28 and 2026-12-30:
  a correction of the wrong line above it may come first), and then the correction only receives,
  and the last such correction is signed;
- the correction carries the stock of the signed lines (the opening with what they received and
  issued) with what more it received or issued, so one that would issue more than the stock meets the CHECK on a negative stock, and one
  without a stock is refused.

A counted sheet is not asked: its lines are signed in any order, and its corrections stay as they
were. The block goes into the guard's current definition (pg_get_functiondef) before the end of
its INSERT branch, as lineage 0026 put its hook in, so the hook stays; going back takes it out and
restores the body as it was. Only an INSERT is read, so the migration fails on no existing row: a
correction written earlier while a line above it was unsigned keeps its row and takes its stock
when it is signed (register._corrected).
"""

from typing import Any

from django.db import migrations

GUARD = "lineage_registerline_guard"

# The end of the INSERT branch, from lineage 0025.
ANCHOR = """        RETURN NEW;
    END IF;
    IF OLD.signed_by_id IS NOT NULL"""

# COUNTED_UNITS of cultures.biosafety.models as a literal: a migration produces the same database
# forever (ADR 0010); the parity test of #521 reads the constant and asks every unit.
BLOCK = """        -- #521: on a measured sheet a correction is written below signed lines only, or when
        -- the first unsigned line is an issue, and then it only receives, one at a time. It
        -- carries the stock that follows from the signed lines (lineage 0033).
        IF NEW.kind = 'correction' THEN
            DECLARE
                sheet_unit text;
                first_unsigned text;
                waits boolean;
                stock_now numeric;
            BEGIN
                EXECUTE format('SELECT unit FROM %I.lineage_registersheet WHERE id = $1',
                    TG_TABLE_SCHEMA) INTO sheet_unit USING NEW.sheet_id;
                IF sheet_unit <> ALL (ARRAY['ampoule', 'diagnostic_kit', 'gelatin_disc',
                        'inoculation_loop', 'isolate', 'petri_dish', 'straw']) THEN
                    EXECUTE format('SELECT kind FROM %I.lineage_registerline'
                        ' WHERE sheet_id = $1 AND signed_by_id IS NULL ORDER BY number LIMIT 1',
                        TG_TABLE_SCHEMA) INTO first_unsigned USING NEW.sheet_id;
                    IF first_unsigned <> 'issue' THEN
                        RAISE EXCEPTION 'a correction on a measured register sheet is written once every line above it is signed (line %)',
                            NEW.public_id USING ERRCODE = 'check_violation';
                    END IF;
                    EXECUTE format('SELECT EXISTS (SELECT FROM %I.lineage_registerline'
                        ' WHERE sheet_id = $1 AND signed_by_id IS NULL AND kind = ''correction'''
                        ' AND stock IS NOT NULL)', TG_TABLE_SCHEMA) INTO waits USING NEW.sheet_id;
                    IF waits THEN
                        RAISE EXCEPTION 'a measured register sheet takes the next correction once the last one is signed (line %)',
                            NEW.public_id USING ERRCODE = 'check_violation';
                    END IF;
                    IF first_unsigned = 'issue'
                       AND (NEW.received IS NULL OR NEW.issued IS NOT NULL) THEN
                        RAISE EXCEPTION 'a correction past an unsigned issue on a measured register sheet only receives (line %)',
                            NEW.public_id USING ERRCODE = 'check_violation';
                    END IF;
                    EXECUTE format('SELECT sum(CASE kind WHEN ''opening'' THEN stock'
                        ' ELSE coalesce(received, 0) - coalesce(issued, 0) END)'
                        ' FROM %I.lineage_registerline'
                        ' WHERE sheet_id = $1 AND signed_by_id IS NOT NULL', TG_TABLE_SCHEMA)
                        INTO stock_now USING NEW.sheet_id;
                    IF NEW.stock IS NULL OR stock_now IS NULL
                       OR NEW.stock <> stock_now + coalesce(NEW.received, 0)
                           - coalesce(NEW.issued, 0) THEN
                        RAISE EXCEPTION 'a correction on a measured register sheet carries the stock that follows from the signed lines (line %)',
                            NEW.public_id USING ERRCODE = 'check_violation';
                    END IF;
                END IF;
            END;
        END IF;
"""


def _definition(cursor: Any) -> str:
    cursor.execute("SELECT pg_get_functiondef(%s::regproc)", [GUARD])
    (text,) = cursor.fetchone()
    return str(text)


def add_block(apps: Any, schema_editor: Any) -> None:
    with schema_editor.connection.cursor() as cursor:
        text = _definition(cursor)
        if text.count(ANCHOR) != 1:
            raise RuntimeError(f"{GUARD}: the end of its INSERT branch is not in it once")
        cursor.execute(text.replace(ANCHOR, BLOCK + ANCHOR, 1))


def remove_block(apps: Any, schema_editor: Any) -> None:
    with schema_editor.connection.cursor() as cursor:
        text = _definition(cursor)
        if text.count(BLOCK) != 1:
            raise RuntimeError(f"{GUARD}: the block of lineage 0033 is not in it once")
        cursor.execute(text.replace(BLOCK, "", 1))


class Migration(migrations.Migration):
    dependencies = [("lineage", "0032_witness_access_confirmed")]

    operations = [migrations.RunPython(add_block, remove_block)]
