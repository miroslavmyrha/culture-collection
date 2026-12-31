# Addendum 2026-12-31: the lab's permit is asked at the receipt of a deposit (#455)

Mirek's decision of 2026-12-25: the permit is checked when a deposit's material is received, not
first at the accession. Act 281/2002 Sb., § 13 a), has the holder handle the agents "jen v rozsahu
stanoveném v povolení", and Regulation (EU) 2016/2031, Art. 5(1), forbids a quarantine pest to be
"introduced into, moved within, or held" without the authorisation. The addendum of 2026-11-30
(#170) left the receipt unchecked, because a deposit held nothing to check.

- **The statement.** The form of the receipt is the deposit's notice: a curator fills it in for
  the depositor, and there is no earlier record. It asks what the depositor states: a VRAT, a
  quarantine pest, both or neither. An agent is named as a restriction at the accession names it,
  by its kind and the entry of its list (`stated_restrictions` in the API, checked by the same
  `check_restriction` and `_entry_of`). The deposit keeps one entry of each list (`stated_vrat`,
  `stated_quarantine_pest`) and whether anybody was asked (`restrictions_stated`). It is a receipt
  fact: it never changes (the guard of deposits 0003).
- **The refusal.** `deposit_receive` asks `require_authorisation` and `require_agents`, as the
  accession does, on the Czech day the receipt is recorded, with the same codes on the statement's
  fields. A refused receipt records nothing. The guard of deposits 0008 refuses the same row for
  every writer (ADR 0010).
- **The accession decides again, from the check.** The strain takes the restrictions the check
  found, each under its own gate, whatever was stated: the depositor may be wrong either way. The
  form of the acceptance starts with the stated ones filled in, so leaving one out is an act. The
  statement stays on the deposit and in its event beside the strain's restrictions.
- **A RAT stays out.** The decision names a VRAT and a quarantine pest. A RAT needs a notice, not
  a permit, and a diagnostic culture may be held without one (R-RAT-01, R-RAT-03); it is asked at
  the accession, as before.
- **Deposits received before.** They read "Not recorded" and are not rewritten; their acceptance
  asks the permit as it always did. This query lists those still undecided, for a person to ask
  their depositors:

```sql
SELECT d.public_id, d.lab_id, d.received_on, d.status
FROM deposits_deposit d
WHERE NOT d.restrictions_stated AND d.status IN ('received', 'checking')
ORDER BY d.received_on;
```

- **Rows of the former catalogue (#70).** Nobody asked their depositors, and the file has no such
  column, so they record no statement. The import accepts each row in the same transaction, where
  the permit is asked for its restrictions.
- **Choices taken in building it, for Mirek to change:** one entry of each list per deposit, since
  a deposit becomes one strain; the permit of the day of recording, not of `received_on`.
- **Open, for Mirek:** a depositor who does not know (the form has no such answer yet, so the
  receipt waits for one); material already in the building that the permit does not cover (it is
  refused and the app keeps no trace of it); whether a RAT is asked at the receipt too.

Migrations: deposits 0007 (the columns) and 0008 (the guard), reversible with
`migrate deposits 0006`, which drops the statements. The release before this one records no
statement, so after a rollback to it on the new schema its receipts are refused until the
migrations are reversed.

Proof: `deposits/tests/test_statement_parity.py` asks both sides, as the runtime role, whether
anybody was asked, every kind against an entry of every list, and every standing of a permit
against what it names and whose it is. `deposits/tests/test_statement_migration.py` runs the query.
