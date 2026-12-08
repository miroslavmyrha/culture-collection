"""The register books filled and guarded (#355).

- One open book per workplace and group for the sheets there are (number 1, its opening page
  empty: Home asks a keeper to complete and sign it), every sheet in its book; the sheet's link
  becomes NOT NULL and its two unique keys count within the book. Ignored by the migration linter
  on purpose (MIGRATION_LINTER_OPTIONS in the test settings): the column is NOT NULL only after
  every row has its book, in the same migration, and no release older than this one writes sheets
  once it ran.
- lineage_registerbook: never deleted; starts open at a workplace of its lab; its lab, workplace,
  group and number never change; open, its opening page and its close are written; closed, only
  its handover, once (decree 474/2002 Sb., § 5 odst. 5; act 281/2002 Sb., § 16 odst. 3).
- lineage_registerbookkeeper: only inserted, into an open book of its lab.
- lineage_statutoryrepresentative: never deleted; ends once. A book's statutory signature is
  written once.
- lineage_registersheet: a new sheet is in an open book of its lab, workplace and group.
- lineage_registerline: a closed book takes no new line.
- Row audit: the names and addresses on the book are personal columns (#351).

The runtime role has SELECT, INSERT and UPDATE on books and SELECT, INSERT on their designated
persons (audit.roles).
"""

from typing import Any

import django.db.models.deletion
from django.db import connection, migrations, models
from django.db.models import Q

from cultures.audit.context import migration_audit
from cultures.audit.events import Change, record_event
from cultures.audit.operations import attach_row_audit
from cultures.audit.registry import REGISTER_BOOK_OPENED

GUARDS = r"""
CREATE OR REPLACE FUNCTION lineage_registerline_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    sheet_lab bigint;
    sheet_closed timestamptz;
    last_number integer;
    corrected_sheet bigint;
    book_closed date;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a register line is never deleted (line %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT lab_id, closed_at FROM %I.lineage_registersheet WHERE id = $1',
            TG_TABLE_SCHEMA) INTO sheet_lab, sheet_closed USING NEW.sheet_id;
        IF sheet_closed IS NOT NULL THEN
            RAISE EXCEPTION 'a closed register sheet takes no new line (line %)', NEW.public_id
                USING ERRCODE = 'check_violation';
        END IF;
        EXECUTE format('SELECT b.closed_on FROM %I.lineage_registersheet s'
            ' JOIN %I.lineage_registerbook b ON b.id = s.register_book_id WHERE s.id = $1',
            TG_TABLE_SCHEMA, TG_TABLE_SCHEMA) INTO book_closed USING NEW.sheet_id;
        IF book_closed IS NOT NULL THEN
            RAISE EXCEPTION 'a closed register book takes no new record (line %)', NEW.public_id
                USING ERRCODE = 'check_violation';
        END IF;
        EXECUTE format('SELECT max(number) FROM %I.lineage_registerline WHERE sheet_id = $1',
            TG_TABLE_SCHEMA) INTO last_number USING NEW.sheet_id;
        IF sheet_lab IS DISTINCT FROM NEW.lab_id
           OR NEW.number <> coalesce(last_number, 0) + 1
           OR NEW.signed_by_id IS NOT NULL OR NEW.signed_at IS NOT NULL
           OR NEW.signed_by_name <> '' THEN
            RAISE EXCEPTION 'a register line is of its sheet''s lab, numbered next on its sheet and unsigned (line %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.corrects_id IS NOT NULL THEN
            EXECUTE format('SELECT sheet_id FROM %I.lineage_registerline WHERE id = $1',
                TG_TABLE_SCHEMA) INTO corrected_sheet USING NEW.corrects_id;
            IF corrected_sheet IS DISTINCT FROM NEW.sheet_id THEN
                RAISE EXCEPTION 'a correction names a line of its own sheet (line %)',
                    NEW.public_id USING ERRCODE = 'check_violation';
            END IF;
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.signed_by_id IS NOT NULL OR NEW.signed_by_id IS NULL
       OR (OLD.received IS NOT NULL AND NEW.received IS DISTINCT FROM OLD.received)
       OR (OLD.issued IS NOT NULL AND NEW.issued IS DISTINCT FROM OLD.issued)
       OR (OLD.stock IS NOT NULL AND NEW.stock IS DISTINCT FROM OLD.stock)
       OR (to_jsonb(NEW) - 'signed_by_id' - 'signed_at' - 'signed_by_name' - 'updated_at'
              - 'received' - 'issued' - 'stock')
          IS DISTINCT FROM
          (to_jsonb(OLD) - 'signed_by_id' - 'signed_at' - 'signed_by_name' - 'updated_at'
              - 'received' - 'issued' - 'stock') THEN
        RAISE EXCEPTION 'a register line changes only once, when a keeper signs it (line %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION lineage_registersheet_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    workplace_lab bigint;
    entry_kind text;
    book_row record;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a register sheet is never deleted (sheet %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF OLD.closed_at IS NOT NULL OR NEW.closed_at IS NULL
           OR (to_jsonb(NEW) - 'closed_at' - 'updated_at')
              IS DISTINCT FROM (to_jsonb(OLD) - 'closed_at' - 'updated_at') THEN
            RAISE EXCEPTION 'a register sheet changes only once, when it closes (sheet %)',
                OLD.public_id USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.closed_at IS NOT NULL THEN
        RAISE EXCEPTION 'a register sheet starts open (sheet %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    EXECUTE format('SELECT lab_id, workplace_id, book, closed_on FROM %I.lineage_registerbook'
        ' WHERE id = $1', TG_TABLE_SCHEMA) INTO book_row USING NEW.register_book_id;
    IF NEW.register_book_id IS NULL OR book_row.lab_id IS DISTINCT FROM NEW.lab_id
       OR book_row.workplace_id IS DISTINCT FROM NEW.workplace_id
       OR book_row.book IS DISTINCT FROM NEW.book THEN
        RAISE EXCEPTION 'a register sheet is in a book of its lab, workplace and group (sheet %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF book_row.closed_on IS NOT NULL THEN
        RAISE EXCEPTION 'a closed register book takes no new sheet (sheet %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    EXECUTE format('SELECT lab_id FROM %I.labs_workplace WHERE id = $1', TG_TABLE_SCHEMA)
        INTO workplace_lab USING NEW.workplace_id;
    IF workplace_lab IS DISTINCT FROM NEW.lab_id THEN
        RAISE EXCEPTION 'a register sheet''s workplace is of its lab (sheet %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.list_entry_id IS NOT NULL THEN
        EXECUTE format('SELECT restriction_kind FROM %I.biosafety_regulatorylistentry'
            ' WHERE id = $1', TG_TABLE_SCHEMA) INTO entry_kind USING NEW.list_entry_id;
        IF entry_kind IS DISTINCT FROM NEW.book THEN
            RAISE EXCEPTION 'a register sheet''s agent is of its book''s list (sheet %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION lineage_registerbook_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    workplace_lab bigint;
    fixed text[] := ARRAY['id', 'public_id', 'created_at', 'lab_id', 'workplace_id', 'book',
        'number'];
    handover text[] := ARRAY['handed_over_on', 'handover_reference', 'handed_over_by_id',
        'handed_over_by_name', 'updated_at'];
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a register book is never deleted (book %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT lab_id FROM %I.labs_workplace WHERE id = $1', TG_TABLE_SCHEMA)
            INTO workplace_lab USING NEW.workplace_id;
        IF workplace_lab IS DISTINCT FROM NEW.lab_id OR NEW.closed_on IS NOT NULL
           OR NEW.handed_over_on IS NOT NULL THEN
            RAISE EXCEPTION 'a register book is of its lab''s workplace and starts open (book %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF (SELECT jsonb_object_agg(k, to_jsonb(NEW) -> k) FROM unnest(fixed) k)
       IS DISTINCT FROM (SELECT jsonb_object_agg(k, to_jsonb(OLD) -> k) FROM unnest(fixed) k) THEN
        RAISE EXCEPTION 'a register book keeps its lab, workplace, group and number (book %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    -- The statutory signature is written once (Mirek's decision of 2026-12-07).
    IF OLD.statutory_signed_at IS NOT NULL
       AND (NEW.statutory_by_id IS DISTINCT FROM OLD.statutory_by_id
            OR NEW.statutory_signed_at IS DISTINCT FROM OLD.statutory_signed_at
            OR NEW.statutory_name IS DISTINCT FROM OLD.statutory_name
            OR NEW.statutory_address IS DISTINCT FROM OLD.statutory_address) THEN
        RAISE EXCEPTION 'a register book''s statutory signature is written once (book %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    -- Closed: only the handover is written after it, once (decree 474/2002 Sb., § 5 odst. 5).
    IF OLD.closed_on IS NOT NULL
       AND (OLD.handed_over_on IS NOT NULL
            OR (to_jsonb(NEW) - handover) IS DISTINCT FROM (to_jsonb(OLD) - handover)) THEN
        RAISE EXCEPTION 'a closed register book changes only once more, when it is handed over (book %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION lineage_registerbookkeeper_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    book_lab bigint;
    book_closed date;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a designated person''s signature of a register book never changes (row %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    EXECUTE format('SELECT lab_id, closed_on FROM %I.lineage_registerbook WHERE id = $1',
        TG_TABLE_SCHEMA) INTO book_lab, book_closed USING NEW.register_book_id;
    IF book_lab IS DISTINCT FROM NEW.lab_id OR book_closed IS NOT NULL THEN
        RAISE EXCEPTION 'a designated person signs an open book of their lab (row %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION lineage_statutoryrepresentative_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a statutory representative is never deleted (row %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.ended_at IS NOT NULL THEN
            RAISE EXCEPTION 'a statutory representative starts open (row %)', NEW.public_id
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.ended_at IS NOT NULL OR NEW.ended_at IS NULL
       OR (to_jsonb(NEW) - 'ended_at' - 'ended_by_id' - 'end_reason' - 'updated_at')
          IS DISTINCT FROM (to_jsonb(OLD) - 'ended_at' - 'ended_by_id' - 'end_reason' - 'updated_at') THEN
        RAISE EXCEPTION 'a statutory representative changes only once, when it ends (row %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION lineage_statutoryrepresentative_guard() FROM PUBLIC;
REVOKE ALL ON FUNCTION lineage_registerbook_guard() FROM PUBLIC;
REVOKE ALL ON FUNCTION lineage_registerbookkeeper_guard() FROM PUBLIC;

CREATE TRIGGER lineage_registerbook_guard
    BEFORE INSERT OR UPDATE OR DELETE ON lineage_registerbook
    FOR EACH ROW EXECUTE FUNCTION lineage_registerbook_guard();
CREATE TRIGGER lineage_statutoryrepresentative_guard
    BEFORE INSERT OR UPDATE OR DELETE ON lineage_statutoryrepresentative
    FOR EACH ROW EXECUTE FUNCTION lineage_statutoryrepresentative_guard();
CREATE TRIGGER lineage_registerbookkeeper_guard
    BEFORE INSERT OR UPDATE OR DELETE ON lineage_registerbookkeeper
    FOR EACH ROW EXECUTE FUNCTION lineage_registerbookkeeper_guard();
"""

GUARDS_BACK = r"""
CREATE OR REPLACE FUNCTION lineage_registerline_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    sheet_lab bigint;
    sheet_closed timestamptz;
    last_number integer;
    corrected_sheet bigint;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a register line is never deleted (line %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT lab_id, closed_at FROM %I.lineage_registersheet WHERE id = $1',
            TG_TABLE_SCHEMA) INTO sheet_lab, sheet_closed USING NEW.sheet_id;
        IF sheet_closed IS NOT NULL THEN
            RAISE EXCEPTION 'a closed register sheet takes no new line (line %)', NEW.public_id
                USING ERRCODE = 'check_violation';
        END IF;
        EXECUTE format('SELECT max(number) FROM %I.lineage_registerline WHERE sheet_id = $1',
            TG_TABLE_SCHEMA) INTO last_number USING NEW.sheet_id;
        IF sheet_lab IS DISTINCT FROM NEW.lab_id
           OR NEW.number <> coalesce(last_number, 0) + 1
           OR NEW.signed_by_id IS NOT NULL OR NEW.signed_at IS NOT NULL
           OR NEW.signed_by_name <> '' THEN
            RAISE EXCEPTION 'a register line is of its sheet''s lab, numbered next on its sheet and unsigned (line %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.corrects_id IS NOT NULL THEN
            EXECUTE format('SELECT sheet_id FROM %I.lineage_registerline WHERE id = $1',
                TG_TABLE_SCHEMA) INTO corrected_sheet USING NEW.corrects_id;
            IF corrected_sheet IS DISTINCT FROM NEW.sheet_id THEN
                RAISE EXCEPTION 'a correction names a line of its own sheet (line %)',
                    NEW.public_id USING ERRCODE = 'check_violation';
            END IF;
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.signed_by_id IS NOT NULL OR NEW.signed_by_id IS NULL
       OR (OLD.received IS NOT NULL AND NEW.received IS DISTINCT FROM OLD.received)
       OR (OLD.issued IS NOT NULL AND NEW.issued IS DISTINCT FROM OLD.issued)
       OR (OLD.stock IS NOT NULL AND NEW.stock IS DISTINCT FROM OLD.stock)
       OR (to_jsonb(NEW) - 'signed_by_id' - 'signed_at' - 'signed_by_name' - 'updated_at'
              - 'received' - 'issued' - 'stock')
          IS DISTINCT FROM
          (to_jsonb(OLD) - 'signed_by_id' - 'signed_at' - 'signed_by_name' - 'updated_at'
              - 'received' - 'issued' - 'stock') THEN
        RAISE EXCEPTION 'a register line changes only once, when a keeper signs it (line %)',
            OLD.public_id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION lineage_registersheet_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    workplace_lab bigint;
    entry_kind text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a register sheet is never deleted (sheet %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF OLD.closed_at IS NOT NULL OR NEW.closed_at IS NULL
           OR (to_jsonb(NEW) - 'closed_at' - 'updated_at')
              IS DISTINCT FROM (to_jsonb(OLD) - 'closed_at' - 'updated_at') THEN
            RAISE EXCEPTION 'a register sheet changes only once, when it closes (sheet %)',
                OLD.public_id USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.closed_at IS NOT NULL THEN
        RAISE EXCEPTION 'a register sheet starts open (sheet %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    EXECUTE format('SELECT lab_id FROM %I.labs_workplace WHERE id = $1', TG_TABLE_SCHEMA)
        INTO workplace_lab USING NEW.workplace_id;
    IF workplace_lab IS DISTINCT FROM NEW.lab_id THEN
        RAISE EXCEPTION 'a register sheet''s workplace is of its lab (sheet %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.list_entry_id IS NOT NULL THEN
        EXECUTE format('SELECT restriction_kind FROM %I.biosafety_regulatorylistentry'
            ' WHERE id = $1', TG_TABLE_SCHEMA) INTO entry_kind USING NEW.list_entry_id;
        IF entry_kind IS DISTINCT FROM NEW.book THEN
            RAISE EXCEPTION 'a register sheet''s agent is of its book''s list (sheet %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER lineage_statutoryrepresentative_guard ON lineage_statutoryrepresentative;
DROP FUNCTION lineage_statutoryrepresentative_guard();
DROP TRIGGER lineage_registerbookkeeper_guard ON lineage_registerbookkeeper;
DROP TRIGGER lineage_registerbook_guard ON lineage_registerbook;
DROP FUNCTION lineage_registerbookkeeper_guard();
DROP FUNCTION lineage_registerbook_guard();
"""

FILL = [
    "ALTER TABLE lineage_registersheet DISABLE TRIGGER lineage_registersheet_guard",
    "INSERT INTO lineage_registerbook (public_id, created_at, updated_at, lab_id, workplace_id,"
    " book, number) SELECT gen_random_uuid(), now(), now(), lab_id, workplace_id, book, 1"
    " FROM lineage_registersheet GROUP BY lab_id, workplace_id, book"
    " RETURNING id, public_id, lab_id, book, number, workplace_id",
    "UPDATE lineage_registersheet s SET register_book_id = b.id FROM lineage_registerbook b"
    " WHERE b.lab_id = s.lab_id AND b.workplace_id = s.workplace_id AND b.book = s.book",
    # The deferred checks fire now: a table with pending trigger events takes no ALTER TABLE
    # (#365: without it the fill failed on any database with register sheets).
    "SET CONSTRAINTS ALL IMMEDIATE",
    "ALTER TABLE lineage_registersheet ENABLE TRIGGER lineage_registersheet_guard",
]

UNFILL = [
    "ALTER TABLE lineage_registersheet DISABLE TRIGGER lineage_registersheet_guard",
    "UPDATE lineage_registersheet SET register_book_id = NULL",
    "SET CONSTRAINTS ALL IMMEDIATE",
    "ALTER TABLE lineage_registersheet ENABLE TRIGGER lineage_registersheet_guard",
    "ALTER TABLE lineage_registerbook DISABLE TRIGGER lineage_registerbook_guard",
    "DELETE FROM lineage_registerbook",
    "SET CONSTRAINTS ALL IMMEDIATE",
    "ALTER TABLE lineage_registerbook ENABLE TRIGGER lineage_registerbook_guard",
]


def _run(statements: list[str]) -> list[tuple[Any, ...]]:
    """The statements in the migration's audit context; the rows the INSERT returned."""
    opened: list[tuple[Any, ...]] = []
    with migration_audit(
        "lineage_0025_register_book", reason="Put every register sheet in its book (#355)."
    ), connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)
            if statement.startswith("INSERT"):
                opened = cursor.fetchall()
        # Each book the fill opens gets its event in the same transaction, so audit_reconcile
        # reads the new books and the sheets put in them as the migration's (#365).
        for book_id, public_id, lab_id, kind, number, workplace_id in opened:
            cursor.execute("SELECT public_id FROM labs_workplace WHERE id = %s", [workplace_id])
            (workplace,) = cursor.fetchone()
            cursor.execute(
                "SELECT count(*) FROM lineage_registersheet WHERE register_book_id = %s", [book_id]
            )
            (sheets,) = cursor.fetchone()
            record_event(
                REGISTER_BOOK_OPENED,
                Change(
                    "register_book",
                    public_id,
                    {
                        "book": [None, kind],
                        "number": [None, number],
                        "workplace": [None, str(workplace)],
                        "sheets": [None, sheets],
                    },
                    lab_id=lab_id,
                ),
            )
    return opened


def fill(apps: Any, schema_editor: Any) -> None:
    _run(FILL)


def unfill(apps: Any, schema_editor: Any) -> None:
    _run(UNFILL)


class Migration(migrations.Migration):
    dependencies = [("lineage", "0024_register_book")]

    operations = [
        attach_row_audit(
            "lineage_registerbook",
            label="lineage.registerbook",
            personal=(
                "statutory_name",
                "statutory_address",
                "recorded_by_name",
                "closed_by_name",
                "handed_over_by_name",
            ),
        ),
        attach_row_audit("lineage_statutoryrepresentative", label="lineage.statutoryrepresentative"),
        attach_row_audit(
            "lineage_registerbookkeeper",
            label="lineage.registerbookkeeper",
            personal=("name", "address"),
        ),
        migrations.RunSQL(GUARDS, GUARDS_BACK),
        migrations.RunPython(fill, unfill, elidable=False),
        migrations.AlterField(
            model_name="registersheet",
            name="register_book",
            field=models.ForeignKey(
                db_index=False,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="sheets",
                to="lineage.registerbook",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="registersheet", name="lineage_registersheet_one_per_agent"
        ),
        migrations.RemoveConstraint(
            model_name="registersheet", name="lineage_registersheet_ordinal_uniq"
        ),
        migrations.AddConstraint(
            model_name="registersheet",
            constraint=models.UniqueConstraint(
                condition=Q(closed_at__isnull=True),
                fields=("register_book", "agent_key"),
                name="lineage_registersheet_one_per_agent",
            ),
        ),
        migrations.AddConstraint(
            model_name="registersheet",
            constraint=models.UniqueConstraint(
                fields=("register_book", "ordinal"), name="lineage_registersheet_ordinal_uniq"
            ),
        ),
    ]
