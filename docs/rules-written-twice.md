# Rules written twice

This file lists the rules that are decided twice: once in Python, by a service, policy or selector, and once in the database, by a trigger, a constraint or a guard function. It is the inventory behind ADR 0010. It was read from develop `3bd58fb` on 2026-12-12, by reading code only. No tests were run. On 2026-12-14 the maintainer decided two of the drifts: the database refuses what Python refuses. #125 closes both, so the rows say what changes with it. On 2026-12-15 he decided the same for who confirms a shipment, and #417 closes it. #401 adds a twin, the packing of UN 3245, read from develop `70e1413`. #418 proves the shipment documents, with no difference found. #420 closes the witness's workplace and the permit of a destruction. #509 adds the rules a destruction's confirmation asks again, read from develop `55c74d4`. On 2026-12-26 he decided two access rules for both sides, and #508 adds them: a location grant ends with the deactivation, and a reset of a superuser or of a manager of another lab is for superusers. On 2026-12-26 and 2026-12-27 he decided three more access rules, and #518 adds the two the database holds: a second manager confirms a manager's own VRAT entry or training, which the witness of a VRAT destruction counts the same way, and the enrolment code of a superuser or of a manager of another lab is for superusers. On 2026-12-27 he decided that a correction on a measured register sheet waits for the lines above it, and on 2026-12-28 and 2026-12-30 the one exception, and #521 adds both to both sides. On 2026-12-25 he decided that the lab's permit is asked at the receipt of a deposit, and #455 adds it to both sides.

The rows come from four sources:

- the `Code` fields of the live R- rules in `docs/compliance.md`
- the 27 twins of the 2026-10-25 survey
- a pass over every function a guard calls
- a pass over every rule listed with only one side, looking for the side compliance.md does not name

Some rules have both sides named in compliance.md and are still not twins. For example, a service writes a row and the database keeps it frozen. Those are listed at the end. Each database place is the latest definition. For a function, that is the last migration that creates or rebuilds it. Lineage 0026 adds an anonymisation hook to seven guards in place.

Python paths are relative to `backend/cultures/`. Database places are `app migration object`.

Parity:

- `every-pair`: a test builds its cases from the Python source and asserts the database agrees on each case.
- `constant`: the constraint is built from the same Python constant, and `makemigrations --check` keeps the two in step.
- `examples`: each side has its own example tests. Nothing proves the two sides agree on every case.
- `one side`: only one side is tested.

## Counts

- Twins: 71.
- Regulated: 55.
- Every-pair parity: 17, of which 11 regulated.
- Constant parity: 5, of which 3 regulated.
- Examples or one side only: 49, of which 41 regulated.
- Drift: 9 places where the two sides differ today. In 8 of them Python is stricter than the database.

With #125 (parity tests for the shipment guards and the risk group, and two migrations):

- Every-pair parity: 21, of which 15 regulated.
- Examples or one side only: 45, of which 37 regulated.
- Drift: 7 places. In 6 of them Python is stricter than the database.

With #401 (a new twin, the packing of UN 3245) and #417 (who confirms a shipment, one migration):

- Twins: 72.
- Regulated: 56.
- Every-pair parity: 22, of which 16 regulated.
- Examples or one side only: 45, of which 37 regulated.
- Drift: 6 places. In 5 of them Python is stricter than the database.

With #418 (a parity test for the shipment documents, no migration):

- Twins: 72.
- Regulated: 56.
- Every-pair parity: 23, of which 17 regulated.
- Examples or one side only: 44, of which 36 regulated.
- Drift: 6 places. In 5 of them Python is stricter than the database.

With #419 (the list entry of a restriction, one migration):

- Every-pair parity: 25, of which 19 regulated.
- Examples or one side only: 42, of which 34 regulated.
- Drift: 5 places. In 4 of them Python is stricter than the database.

With #420 (the witness and the permit of a destruction, one migration):

- Every-pair parity: 25, of which 19 regulated. The two twins already counted there; their test now holds the cases it missed.
- Examples or one side only: 42, of which 34 regulated.
- Drift: 3 places. In 2 of them Python is stricter than the database.

With #509 (the rules at a destruction's confirmation, one migration):

- Twins: 73.
- Regulated: 57.
- Every-pair parity: 26, of which 20 regulated.
- Examples or one side only: 42, of which 34 regulated.
- Drift: 3 places, as before. The confirmation was a difference this inventory did not list, and #509 closes it.

With #509 and #508 together:

- Twins: 74.
- Regulated: 58.
- Every-pair parity: 28, of which 21 regulated.
- Examples or one side only: 41, of which 34 regulated.
- Drift: 3 places. In 2 of them Python is stricter than the database.

With #509, #508 and #518 together:

- Twins: 76.
- Regulated: 60.
- Every-pair parity: 31, of which 23 regulated. The enrolment code moves here from the examples.
- Examples or one side only: 40, of which 34 regulated.
- Drift: 3 places, as before.

With #521 (a correction on a measured register sheet, one migration):

- Twins: 77.
- Regulated: 61.
- Every-pair parity: 32, of which 24 regulated.
- Examples or one side only: 40, of which 34 regulated.
- Drift: 3 places, as before. The rule is new, and both sides get it in the same change.

With #455 (what the depositor states at the receipt, one migration of the guard):

- Twins: 78.
- Regulated: 62.
- Every-pair parity: 33, of which 25 regulated.
- Examples or one side only: 40, of which 34 regulated.
- Drift: 3 places, as before. The rule is new, and both sides get it in the same change.

## Twins

Regulated rules come first, ordered by risk: shipment, distribution, lineage and destruction, strains, permits, access. The rest follow.

| id | Rule | Python | Database | Reg. | Parity |
|---|---|---|---|---|---|
| R-SHIP-01 | Two people ship a regulated request, the confirmer is neither preparer, approver nor re-approver | `distribution/services/two_person.py:147 request_confirm_shipment` | distribution 0018 `distribution_shipment_guard` (body 0016); with #417 distribution 0025 | yes | examples: `distribution/tests/test_two_person.py::test_the_table_refuses_a_confirmation_by_the_preparer_or_the_approver`; every-pair with #417: `distribution/tests/test_shipment_guard_parity.py::test_the_table_refuses_a_confirmer_exactly_when_the_service_does` |
| `regulated-in-shipment` | Regulated means an active restriction | `strains/selectors.py:47 regulating_restrictions` | distribution 0018 `distribution_shipment_guard` (`ended_at IS NULL`, 0016:158) | yes | examples: `distribution/tests/test_two_person.py::test_the_table_refuses_a_regulated_shipment_without_a_preparation`; every-pair with #125: `distribution/tests/test_shipment_guard_parity.py::test_the_table_refuses_a_one_step_shipment_exactly_when_python_calls_the_strain_regulated` |
| `package-fields` | A confirmation repeats the preparation's package facts | `distribution/models.py:811 PACKAGE_FIELDS` | distribution 0018 `distribution_shipment_guard` (column list 0016:172) | yes | examples: `distribution/tests/test_two_person.py::test_the_table_refuses_a_confirmation_that_differs_from_the_preparation`; every-pair with #125: `distribution/tests/test_shipment_guard_parity.py::test_the_table_refuses_a_confirmation_that_changes_any_package_field` |
| R-SHIP-07 | Documents a shipment needs (`REGISTERED`) | `distribution/documents.py:89 REGISTERED`, `:153 needs` | distribution 0010 `distribution_shipment_documented`, `distribution_shipmentdocument_guard` | yes | examples: `distribution/tests/test_documents.py::test_at_commit_a_shipment_without_its_documents_is_refused`; every-pair with #418: `distribution/tests/test_shipment_documents_parity.py::test_the_table_asks_for_a_document_exactly_when_python_does` |
| R-SHIP-10 | Transport class a GMO package's records force | `distribution/policy.py:667 recorded_transport_class` | distribution 0016 `distribution_recorded_transport_class` | yes | every-pair: `distribution/tests/test_shipment.py::test_the_service_and_the_trigger_read_the_same_class_from_the_records` |
| R-SHIP-02 | A GMO line is never exempt, UN 3245 is for a GMO line only | `distribution/services/shipment.py:231 _check_gmo` | distribution 0016 `distribution_check_gmo_class`; with #125 distribution 0023 | yes | examples: `distribution/tests/test_shipment.py::test_the_table_refuses_a_gmo_package_the_records_do_not_allow`; every-pair with #125: `distribution/tests/test_shipment_guard_parity.py::test_the_table_refuses_a_gmo_class_exactly_when_the_service_does` |
| R-SHIP-04 | UN 3245 is packed to P904, and nothing else is (#401) | `distribution/services/shipment.py:74 _checked_class` | distribution 0024 `distribution_shipment_un3245_in_p904`, `distribution_shipmentpreparation_un3245_in_p904` | yes | examples: `distribution/tests/test_shipment.py::test_un_3245_is_packed_to_p904_and_to_nothing_else`, `::test_p904_is_refused_for_any_class_but_un_3245`, `::test_the_table_refuses_un_3245_off_p904`, `::test_the_table_refuses_p904_off_un_3245` |
| R-DIST-16 | A quarantine pest goes only to a recorded isolation facility | `distribution/policy.py:287 isolation_facilities` | distribution 0018 `distribution_isolation_facility_recorded` | yes | every-pair: `distribution/tests/test_policy.py::test_the_gate_and_the_trigger_agree_on_a_recorded_isolation_facility` |
| R-BORDER-01/04 | When a border notice may be recorded | `distribution/services/border.py:366`, `:392 UNDECIDED` | distribution 0022 `distribution_bordernotice_guard` | yes | one side (the import notice has one bare database test) |
| R-END-06 | A regulated destruction needs a second person | `lineage/services/destructions.py:141 required_for` | lineage 0023 `lineage_destructionrecord_guard` | yes | every-pair: `lineage/tests/test_destruction_guards.py::test_the_trigger_asks_a_second_person_exactly_when_python_does` |
| R-END-10 | A regulated destruction says how inactivation was verified | `lineage/services/destructions.py:279 _check_verification` | lineage 0023 `lineage_destructionrecord_guard` | yes | every-pair: `lineage/tests/test_destruction_guards.py::test_the_trigger_holds_each_kinds_rule_exactly_when_python_does` |
| R-END-07 | A VRAT destruction has a witness with access and training | `lineage/services/destructions.py:338 _witness_had_access` | lineage 0023 `lineage_destructionrecord_guard`; with #420 lineage 0030 `lineage_destructionvial_guard`, `lineage_vial_workplace` | yes | every-pair: same test (misses the workplace case); with #420: `lineage/tests/test_destruction_guard_parity.py::test_the_tables_take_a_witness_exactly_when_the_service_does`; with #518 lineage 0032 counts an own entry and an own training as `has_vrat_access` does: `::test_the_tables_count_an_own_entry_and_an_own_training_as_the_service_does`, `lineage/tests/test_destruction_confirm_parity.py::test_the_table_counts_an_own_entry_of_the_new_workplace_as_the_service_does` |
| R-END-08 | A VRAT or RAT is inactivated in the lab before a firm takes it | `lineage/services/destructions.py:322 _check_handover_rules` | lineage 0023 `lineage_destructionrecord_guard` | yes | every-pair: same test |
| R-END-09 | A quarantine pest is destroyed by its permit's method | `lineage/services/destructions.py:244 _permits_of_the_day`, `:255 _declaring_authorisation` | lineage 0023 `lineage_destructionrecord_guard`; with #420 lineage 0030, `lineage_permit_of_the_day` | yes | every-pair: same test (one permit only); with #420: `lineage/tests/test_destruction_guard_parity.py::test_the_table_takes_a_permit_exactly_when_the_service_does` |
| `destruction-not-recorder` | Witness and confirmer are not the recorder | `lineage/services/destructions.py:300`, `:597` | lineage `lineage_destructionrecord_witness_not_recorder`, `_confirmer_not_recorder` | yes | examples: `lineage/tests/test_destruction_guards.py::test_the_recorder_never_confirms_also_past_the_service` |
| R-END-05 | A record is confirmed once or entered in error once | `lineage/services/destructions.py:595`, `:670` | lineage 0023 `lineage_destructionrecord_guard` | yes | examples: `lineage/tests/test_destruction_guards.py::test_an_entry_in_error_is_once_and_then_nothing_changes` |
| R-END-05 | A confirmation asks the kinds' rules again, with the restrictions of the moment | `lineage/services/destructions.py:637 destruction_confirm` | lineage 0031 `lineage_destructionrecord_guard`, `lineage_declaring_permit` | yes | every-pair: `lineage/tests/test_destruction_confirm_parity.py::test_the_table_confirms_a_record_exactly_when_the_service_does` |
| R-END-03 | A vial is destroyed only through a record | `lineage/services/_shared.py:179 _transition` | lineage 0014 `lineage_vial_destroyed_by_record` | yes | examples: `lineage/tests/test_destruction_guards.py::test_a_vial_is_destroyed_only_with_its_record` |
| R-END-04 | A lost vial owes a police report if VRAT or RAT | `lineage/models.py:547 LOSS_REPORTED_KINDS` | lineage 0012 `lineage_viallossreport_guard` | yes | every-pair: `lineage/tests/test_loss_reports.py::test_the_trigger_and_the_service_agree_with_the_python_definition` |
| R-ESC-01 | An escape notice is owed for VRAT or quarantine pest | `lineage/models.py:591 ESCAPE_NOTIFIED_KINDS` | lineage 0020 `lineage_vialescapenotice_guard` | yes | every-pair: `lineage/tests/test_escape_notices.py::test_the_trigger_agrees_with_escape_due` |
| R-REG-08 | A closed book changes only by its handover | `lineage/services/register_book.py:147`, `:412` | lineage 0025 `lineage_registerbook_guard` | yes | examples: `lineage/tests/test_register_book.py::test_a_book_closes_with_every_line_signed_and_takes_no_record_after` |
| R-REG-07 | Statutory and keeper signatures are written once | `lineage/services/register_book.py:215`, `:315` | lineage 0025 `lineage_registerbookkeeper_guard`, `lineage_statutoryrepresentative_guard` | yes | examples: `lineage/tests/test_register_book.py::test_the_statutory_representative_signs_once_and_home_asks_until_then` |
| R-REG-04 | On a measured sheet a correction is written below signed lines only, or as a receipt when the first unsigned line is an issue, one at a time, with the stock that follows from the signed lines. On a closed sheet only that receipt | `lineage/services/register.py register_line_correct` | lineage 0033 and 0034 `lineage_registerline_guard` | yes | every-pair: `lineage/tests/test_register_correction_parity.py::test_the_table_takes_a_correction_exactly_when_the_service_does` |
| R-REG-05 | A line is signed once, a closed sheet takes no line but the correction of R-REG-04 (lineage 0034, #526) | `lineage/services/register.py:581`, `:699` | lineage 0025 `lineage_registerline_guard` | yes | examples: `lineage/tests/test_register.py::test_the_database_keeps_lines_as_written` |
| R-REG-02 | A unit's workplace is of its lab and set once | `storage/services.py:573 unit_set_workplace` | storage 0005 `storage_unit_workplace_guard` | yes | examples: `lineage/tests/test_register.py::test_a_workplace_and_a_units_workplace_are_set_once` |
| R-RET-01/02 | Anonymise only the name columns, after the keeping period | `lineage/services/retention.py:53 BOOK_FIELDS`, `:228 _expired_row` | lineage 0026 `lineage_anonymisation_only` | yes | examples: `lineage/tests/test_retention.py::test_the_guards_let_through_only_the_marker_on_a_record_past_its_period` |
| R-QEND-03 | An end notice names a quarantine permit and a strain of its lab | `lineage/services/quarantine_end.py:85` | lineage 0028 `lineage_quarantineendnotice_guard` | yes | none |
| R-KIND-09 | A strain is regulated while a restriction is active | `strains/selectors.py:47 regulating_restrictions` | strains 0018 `strains_strain_guard` | yes | every-pair: `strains/tests/test_deaccession.py::test_the_trigger_and_the_python_predicate_agree_on_regulated` |
| R-END-01 | A regulated strain is deaccessioned by two people | `strains/services/deaccession.py:204`, `:280` | strains 0018 `strains_strain_guard`, `strains_deaccessionproposal_second_person` | yes | examples: `strains/tests/test_deaccession.py::test_the_database_refuses_a_one_person_deaccession_of_a_regulated_strain` |
| R-END-02 | A quarantine pest states its final use | `strains/services/deaccession.py:128 _check_final_use` | strains 0018 `strains_strain_guard` | yes | examples: `strains/tests/test_deaccession.py::test_the_database_asks_a_quarantine_pest_for_its_final_use` |
| R-KIND-07 | A restriction ends by a second person's confirmation | `strains/services/restrictions.py:274` | strains 0005 `strains_restriction_guard`, `strains_endproposal_second_person` | yes | examples: `strains/tests/test_end_proposals.py::test_the_proposer_never_confirms_in_the_database_either` |
| R-KIND-10 | A restriction points at an entry of its own current list | `strains/services/_shared.py:326 _entry_of` | strains 0016 `strains_restriction_list_entry`; with #419 strains 0023 | yes | every-pair with #419: `strains/tests/test_list_entry_parity.py::test_the_table_refuses_a_list_entry_exactly_when_the_service_does` |
| R-KIND-11 | A dual-use entry also in decree 474/2002 needs that restriction | `strains/services/_shared.py:342 _require_cz_agent` | strains 0016 `strains_restriction_cz_agent` | yes | every-pair with #419: `strains/tests/test_list_entry_parity.py::test_the_table_asks_the_decrees_restriction_exactly_when_the_service_does` |
| R-RISK-09 | A risk group basis entry is in annex 7 and states the group | `biosafety/selectors.py:338 states_risk_group` | strains 0018 `strains_risk_group_entry_states` | yes | every-pair: `strains/tests/test_risk_group_basis.py::test_the_python_check_and_the_trigger_agree_on_which_entry_states_a_group` |
| R-RISK-06 | A risk group drops only by a second person | `strains/services/risk_group.py:197`, `:306` | strains 0018 `strains_strain_guard`, `strains_riskgroupproposal_second_person` | yes | examples: `strains/tests/test_risk_group_proposals.py::test_the_proposer_never_confirms_in_the_database_either` |
| R-RISK-08 | A risk group rises one step at a time | `strains/services/risk_group.py:198` | strains 0018 `strains_strain_guard` | yes | examples: `strains/tests/test_risk_group_proposals.py::test_the_database_lets_a_group_rise_one_step_at_a_time` |
| R-RISK-07 | A risk group states its basis and time | `strains/services/_shared.py:233 _check_basis` | strains 0018 `strains_strain_guard`, `strains_strain_risk_group_basis_with_time` | yes | examples: `strains/tests/test_risk_group_basis.py::test_the_database_asks_every_new_strain_what_its_group_rests_on` |
| R-RISK-01/02 | Risk group range | `strains/services/_shared.py:137` (1 to 3) | strains `strains_strain_risk_group_1_to_4`; with #125 strains 0022 `strains_strain_risk_group_1_to_3` | yes | examples (database tries 0 and 5 only); every-pair with #125: `strains/tests/test_models.py::test_the_table_refuses_a_risk_group_exactly_when_python_does` |
| R-KIND-02 | A dual-use reference matches `DUAL_USE_ENTRY` | `strains/services/_shared.py:187` | strains `strains_restriction_dual_use_entry` | yes | constant: `strains/tests/test_models.py::test_a_restriction_has_the_fields_of_its_kind` |
| R-KIND-03 | A dual-use restriction names its act | `strains/services/_shared.py:192` | strains `strains_restriction_act_iff_dual_use` | yes | constant: same test |
| R-KIND-04 | A GMO has category I to IV, no other kind has one | `strains/services/_shared.py:201` | strains `strains_restriction_category_iff_gmo` | yes | examples: same test |
| R-LIST-03 | A list entry gives only its own list's restriction | `biosafety/lists.py:219 _entry_values` | biosafety 0005 `biosafety_regulatorylistentry_guard` | yes | examples: `biosafety/tests/test_regulatory_lists.py::test_the_database_refuses_an_entry_that_does_not_fit_its_own_list` |
| R-PERMIT-08 | A permit covers only entries of its kind's list | `biosafety/services.py:192` | biosafety 0008 `biosafety_permitagent_guard` | yes | examples: `biosafety/tests/test_models.py::test_a_permit_covers_only_entries_of_the_list_of_its_kind_in_the_database` |
| R-PERMIT-08 | A receipt records what the depositor states, and a valid permit of the lab covers it (#455) | `deposits/services.py _checked_statement`, `_covered_entries` | deposits 0008 `deposits_deposit_statement`, `deposits_permit_covers` | yes | every-pair: `deposits/tests/test_statement_parity.py::test_the_table_reads_a_permit_exactly_as_the_service_does`, `::test_the_table_takes_an_entry_of_every_list_exactly_when_the_service_does`, `::test_the_table_wants_a_statement_exactly_when_the_service_does` |
| R-PERMIT-09 | A counted unit holds a whole quantity | `biosafety/services.py:216` | biosafety `biosafety_permitagent_counted_whole` | yes | constant: `biosafety/tests/test_models.py::test_the_database_refuses_a_quantity_that_cannot_be` |
| R-PERMIT-04 | Kind and issuer go together | `biosafety/models.py:82 ISSUER_OF` | biosafety `biosafety_labauthorisation_kind_issuer` | yes | examples: `biosafety/tests/test_models.py::test_each_kind_has_its_issuer_and_no_other_kind_is_a_permit` |
| `permit-destruction-method` | Only a quarantine permit declares a destruction method | `biosafety/services.py:267` | biosafety `biosafety_labauthorisation_destruction_method_of_kind` | yes | examples: `biosafety/tests/test_models.py::test_only_a_quarantine_permit_declares_a_destruction_method` |
| R-PERMIT-06 | Expiry and end are not before the start | `biosafety/services.py:272`, `:299` | biosafety `biosafety_labauthorisation_expires_after_start` | yes | examples: `biosafety/tests/test_models.py::test_the_expiry_is_not_before_the_start` |
| R-RAT-01 | A RAT notice covers only annex 2 entries | `biosafety/services.py:336` | biosafety 0010 `biosafety_ratnoticeagent_guard` | yes | examples: `biosafety/tests/test_rat_notice.py::test_the_database_keeps_a_notice_and_its_agents` |
| R-KHS-01 | A health notice covers group 2 to 4 | `biosafety/services.py:926` | biosafety `biosafety_healthnotice_group_2_to_4` | yes | one side |
| R-GMO-05 | A risk assessment adds only a category 1 GMO | `biosafety/services.py:759` | biosafety 0012 `biosafety_gmoorganism_guard` | yes | examples: `biosafety/tests/test_gmo_authorisation.py::test_the_database_adds_by_a_risk_assessment_only_category_1_to_a_notification` |
| R-GMO-01 | A GMO is at most its authorisation's category | `biosafety/services.py:546` | biosafety 0012 `biosafety_gmoorganism_guard` | yes | examples: same test |
| R-GMO-04 | A renewal is asked only of a permit in effect | `biosafety/services.py:810` | biosafety 0012 `biosafety_gmopermitrenewal_guard` | yes | examples: `biosafety/tests/test_gmo_authorisation.py::test_the_database_keeps_an_authorisation_its_gmos_and_renewals` |
| `own-workplace` | A notice or GMO authorisation names a workplace of its lab | `biosafety/services.py:363`, `:439`, `:639`, `:927` | biosafety 0010, 0012, 0014 guards | yes | examples for GMO and health notice, one side for RAT notice and designation |
| R-MASK-06 | A second manager confirms a location grant | `labs/services.py:456 location_grant_confirm` | labs `labs_locationgrant_second_person`, labs 0008 `labs_locationgrant_guard` | yes | examples: `labs/tests/test_location_grants.py::test_the_database_refuses_a_manager_confirming_their_own_grant` |
| R-MASK-03 end | An inactive person holds no open location grant (#508) | `labs/services.py:516 location_grants_end_for_users` | labs 0018 `labs_locationgrant_holder_deactivated` | yes | every-pair: `labs/tests/test_location_grants.py::test_the_table_refuses_a_deactivation_exactly_when_the_service_ends_a_grant` |
| R-ACCESS-02 | Only an active member goes on the VRAT list | `labs/services.py:598 vrat_access_grant` | labs 0016 `labs_vrataccess_guard` | yes | examples: `labs/tests/test_vrat_access.py::test_the_database_puts_only_an_active_member_on_the_list` |
| R-ACCESS-02 end | A departed or inactive person has no open entry | `labs/services.py:651 vrat_access_end_for_users` | labs 0006 `labs_vrataccess_holder_deactivated`, `labs_vrataccess_member_left` | yes | examples: `labs/tests/test_vrat_access.py::test_a_deactivation_past_the_service_with_an_open_entry_fails_at_commit` |
| R-ACCESS-06 | A VRAT entry names a workplace of its lab | `labs/services.py:600 vrat_access_grant` | labs 0016 `labs_vrataccess_guard` | yes | examples: `labs/tests/test_training.py::test_the_database_wants_a_workplace_of_the_entrys_lab` |
| R-ACCESS-07 | A training is recorded for an active member | `labs/services.py:754 training_record` | labs 0016 `labs_training_guard` | yes | examples: `labs/tests/test_training.py::test_the_database_keeps_a_training_and_changes_it_only_when_withdrawn` |
| R-ACCESS-01 confirm | A manager's own VRAT entry counts once another active manager of the lab confirmed it, once, while open (#518) | `labs/services.py vrat_access_confirm`, `labs/selectors.py entry_counts_at` | labs 0019 `labs_vrataccess_second_person`, `labs_vrataccess_confirmation_complete`; labs 0020 `labs_vrataccess_guard` | yes | every-pair: `labs/tests/test_own_records.py::test_the_table_confirms_an_entry_exactly_when_the_service_does` |
| R-ACCESS-07 confirm | A manager's own training counts once another active manager of the lab confirmed it, once, while the person is an active member (#518) | `labs/services.py training_confirm`, `labs/selectors.py COUNTED_TRAINING` | labs 0019 `labs_training_second_person`, `labs_training_confirmation_complete`; labs 0020 `labs_training_guard` | yes | every-pair: `labs/tests/test_own_records.py::test_the_table_confirms_a_training_exactly_when_the_service_does` |
| R-ACCESS-04 | A factor reset is decided by a manager, never the user, confirmed by another; for a superuser or a manager of another lab by superusers (#508) | `users/factors.py:524 _may_decide`, `:538 _needs_superusers` | users 0009 `users_factorreset_decider`; with #508 users 0013 `users_factorreset_by_superusers`, `users_factorreset_guard` | no | examples: `users/tests/test_factor_reset.py`; every-pair with #508: `users/tests/test_factor_reset.py::test_the_table_refuses_a_proposal_exactly_when_the_service_does`, `::test_the_table_refuses_a_confirmation_exactly_when_the_service_does` |
| R-ACCESS-05 | An enrolment code is issued by a decider, not the user, used once; for a superuser or a manager of another lab by superusers (#518) | `users/factors.py:515 _may_decide`, `:498`, `_needs_superusers` | users 0011 `users_enrolmentcode_guard`; with #518 users 0016 `users_enrolmentcode_guard` asks users 0015 `users_factorreset_by_superusers` | no | examples: `users/tests/test_enrolment_code.py`; every-pair with #518: `users/tests/test_enrolment_code.py::test_the_table_takes_a_managers_code_exactly_when_the_service_does` |
| `reason-required` | Event types that need a reason | `audit/events.py:92 _checked`, `audit/registry.py:44 reason_required_codes` | audit 0059 `audit_auditevent_reason_required` | no | constant (model state only) + examples: `audit/tests/test_events.py::test_the_database_refuses_an_invalid_event` |
| `request-edges` | Request status edges | `distribution/models.py:325 REQUEST_EDGES` | distribution 0008 `distribution_request_guard` | no | every-pair: `distribution/tests/test_request_states.py::test_the_trigger_allows_exactly_the_edges` |
| `class-and-basis` | A transport class rests on its own bases | `distribution/models.py:710 BASES` | distribution 0015 `distribution_shipment_class_and_basis` | no | constant: `distribution/tests/test_shipment.py::test_the_table_refuses_a_shipment_the_rules_refuse` |
| `vial-edges` | Vial status edges | `lineage/models.py:212`, `lineage/services/_shared.py:181` | lineage 0014 `lineage_vial_guard` | no | every-pair: `lineage/tests/test_vial_states.py::test_the_trigger_allows_exactly_the_edges` |
| R-END-11 | A destroyed strain's vials are never held again | `lineage/models.py:230 EDGES_MATERIAL_DESTROYED` | lineage 0014 `lineage_vial_guard` | no | every-pair: same test (final use partly) |
| `vial-entered-in-error` | Only a vial with no status change is entered in error | `lineage/services/_shared.py:187` | lineage 0014 `lineage_vial_guard` | no | examples: `lineage/tests/test_vial_states.py::test_a_vial_with_a_history_is_not_entered_in_error` |
| `not-in-a-box` | Statuses that take a vial out of its box | `lineage/models.py:250 NOT_IN_A_BOX` | lineage 0014 `lineage_vial_guard`, 0004 `lineage_placement_guard` | no | examples (the database test uses a literal copy) |
| `batch-edges` | Batch status edges | `lineage/models.py:122` | lineage 0006 `lineage_batch_guard` | no | every-pair: `lineage/tests/test_batch_states.py::test_the_trigger_allows_exactly_the_edges` |
| `batch-release` | Released only when every check kind passed | `lineage/models.py:399 PASSING` | lineage 0006 `lineage_batch_guard` | no | every-pair: `lineage/tests/test_checks.py::test_the_release_rule_for_every_combination` |
| `placement-in-box` | A vial sits inside its box's grid | `lineage/services/vials.py:89` | lineage 0004 `lineage_placement_guard` | no | examples |
| `storage-kind-spec` | Which unit kind holds which | `storage/models.py:79 KIND_SPEC`, `storage/services.py:242` | storage 0003 `storage_unit_path` | no | every-pair: `storage/tests/test_tree.py::test_the_trigger_refuses_every_pair_the_kind_spec_does_not_name` |
| `storage-same-lab` | A unit and its holder are in one lab | `storage/services.py:233 _check_parent` | storage 0003 `storage_unit_path` | no | examples: `storage/tests/test_tree.py::test_a_parent_in_another_lab_is_refused` |
| `deposit-edges` | Deposit status edges | `deposits/services.py:600 _locked_deposit` | deposits 0003 `deposits_deposit_guard` | no | examples (4 pairs): `deposits/tests/test_models.py::test_the_status_moves_only_forward_along_d8` |
| `medium-lab` | A strain's medium is of its lab | `growth/services.py:131 locked_growth` | growth 0002 `growth_medium_lab_guard` | no | one side |

## Drift

The sides differ today. "Python stricter" is the dangerous direction: a write outside the services does what the app refuses.

- **Python stricter, risk group 4:** `strains/services/_shared.py:137` refuses group 4. `strains_strain_risk_group_1_to_4` (`strains/models.py:240`) and `strains_riskgroupproposal_lowers` (`strains/models.py:585`) allow it. Closed in #125, see below.
- **Python stricter, entry required:** VRAT, RAT and quarantine pest restrictions need a list entry in Python (`biosafety/policy.py:169`, `:448`). `strains_restriction_list_entry` (strains 0016:46-51) asks for one only for dual use. Closed in #419 by strains 0023, with an every-pair test.
- **Python stricter, training for the VRAT list:** `labs/services.py:601` refuses a person without valid training. `labs_vrataccess_guard` (labs 0016) does not check training.
- **Python stricter, re-approver confirms:** `distribution/services/two_person.py:151` refuses a confirmer who decided a finding at an approve-again. `distribution_shipment_guard` compares only `request.decided_by` (0016:186). Closed in #417, see below.
- **Python stricter, UN 3245 without a GMO:** `distribution/services/shipment.py:239` refuses it. `distribution_check_gmo_class` returns early when no line is a GMO (0016:68). Closed in #125, see below.
- **Python stricter, ministry GMO notice:** `distribution/services/border.py:366` also refuses a domestic or non-GMO request. The guard checks only "not shipped" (0022:49).
- **Python stricter, witness workplace:** `lineage/services/destructions.py:338` wants the witness on the list of the vials' workplace. `lineage_destructionrecord_guard` (0023:79-90) takes any workplace of the lab, as its docstring says: the record is written before its vials, so the guard could not see them. Closed in #420, see below.
- **Python stricter, destruction permit:** `lineage/services/destructions.py:244` takes the permit in force that day, or else the latest one. The guard (0023:102-105) takes any earlier quarantine permit with the same method. Closed in #420, see below.
- **Python stricter by design, permit method:** `biosafety/services.py:263` requires a destruction method. The constraint accepts an empty method for rows recorded before #160 (`biosafety/models.py:104`).
- **Database stricter, diagnostic RAT (found by #419):** `biosafety/policy.py:435 require_notified` let a diagnostic RAT name a VRAT entry of decree 474/2002 Sb., which `strains_restriction_list_entry` refuses. Decided 2026-12-22: the service refuses it too, on the field `reference`. Closed in #419.
- **Agree today, held by literals:** `NOT_IN_A_BOX`, `KEEPS_MATERIAL`, `DUAL_USE_ORGANISM`, `LIST_RESTRICTIONS`, `ISSUER_OF`, `REGISTERED`, the `UNDECIDED` deposit statuses and the retention column lists are copied as SQL literals. No test reads the constant, except `REGISTERED`, which the parity test of #418 reads through `needs()`.
- **Closed by the decision of 2026-12-14 (ADR 0010), in #125:** strains 0022 replaces the CHECK with `strains_strain_risk_group_1_to_3`. The proposal constraint keeps 4, because the guard of strains 0018 holds a proposal's starting group to the strain's own. Distribution 0023 rebuilds `distribution_check_gmo_class` so that both shipment guards refuse UN 3245 when no line is a GMO. Both have every-pair tests, and each test fails when either side is loosened.
- **Closed by the decision of 2026-12-15 (ADR 0010), in #417:** distribution 0025 rebuilds `distribution_shipment_guard`, which refuses as the confirmer whoever decided a finding of the request, beside the approver and the preparer. The every-pair test holds every set of these roles, and it fails when any of the three checks is loosened on either side.
- **Closed by the decision of 2026-12-15 (ADR 0010), in #420:** lineage 0030 rebuilds `lineage_destructionvial_guard`, which asks a VRAT's witness on the list of the workplace each vial counts in (`lineage_vial_workplace`, the SQL of `register._resolve`), and `lineage_destructionrecord_guard`, which asks the permit of the day (`lineage_permit_of_the_day`). The every-case test fails when either side is loosened alone. Queries in ADR 0010 list older records.
- **Closed in #509 (ADR 0010: Python is the source):** `destruction_confirm` runs the kinds' rules again at a confirmation and refuses a record they no longer hold. The UPDATE branch of `lineage_destructionrecord_guard` checked only the shape of the confirmation. Lineage 0031 asks the same rules there, the witness's list of each vial's workplace and the permit the service declares (`lineage_declaring_permit`). The every-case test fails when either side is loosened alone. It reads only confirmations, so no older row is listed.
- **Stale comments:** `lineage/models.py:341` says the placement trigger is in migration 0005, but it is in 0004. The audit 0059 reason list equals `reason_required_codes()` today (57 codes). Nothing compares the live constraint with the function.

## Not twins

- **Frozen row** (the service writes the row, the database only keeps it): R-REG-01, R-SHIP-08, R-LIST-04, R-KIND-06, R-RAT-04, R-GMO-06, R-MASK-03, R-ACCESS-03.
- **Arbiter** (a unique constraint decides, the service maps the error): R-LIST-01, R-KIND-05, R-ACCESS-01.
- **Shape only** (the database checks the row's form, not the rule): R-DIST-05, R-DIST-15, R-DIST-02.
- **Python only:** R-SHIP-03, R-BORDER-03, R-DIST-03, R-DIST-14, R-REG-03, the "every line signed" part of R-REG-08, R-MATCH-02.
- **Data only:** R-QEND-04.
- **Database computes, Python verifies:** R-AUDIT-01, R-AUDIT-02, R-AUDIT-05. The hash chain columns are proven by `audit/tests/test_chain.py::test_every_column_of_a_chained_table_is_in_the_chain`.
- **Database only:** `lineage_destruction_complete`.
