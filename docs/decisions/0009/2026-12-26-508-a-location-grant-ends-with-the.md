# Addendum 2026-12-26: a location grant ends with the account, and superusers reset a superuser (#508)

Two access rules, decided by Mirek on 2026-12-26. Both are written in Python and in the database
(ADR 0010), each with a parity test.

- **A location grant ends when its user is deactivated** (R-MASK-03). `user_deactivate` and
  `users_deactivate` end every open grant of the person, proposed or confirmed, as they end the
  VRAT access and the keeper designation, under the same lab locks, each with its
  `location_grant_revoked` event and the reason "The account was deactivated.". Activating the
  account again brings no grant back: a new one is proposed and confirmed by two managers, as
  every grant is (#267). The deferred trigger `labs_locationgrant_holder_deactivated` (labs 0018)
  refuses at commit an inactive account with an open grant.
- **A superuser's factors, and those of a manager of another lab than the proposers', are
  reset by superusers** (R-ACCESS-04). In a lab, the proposal and the confirmation are refused
  with `reset_by_superusers` (422) when the person is a superuser or manages a lab other than the
  reset's; two different superusers then reset with a reset that names no lab (the admin page).
  Everyone else stays as before: two managers of a lab the person is a member of. A withdrawal
  stays with the managers of the reset's lab. `users_factorreset_guard` (users 0013) refuses the
  same proposals and confirmations; `users_factorreset_decider` is unchanged, because the
  enrolment codes read it too.

**Grants of accounts deactivated before.** labs 0018 ends them in a data migration, inside
`migration_audit`, with the same reason and one event each, so `audit_reconcile` reads the
change as the migration's. #417 and #419 left their old rows and listed them by a query, because
those rows record acts that are over (a shipment confirmed, a restriction recorded) and their
tables let nobody change them. An open grant is not a past act but a right still in force, and
its table has the step that ends it, the revocation. Ending it is what the rule asks, so the
migration does it. Before migrating, this query lists the grants it ends:

```sql
SELECT g.public_id, g.lab_id, g.confirmed_at IS NOT NULL AS confirmed
FROM labs_locationgrant g
JOIN users_user u ON u.id = g.user_id
WHERE NOT u.is_active AND g.revoked_at IS NULL;
```

**Resets proposed before.** The guard reads only the row being written, so no row fails the
migration. An open lab reset of a person who needs superusers can no longer be confirmed; a
manager of its lab withdraws it. This query lists them:

```sql
SELECT r.public_id, r.lab_id, r.created_at
FROM users_factorreset r
JOIN users_user u ON u.id = r.user_id
WHERE r.lab_id IS NOT NULL AND r.confirmed_at IS NULL AND r.withdrawn_at IS NULL
  AND (u.is_superuser OR EXISTS (SELECT FROM labs_membership m
       WHERE m.user_id = u.id AND m.role = 'manager' AND m.lab_id <> r.lab_id));
```

Proof: `labs/tests/test_location_grants.py::test_the_table_refuses_a_deactivation_exactly_when_the_service_ends_a_grant`
and `users/tests/test_factor_reset.py::test_the_table_refuses_a_proposal_exactly_when_the_service_does`,
`::test_the_table_refuses_a_confirmation_exactly_when_the_service_does` ask both sides for every
state of a grant and every standing of the person. Each fails when its rule is put back alone,
on either side.

Migration impact: labs 0018 (the trigger, then the fill; backwards the trigger goes and the ended
grants stay ended) and users 0013 (a function and the guard rebuilt from 0009; backwards the 0009
guard). Each rule, its source, its code and its tests are in `docs/compliance.md`.
