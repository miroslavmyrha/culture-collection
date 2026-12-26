# Addendum 2026-12-26: the database sets the values of every audit row, anchors that count, sign-in events (#461)

Three changes to the audit trail of the amendment of 2026-11-04 and its addenda.

- **The transaction id and the time of every audit row are the database's.** Both chain
  triggers set them for every insert, after they draw the id under the chain lock and before
  the hash (`audit` 0063): `txid` is `pg_current_xact_id()` as bigint, the column default's
  expression, and `occurred_at` is `transaction_timestamp()`, the default's `TransactionNow`.
  A row change also gets `stmt_at` from `statement_timestamp()`. The row trigger already wrote
  those same values for the rows it inserts, so nothing changes for the application's writes.
  The rule now holds for every writer. Rows written before are not rewritten.
- **The anchor job counts a head as covered only by an anchor it can check.**
  `audit_chain_anchor_record` checks that an anchor names the real head and its hash. It cannot
  check a token. The job (`anchors.anchor`) now counts an anchor of the head only when
  `timestamping.vouches` accepts its token: with `AUDIT_TIMESTAMP_CA_FILE`, the token must
  verify over the head's hash against that bundle. Without one, only the fake authority's own
  token over that hash counts, and only while the fake authority is configured. Otherwise the
  job stamps the head itself. An anchor that is not vouched for stays in the table, which is
  append-only. With a bundle, `audit_chain_verify` reports its token (`anchor_token_invalid`).
  With no provider configured no anchor counts, and the job keeps failing, as it does from the
  first day.
- **Not chosen for the anchors: a database role of its own for the job.** It is the open
  question of the 2026-11-04 amendment, and it would also keep anchors out of the table that
  the job did not write. It needs a fourth role in `audit/roles.py` and `db_roles`, its own
  login for the scheduler, and a change to the deploy. The job's check is needed with such a
  role too, because the token is the evidence and the role is not, so it comes first. Also not
  chosen: the function refusing an authority it does not know. The database does not hold the
  configured authority, and a name in the column vouches for nothing.
- **Sign-in and sign-out are events.** `user_signed_in` when `signin.finish` writes the session,
  `user_signed_out` for the API's sign-out and the admin's, both with the person as the actor,
  and `user_session_ended` with the system actor `sign-in` when the app ends a session itself:
  a session without a second factor (`SecondFactorMiddleware`) or a new password step in the
  same browser. Each is written in the transaction that writes or ends the session, with the
  channel and the request id. No session key, password or code is in them. A failed attempt
  stays the `login_failed` log line of the login limits (ADR 0007). A session ended by a factor
  reset or an erasure is already in the event of that act.
