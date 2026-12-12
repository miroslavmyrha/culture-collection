"""The one change the guards of retained records allow after their keeping period: names and
addresses replaced by the marker (#356).

`lineage_anonymisation_only(schema, table, old, new)` is true when an UPDATE of a row of one of
seven tables changes nothing but its name and address columns, each changed one to the marker
'(anonymised)', and the row's keeping period is over by the Czech day (decree 474/2002 Sb., § 6a;
act 78/2004 Sb., § 19 b); the periods of cultures.lineage.services.retention). Each guard asks
it first and lets such an UPDATE through; every other change meets the guard as before.

The hook goes into each guard's current definition (pg_get_functiondef), right after its first
BEGIN, so the guards' own text stays where its migration wrote it; the reverse takes it out.
A later migration that redefines a guard from its source must keep the hook: the anonymisation
tests of cultures.lineage.tests.test_retention fail without it.
"""

from typing import Any

from django.db import migrations

GUARDS = [
    "lineage_registerbook_guard",
    "lineage_registerbookkeeper_guard",
    "lineage_registerline_guard",
    "lineage_gmodiary_guard",
    "lineage_gmodiaryentry_guard",
    "lineage_destructionrecord_guard",
    "labs_vrataccess_guard",
]

HOOK = """
    -- #356: the anonymisation of a record whose keeping period is over (lineage 0026).
    IF TG_OP = 'UPDATE' THEN
        DECLARE
            anonymised boolean;
        BEGIN
            EXECUTE format('SELECT %I.lineage_anonymisation_only($1, $2, $3, $4)', TG_TABLE_SCHEMA)
                INTO anonymised USING TG_TABLE_SCHEMA, TG_TABLE_NAME, to_jsonb(OLD), to_jsonb(NEW);
            IF anonymised THEN
                RETURN NEW;
            END IF;
        END;
    END IF;"""

HELPER = r"""
CREATE FUNCTION lineage_anonymisation_only(schema text, tbl text, old jsonb, new jsonb)
    RETURNS boolean
    LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    cols text[];
    col text;
    changed boolean := false;
    keep date;
    ended timestamptz;
    end_day date;
    today date := (now() AT TIME ZONE 'Europe/Prague')::date;
BEGIN
    cols := CASE tbl
        WHEN 'lineage_registerbook' THEN ARRAY['statutory_name', 'statutory_address',
            'recorded_by_name', 'closed_by_name', 'handed_over_by_name']
        WHEN 'lineage_registerbookkeeper' THEN ARRAY['name', 'address']
        WHEN 'lineage_registerline' THEN ARRAY['written_by_name', 'signed_by_name']
        WHEN 'lineage_gmodiary' THEN ARRAY['described_by_name', 'closed_by_name']
        WHEN 'lineage_gmodiaryentry' THEN ARRAY['decided_by_name', 'written_by_name',
            'signed_by_name']
        WHEN 'lineage_destructionrecord' THEN ARRAY['recorded_by_name', 'witness_name',
            'confirmed_by_name', 'entered_in_error_by_name']
        WHEN 'labs_vrataccess' THEN ARRAY['person_name', 'granted_by_name', 'ended_by_name']
    END;
    IF cols IS NULL THEN
        RETURN false;
    END IF;
    IF (old - cols - 'updated_at') IS DISTINCT FROM (new - cols - 'updated_at') THEN
        RETURN false;
    END IF;
    FOREACH col IN ARRAY cols LOOP
        IF new ->> col IS DISTINCT FROM old ->> col THEN
            IF new ->> col IS DISTINCT FROM '(anonymised)' THEN
                RETURN false;
            END IF;
            changed := true;
        END IF;
    END LOOP;
    IF NOT changed THEN
        RETURN false;
    END IF;
    CASE tbl
        WHEN 'lineage_registerbook', 'lineage_gmodiary' THEN
            keep := (old ->> 'keep_until')::date;
        WHEN 'lineage_registerbookkeeper' THEN
            EXECUTE format('SELECT keep_until FROM %I.lineage_registerbook WHERE id = $1', schema)
                INTO keep USING (old ->> 'register_book_id')::bigint;
        WHEN 'lineage_registerline' THEN
            EXECUTE format('SELECT b.keep_until FROM %1$I.lineage_registersheet s'
                ' JOIN %1$I.lineage_registerbook b ON b.id = s.register_book_id WHERE s.id = $1',
                schema) INTO keep USING (old ->> 'sheet_id')::bigint;
        WHEN 'lineage_gmodiaryentry' THEN
            EXECUTE format('SELECT keep_until FROM %I.lineage_gmodiary WHERE id = $1', schema)
                INTO keep USING (old ->> 'diary_id')::bigint;
        WHEN 'lineage_destructionrecord' THEN
            ended := coalesce((old ->> 'completed_at')::timestamptz,
                (old ->> 'entered_in_error_at')::timestamptz);
        WHEN 'labs_vrataccess' THEN
            ended := (old ->> 'ended_at')::timestamptz;
    END CASE;
    IF tbl IN ('lineage_destructionrecord', 'labs_vrataccess') AND ended IS NOT NULL THEN
        -- Ten years from the Czech day of the end; 29 February goes to 1 March.
        end_day := (ended AT TIME ZONE 'Europe/Prague')::date;
        keep := CASE WHEN extract(month FROM end_day) = 2 AND extract(day FROM end_day) = 29
                     THEN make_date(extract(year FROM end_day)::integer + 10, 3, 1)
                     ELSE (end_day + interval '10 years')::date END;
    END IF;
    RETURN keep IS NOT NULL AND keep < today;
END;
$$;
"""

DROP_HELPER = "DROP FUNCTION lineage_anonymisation_only(text, text, jsonb, jsonb);"


def _definition(cursor: Any, guard: str) -> str:
    cursor.execute("SELECT pg_get_functiondef(%s::regproc)", [guard])
    (text,) = cursor.fetchone()
    return str(text)


def add_hook(apps: Any, schema_editor: Any) -> None:
    with schema_editor.connection.cursor() as cursor:
        for guard in GUARDS:
            text = _definition(cursor, guard)
            if text.count("\nBEGIN\n") != 1:
                raise RuntimeError(f"{guard}: no single BEGIN line to put the hook after")
            cursor.execute(text.replace("\nBEGIN\n", "\nBEGIN" + HOOK + "\n", 1))


def remove_hook(apps: Any, schema_editor: Any) -> None:
    with schema_editor.connection.cursor() as cursor:
        for guard in GUARDS:
            text = _definition(cursor, guard)
            if text.count(HOOK) != 1:
                raise RuntimeError(f"{guard}: the hook of lineage 0026 is not in it once")
            cursor.execute(text.replace(HOOK, "", 1))


class Migration(migrations.Migration):
    dependencies = [
        ("lineage", "0025_register_book_fill_and_guards"),
        ("labs", "0016_vrat_access_workplace_training_guards"),
    ]

    operations = [
        migrations.RunSQL(HELPER, DROP_HELPER),
        migrations.RunPython(add_hook, remove_hook),
    ]
