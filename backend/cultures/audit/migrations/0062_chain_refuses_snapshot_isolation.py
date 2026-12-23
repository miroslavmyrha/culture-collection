"""The chain triggers refuse a write outside READ COMMITTED (ADR 0009, #443).

Both triggers take the chain lock, draw the id, then read the head (0061). In READ COMMITTED the
head read takes a new snapshot after the lock, so it sees the head the last holder committed. In
REPEATABLE READ or SERIALIZABLE the snapshot was taken at the transaction's first statement,
which can be older than the lock: the row chains onto a head that is no longer the head, and the
chain forks. The application writes in READ COMMITTED, so this refuses only a session from
outside (psql, a script) that set another level. The check runs before the lock, so a refused
write never waits for it.

READ UNCOMMITTED behaves as READ COMMITTED in PostgreSQL, but it is refused too: the rule is
the one level the chain was tested in. The bodies are 0061's with the check added before the
lock; the reverse restores 0061's.
"""

from importlib import import_module

from django.db import migrations

ORDER = import_module("cultures.audit.migrations.0061_chain_order_follows_the_lock")

LOCK = "    PERFORM pg_advisory_xact_lock("
CHECK = """    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'audit chain: % refused in % isolation, write in READ COMMITTED',
            TG_TABLE_NAME, current_setting('transaction_isolation')
            USING ERRCODE = 'invalid_transaction_state';
    END IF;
"""

FORWARD = ORDER.FORWARD.replace(LOCK, CHECK + LOCK)
REVERSE = ORDER.FORWARD


class Migration(migrations.Migration):
    dependencies = [("audit", "0061_chain_order_follows_the_lock")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
