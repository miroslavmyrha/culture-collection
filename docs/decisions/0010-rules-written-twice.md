# 0010 Rules written twice in Python and the database

Date: 2026-10-25, brought up to date 2026-12-12, two drifts decided 2026-12-14, a third
2026-12-15
Status: accepted 2026-12-15 (#122)
Deciders: maintainer

## Context

The services decide every rule and give the user a reason. The database refuses what must never
be stored, whoever writes it: a bug, the admin, a script, raw SQL (ADR 0005, ADR 0009). So a rule
that guards regulated data or the history lives on both sides, and both sides are written by
hand. Only Django `CheckConstraint`s built from a shared constant come from one source, and
`makemigrations --check` in `check.sh` keeps them in step.

The inventory of 2026-12-12 (develop 3bd58fb) is [rules-written-twice.md](../rules-written-twice.md):
every twin with its Python place, its database place and the test that proves they agree. The
survey of 2026-10-25 found 27 twins. Since then permits, the register book, the GMO diary,
border notices, destruction records and retention guards added more:

| | Twins | Regulated |
|---|---|---|
| All | 71 | 55 |
| Every-pair parity test | 17 | 11 |
| Constraint built from the constant | 5 | 3 |
| Examples or one side only | 49 | 41 |

With #125 the shipment guards and the risk group range gain every-pair tests: 21 twins (15
regulated) have one, and 45 (37 regulated) rest on examples or one side. #401 adds a twin,
the packing of UN 3245 (R-SHIP-04), held by examples. With it and #417 (who confirms a shipment)
there are 72 twins (56 regulated): 22 (16 regulated) have an every-pair test and 45 (37 regulated)
rest on examples or one side. #418 gives the shipment documents their test: 23 (17 regulated) and
44 (36 regulated). With #419 it is 25 (19 regulated) and 42 (34 regulated). #420 changes no
count: its two twins had an every-kind test that missed the cases where the sides differ.

Drift in one direction fails closed: Python allows something new, the database refuses, a test
goes red. Drift in the other direction is the danger: Python is stricter, the database keeps the
looser rule, every test stays green, and a write outside the services does what the app refuses.
The inventory found 9 places where the sides differ today, 8 of them with Python stricter. Among
them: risk group 4 (refused by the service, allowed by the constraint), a list entry required for
VRAT, RAT and quarantine pest restrictions (the database asks it of dual use only), VRAT list
training (not in `labs_vrataccess_guard`), a re-approver confirming a shipment, and UN 3245 on a
request with no GMO line (found by the parity test of #125). Risk group 4 and UN 3245 are closed
by the decision of 2026-12-14 below, the re-approver by that of 2026-12-15. That left 6 places,
5 of them with Python stricter. #419 closes the list entry: 5 places, 4 of them with Python
stricter. #420 closes the witness's workplace and the permit of a destruction: 3 places, 2 of
them with Python stricter.

Nine more twins agree today only because two literals happen to match, with no test reading
both: `NOT_IN_A_BOX`, `KEEPS_MATERIAL`, `DUAL_USE_ORGANISM`, `LIST_RESTRICTIONS`, `ISSUER_OF`,
`REGISTERED`, the undecided deposit statuses, the retention column lists and the audit reasons
(`reason_required_codes()` and audit 0059, 57 codes each). Since #418 a test reads `REGISTERED`.

The live body of a guard is not always its latest `CREATE OR REPLACE`: distribution 0018 rebuilds
the shipment guards from the text of 0016, and lineage 0026 adds an anonymisation hook to seven
guards in place.

## Decision

1. **Python is the source of each rule.** A constant or a function names it: an edge table, a set
   of statuses, a predicate. The service uses it. The database follows it.

2. **The database keeps its guard where a wrong row is a legal or historical fault**: regulated
   material, distribution, lineage, audit, frozen rows (ADR 0005, 0009). Elsewhere the service
   alone is enough and no new trigger is added.

3. **How the database follows**: a single-row rule is a `CheckConstraint` built from the constant,
   so `makemigrations --check` fails when the constant changes without a migration. A trigger is
   for what a constraint cannot say: transitions, other rows, frozen rows. Its body in a
   migration stays a literal, never built from a live constant: an old migration must produce
   the same database forever. A change to the rule is a new migration that replaces the function.

4. **Proof: a parity test against the live database, generated from the Python source.** For a
   set or an edge table, every member and every pair. For a predicate over rows, every case the
   predicate tells apart. Each case asks both sides the same input: the service refuses it and
   the table refuses it, or neither does. A change to one side alone fails the test in either
   direction. A new parity test is proven by loosening each side once and seeing it fail.

5. **Order by risk.** Regulated twins first, and within them those where a wrong row leaves the
   collection or loses a record: shipment, distribution, destruction, restrictions, permits,
   access. A rule with no parity test gets one before its next change. A rule whose sides differ
   gets the parity test first, red where they differ, and the database is aligned in the same
   pull request, or the difference is written down as below.

6. **A rule that is stricter in Python on purpose says so**: a line in the inventory with the
   reason, written by the maintainer, and the parity test marks that case as a strict expected
   failure with the same reason. Without that line a difference is a fault.

7. **The inventory is kept by hand for now**: a change that adds or changes a twin changes its
   row. A registry read by an invariant test (each trigger in `pg_trigger` named by a rule or
   marked frozen-row) is deferred until the regulated twins have parity tests: it costs a file
   per app and proves only that a row exists, not that the sides agree.

## Decision of 2026-12-14: two drifts

The maintainer decided the first two drifts the parity work found: both are closed by a migration,
so the database refuses what Python refuses. Neither is Python stricter on purpose, so decision 6
does not apply to them.

- **Risk group 4.** The services refuse it at accession and on change (ADR 0009). Strains 0022
  makes the CHECK `strains_strain_risk_group_1_to_3`. The migration fails on a strain of group 4
  already in the table, which only a write past the services could have made. A person reads
  such a row first. A proposal's starting group is the strain's own (guard of strains 0018), so
  its constraint is left as it is.
- **UN 3245 for a GMO line only.** Distribution 0023 rebuilds `distribution_check_gmo_class`,
  which both shipment guards call on every INSERT, so a package of UN 3245 with no GMO line is
  refused by the table as by `_check_gmo`. Rows written before the migration are not read again.

Proof, as decision 4 asks: `strains/tests/test_models.py::test_the_table_refuses_a_risk_group_exactly_when_python_does`
(groups 0 to 6) and the GMO class cases of `distribution/tests/test_shipment_guard_parity.py`
(every class against every record shape, with and without a GMO line). The strict expected
failures that marked the UN 3245 drift are gone. Each test fails when either side is loosened
alone.

## Decision of 2026-12-15: who confirms a shipment

The maintainer accepted this ADR and decided the third drift the same way: the database refuses
what Python refuses. The service refuses as the confirmer the approver, the preparer and whoever
decided a finding of the request at a second approval (R-SHIP-01, #263). Distribution 0025
rebuilds `distribution_shipment_guard`, which knew only the first two, so the table refuses all
three (#417).

The guard reads only the row being written, and a shipment never changes, so the migration fails
on no existing row and no row is read again. This query lists the shipments a re-approver
confirmed, which only a write past the services could have made. A person reads them, nothing
rewrites them:

```sql
SELECT DISTINCT s.public_id, s.shipped_at
FROM distribution_shipment s
JOIN distribution_findingdecision d
  ON d.request_id = s.request_id AND d.decided_by_id = s.shipped_by_id
WHERE s.preparation_id IS NOT NULL;
```

Proof: `distribution/tests/test_shipment_guard_parity.py::test_the_table_refuses_a_confirmer_exactly_when_the_service_does`
gives the confirmer every set of the roles (approver, first and last re-approver, preparer) and
asks both sides. It fails when any of the three checks is loosened on either side.

## Decision of 2026-12-15: the list entry of a restriction

Decided the same way for R-KIND-10 (#419). The service writes a VRAT, a RAT or a quarantine pest
only with the entry of its list whose code is the reference, because a permit (#170) or a notice
(#181) covers the agent by that entry. Strains 0023 rebuilds `strains_restriction_list_entry`,
which asked this of dual use only.

The guard reads only a row being inserted, so the migration fails on no existing row. A
restriction recorded earlier in words stays and can end as before. Its strain can be shipped or
destroyed but takes no new work until a curator records the restriction again with its entry
(R-PERMIT-08, R-RAT-01). This query lists the active ones, nothing rewrites them:

```sql
SELECT s.accession_number, r.kind, r.reference, r.public_id
FROM strains_strainrestriction r
JOIN strains_strain s ON s.id = r.strain_id
LEFT JOIN biosafety_regulatorylistentry e ON e.id = r.list_entry_id
WHERE r.ended_at IS NULL AND r.kind <> 'gmo' AND e.code IS DISTINCT FROM r.reference;
```

Proof: `strains/tests/test_list_entry_parity.py`, every kind against no entry and an entry of
each list, and every dual-use entry against the decree's restrictions (R-KIND-11). It found one
case where the table was the stricter side: a diagnostic RAT that names a VRAT entry. The
maintainer decided on 2026-12-22 that the service refuses it too, on the field `reference`:
act 281/2002 Sb., § 17a(4) b) spares only a RAT the notice, and a VRAT needs the SÚJB permit of
§ 6(1).

## Decision of 2026-12-15: the witness and the permit of a destruction

Decided the same way for R-END-07 and R-END-09 (#420). The service wants a VRAT's witness on the
access list of each workplace the vials count in (#329) and takes the permit in force on the day
of the destruction, or else the last one started before it (Regulation (EU) 2019/829, Art. 5
(d)). `lineage_destructionrecord_guard` took a list of any workplace of the lab and any earlier
quarantine permit with the record's method. Its docstring calls the workplace a floor, not a
reading of the law: the record is written before its vials, so its guard could not see them, and
§ 14a(5) of act 281/2002 Sb. keeps the list per workplace. Lineage 0030 asks the workplace in
`lineage_destructionvial_guard`, as each vial joins its record, and the permit of the day in the
record's guard. Two helpers, `lineage_vial_workplace` and `lineage_permit_of_the_day`, are the
Python rules in SQL. A permit recorded before #160 without a method still refuses every
destruction.

The guards read only the rows being inserted, so the migration fails on no existing row. These
queries list the valid records only a write past the services could have made. A person reads
them, nothing rewrites them. The first reads each vial's workplace as its last place stands now,
so a unit given a workplace since the record was made can list a record that was right then:

```sql
SELECT DISTINCT r.public_id, r.destroyed_on
FROM lineage_destructionrecord r
JOIN lineage_destructionvial d ON d.record_id = r.id
CROSS JOIN LATERAL (SELECT lineage_vial_workplace(current_schema()::text, d.vial_id) AS place) w
WHERE r.status = 'valid' AND w.place IS NOT NULL
  AND EXISTS (SELECT FROM strains_strainrestriction s
      WHERE s.strain_id = r.strain_id AND s.kind = 'cz_vrat' AND s.created_at <= r.recorded_at
        AND (s.ended_at IS NULL OR s.ended_at > r.recorded_at))
  AND NOT EXISTS (SELECT FROM labs_vrataccess a
      WHERE a.lab_id = r.lab_id AND a.user_id = r.witness_id AND a.workplace_id = w.place
        AND a.created_at <= (r.destroyed_on + 1)::timestamp AT TIME ZONE 'Europe/Prague'
        AND (a.ended_at IS NULL
             OR a.ended_at > (r.destroyed_on + 1)::timestamp AT TIME ZONE 'Europe/Prague'));
```

The second reads the permits as they stand now, so a permit ended later on an earlier day can
list a record that was right then:

```sql
SELECT r.public_id, r.destroyed_on, a.permit_reference
FROM lineage_destructionrecord r
JOIN biosafety_labauthorisation a ON a.id = r.authorisation_id
WHERE r.status = 'valid'
  AND NOT lineage_permit_of_the_day(current_schema()::text, r.authorisation_id, r.lab_id,
      r.destroyed_on);
```

Proof: `lineage/tests/test_destruction_guard_parity.py`. Every restriction kind and none, against
the vials in one workplace, in two and in a unit of no workplace, and the witness on no list, on
either list, on both and on a list of another lab. Every method against every permit a record
could name (in force, through its last day, expired, ended, later, earlier with the method under
one of another, of another method, without a method, of another lab, the VRAT permit, none), in
thirteen sets of permits. It fails when either side is loosened alone. The queries run in
`lineage/tests/test_destruction_guard_migration.py`.

## Follow-up, by risk

One issue each. The first and the fifth are done in #125, the second in #417, the
third in #418, the fourth in #419, the sixth in #420.

1. Shipment guard (#125): "regulated" on a one-step shipment, the package facts and the GMO
   transport class, service against table. Found: UN 3245 with no GMO line passes the table.
   Closed there by distribution 0023 (decision of 2026-12-14).
2. Two-person roles at confirmation (R-SHIP-01): approver, re-approver through a finding
   decision, preparer. Found: the re-approver was refused by Python only. Done in #417 with
   distribution 0025 (decision of 2026-12-15).
3. Shipment documents (R-SHIP-07): `REGISTERED` and `needs()` against
   `distribution_shipment_documented`, every restriction kind and ABS scope. Done in #418, with
   the guard of a single document beside it: no difference found, no migration.
4. A restriction's list entry (R-KIND-10, R-KIND-11): every kind against each kind of entry. Found:
   the database asked an entry of dual use only. Done in #419 with strains 0023 (decision of
   2026-12-15).
5. Risk group range (R-RISK-01, R-RISK-02): decided 2026-12-14, done in #125 with strains 0022
   and a test of groups 0 to 6.
6. Destruction (R-END-03, R-END-07, R-END-09): vial status by regulated by record, the witness's
   workplace and the permit in force on the day. Found: the guard took a list of any workplace
   and any earlier permit with the method. Done in #420 with lineage 0030 (decision of
   2026-12-15). Vial status by regulated was already asked of both triggers for every kind.
7. VRAT access and grants (R-ACCESS-02, R-ACCESS-06, R-ACCESS-07, R-MASK-06): training is in
   Python only.
8. The literal pairs that agree today: one test each that reads both (`NOT_IN_A_BOX` first, with
   the fourth copy in the tests removed).

## Consequences

- A rule change is one constant plus one migration, and a test fails until both are in.
- The dangerous drift becomes a red test instead of a quiet gap, rule by rule as the follow-ups
  land. Until then 34 regulated twins rest on example tests (41 before #125).
- More tests, each exhaustive over a small set: seconds per rule, not minutes.
- The inventory is a document and can go stale. Revisit decision 7 when a twin is found missing
  from it.

## Alternatives considered

- **The database as the one source**: the service writes and maps the database error to a domain
  error. Rejected: the user gets the reason late, in the trigger's words, after locks; rules that
  need several reads (gates, `may_store`) do not fit a trigger.
- **Python only, drop the triggers**: rejected for regulated data and history (ADR 0005, 0009).
  The admin, scripts and bugs write too.
- **Generate trigger bodies from Python after migrate** (`post_migrate`, as the grants are): one
  source, but the SQL leaves the migration history, review sees no diff of the trigger, and a
  rollback has nothing to go back to. Kept as an option if parity tests prove too costly.
- **A registry file per app with an invariant test now**: deferred (decision 7).
- **Example tests only**: rejected, the inventory found live gaps of the dangerous kind.

## Open questions

- Which Python-only regulated rules get a database guard: `may_store` at placement and "only
  released distribution stock leaves" first.

## Sources

- Inventory: [rules-written-twice.md](../rules-written-twice.md), develop 3bd58fb, every
  `RunSQL` migration and the live function bodies, the `Code` fields of `docs/compliance.md`.
- Every-pair tests to copy: `lineage/tests/test_vial_states.py`, `test_batch_states.py`,
  `distribution/tests/test_request_states.py`, `storage/tests/test_tree.py`,
  `lineage/tests/test_destruction_guards.py`,
  `distribution/tests/test_shipment_guard_parity.py`,
  `lineage/tests/test_destruction_guard_parity.py`.
