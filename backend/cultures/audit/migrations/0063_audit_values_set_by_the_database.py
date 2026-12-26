"""The database sets the transaction id and the time of every audit row (ADR 0009, #461).

AuditEvent.txid and AuditEvent.occurred_at came from column defaults, and a default is only
what an INSERT gets when it names no value. Both chain triggers now set them for every row,
right after they draw the id under the chain lock (0061), before the hash that covers them:

- txid is pg_current_xact_id() as bigint, the expression of the column default
  (models.CurrentTransactionId). It is the top-level transaction's id also inside a savepoint,
  so an event still joins the row changes of its transaction (audit_reconcile).
- occurred_at is transaction_timestamp(), the default's TransactionNow: every row of one
  transaction keeps one time, which the timelines and audit_reconcile --since read.

A row change gets the same two values from the row trigger (0010), and stmt_at
statement_timestamp(); the chain trigger of that table sets all three again, so both tables
follow one rule whoever inserts. The values are the ones the row trigger computes in the same
statement, so nothing changes for the rows the application writes.

Rows written before this migration are not rewritten. The bodies are 0062's with the lines
added after the id; the reverse restores 0062's.
"""

from importlib import import_module

from django.db import migrations

ORDER = import_module("cultures.audit.migrations.0061_chain_order_follows_the_lock")
ISOLATION = import_module("cultures.audit.migrations.0062_chain_refuses_snapshot_isolation")

TRANSACTION_ID = "pg_current_xact_id()::text::bigint"  # models.CurrentTransactionId
VALUES: dict[str, tuple[tuple[str, str], ...]] = {
    "audit_auditevent": (
        ("txid", TRANSACTION_ID),
        ("occurred_at", "transaction_timestamp()"),
    ),
    "audit_rowchange": (
        ("txid", TRANSACTION_ID),
        ("occurred_at", "transaction_timestamp()"),
        ("stmt_at", "statement_timestamp()"),
    ),
}


def with_values(sql: str, table: str) -> str:
    """0062's body of this table's trigger with the values set after the id."""
    line = ORDER.ORDER.format(table=table)
    if sql.count(line) != 1:
        raise ValueError(f"the id line of {table} is not in the chain bodies exactly once")
    values = "".join(f"\n    NEW.{column} := {expression};" for column, expression in VALUES[table])
    return sql.replace(line, line + values)


FORWARD = ISOLATION.FORWARD
for _table in VALUES:
    FORWARD = with_values(FORWARD, _table)
REVERSE = ISOLATION.FORWARD


class Migration(migrations.Migration):
    dependencies = [("audit", "0062_chain_refuses_snapshot_isolation")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
