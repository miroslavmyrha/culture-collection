# Addendum 2026-12-23: the chain refuses a write outside READ COMMITTED (#443)

The addendum of 2026-12-22 (#436) left a limit: a writer in REPEATABLE READ or SERIALIZABLE
reads the head from its own snapshot, which can be older than the chain lock, and forks the
chain. The walk reports the fork, but only after the row is in.

- **The decision** (2026-12-23). Both chain triggers refuse a write when
  `transaction_isolation` is not `read committed` (`audit` 0062), with SQLSTATE 25000
  (`invalid_transaction_state`) and a message that names the level. The check runs before the
  lock, so a refused write never waits for it. The transaction ends and nothing is written.
- **Who it can stop.** Nobody in the application: Django's default is READ COMMITTED and no
  setting, command, job or migration here sets another level. The backup's repeatable read
  session and `pg_dump` only read, and `pg_restore` loads the data before it creates the
  triggers. Only a session from outside (psql, a script) that set another level is refused.
- **READ UNCOMMITTED is refused too.** PostgreSQL runs it as READ COMMITTED, but the rule names
  the one level the chain is tested in.
- **Not chosen: keeping the limit documented.** A fork found after the fact cannot be repaired
  without voiding the anchors over it. Refusing the write costs one setting read per row.
