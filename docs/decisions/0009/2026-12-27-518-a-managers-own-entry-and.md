# Addendum 2026-12-27: a manager's own entry and training take a second manager, the admin asks a fresh second factor, superusers issue some enrolment codes (#518)

Three access rules, decided by Mirek: the first two on 2026-12-26, the third on 2026-12-27. Where
the database holds a rule too, both sides change and a parity test asks them (ADR 0010).

- **A manager's own entry on the VRAT access list, and a manager's own training record, are
  confirmed by another manager of the lab** (R-ACCESS-01, R-ACCESS-07). The pattern is the
  location grant's (#267): the row is proposed, a second person confirms it with a reason, and
  until then it counts for nothing. An own entry counts from the moment of its confirmation, an
  own training record once confirmed. The holder never confirms their own row, nor does a
  manager of another lab or a member below manager. Entries and records for other people count
  from when they are made, as before. The rule holds for every kind of training: a GMO or RAT
  security training lets its holder work alone as the VRAT one does. The new columns are
  `confirmed_by` and `confirmed_at` on `labs_vrataccess` and `labs_training` (labs 0019), whose
  checks keep a confirmation whole, on an own row, by another person; the guards of labs 0020
  take it once, by an active manager of the lab. The guards of a VRAT destruction's witness count
  the rows the same way (lineage 0032), as `has_vrat_access` and `valid_trainings` do.
- **A change of privileges or of a password in the Django admin takes a second factor of the last
  MFA_STEP_UP_SECONDS** (R-ACCESS-08): staff or superuser status, groups, per-user permissions,
  another user's password and the own one. Without it the save is refused with a link to the
  Security page of the account, where the person confirms the factor, and nothing is recorded.
  The session holds the step-up, so the rule is Python only.
- **The enrolment code of a superuser, or of a manager of another lab than the code's, is issued
  by superusers** (R-ACCESS-05), the rule of the second factor reset since #508. A manager's code
  is refused with `code_by_superusers`; two superusers then reset the person through the admin,
  and the confirmation hands over a code that names no lab. `enrolment_code_issue` asks
  `_needs_superusers`, and `users_enrolmentcode_guard` (users 0016) asks
  `users_factorreset_by_superusers` of users 0015.

**Rows written before.** No row is changed. An own entry or own training record made before #518
waits for a second manager from the migration on, and counts for past moments only from its
confirmation, like every own row. A destruction record waiting for its confirmation whose witness
counted only through such a row is refused at the confirmation, as #509 asks, and is made again
afterwards. Before migrating, these queries list the rows that wait:

```sql
SELECT a.public_id, a.lab_id, a.workplace_id, a.created_at
FROM labs_vrataccess a
WHERE a.user_id = a.granted_by_id AND a.confirmed_at IS NULL AND a.ended_at IS NULL;

SELECT t.public_id, t.lab_id, t.kind, t.trained_on
FROM labs_training t
WHERE t.user_id = t.recorded_by_id AND t.confirmed_at IS NULL AND t.withdrawn_at IS NULL;
```

**Seed data.** seed_dev and seed_e2e record the managers' own trainings and entries as before and
have a second manager confirm them: reg-deputy and e2e-manager, each a manager of the lab only for
the moment it confirms when it is not one already (labs.seeding).

Proof: `labs/tests/test_own_records.py::test_the_table_confirms_an_entry_exactly_when_the_service_does`,
`::test_the_table_confirms_a_training_exactly_when_the_service_does`,
`lineage/tests/test_destruction_guard_parity.py::test_the_tables_count_an_own_entry_and_an_own_training_as_the_service_does`,
`lineage/tests/test_destruction_confirm_parity.py::test_the_table_counts_an_own_entry_of_the_new_workplace_as_the_service_does`
and `users/tests/test_enrolment_code.py::test_the_table_takes_a_managers_code_exactly_when_the_service_does`
ask both sides for every state of a row and every standing of the person; the step-up is asked
in `users/tests/test_admin_step_up.py`. Each fails when its rule is put back alone, on either
side. The new and changed database functions are tested as the runtime role as well.

Migration impact: labs 0019 (columns and checks; backwards they go), labs 0020 (both guards
rebuilt from labs 0016, the VRAT guard with the hook of lineage 0026; backwards the 0016 guards),
lineage 0032 (the witness reads of lineage 0031 and 0030; backwards those guards), users 0016
(the enrolment code guard of users 0011 with the superusers' rule; backwards the 0011 guard) and
audit 0064 and 0065 (the reason constraint with the two confirmation events). Each rule, its
source, its code and its tests are in `docs/compliance.md`.

Limits: a lab with one manager cannot put that manager on its VRAT access list or count that
manager's own training; it names a second manager first. The confirmer is named through the
account, not by a name kept on the row. A new user's first password in the admin's add form
needs no fresh second factor: the account holds no privilege and enrols its first factor with a
code.
