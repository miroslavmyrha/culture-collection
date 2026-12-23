"""A row's place in its chain is taken after the chain lock, not before it (ADR 0009, #436).

The chain is read back in id order (cultures/audit/chain.py, walk), and the id came from the
column default, which INSERT evaluates before any BEFORE trigger runs. A row written outside
audited_atomic() (psql, a script) while an audited transaction held the lock therefore had its
id already, then waited in audit_chain_* for the lock, and chained onto the head the other
transaction committed with higher ids. The walk then reported prev_mismatch for good, as if a
row had been moved.

Both triggers now draw the id from the column's sequence after they hold the lock. The lock is
held to commit and released only after the commit is visible, so the next holder reads that
head and draws a higher id: the id order is the order in which rows joined the chain. The value
the default drew is left as a gap, which the walk does not mind. An id passed in the INSERT is
replaced the same way, so no writer chooses a row's place.

Rows written before this migration are not rewritten. Their ids were drawn under the old rule,
and they walk clean unless the race above already happened on that database; a break it left
stays reported. The bodies are 0034's with the one line added; the reverse restores 0034's.
"""

from importlib import import_module

from django.db import migrations

CHAIN = import_module("cultures.audit.migrations.0034_hash_chain")

BODY = """
CREATE OR REPLACE FUNCTION audit_chain_{chain}() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    prev bytea;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('audit_chain', 0));{order}
    SELECT a.chain_hash INTO prev FROM public.{table} a ORDER BY a.id DESC LIMIT 1;
    NEW.chain_version := 1;
    NEW.chain_prev := prev;
    NEW.chain_hash := {hash};
    RETURN NEW;
END;
$$;
"""

ORDER = "\n    NEW.id := nextval(pg_get_serial_sequence('public.{table}', 'id'));"


def bodies(order: str) -> str:
    return "".join(
        BODY.format(
            chain=chain,
            table=table,
            order=order.format(table=table),
            hash=expression.format(a="NEW"),
        )
        for chain, table, expression in CHAIN.CHAINS
    )


FORWARD = bodies(ORDER)
REVERSE = bodies("")


class Migration(migrations.Migration):
    dependencies = [("audit", "0060_validate_reason_required_quarantine_end")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
