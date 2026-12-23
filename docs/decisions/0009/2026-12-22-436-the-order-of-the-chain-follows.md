# Addendum 2026-12-22: the order of the chain follows the lock (#436)

The amendment of 2026-11-04 reads each chain back in id order and serialises the appends on one
advisory lock. The id came from the column default, which INSERT evaluates before any BEFORE
trigger. A row written outside `audited_atomic()` (psql, a script) while an audited transaction
held the lock had its id already, then waited in the chain trigger, and chained onto the rows
the other transaction committed with higher ids. The walk then reported `prev_mismatch` for
good, as if someone had moved a row. Found while rewriting the race tests (#426).

- **The fix.** Both chain triggers draw the row's id from the column's sequence after they hold
  the lock (`audit` 0061). The id order is then the order in which rows joined the chain. The
  value the default drew stays a gap, which the walk ignores. An id passed in the INSERT is
  replaced too, so no writer puts a row below the head.
- **Why the lock order is the commit order.** The lock is transaction-level and held to commit,
  for both chains: `audited_atomic()` takes it first, and each trigger takes it again before it
  reads the head. PostgreSQL releases it after the commit is visible, so the next holder reads
  that head and draws a higher id. A savepoint rolled back releases a lock it took, together
  with the rows it wrote, so no surviving row was chained without the lock held to commit.
- **Not chosen: walking `chain_prev` links instead of ids.** It would change what an existing
  chain means: the anchors name a head by id, the head is the highest id, and a break is
  reported at a row id. A link walk must also define what a fork is. The trigger fix keeps all
  of that and changes one line per trigger.
- **Rows already there are not rewritten** (decided 2026-12-22). They walk clean unless the race
  already happened on that database, and a break it left stays reported. Rewriting them would
  void every anchor over them. There is no production database.
- **Limit.** A writer in REPEATABLE READ or SERIALIZABLE reads the head from its own snapshot,
  which can be older than the lock, and forks the chain. The walk reports it. The application
  writes in READ COMMITTED (Django's default, not changed in the settings), so only a session
  from outside can do it.
- Retention and erasure never delete audit rows, the anchor and verify commands read by id
  only, no index changes, and no query count moves: the change is inside the triggers.
