# Compliance: regulated material

Every rule the app enforces about regulated material (VRAT and RAT agents, dual-use items,
Union quarantine pests, GMOs and risk groups), with what it rests on, where the code enforces it
and which tests prove it. Then the legal duties the app does not enforce yet, with their issues,
and the questions put to an authority that are still open.

## How to read this document

Each rule has a stable id, `R-<area>-<nn>`, and these fields:

- **Kind**: one of
  - `law`: a legal text puts the duty on the collection, and the code enforces it;
  - `law in part`: part of the rule is such a duty, the rest is a choice of our own (both are
    named);
  - `own control`: no legal text read puts this duty on the collection. The source is an ADR, a
    guidance document, the practice of other collections, or another party's legal duty the app
    checks;
  - `not verified`: the rule rests on a text that was not read in the original (only through a
    study or a summary), so no sentence of it is quoted as fact.
- **Source**: the act or regulation and its section, or the ADR or guidance.
- **Quote**: the sentence in the original language, copied from the official text. Required for
  `law` and `law in part`. Czech quotes come from the consolidated texts of e-Sbírka (act
  281/2002 Sb. in force from 2022-02-01, act 78/2004 Sb. from 2025-07-01, act 326/2004 Sb. from
  2025-04-01, decree 474/2002 Sb. from 2026-01-01, decree 209/2004 Sb. from 2020-01-01), with the
  space the export puts before a comma after a link removed. EU quotes come from the texts on
  EUR-Lex: Directive 2000/54/EC, Regulation (EU) 2016/2031, Implementing Regulation (EU) 2019/829,
  Regulation (EU) 2021/821 and Delegated Regulation (EU) 2025/2003.
- **English**: a translation of a Czech quote.
- **Code**: where the rule is enforced, as `path::symbol` (a function, class or constant of that
  file) or `path::"text"` (a database constraint or trigger named in a string of that file,
  usually a migration).
- **Tests**: the tests that prove the rule, as `path::test_name`.
- **Gate codes**: the codes of `distribution.policy.gate_codes()` the rule answers with.
- **Limits**: where the rule is weaker or wider than its source, with the issue that closes it.

Only backend tests are named. The server enforces every rule here, in a service, a constraint or
a trigger. The screens explain the rules and hide actions that would be refused, and their tests
live with the screens.

## How this document is kept true

`backend/cultures/core/tests/test_compliance.py` reads this file and fails when:

- a rule names a code path or symbol that does not exist;
- a rule names a test that does not exist, or a test that does not carry the rule's id;
- a test carries a rule id (`@pytest.mark.rule("R-...")`) that has no rule here, or carries the
  id of a rule that does not name it;
- a rule of kind `law` or `law in part` has no quoted sentence;
- an id appears twice;
- a gate code of `distribution.policy.gate_codes()` is in no rule and not in the list of gates
  that are not about regulated material, or a listed gate code does not exist;
- a duty or a rule that breaks a source names no issue (write `none` when there is none).

The test reads the source files, it does not import the tests, so it runs in a second. In the
development container `docs/` is mounted read-only at `/docs` (`compose.yaml`).

To change a rule: change the code and its tests, then the rule here, in the same commit. To add
one: give it the next free id of its area (ids are never reused), write its fields, and mark each
test that proves it with `@pytest.mark.rule("<id>")` (one marker may carry several ids). A rule
that ends keeps its heading with Kind `own control` and the line "Ended: <date>, <why>", or moves
to the duties when the law still asks it. A duty that gets built becomes a rule and leaves the
duties. An answer from an authority is written into its question with the day and the reference,
and the rules and duties it decides are changed in the same commit.

## Rules enforced

### The official lists

#### R-LIST-01 Each official list is held as a reading of its source, with its version, its dates and its checksums

- Kind: own control
- Source: ADR 0009, amendment 2026-11-08 (#169). The five lists are legal texts (decree
  474/2002 Sb. Annexes 1 and 2, government order 361/2007 Sb. Annex 7, Regulation (EU) 2021/821
  Annex I, Implementing Regulation (EU) 2019/2072 Annex II, and since #401 the table of
  ADR 2025, 2.2.62.1.4.1, read from the Czech text of the Ministry of Transport, which is not
  yet officially published, by `tools/fetch_regulatory_lists.py adr-file`, loaded by migration
  biosafety 0019); that the app holds each reading of
  one with its source URL, version, version date, fetch date and two checksums, and that a
  changed data file is a new reading with the one before it kept, is our own control.
- Code: `backend/cultures/biosafety/models.py::RegulatoryList`, `backend/cultures/biosafety/lists.py::load`, `backend/cultures/biosafety/lists.py::load_one`, `backend/cultures/biosafety/management/commands/load_regulatory_lists.py::Command`, `backend/cultures/biosafety/migrations/0006_official_lists.py::load`, `backend/cultures/biosafety/models.py::"biosafety_regulatorylist_one_current"`
- Tests: `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_migration_loaded_every_list_with_its_source_and_its_checksums`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_lists_are_there_for_a_test_that_works_in_a_real_transaction`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_loading_the_same_files_again_changes_nothing`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_command_loads_the_lists_and_says_what_it_did`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_a_changed_data_file_is_a_new_version_and_the_one_before_it_steps_down`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_a_newer_list_loaded_by_the_command_is_one_event_with_the_version_and_the_checksums`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_one_reading_of_a_list_is_current_and_one_row_per_file`
- Limits: the lists are held, and nothing reads them yet: a strain's restrictions and its risk
  group are still typed by hand (#169, the boxes after the first). The reading a version ships
  is loaded by migration 0006 and records no audit event: its own row is the record, with the
  source, the version, the load time and both checksums, and nothing can change it. A newer
  list loaded by the command records one.

#### R-LIST-02 A data file is loaded only with the SHA-256 its manifest records

- Kind: own control
- Source: ADR 0009, amendment 2026-11-08 (#169). `tools/fetch_regulatory_lists.py` writes the
  data files and `manifest.json` with the SHA-256 of each file; the loader computes it again and
  refuses a file the manifest does not confirm, so an edited list cannot enter the app as if it
  came from the source.
- Code: `backend/cultures/biosafety/lists.py::read_list`, `backend/cultures/biosafety/lists.py::read_manifest`, `backend/cultures/biosafety/lists.py::ListDataError`
- Tests: `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_a_data_file_whose_checksum_the_manifest_does_not_confirm_is_not_loaded`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_command_reports_a_data_file_it_cannot_read`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_a_data_file_that_is_not_the_list_the_manifest_names_is_refused`
- Limits: the manifest sits in the same repository as the files, so the pair proves that the
  file is the one the fetch wrote, not that the source said it. What the source said is the
  SHA-256 of the fetched text on the reading's row, which only a new fetch can check (#187).

#### R-LIST-03 An entry carries what its own list says: its restriction, a risk group only from annex 7, and a name only where its name yields one

- Kind: law in part
- Source: government order 361/2007 Sb., Annex 7, Part A, the sentence before table 1 (the
  consolidated text in force from 2026-09-01, e-Sbírka, SHA-256
  6dd28ebb7fede464528d766d7dd58d066281a6a7fac6ccca99a76c7eb251d64c, the version
  `backend/cultures/biosafety/data/manifest.json` records). The law is why an entry whose group
  the annex does not state carries none: no group follows from a row that gives none. Which
  restriction each list gives, and the narrow rule that derives a scientific name to match a
  taxon against, are our own (ADR 0009, amendment 2026-11-08, #169).
- Quote: „Biologické činitele, které nebyly zařazeny do skupin 2 až 4 seznamu, nejsou automaticky zařazeny do skupiny 1.“
- English: Biological agents that have not been classified into groups 2 to 4 of the list are
  not automatically classified into group 1.
- Code: `backend/cultures/biosafety/models.py::LIST_RESTRICTIONS`, `backend/cultures/biosafety/lists.py::match_of`, `backend/cultures/biosafety/lists.py::_entry_values`, `backend/cultures/biosafety/models.py::"biosafety_regulatorylistentry_match_name_with_scope"`, `backend/cultures/biosafety/migrations/0005_regulatory_list_guards.py::"an entry gives the restriction its own list gives"`, `backend/cultures/biosafety/migrations/0005_regulatory_list_guards.py::"only annex 7 of government order 361/2007 Sb. states a risk group"`
- Tests: `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_each_entry_carries_what_its_own_list_says_and_nothing_else`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_every_match_name_is_a_lower_case_scientific_name_with_its_scope`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_a_name_yields_its_scientific_name_or_none_at_all`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_a_match_name_never_comes_from_a_part_of_a_word`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_database_refuses_an_entry_that_does_not_fit_its_own_list`
- Limits: 762 of the 1061 entries yield a name to match, and 51 of the 125 entries of decree
  474/2002 Sb., because the data file's `scientific_name` field holds the item number rather
  than a name (the `<var>` element of the e-Sbírka text marks the number) and the Czech item
  text is prose. An entry with no match name suggests nothing. A corrected parser is a new fetch
  and a new data file (#187). The common name of a virus ("Rift Valley fever virus", "Porcine
  Teschovirus") yields no name: its first word is no genus (#242), so 6 entries of the decree and
  13 of the dual-use annex suggest nothing rather than every taxon that starts with that word. A
  match name is derived when a reading is loaded, so a reading loaded before this change keeps the
  names it was loaded with until its file is loaded again.

#### R-LIST-04 No screen, no API, no admin page and no app write edits an official list

- Kind: own control
- Source: ADR 0009, amendment 2026-11-08 (#169): a reading of a list says what a legal text
  said on a day. An editable copy would be a classification of our own wearing the law's name.
- Code: `backend/cultures/biosafety/migrations/0005_regulatory_list_guards.py::"an entry of an official list is never edited"`, `backend/cultures/biosafety/migrations/0005_regulatory_list_guards.py::"a reading of an official list is never edited"`, `backend/cultures/biosafety/migrations/0005_regulatory_list_guards.py::"a reading that was replaced does not become current again"`, `backend/cultures/biosafety/migrations/0005_regulatory_list_guards.py::"an entry is added to the current reading of its list"`, `backend/cultures/audit/roles.py::APP_ROLE_GRANTS`
- Tests: `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_no_api_and_no_admin_page_writes_a_list`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_database_refuses_to_edit_an_entry_of_a_list`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_database_refuses_to_delete_an_entry_or_a_list`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_database_refuses_every_change_of_a_list_but_stepping_down`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_database_refuses_an_entry_of_a_list_that_was_replaced`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_runtime_role_cannot_edit_or_delete_a_list`
- Limits: the migration role, which runs `migrate`, owns the tables and is not held by the
  guards, as everywhere else (ADR 0005).

### Classification of a strain

#### R-KIND-01 A strain carries any number of restrictions of five kinds

- Kind: own control
- Source: ADR 0009, Context: the kinds name the lists a strain can be on (decree 474/2002 Sb.
  Annexes 1 and 2, Regulation (EU) 2021/821 Annex I, Implementing Regulation (EU) 2019/2072 Annex
  II, act 78/2004 Sb.). Which lists the app models is a scope choice.
- Code: `backend/cultures/biosafety/models.py::RestrictionKind`, `backend/cultures/strains/models.py::"strains_restriction_kind_valid"`
- Tests: `backend/cultures/strains/tests/test_models.py::test_a_restriction_has_the_fields_of_its_kind`, `backend/cultures/strains/tests/test_models.py::test_restrictions_of_the_right_shape_are_stored`
- Limits: every restriction is typed by a person, and the taxon is not consulted (#169, the
  boxes after the second). A dual-use restriction now points at the Annex I entry it names
  (R-KIND-10), and so do a VRAT, a RAT and a quarantine pest at the entry of their list.

#### R-KIND-02 A dual-use restriction names an entry of 1C351, 1C353 or 1C354

- Kind: own control
- Source: Regulation (EU) 2021/821, Annex I, entries 1C351 (human and animal pathogens and
  toxins), 1C353 (genetic elements and genetically modified organisms), 1C354 (plant pathogens).
  The pattern is a data rule of our own.
- Code: `backend/cultures/strains/models.py::DUAL_USE_ENTRY`, `backend/cultures/strains/services/_shared.py::check_restriction`, `backend/cultures/strains/models.py::"strains_restriction_dual_use_entry"`
- Tests: `backend/cultures/strains/tests/test_models.py::test_a_restriction_has_the_fields_of_its_kind`
- Limits: the pattern accepts entries the annex does not have: 1C351.b reads "b. Not used;" in
  Annex I as replaced by Delegated Regulation (EU) 2025/2003. Since #169 the entry itself is the
  arbiter (R-KIND-10), which refuses such a reference before the pattern is reached, so the
  pattern is the first line and no longer the only one. Issue: none

#### R-KIND-03 A dual-use restriction names the delegated act its annex was read in

- Kind: own control
- Source: ADR 0009, Decision: Annex I of Regulation (EU) 2021/821 is replaced by a delegated act
  about once a year, so an entry is only meaningful with the act it was read in.
- Code: `backend/cultures/strains/models.py::EU_ACT`, `backend/cultures/strains/services/_shared.py::check_restriction`, `backend/cultures/strains/models.py::"strains_restriction_act_iff_dual_use"`
- Tests: `backend/cultures/strains/tests/test_models.py::test_a_restriction_has_the_fields_of_its_kind`

#### R-KIND-04 A GMO restriction has a category of risk I to IV, no other kind has one

- Kind: law
- Source: act 78/2004 Sb., § 15(1), § 16(2)
- Quote: „Výsledkem hodnocení rizika je v případě uzavřeného nakládání zařazení tohoto nakládání do jedné z kategorií rizika uvedených v příloze č. 3 k tomuto zákonu.“
- English: The result of the risk assessment of a contained use is its classification into one
  of the categories of risk of Annex 3 of this act (§ 16(2) names the first to fourth category).
- Code: `backend/cultures/strains/services/_shared.py::check_restriction`, `backend/cultures/strains/models.py::"strains_restriction_category_iff_gmo"`
- Tests: `backend/cultures/strains/tests/test_models.py::test_a_restriction_has_the_fields_of_its_kind`, `backend/cultures/strains/tests/test_models.py::test_restrictions_of_the_right_shape_are_stored`

#### R-KIND-05 One active restriction per strain, kind and entry

- Kind: own control
- Source: a data rule of our own.
- Code: `backend/cultures/strains/models.py::ACTIVE_RESTRICTION_UNIQUE`, `backend/cultures/strains/services/restrictions.py::strain_restriction_add`
- Tests: `backend/cultures/strains/tests/test_models.py::test_one_active_restriction_of_a_kind_and_entry_per_strain`, `backend/cultures/strains/tests/test_services.py::test_a_restriction_twice_is_a_field_error`, `backend/cultures/strains/tests/test_services.py::test_a_restriction_twice_says_so`

#### R-KIND-06 A restriction is never deleted and ends once, with a reason

- Kind: own control
- Source: ADR 0009 (history is kept). Decree 474/2002 Sb. § 5(2) a) asks the same of the
  register book, not of a classification.
- Code: `backend/cultures/strains/migrations/0005_end_proposal_audit_and_guards.py::"strains_restriction_guard"`, `backend/cultures/strains/models.py::"strains_restriction_end_has_reason"`
- Tests: `backend/cultures/strains/tests/test_models.py::test_a_restriction_only_ends_once`, `backend/cultures/strains/tests/test_services.py::test_a_restriction_ends_once`

#### R-KIND-07 A restriction ends only by two people: a proposal and a confirmation by another manager

- Kind: own control
- Source: ADR 0009, amendment 2026-10-24 (#105). No law read asks it.
- Code: `backend/cultures/strains/services/restrictions.py::strain_restriction_end_propose`, `backend/cultures/strains/services/restrictions.py::strain_restriction_end_confirm`, `backend/cultures/strains/services/restrictions.py::ConfirmOwnEndProposal`, `backend/cultures/strains/migrations/0010_confirmed_proposal_outcome.py::"strains_endproposal_confirmed"`
- Tests: `backend/cultures/strains/tests/test_end_proposals.py::test_nobody_confirms_their_own_proposal`, `backend/cultures/strains/tests/test_end_proposals.py::test_a_restriction_ends_only_at_a_confirmed_proposal`, `backend/cultures/strains/tests/test_end_proposals.py::test_the_runtime_role_cannot_confirm_an_end_that_did_not_happen`, `backend/cultures/strains/tests/test_end_proposals.py::test_a_curator_alone_no_longer_lets_a_vrat_out_of_its_rules`

#### R-KIND-08 A restriction is added by one person who manages strains, with a reason

- Kind: own control
- Source: our own. Adding a restriction only tightens the rules, so one person suffices, while
  its end takes two (R-KIND-07).
- Code: `backend/cultures/strains/services/restrictions.py::strain_restriction_add`
- Tests: `backend/cultures/strains/tests/test_services.py::test_a_curator_adds_a_restriction_and_it_ends_by_two_people`, `backend/cultures/strains/tests/test_services.py::test_the_events_of_a_restriction_hold_it_whole`

#### R-KIND-10 A restriction points at the entry of its official list, and a dual-use reference is one Annex I holds

- Kind: own control
- Source: ADR 0009, amendment 2026-11-08 (#169). The Annex I entry codes of Regulation (EU)
  2021/821 are the annex's own, so a dual-use reference is checked against the list the app
  holds (R-LIST-01) and is nothing else. A VRAT and a quarantine pest need their entry since
  #170, where a permit must cover them (R-PERMIT-08), and a RAT since #181, where a notice must
  name it (R-RAT-01). The database asks the same of all four since #419. An entry of decree
  474/2002 Sb. gives one restriction, so a RAT does not name a VRAT entry, also as a diagnostic
  culture (act 281/2002 Sb., § 17a(4) b) spares only a RAT the notice; Mirek's decision of
  2026-12-22). A GMO is on no list.
- Code: `backend/cultures/biosafety/selectors.py::list_entry`, `backend/cultures/biosafety/selectors.py::ENTRY_REQUIRED`, `backend/cultures/strains/services/_shared.py::_entry_of`, `backend/cultures/strains/services/_shared.py::DualUseEntryUnknown`, `backend/cultures/strains/services/_shared.py::EntryOfAnotherKind`, `backend/cultures/strains/migrations/0023_restriction_entry_required.py::"a dual-use restriction names an entry Annex I of Regulation (EU) 2021/821 holds"`, `backend/cultures/strains/migrations/0023_restriction_entry_required.py::"a restriction points at an entry of the current reading of its own list"`, `backend/cultures/strains/migrations/0023_restriction_entry_required.py::"a VRAT, a RAT and a quarantine pest name the entry of their list"`
- Tests: `backend/cultures/strains/tests/test_list_entries.py::test_a_dual_use_restriction_points_at_the_annex_entry_it_names`, `backend/cultures/strains/tests/test_list_entries.py::test_a_dual_use_reference_annex_i_does_not_hold_is_refused`, `backend/cultures/strains/tests/test_list_entries.py::test_the_database_refuses_a_dual_use_row_with_no_entry`, `backend/cultures/strains/tests/test_list_entries.py::test_the_database_refuses_an_entry_that_is_not_the_reference`, `backend/cultures/strains/tests/test_list_entries.py::test_the_database_refuses_an_entry_of_another_list`, `backend/cultures/strains/tests/test_list_entries.py::test_the_database_refuses_an_entry_on_a_gmo`, `backend/cultures/strains/tests/test_list_entries.py::test_a_gmo_keeps_no_entry_and_a_regulated_agent_in_words_is_refused`, `backend/cultures/strains/tests/test_list_entries.py::test_a_vrat_reference_that_is_an_entry_code_of_the_decree_gets_its_entry`, `backend/cultures/strains/tests/test_list_entries.py::test_a_rat_that_names_a_vrat_entry_is_refused_on_its_reference`, `backend/cultures/strains/tests/test_list_entry_parity.py::test_the_table_refuses_a_list_entry_exactly_when_the_service_does`, `backend/cultures/strains/tests/test_list_entry_parity.py::test_both_sides_refuse_the_entry_of_a_replaced_reading`, `backend/cultures/strains/tests/test_restriction_entry_migration.py::test_an_older_restriction_in_words_is_listed_until_it_ends`
- Limits: the rule binds every restriction written from now on. A restriction recorded before
  this keeps no entry, and none is filled in after the fact, because a restriction changes by
  nothing but ending (R-KIND-06). The query in ADR 0010 lists the active ones. A reference the
  current reading of its list does not hold stops being writable, so a strain whose entry a later
  reading drops keeps the restriction it has and the end of it is R-KIND-07. Issue: none

#### R-KIND-11 A dual-use entry of 1C351.a, 1C351.c, 1C351.e or 1C354 that decree 474/2002 Sb. also lists needs that restriction

- Kind: own control
- Source: ADR 0009, amendment 2026-11-08 (#169). The two lists name the same organisms under
  two acts: Annex I of Regulation (EU) 2021/821 for export control, annexes 1 and 2 of decree
  474/2002 Sb. for the duties of act 281/2002 Sb. No text read says one follows from the other,
  so the rule is the collection's own: a strain recorded as the dual-use item and not as the
  highly risky or risky agent would be out of the permit gate (R-PERMIT-01), the distribution
  gates (R-DIST-04, R-DIST-05) and the register entry (R-SHIP-07).
- Code: `backend/cultures/biosafety/selectors.py::also_a_cz_agent`, `backend/cultures/biosafety/selectors.py::DUAL_USE_ORGANISM`, `backend/cultures/strains/services/_shared.py::_require_cz_agent`, `backend/cultures/strains/services/_shared.py::RestrictionRequiredByEntry`, `backend/cultures/strains/services/restrictions.py::_check_end_allowed`, `backend/cultures/strains/services/_shared.py::RestrictionHeldByDualUse`, `backend/cultures/strains/migrations/0016_restriction_list_entry_guards.py::"a dual-use entry decree 474/2002 Sb. also lists needs its own restriction"`
- Tests: `backend/cultures/strains/tests/test_list_entries.py::test_a_dual_use_entry_the_decree_also_lists_needs_that_restriction`, `backend/cultures/strains/tests/test_list_entries.py::test_the_dual_use_restriction_is_taken_once_the_decrees_restriction_is_there`, `backend/cultures/strains/tests/test_list_entries.py::test_one_accession_may_record_both_restrictions_at_once`, `backend/cultures/strains/tests/test_list_entries.py::test_an_accession_of_the_dual_use_entry_alone_is_refused`, `backend/cultures/strains/tests/test_list_entries.py::test_the_database_asks_for_the_decrees_restriction_at_the_commit`, `backend/cultures/strains/tests/test_list_entries.py::test_the_database_takes_both_restrictions_in_one_transaction`, `backend/cultures/strains/tests/test_list_entries.py::test_a_dual_use_entry_the_decree_does_not_list_asks_for_nothing`, `backend/cultures/strains/tests/test_list_entries.py::test_the_decrees_restriction_does_not_end_while_the_dual_use_entry_asks_for_it`, `backend/cultures/strains/tests/test_list_entries.py::test_a_dual_use_entry_of_another_strain_holds_nothing`, `backend/cultures/strains/tests/test_list_entries.py::test_an_ended_dual_use_entry_holds_nothing`, `backend/cultures/strains/tests/test_list_entries.py::test_a_dual_use_entry_holds_only_the_restriction_of_its_own_agent`, `backend/cultures/strains/tests/test_list_entry_parity.py::test_the_table_asks_the_decrees_restriction_exactly_when_the_service_does`, `backend/cultures/strains/tests/test_list_entry_parity.py::test_both_sides_pair_the_entries_by_name_and_scope_in_the_current_reading`, `backend/cultures/strains/tests/test_list_entry_parity.py::test_the_table_holds_the_decrees_restriction_exactly_when_the_service_does`
- Limits: the two entries are paired when they derive the same scientific name at the same scope
  (R-LIST-03), which pairs 46 of the entries of this version's lists: 32 as a VRAT and 14 as a
  RAT. An entry with no derived name pairs with nothing, and a genus-wide entry of the decree
  does not pair with a species entry of Annex I (no such pair exists in this version, so the
  case is not built and not tested). Only a dual-use restriction asks for its counterpart: a
  VRAT or RAT restriction does not ask for the dual-use one, because the export duty falls on
  the exporter and not on holding the strain. Issue: none

#### R-KIND-12 A strain imported from a former catalogue passes the checks of a strain entered by hand, and its restrictions name entries of their lists

- Kind: own control
- Source: #70, decided by the collection on 2026-11-25. A strain comes from an accepted deposit
  (ADR 0008, amendment of 2026-10-19), so each row of the file is a deposit received, checked and
  accepted through the same services, and passage 0 comes from that deposit. A row the lab could
  not enter by hand is an error, and one error imports nothing. What a person typed into the
  former catalogue was never checked here, so a restriction other than a GMO must name the code
  of an entry of its list, as a person entering it by hand does (R-KIND-10). Missing terms are the
  safe ones: every use on request, ABS scope unknown. The import is one audit event with the
  file's SHA-256, the rows and a reason, and only a manager makes it.
- Code: `backend/cultures/deposits/catalogue.py::_restriction`, `backend/cultures/deposits/catalogue.py::_accept`, `backend/cultures/deposits/catalogue.py::catalogue_check`, `backend/cultures/deposits/catalogue.py::catalogue_import`, `backend/cultures/labs/permissions.py::Perm`
- Tests: `backend/cultures/deposits/tests/test_catalogue.py::TestImport::test_a_clean_file_imports_every_row_as_an_accepted_deposit_with_passage_0`, `backend/cultures/deposits/tests/test_catalogue.py::TestImport::test_one_bad_row_imports_none`, `backend/cultures/deposits/tests/test_catalogue.py::TestImport::test_a_row_the_lab_could_not_enter_by_hand_is_an_error_on_its_column`, `backend/cultures/deposits/tests/test_catalogue.py::TestImport::test_a_restriction_names_an_entry_of_its_list_not_words_of_ones_own`, `backend/cultures/deposits/tests/test_catalogue.py::TestImport::test_a_regulated_strain_passes_the_gates_of_a_strain_by_hand`, `backend/cultures/deposits/tests/test_catalogue.py::TestImport::test_the_import_is_one_event_with_the_hash_the_rows_and_the_reason`, `backend/cultures/deposits/tests/test_catalogue.py::TestImport::test_a_file_changed_after_the_check_is_refused`, `backend/cultures/deposits/tests/test_catalogue.py::TestImport::test_every_row_is_explained_to_the_reconcile`, `backend/cultures/deposits/tests/test_catalogue.py::test_a_curator_does_not_import`
- Limits: the depositor, the taxon, the MTA and the list entries must exist before the import;
  the file cannot create them. The received condition is recorded as "other" with a note that
  the strain was imported, since nobody saw the parcel arrive, and without what its depositor
  states (R-PERMIT-08), since nobody asked. Issue: none

#### R-KIND-09 A strain is regulated while it has any active restriction, one definition in Python and SQL

- Kind: own control
- Source: ADR 0009, Decision: "A strain with any restriction is a regulated strain in this ADR".
- Code: `backend/cultures/strains/selectors.py::regulating_restrictions`, `backend/cultures/strains/migrations/0009_deaccession_audit_and_guards.py::"strains_strain_guard"`, `backend/cultures/lineage/services/destructions.py::required_for`, `backend/cultures/lineage/migrations/0014_destruction_audit_and_guards.py::"lineage_destructionrecord_guard"`
- Tests: `backend/cultures/strains/tests/test_deaccession.py::test_the_trigger_and_the_python_predicate_agree_on_regulated`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_the_trigger_asks_a_second_person_exactly_when_python_does`

### What the lists suggest

#### R-MATCH-01 The lists only suggest: whole names, the accepted name, its synonyms and genus-wide entries, and a person confirms with a reason

- Kind: own control
- Source: ADR 0009, amendment 2026-11-08 (#169). No text read lets a classification follow from
  a name alone: one organism carries different names under its accepted name and its synonyms
  (ADR 0008, D4), an annex names a genus where the collection holds a species, and a strain's
  taxon may be wrong. So the match is a read, and recording what it suggests is a write of its
  own with a reason, through the same services as a classification typed by hand (R-KIND-08,
  R-RISK-03, R-RISK-07).
- Code: `backend/cultures/biosafety/selectors.py::match_names`, `backend/cultures/biosafety/selectors.py::list_matches`, `backend/cultures/strains/api/views.py::StrainViewSet.list_matches`, `backend/cultures/strains/api/serializers.py::ListMatchOutputSerializer`
- Tests: `backend/cultures/strains/tests/test_list_matches.py::test_an_exact_entry_matches_the_taxons_own_name`, `backend/cultures/strains/tests/test_list_matches.py::test_an_entry_of_a_genus_matches_a_species_of_it`, `backend/cultures/strains/tests/test_list_matches.py::test_a_synonym_and_its_accepted_name_match_the_same_entries`, `backend/cultures/strains/tests/test_list_matches.py::test_a_part_of_a_name_matches_nothing`, `backend/cultures/strains/tests/test_list_matches.py::test_an_invented_taxon_matches_nothing`, `backend/cultures/strains/tests/test_list_matches.py::test_a_reading_that_was_replaced_suggests_nothing`, `backend/cultures/strains/tests/test_list_matches.py::test_the_api_lists_what_the_lists_say_about_the_taxon`, `backend/cultures/strains/tests/test_list_matches.py::test_nobody_outside_the_lab_reads_the_suggestions`, `backend/cultures/strains/tests/test_list_disagreements.py::test_a_genus_entry_reached_through_a_synonym_of_another_genus_is_suggested_with_its_name`, `backend/cultures/strains/tests/test_list_disagreements.py::test_an_entry_reached_through_the_accepted_name_names_no_synonym`
- Limits: a suggestion reaches only an entry the loader derived a name for (R-LIST-03), so 762
  of the 1061 entries of this version's lists can suggest anything, and 51 of the 125 entries of
  decree 474/2002 Sb. A genus of a name is its first word, not the taxon's ancestor at rank
  genus, so a genus-wide entry reaches a species whose name begins with that genus and not a
  species the tree places under it under another name. Nothing compares a part of a name.
  Issue: none

#### R-MATCH-02 Managers see every strain whose classification disagrees with the official lists

- Kind: own control
- Source: ADR 0009, amendment 2026-11-09 (#169). No text read makes a classification follow
  from a list (R-MATCH-01), so the app cannot correct a record by itself. What it can do is say
  where the record and the lists differ and leave the answer to a person. The duties the
  classification carries are the lab's permit (R-PERMIT-01, R-PERMIT-02), the distribution gates
  (R-DIST-04, R-DIST-05, R-DIST-07), the register entry (R-SHIP-07) and the containment a box
  must give (R-RISK-04), so a strain classified below the lists is a legal risk and one
  classified above it is a cost.
- Code: `backend/cultures/strains/selectors.py::list_findings`, `backend/cultures/strains/selectors.py::list_disagreements`, `backend/cultures/biosafety/selectors.py::entries_for`, `backend/cultures/biosafety/selectors.py::matches`, `backend/cultures/strains/api/views.py::StrainViewSet.list_disagreements`, `backend/cultures/labs/permissions.py::"strains.view_list_disagreements"`
- Tests: `backend/cultures/strains/tests/test_list_disagreements.py::test_an_entry_that_names_a_restriction_the_strain_does_not_carry_is_listed`, `backend/cultures/strains/tests/test_list_disagreements.py::test_a_restriction_of_a_kind_no_matching_entry_names_is_listed`, `backend/cultures/strains/tests/test_list_disagreements.py::test_a_gmo_restriction_is_never_unlisted`, `backend/cultures/strains/tests/test_list_disagreements.py::test_an_entry_of_annex_7_that_states_another_group_is_listed`, `backend/cultures/strains/tests/test_list_disagreements.py::test_a_group_that_differs_carries_the_reason_the_collection_recorded`, `backend/cultures/strains/tests/test_list_disagreements.py::test_a_strain_the_lists_say_nothing_about_is_not_listed`, `backend/cultures/strains/tests/test_list_disagreements.py::test_recording_everything_the_lists_say_takes_the_strain_off_the_list`, `backend/cultures/strains/tests/test_list_disagreements.py::test_a_reading_that_was_replaced_says_nothing_any_more`, `backend/cultures/strains/tests/test_list_disagreements.py::test_a_strain_that_left_the_collection_is_not_listed`, `backend/cultures/strains/tests/test_list_disagreements.py::test_the_managers_read_matches_the_suggestions_of_each_strain_page`, `backend/cultures/strains/tests/test_list_disagreements.py::test_only_a_manager_reads_the_list`, `backend/cultures/strains/tests/test_list_disagreements.py::test_the_api_names_the_strain_and_every_disagreement`, `backend/cultures/strains/tests/test_list_disagreements.py::test_the_read_costs_the_same_whatever_the_number_of_strains`, `backend/cultures/strains/tests/test_list_disagreements.py::test_a_genus_entry_reached_through_a_synonym_of_another_genus_is_no_disagreement`, `backend/cultures/strains/tests/test_list_disagreements.py::test_a_genus_entry_of_the_accepted_names_own_genus_still_disagrees`, `backend/cultures/strains/tests/test_list_disagreements.py::test_a_genus_entry_through_a_synonym_still_names_the_restriction_the_strain_carries`
- Limits: the answer is computed at every read and stored nowhere, so it follows a
  reclassification, a restriction added or ended, a risk group changed and a new reading of a
  list with nothing to refresh. There is no database guard, because there is no rule to hold: a
  disagreement is a question, not a fault, and a strain may stay on the list as long as its
  managers decide the lists are wrong about it. It reaches only what the lists can suggest
  (R-MATCH-01, R-LIST-03): a strain whose entry the loader derived no name for is never listed,
  and neither is a strain of a taxon no entry names. A deaccessioned strain is left out. A GMO
  restriction is never reported as unlisted, because act 78/2004 Sb. keeps no list of agents.
  Nothing is read back for a reading that was replaced. A finding of a group that differs
  carries the words the collection recorded for the group (R-RISK-07), so the line reads as a
  case a person accepted, with the reason readable. The view cannot tell a decision a person took
  from words typed at accession. A genus-wide entry reached only through a synonym of another
  genus than the accepted name's gives no finding of its own (#220): an old name in another genus
  is often one the species left, so the strain page suggests it with the synonym named and a
  person reads it there. It still counts as naming a restriction the strain carries. Issue: none

### Risk groups

#### R-RISK-01 A risk group is one of the four groups

- Kind: law
- Source: Directive 2000/54/EC, Art. 2, second paragraph (Czech: government order 361/2007 Sb.)
- Quote: "'Biological agents' shall be classified into four risk groups, according to their level of risk of infection"
- Code: `backend/cultures/strains/models.py::"strains_strain_risk_group_1_to_3"`
- Tests: `backend/cultures/strains/tests/test_models.py::test_risk_groups_one_to_three_are_stored`, `backend/cultures/strains/tests/test_models.py::test_a_strain_row_that_cannot_be_true_is_refused`, `backend/cultures/strains/tests/test_models.py::test_the_table_refuses_a_risk_group_exactly_when_python_does`
- Limits: the group is still chosen by a person. Since #169 the choice may rest on the entry of
  annex 7 the person read it in, which the app checks (R-RISK-09), and the strain page offers the
  entries that match its taxon (R-MATCH-01); nothing picks a group by itself. The table holds
  groups 1 to 3 only, since group 4 is refused (R-RISK-02).

#### R-RISK-02 A risk group 4 agent is refused at accession and on change

- Kind: own control
- Source: ADR 0009, Decision: "A risk group 4 strain is refused at accession, and so is a later
  change of a strain's risk group to 4". No law read forbids holding one under containment
  level 4.
- Code: `backend/cultures/strains/services/_shared.py::_check_risk_group`, `backend/cultures/strains/services/_shared.py::RiskGroupRefused`, `backend/cultures/strains/models.py::"strains_strain_risk_group_1_to_3"`
- Tests: `backend/cultures/strains/tests/test_services.py::test_a_risk_group_4_agent_is_refused_on_its_field`, `backend/cultures/strains/tests/test_services.py::test_a_change_to_risk_group_4_is_refused`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_a_proposal_to_group_4_is_refused_before_anything_is_written`, `backend/cultures/deposits/tests/test_services.py::test_a_risk_group_4_agent_is_refused_at_acceptance`, `backend/cultures/strains/tests/test_models.py::test_the_table_refuses_a_risk_group_exactly_when_python_does`, `backend/cultures/strains/tests/test_models.py::test_a_raise_to_group_4_past_the_service_is_refused`
- Limits: the services refuse group 4 and, since strains 0022 (ADR 0010, decision of
  2026-12-14), so does the table, for a write past them too. A proposal's starting group is the
  strain's own (the guard of strains 0018), so it cannot be 4 either.

#### R-RISK-03 A risk group rises by one person who manages strains, with a reason

- Kind: own control
- Source: our own. A raise only tightens the rules the group brings, so one person suffices,
  while lowering it takes two (R-RISK-06).
- Code: `backend/cultures/strains/services/risk_group.py::strain_set_risk_group`
- Tests: `backend/cultures/strains/tests/test_services.py::test_a_risk_group_change_records_old_new_and_the_reason`, `backend/cultures/strains/tests/test_services.py::test_a_risk_group_change_needs_a_reason`, `backend/cultures/strains/tests/test_services.py::test_the_same_risk_group_again_records_nothing`
- Limits: the same group again changes nothing and records nothing, so a new basis for an
  unchanged group is not recorded. To restate the basis of a group a strain already has, raise it
  and lower it again, each step with its own basis. Issue: none

#### R-RISK-04 A higher risk group must fit the cap of every box holding the strain

- Kind: own control
- Source: ADR 0009, the `may_store` gate.
- Code: `backend/cultures/strains/services/risk_group.py::_check_boxes_hold`, `backend/cultures/strains/services/risk_group.py::RiskGroupAboveBoxCap`
- Tests: `backend/cultures/lineage/tests/test_risk_group_caps.py::test_raising_above_the_cap_of_one_of_several_boxes_is_refused`, `backend/cultures/lineage/tests/test_risk_group_caps.py::test_lowering_always_fits`, `backend/cultures/lineage/tests/test_risk_group_caps.py::test_the_api_refusal_names_no_box`

#### R-RISK-05 Pathogenicity for animals and for plants is recorded apart from the risk group

- Kind: own control
- Source: ADR 0009, Decision: the risk group rates harm to humans only.
- Code: `backend/cultures/strains/models.py::Pathogenicity`, `backend/cultures/strains/models.py::"strains_strain_pathogenicity_valid"`
- Tests: `backend/cultures/strains/tests/test_models.py::test_a_strain_row_that_cannot_be_true_is_refused`
- Limits: one gate reads it, the exemption at shipment (R-SHIP-03). No other gate does, and the
  value is typed by a person, never read from a list.

#### R-RISK-06 A risk group drops only by two people: a proposal and a confirmation by another manager

- Kind: own control
- Source: ADR 0009, amendment 2026-11-04 (#174). No law read asks it. A lower group relaxes
  R-RISK-04, R-DIST-10, R-DIST-12 and R-SHIP-03, so it is a gated action of the project's
  two-person rule, like the end of a restriction (R-KIND-07) and the departure of a regulated
  strain (R-END-01).
- Code: `backend/cultures/strains/services/risk_group.py::strain_risk_group_lower_propose`, `backend/cultures/strains/services/risk_group.py::strain_risk_group_lower_confirm`, `backend/cultures/strains/services/risk_group.py::RiskGroupNeedsSecondPerson`, `backend/cultures/strains/services/risk_group.py::ConfirmOwnRiskGroup`, `backend/cultures/strains/models.py::"strains_riskgroupproposal_second_person"`, `backend/cultures/strains/migrations/0014_risk_group_audit_and_guards.py::"a second person confirms a proposal to lower it"`
- Tests: `backend/cultures/strains/tests/test_risk_group_proposals.py::test_one_person_no_longer_lowers_a_risk_group`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_a_proposal_changes_nothing_for_the_strain`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_another_manager_confirms_and_the_group_drops_with_both_people`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_the_events_of_a_lowering_hold_no_personal_value`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_nobody_confirms_their_own_proposal`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_only_a_manager_confirms`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_a_manager_demoted_after_reading_does_not_confirm`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_a_proposal_is_withdrawn_with_a_reason_and_another_may_follow`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_the_shipment_rule_and_the_detail_read_the_higher_group_while_it_waits`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_a_lower_group_is_set_only_at_a_confirmed_proposal`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_a_confirmed_proposal_is_not_applied_twice`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_the_runtime_role_cannot_confirm_a_lowering_that_did_not_happen`, `backend/cultures/lineage/tests/test_risk_group_caps.py::test_a_lower_group_reaches_the_box_cap_only_at_the_confirmation`
- Limits: the confirmer is not written on the strain, so the trigger pins a lowering by the
  strain, both groups, the basis and the confirmation's time, not by the person; the proposal
  holds both people. The check that a confirmed proposal was applied passes when the strain
  changed again afterwards (a group changes again and again, unlike a deaccession). Issue: none

#### R-RISK-07 Every risk group names what it rests on, from the accession on

- Kind: law in part
- Source: government order 361/2007 Sb., Annex 7, Part A, the sentence before table 1 (the
  consolidated text in force from 2026-09-01, e-Sbírka, SHA-256
  6dd28ebb7fede464528d766d7dd58d066281a6a7fac6ccca99a76c7eb251d64c, the version
  `backend/cultures/biosafety/data/manifest.json` records). The law says a group never follows
  from a missing list entry; that the basis is recorded as a field of the change, in the
  person's words, is our own (ADR 0009, amendment 2026-11-04, #174).
- Quote: „Biologické činitele, které nebyly zařazeny do skupin 2 až 4 seznamu, nejsou automaticky zařazeny do skupiny 1.“
- English: Biological agents that have not been classified into groups 2 to 4 of the list are
  not automatically classified into group 1.
- Code: `backend/cultures/strains/services/_shared.py::_check_basis`, `backend/cultures/strains/services/accession.py::strain_create`, `backend/cultures/strains/models.py::"strains_strain_risk_group_basis_with_time"`, `backend/cultures/strains/migrations/0014_risk_group_audit_and_guards.py::"a risk group change states its basis and the time it was made"`, `backend/cultures/strains/migrations/0018_risk_group_basis_guards.py::"a strain states what its risk group rests on and when"`
- Tests: `backend/cultures/strains/tests/test_services.py::test_a_risk_group_change_needs_a_basis`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_a_proposal_without_a_basis_or_a_reason_is_refused`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_the_database_asks_every_change_for_its_basis_and_its_time`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_an_accession_states_what_its_risk_group_rests_on`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_an_accession_without_a_basis_is_refused`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_group_1_states_a_reason_too_and_never_follows_from_a_missing_entry`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_the_database_asks_every_new_strain_what_its_group_rests_on`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_the_strain_page_shows_the_basis_and_the_entry_of_its_group`
- Limits: since #169 the accession states the basis too, so every group recorded from then on
  says what it rests on, in words, whether or not it also names a list entry (R-RISK-09). A
  strain accessioned before #169 keeps an empty basis: nothing writes one after the fact, and its
  next change of group states one. The words themselves are not checked against the entry they
  cite. Issue: none

#### R-RISK-08 A risk group rises one step at a time

- Kind: own control
- Source: ADR 0009, amendment 2026-11-04 (#174). No law read asks it: it is ours, so that each
  step states its own basis instead of one jump from 1 to 3.
- Code: `backend/cultures/strains/services/risk_group.py::RiskGroupStepTooBig`, `backend/cultures/strains/migrations/0014_risk_group_audit_and_guards.py::"a risk group rises one step at a time"`
- Tests: `backend/cultures/strains/tests/test_risk_group_proposals.py::test_a_raise_stays_one_step_and_needs_no_second_person`, `backend/cultures/strains/tests/test_risk_group_proposals.py::test_the_database_lets_a_group_rise_one_step_at_a_time`
- Limits: a strain may still be accessioned straight into group 3 (R-RISK-02 refuses only group
  4): the rule is about changing a classification, not about the first one. Issue: none

#### R-RISK-09 A risk group that rests on a list entry rests on an entry of the current annex 7 that states it

- Kind: law in part
- Source: government order 361/2007 Sb., Annex 7 (the consolidated text in force from
  2026-09-01, e-Sbírka, SHA-256
  6dd28ebb7fede464528d766d7dd58d066281a6a7fac6ccca99a76c7eb251d64c, the version
  `backend/cultures/biosafety/data/manifest.json` records). The annex is the only list the app
  holds that states a risk group, so a basis that cites one cites it. That the citation is a
  foreign key to the entry rather than free text, and that it must state the very group being
  recorded, is ours (ADR 0009, amendment 2026-11-09, #169).
- Quote: „Biologické činitele, které nebyly zařazeny do skupin 2 až 4 seznamu, nejsou automaticky zařazeny do skupiny 1.“
- English: Biological agents that have not been classified into groups 2 to 4 of the list are
  not automatically classified into group 1.
- Code: `backend/cultures/biosafety/selectors.py::risk_group_entries`, `backend/cultures/biosafety/selectors.py::states_risk_group`, `backend/cultures/strains/services/_shared.py::_check_basis_entry`, `backend/cultures/strains/services/_shared.py::RiskGroupEntryMismatch`, `backend/cultures/strains/migrations/0018_risk_group_basis_guards.py::"a risk group rests on an entry of the current annex 7 of government order 361/2007 Sb. that states it"`, `backend/cultures/strains/migrations/0018_risk_group_basis_guards.py::"a proposed risk group rests on an entry of the current annex 7 of government order 361/2007 Sb. that states it"`
- Tests: `backend/cultures/strains/tests/test_risk_group_basis.py::test_an_accession_may_rest_on_an_entry_of_the_annex`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_an_entry_that_states_another_group_is_refused`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_an_entry_of_another_list_is_refused`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_an_entry_of_a_reading_that_was_replaced_is_refused`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_a_raise_may_name_an_entry_and_the_event_holds_its_code`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_a_raise_on_an_entry_of_another_group_is_refused`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_a_lowering_carries_the_entry_of_the_proposal_it_confirms`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_a_proposal_on_an_entry_of_another_group_is_refused`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_the_database_refuses_a_new_strain_on_an_entry_that_does_not_state_its_group`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_the_database_refuses_a_change_onto_an_entry_that_does_not_state_the_group`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_the_database_lets_the_entry_change_only_with_the_group`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_the_database_refuses_a_lowering_that_drops_the_entry_of_its_proposal`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_the_database_refuses_a_proposal_on_an_entry_that_does_not_state_its_group`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_the_python_check_and_the_trigger_agree_on_which_entry_states_a_group`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_the_api_takes_the_entry_by_public_id_and_refuses_one_of_another_list`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_a_raise_from_a_group_on_an_entry_records_the_old_entry_too`, `backend/cultures/strains/tests/test_risk_group_basis.py::test_the_proposal_event_names_the_entry_of_the_lower_group`
- Limits: the entry is optional, because the annex states a group for a minority of the taxa a
  collection holds and because an agent it does not list is not thereby group 1 (the sentence
  above): the words of the basis carry that case and are always required (R-RISK-07). An entry
  may be named only where the app can offer it, which is where the loader derived a name for it
  (R-LIST-03, R-MATCH-01). Nothing checks that the entry's organism is the strain's taxon: the
  person reads the suggestion and decides, as the taxon itself may be wrong. A strain keeps the
  entry it was given even after a newer reading of the annex replaces it: the row is history, and
  the next change of the group names an entry of the reading in force then. Issue: none

#### R-RISK-10 A group that differs from what annex 7 states for the agent is recorded with its reason and shown to managers as a case a person accepted

- Kind: law in part
- Source: government order 361/2007 Sb., Annex 7, the notes to the list (Czech text of the
  e-Sbírka consolidated version in force from 2026-09-01), with section 36(2) and (3) of the
  same order and Directive 2000/54/EC, Annex III, introductory notes 3 and the note to the
  list of bacteria. The texts say three things. A genus written with "spp." covers other species
  only where they are known human pathogens. A whole genus on the list leaves out the species
  and strains known not to be pathogenic. An agent the list does not name is not thereby group
  1. Section 36(2)(a) defines group 1 as agents not likely to cause human disease, and section
  36(3) says the annex lists groups 2, 3 and 4. They do not say whether a named species of a
  "spp." genus is a known human pathogen, nor which strain of a listed species is non-pathogenic.
  A person decides that, so the app never decides it. What is ours (ADR 0009, #211): the
  decision is recorded in words (R-RISK-07), the Classification view (R-MATCH-02) shows the
  words beside the entry the group differs from, and the seeds use group 1 only for four standard
  laboratory organisms and say in the basis that annex 7 does not list them or excepts them.
- Quote: „U biologických činitelů uvedených v tomto seznamu zápis celého rodu s dodatkem ‚spp.‘ znamená, že zahrnuje i ostatní druhy patřící do stejného rodu, které nejsou v seznamu jmenovitě uvedeny, ale které jsou známými lidskými patogeny. Biologické činitele, které nebyly zařazeny do skupin 2 až 4 seznamu, nejsou automaticky zařazeny do skupiny 1. [...] Pokud je v klasifikovaném seznamu biologických činitelů uveden celý rod, má se za to, že druhy a kmeny, o nichž je známo, že patogenní nejsou, jsou vyjmuty.“
- English: For the agents on this list, a whole genus written with "spp." also covers the other
  species of the same genus that are not named on the list but are known human pathogens.
  Agents that have not been classified into groups 2 to 4 of the list are not automatically
  classified into group 1. [...] Where a whole genus is on the classified list, the species and
  strains known not to be pathogenic are taken as excluded. Directive 2000/54/EC, Annex III, note
  3, says the same in English: "Biological agents which have not been classified for inclusion in
  groups 2 to 4 of the list are not implicitly classified in group 1" and "When a whole genus is
  mentioned in the classified list of biological agents, it is implicit that the species and
  strains known to be non-pathogenic are excluded".
- Code: `backend/cultures/strains/selectors.py::list_findings`, `backend/cultures/strains/selectors.py::Finding`, `backend/cultures/strains/api/serializers.py::DisagreementFindingSerializer`, `backend/cultures/biosafety/entry_seed.py::standard`, `backend/cultures/biosafety/entry_seed.py::species_under_genus`
- Tests: `backend/cultures/strains/tests/test_list_disagreements.py::test_a_group_that_differs_carries_the_reason_the_collection_recorded`, `backend/cultures/biosafety/tests/test_entry_seed.py::test_a_standard_organism_is_group_1_with_no_pointer_and_says_annex_7_does_not_list_it`, `backend/cultures/biosafety/tests/test_entry_seed.py::test_escherichia_coli_k12_quotes_the_entry_that_excepts_non_pathogenic_strains`, `backend/cultures/biosafety/tests/test_entry_seed.py::test_the_standard_organisms_are_four_and_none_is_listed_as_group_1`, `backend/cultures/biosafety/tests/test_entry_seed.py::test_a_species_under_a_genus_entry_keeps_the_entrys_group_and_says_why`, `backend/cultures/strains/tests/test_seed_dev.py::test_a_group_one_strain_uses_a_standard_organism_and_says_annex_7_does_not_list_it`
- Limits: nothing in the texts settles whether a named species of a "spp." genus is a known
  human pathogen. The seed that stands for such a species (`species_under_genus`) keeps the
  genus entry's group and says that it holds until a person decides. A strain whose group agrees
  with its entry gives no finding, so "spp." entries do not fill the view. Entries match on any
  synonym of the taxon, so the old name of a species can reach a genus-wide entry of another
  genus. Such an entry is suggested on the strain page with the synonym named and gives no
  finding (#220, R-MATCH-02): the seeded Bacillus subtilis strains reach entry 1.199 only through
  Vibrio subtilis.
  The view cannot tell a decision a person took from a basis typed at accession: it shows the
  words and leaves the judgement to the manager. Issue: none

#### R-SEED-01 The development and e2e seeds name list entry codes and nothing else about a classification

- Kind: own control
- Source: ADR 0009, amendment 2026-11-12 (#211). A seed that types a risk group, a restriction
  kind or an entry title beside an invented name states a legal fact nobody read. The seeds name
  entry codes, and a script reads the taxon, the risk group, the pointer and the restrictions out
  of the data files (R-LIST-01), so a seeded strain of a listed agent carries the group its entry
  states and points at that entry (R-RISK-09). An act is derived only for a dual-use entry, from
  the CELEX number of the reading (R-KIND-03). Invented names stay in unit test fixtures. A pest
  of plants is group 1 in the collection's own words only when every code is an entry of the
  plant health list (Regulation (EU) 2019/2072, Annex II) and annex 7 has no entry its taxon
  matches, read by the script, so a seed cannot give group 1 to an agent annex 7 names by leaving
  its code out (ADR 0009, amendment 2026-11-14, #221).
- Code: `backend/cultures/biosafety/entry_seed.py::classify`, `backend/cultures/biosafety/entry_seed.py::listed`, `backend/cultures/strains/seeding.py::resolve`, `backend/cultures/strains/management/commands/seed_dev.py::Command`, `backend/cultures/labs/management/commands/seed_e2e.py::Command`, `backend/cultures/biosafety/entry_seed.py::_plant_pest_basis`
- Tests: `backend/cultures/biosafety/tests/test_entry_seed.py::test_a_listed_agent_takes_the_group_its_annex_7_entry_states_and_points_at_it`, `backend/cultures/biosafety/tests/test_entry_seed.py::test_the_restrictions_come_from_the_lists_other_than_annex_7`, `backend/cultures/biosafety/tests/test_entry_seed.py::test_a_classification_row_says_entries_a_standard_organism_or_a_genus`, `backend/cultures/biosafety/tests/test_entry_seed.py::test_a_classification_row_of_another_taxon_or_of_no_kind_is_refused`, `backend/cultures/biosafety/tests/test_entry_seed.py::test_the_act_comes_from_the_celex_number_and_a_bad_number_is_refused`, `backend/cultures/strains/tests/test_seed_dev.py::test_every_seeded_classification_comes_from_its_entry`, `backend/cultures/strains/tests/test_seed_dev.py::test_the_data_file_holds_no_invented_taxon_and_no_typed_classification`, `backend/cultures/strains/tests/test_seed_dev.py::test_every_classification_resolves_to_entries_of_the_data_files`, `backend/cultures/biosafety/tests/test_entry_seed.py::test_a_plant_pest_annex_7_does_not_name_is_group_1_in_the_collections_own_words`, `backend/cultures/biosafety/tests/test_entry_seed.py::test_a_plant_pest_annex_7_names_takes_no_group_from_the_plant_pest_rule`, `backend/cultures/biosafety/tests/test_entry_seed.py::test_an_agent_annex_7_does_not_list_on_another_list_takes_no_group`
- Limits: the seed reads the data files committed in the repository, so a new reading of a list
  can change a seeded group, and the seed tests then fail until the seed is looked at. The
  e2e specs and walkthroughs create their own strains through the API with a group typed in the
  test, which is test data and not seed data. Issue: none

### The lab's own permits

#### R-PERMIT-01 A VRAT strain enters a lab only while the lab holds a valid SÚJB permit

- Kind: law
- Source: act 281/2002 Sb., § 6(1). "Úřad" is SÚJB (§ 3(1)).
- Quote: „Nakládat s vysoce rizikovými biologickými agens a s toxiny na území České republiky lze jen na základě povolení vydaného Úřadem…“
- English: Highly risky biological agents and toxins may be handled in the Czech Republic only
  under a permit issued by the Office.
- Code: `backend/cultures/biosafety/policy.py::require_authorisation`, `backend/cultures/strains/services/accession.py::strain_create`, `backend/cultures/strains/services/restrictions.py::strain_restriction_add`, `backend/cultures/deposits/services.py::_covered_entries`, `backend/cultures/deposits/migrations/0008_deposit_statement_guard.py::"deposits_deposit_statement"`
- Tests: `backend/cultures/biosafety/tests/test_policy.py::test_no_permit_refuses_with_the_field_and_the_kind`, `backend/cultures/biosafety/tests/test_policy.py::test_a_permit_of_another_kind_does_not_count`, `backend/cultures/biosafety/tests/test_policy.py::test_a_permit_of_another_lab_does_not_count`, `backend/cultures/strains/tests/test_services.py::test_a_vrat_or_quarantine_strain_enters_with_a_valid_permit`, `backend/cultures/strains/tests/test_services.py::test_an_added_vrat_restriction_needs_the_permit_too`, `backend/cultures/deposits/tests/test_statement.py::test_a_receipt_is_refused_while_the_lab_holds_no_permit_of_the_kind`, `backend/cultures/deposits/tests/test_statement_parity.py::test_the_table_reads_a_permit_exactly_as_the_service_does`
- Limits: the kind alone. Which agents and how much of each the permit covers is R-PERMIT-08
  and R-PERMIT-09 (#170).

#### R-PERMIT-02 A quarantine pest strain enters a lab only while the lab holds a valid ÚKZÚZ authorisation

- Kind: law
- Source: Regulation (EU) 2016/2031, Art. 5(1) and Art. 8(1). In the Czech Republic ÚKZÚZ
  decides on it, act 326/2004 Sb., § 8(1).
- Quote: "A Union quarantine pest shall not be introduced into, moved within, or held, multiplied or released in, the Union territory." and "By way of derogation from Article 5(1), Member States may, on application, temporarily authorise the introduction into, the movement within, and the holding and multiplication in, their territory of Union quarantine pests … for official testing, scientific or educational purposes, trials, varietal selections, or breeding."
- Code: `backend/cultures/biosafety/policy.py::require_authorisation`, `backend/cultures/strains/services/accession.py::strain_create`, `backend/cultures/strains/services/restrictions.py::strain_restriction_add`, `backend/cultures/deposits/services.py::_covered_entries`, `backend/cultures/deposits/migrations/0008_deposit_statement_guard.py::"deposits_deposit_statement"`
- Tests: `backend/cultures/strains/tests/test_services.py::test_without_a_valid_permit_of_its_kind_in_its_lab_the_strain_is_refused`, `backend/cultures/strains/tests/test_services.py::test_a_vrat_or_quarantine_strain_enters_with_a_valid_permit`, `backend/cultures/deposits/tests/test_statement.py::test_a_receipt_is_refused_while_the_lab_holds_no_permit_of_the_kind`, `backend/cultures/deposits/tests/test_statement_parity.py::test_the_table_reads_a_permit_exactly_as_the_service_does`
- Limits: the kind alone. The pest the authorisation names is R-PERMIT-08 (#170).

#### R-PERMIT-03 The lab permit gate reads only the two kinds a permit is recorded for

- Kind: own control
- Source: ADR 0009, Lab authorisation: VRAT and quarantine pests need a permit of the lab. A RAT
  needs a notice of the lab to SÚJB (act 281/2002 Sb., § 17a(1)), its own gate since #181
  (R-RAT-01), and a GMO a notification or permit of contained use (act 78/2004 Sb., § 4(2)),
  its own gate since #182 (R-GMO-01).
- Code: `backend/cultures/biosafety/policy.py::NEEDS_PERMIT`, `backend/cultures/biosafety/models.py::AuthorisationKind`
- Tests: `backend/cultures/biosafety/tests/test_policy.py::test_kinds_without_a_permit_need_none`, `backend/cultures/strains/tests/test_services.py::test_kinds_without_a_permit_need_none`
- Limits: none for a GMO, which has its own gate (R-GMO-01 to R-GMO-07).

#### R-PERMIT-04 A VRAT permit is issued by SÚJB and a quarantine authorisation by ÚKZÚZ

- Kind: law
- Source: act 281/2002 Sb., § 3(1) and § 6(1); act 326/2004 Sb., § 4(1) and § 8(1)
- Quote: „Státní správu v oblasti dodržování zákazu bakteriologických (biologických) a toxinových zbraní vykonává Státní úřad pro jadernou bezpečnost (dále jen „Úřad“)…“ and „Ústav na základě žádosti … rozhoduje o povolení dovozu, přemísťování v rámci území České republiky, držení a množení karanténního materiálu…“
- English: State administration of the ban on biological and toxin weapons is carried out by the
  State Office for Nuclear Safety (the Office). The Institute (ÚKZÚZ, act 326/2004 Sb., § 4(1))
  decides on application on permits to import, move within the Czech Republic, hold and multiply
  quarantine material.
- Code: `backend/cultures/biosafety/models.py::ISSUER_OF`, `backend/cultures/biosafety/models.py::"biosafety_labauthorisation_kind_issuer"`
- Tests: `backend/cultures/biosafety/tests/test_models.py::test_each_kind_has_its_issuer_and_no_other_kind_is_a_permit`

#### R-PERMIT-05 A permit is valid on Czech calendar days

- Kind: own control
- Source: our reading, in the module docstring of `biosafety/policy.py`: the permits are issued
  by Czech authorities and state their dates in local time. No text read states it.
  `expires_on` is the last valid day, `ended_on` the first invalid one.
- Code: `backend/cultures/biosafety/policy.py::permit_today`, `backend/cultures/biosafety/policy.py::valid_on`, `backend/cultures/deposits/migrations/0008_deposit_statement_guard.py::"deposits_permit_covers"`
- Tests: `backend/cultures/biosafety/tests/test_policy.py::test_validity_follows_the_dates`, `backend/cultures/biosafety/tests/test_policy.py::test_the_day_is_the_day_in_prague`, `backend/cultures/deposits/tests/test_statement_parity.py::test_the_table_reads_a_permit_exactly_as_the_service_does`

#### R-PERMIT-06 A lab permit is never deleted, and an end has a reason

- Kind: own control
- Source: ADR 0009, Lab authorisation: "which permit did the lab hold on that day" stays a query.
- Code: `backend/cultures/biosafety/services.py::authorisation_end`, `backend/cultures/biosafety/models.py::"biosafety_labauthorisation_end_has_reason"`, `backend/cultures/biosafety/models.py::"biosafety_labauthorisation_expires_after_start"`
- Tests: `backend/cultures/biosafety/tests/test_models.py::test_an_end_date_comes_with_a_reason_and_only_then`, `backend/cultures/biosafety/tests/test_models.py::test_the_expiry_is_not_before_the_start`

#### R-PERMIT-07 A lab permit that expires within 30 days is listed for the managers

- Kind: own control
- Source: a planning choice. The code cites act 500/2004 Sb., § 71(3) (30 days for a decision of
  an authority): not verified, the text is not among the sources read.
- Code: `backend/cultures/biosafety/policy.py::EXPIRES_SOON_DAYS`, `backend/cultures/biosafety/selectors.py::permit_list`, `backend/cultures/overview/selectors.py::_expiring`, `backend/cultures/overview/selectors.py::_vials_covered`
- Tests: `backend/cultures/overview/tests/test_waiting.py::test_a_lab_permit_waits_for_managers_within_thirty_days_of_its_expiry`, `backend/cultures/biosafety/tests/test_api.py::test_what_expires_soon_comes_first_and_the_history_last`, `backend/cultures/overview/tests/test_waiting.py::test_an_expiring_permit_says_how_many_vials_of_its_agents_the_lab_holds`
- Since #170 the item says how many vials of the permit's agents the lab holds, so the manager
  sees what § 13 k) will ask of them when it ends (R-PERMIT-10).

#### R-PERMIT-08 A lab permit covers the agents recorded with it, and no other

- Kind: law
- Source: act 281/2002 Sb., § 11(3) d) and § 13 a) for a VRAT; Implementing Regulation (EU)
  2019/829, Annex I (b) for a quarantine pest.
- Quote: „druh a množství vysoce rizikových biologických agens nebo toxinů, se kterými lze nakládat,“ and „nakládat s vysoce rizikovými biologickými agens a toxiny jen v rozsahu stanoveném v povolení,“ and "the type of the specified material, the scientific name or the name of the specified material"
- English: the permit states the kind and quantity of the agents that may be handled, and the
  holder handles them only within the scope of the permit.
- Code: `backend/cultures/biosafety/models.py::PermitAgent`, `backend/cultures/biosafety/services.py::authorisation_create`, `backend/cultures/biosafety/services.py::authorisation_agents_record`, `backend/cultures/biosafety/policy.py::require_agents`, `backend/cultures/biosafety/policy.py::covering`, `backend/cultures/biosafety/migrations/0008_permit_agent_audit_and_guard.py::"biosafety_permitagent_guard"`, `backend/cultures/strains/services/accession.py::strain_create`, `backend/cultures/strains/services/restrictions.py::strain_restriction_add`, `backend/cultures/overview/selectors.py::_permits_without_agents`, `backend/cultures/deposits/services.py::deposit_receive`, `backend/cultures/deposits/services.py::_covered_entries`, `backend/cultures/deposits/migrations/0008_deposit_statement_guard.py::"deposits_deposit_statement"`, `backend/cultures/deposits/migrations/0008_deposit_statement_guard.py::"deposits_permit_covers"`
- Tests: `backend/cultures/biosafety/tests/test_policy.py::test_a_valid_permit_covers_the_agents_it_names_and_no_other`, `backend/cultures/biosafety/tests/test_policy.py::test_a_permit_without_agents_covers_none`, `backend/cultures/biosafety/tests/test_policy.py::test_an_agent_of_a_quarantine_permit_names_its_pest`, `backend/cultures/biosafety/tests/test_policy.py::test_the_agent_of_an_ended_expired_future_or_other_labs_permit_does_not_count`, `backend/cultures/biosafety/tests/test_policy.py::test_a_restriction_without_its_entry_is_asked_for_it`, `backend/cultures/biosafety/tests/test_policy.py::test_kinds_without_a_permit_need_no_agent`, `backend/cultures/biosafety/tests/test_policy.py::test_without_any_valid_permit_the_kind_is_refused_first`, `backend/cultures/biosafety/tests/test_models.py::test_a_permit_covers_only_entries_of_the_list_of_its_kind_in_the_database`, `backend/cultures/biosafety/tests/test_models.py::test_an_agent_never_changes_and_is_never_deleted`, `backend/cultures/biosafety/tests/test_services.py::test_a_permit_records_its_agents_and_their_quantities_with_one_event`, `backend/cultures/biosafety/tests/test_services.py::test_the_agents_of_a_permit_recorded_before_them_are_recorded_once`, `backend/cultures/biosafety/tests/test_services.py::test_a_permit_covers_only_entries_of_the_list_of_its_kind`, `backend/cultures/biosafety/tests/test_admin.py::test_staff_record_a_permit_with_its_agents`, `backend/cultures/biosafety/tests/test_admin.py::test_staff_record_the_agents_of_an_older_permit_once`, `backend/cultures/overview/tests/test_waiting.py::test_a_permit_without_its_agents_waits_for_managers_until_they_are_recorded`, `backend/cultures/strains/tests/test_services.py::test_an_accession_is_refused_for_an_agent_its_lab_permit_does_not_cover`, `backend/cultures/strains/tests/test_services.py::test_an_added_restriction_is_refused_for_an_agent_the_permit_does_not_cover`, `backend/cultures/deposits/tests/test_statement.py::test_a_receipt_keeps_what_the_depositor_states_and_its_event_says_it`, `backend/cultures/deposits/tests/test_statement.py::test_a_receipt_is_refused_for_an_agent_the_labs_permit_does_not_cover`, `backend/cultures/deposits/tests/test_statement.py::test_a_statement_that_names_no_entry_of_its_own_list_is_refused_on_its_field`, `backend/cultures/deposits/tests/test_statement.py::test_a_receipt_dated_earlier_asks_the_permit_of_today`, `backend/cultures/deposits/tests/test_statement.py::test_a_permit_that_ended_after_the_receipt_stops_the_acceptance`, `backend/cultures/deposits/tests/test_statement.py::test_the_strain_takes_what_the_check_found_and_the_receipt_keeps_what_was_stated`, `backend/cultures/deposits/tests/test_statement.py::test_the_api_receives_a_stated_agent_and_answers_with_its_name`, `backend/cultures/deposits/tests/test_statement.py::test_the_api_refuses_a_statement_with_the_code_on_its_field`, `backend/cultures/deposits/tests/test_statement_parity.py::test_the_table_wants_a_statement_exactly_when_the_service_does`, `backend/cultures/deposits/tests/test_statement_parity.py::test_the_table_takes_an_entry_of_every_list_exactly_when_the_service_does`, `backend/cultures/deposits/tests/test_statement_parity.py::test_the_table_reads_a_permit_exactly_as_the_service_does`, `backend/cultures/deposits/tests/test_statement_parity.py::test_a_valid_permit_of_another_agent_does_not_carry_an_ended_one_that_names_it`, `backend/cultures/deposits/tests/test_statement_parity.py::test_a_permit_of_an_older_reading_covers_the_entry_of_the_current_one_on_both_sides`, `backend/cultures/deposits/tests/test_statement_parity.py::test_the_runtime_role_asks_the_guard_and_never_changes_a_statement`, `backend/cultures/deposits/tests/test_statement_migration.py::test_an_older_deposit_is_listed_until_its_decision_and_never_rewritten`
- How: an agent is an entry of the list of the permit's kind (annex 1 of decree 474/2002 Sb. for
  a VRAT permit, Annex II of Regulation (EU) 2019/2072 for a quarantine pest), matched with a
  strain's restriction by list and code. The receipt of a deposit, an accession, an added
  restriction, a passage, a revival and a preservation ask it. At the receipt the depositor states
  whether the material is a VRAT or a quarantine pest and its entry of the list, and a receipt no
  valid permit of the lab covers is refused, by the service and by the table (Mirek's decision of
  2026-12-25, #455). The acceptance asks again for the restrictions the check found, which may
  differ from the statement; the statement stays on the deposit. A permit recorded before #170
  covers none until staff record its
  agents once (decision of 2026-11-30); Home lists such a permit for the managers. A permit's
  agents never change: another scope is a new permit.
- Limits: a VRAT or quarantine restriction must name its entry of the list; one recorded by the
  words of its annex before #170 stops new work until a curator records it again with its
  entry. The receipt rests on what the depositor states, and nobody compares it with the name or
  with the check's result. A depositor who does not know has no answer to choose, so the receipt
  waits. A refused receipt records nothing, also when the material is in the building already. The
  permit of the day of recording counts, not of an earlier `received_on`. A RAT is not asked at
  the receipt (R-RAT-01). A deposit from before #455 and a row of the former catalogue hold no
  statement; the query in the addendum of 2026-12-31 to ADR 0009 lists the undecided ones.

#### R-PERMIT-09 A batch keeps the lab within the quantity of each agent its permit allows

- Kind: law in part
- Source: act 281/2002 Sb., § 11(3) d) and § 13 a) (law); SÚJB's application form for a VRAT
  permit (BATOX), which asks for each agent the maximum quantity held at one time in a unit of
  its list (the units of `QuantityUnit`); counting one vial as one piece, and adding up the
  quantities of several valid permits, are Mirek's decisions of 2026-11-30 (Q-SUJB-7).
- Quote: „druh a množství vysoce rizikových biologických agens nebo toxinů, se kterými lze nakládat,“ and „*Požadované maximální okamžité držené množství agens/toxinu“
- English: the permit states the kind and quantity of the agents that may be handled; the form
  asks the requested maximum quantity of the agent or toxin held at one time.
- Code: `backend/cultures/biosafety/models.py::QuantityUnit`, `backend/cultures/biosafety/models.py::COUNTED_UNITS`, `backend/cultures/biosafety/policy.py::require_within`, `backend/cultures/lineage/services/_shared.py::require_permit_scope`, `backend/cultures/lineage/services/_shared.py::held_of_agent`, `backend/cultures/lineage/services/passages.py::batch_preserve`
- Tests: `backend/cultures/biosafety/tests/test_policy.py::test_vials_count_against_a_quantity_of_pieces`, `backend/cultures/biosafety/tests/test_policy.py::test_two_valid_permits_of_one_agent_add_up_in_the_same_unit`, `backend/cultures/biosafety/tests/test_policy.py::test_quantities_the_app_does_not_measure_add_up_in_their_unit_for_the_confirmation`, `backend/cultures/biosafety/tests/test_policy.py::test_pieces_of_different_units_do_not_add_up_and_the_largest_sum_applies`, `backend/cultures/biosafety/tests/test_policy.py::test_a_quantity_the_app_does_not_measure_is_confirmed_and_returned`, `backend/cultures/biosafety/tests/test_policy.py::test_a_quantity_reads_only_valid_permits_of_the_lab`, `backend/cultures/lineage/tests/test_permit_scope.py::test_the_vials_held_of_an_agent_stay_within_its_quantity_of_pieces`, `backend/cultures/lineage/tests/test_permit_scope.py::test_a_quantity_the_app_does_not_measure_is_confirmed_in_the_batch_event`
- How: a quantity in a unit that counts pieces (ampule, slámka, Petriho miska and the others of
  `COUNTED_UNITS`) is compared with the vials of the agent the lab holds (available, reserved,
  quarantined or marked to destroy) plus the new batch. One the app does not measure (a mass, a
  volume, CFU) is shown to the person, who confirms the lab stays within it; the confirmation
  goes into the batch's event. Several valid permits naming one agent add up, unit by unit:
  Mirek decided on 2026-11-30 that each permit sets the quantity the lab may hold under it, so
  two permits of 5 and 3 ampule allow 8. Different units never add up (ampule and slámka, or
  mg and ml, stay apart); a vial is one piece of any unit that counts pieces, so the largest of
  those sums applies, and each unit the app does not measure is confirmed with its own sum.
- Limits: the app counts vials, not what is in them (Q-SUJB-7). A quarantine pest's permit
  states "the quantity of the specified material" (2019/829, Annex I (c)) with no unit and not
  as held at one time; the same units and reading are used (Q-UKZUZ-5). Material other than
  vials (a plate, a culture in growth) is not counted.

#### R-PERMIT-10 After a permit ends, its agents are only handed over or destroyed

- Kind: law
- Source: act 281/2002 Sb., § 13 k)
- Quote: „při zániku a zrušení povolení bez zbytečného odkladu zajistit předání vysoce rizikového biologického agens nebo toxinu jinému držiteli povolení nebo jeho zničení“
- English: when the permit ends or is revoked, the holder hands the agent over to another holder
  of a permit or destroys it, without undue delay.
- Code: `backend/cultures/lineage/services/_shared.py::require_permit_scope`, `backend/cultures/lineage/services/passages.py::passage_subculture`, `backend/cultures/lineage/services/passages.py::vial_revive`, `backend/cultures/overview/selectors.py::_vials_under_ended_permits`
- Tests: `backend/cultures/biosafety/tests/test_policy.py::test_the_agent_of_an_ended_expired_future_or_other_labs_permit_does_not_count`, `backend/cultures/lineage/tests/test_permit_scope.py::test_after_its_permit_ends_nothing_new_is_grown_or_preserved_of_an_agent`, `backend/cultures/lineage/tests/test_permit_scope.py::test_a_permit_that_ends_tomorrow_still_covers_today`, `backend/cultures/overview/tests/test_waiting.py::test_an_expiring_permit_says_how_many_vials_of_its_agents_the_lab_holds`, `backend/cultures/overview/tests/test_waiting.py::test_vials_held_after_their_permit_ended_wait_for_managers_until_they_are_gone`
- How: once no valid permit covers an agent, nothing new is grown, revived or preserved of it;
  shipment to another holder and destruction stay open. Home shows the managers each strain
  whose vials the lab still holds after the last permit that covered it ended, until they are
  gone or a new permit covers them, and 30 days before the end how many vials a permit covers.
- Limits: "without undue delay" has no number of days; the app shows the vials and does not
  date a deadline. The same holds for a quarantine pest's permit by our reading (2019/829,
  Annex I (h) and (i): the final use and the method of destruction on completion).

#### R-PERMIT-11 A quarantine pest's permit states its last day of validity

- Kind: law
- Source: Regulation (EU) 2016/2031, Art. 8(3); Delegated Regulation (EU) 2019/829, Art. 5
  (texts on EUR-Lex, 2016/2031 consolidated 2026-07-06); issue #394
- Quote: "Authorisations granted pursuant to paragraph 1 shall be limited as to the quantity of the pest that can be introduced, moved, held, multiplied or used and the length of time that are adequate for the activity concerned." and "The authorisation of the introduction into, and movement within, holding, multiplication and use, in the Union of the specified material, in accordance, as applicable, with Articles 8(1) and 48(1) of Regulation (EU) 2016/2031 shall be granted by the Member States for a limited period of time and only where the following conditions are satisfied:"
- Code: `backend/cultures/biosafety/services.py::QUARANTINE_EXPIRY_REQUIRED`, `backend/cultures/biosafety/services.py::authorisation_create`, `backend/cultures/biosafety/services.py::authorisation_check`, `backend/cultures/biosafety/admin.py::AuthorisationForm`, `backend/cultures/biosafety/migrations/0017_quarantine_permit_expiry_guard.py::"biosafety_labauthorisation_quarantine_expiry"`, `backend/cultures/biosafety/checks.py::open_ended_quarantine_permits`
- Tests: `backend/cultures/biosafety/tests/test_services.py::test_a_quarantine_permit_without_its_last_day_is_refused`, `backend/cultures/biosafety/tests/test_models.py::test_the_database_refuses_a_quarantine_permit_without_its_last_day`, `backend/cultures/biosafety/tests/test_admin.py::test_a_quarantine_permit_without_its_last_day_is_refused_on_the_form`, `backend/cultures/biosafety/tests/test_quarantine_expiry_migration.py::test_an_older_permit_without_its_last_day_is_listed_until_its_end_is_recorded`
- How: the service and the admin form refuse a quarantine pest's permit without `expires_on`
  with "A permit to hold quarantine pests is granted for a limited period: enter its last day of
  validity." on that field. A trigger refuses the same row for every writer: an insert without
  the day, an update that clears it or turns a permit into a quarantine one without it. A VRAT
  permit may still state no expiry (act 281/2002 Sb. sets none).
- Limits: a permit recorded before #394 without its day keeps its row: the migration does not
  fail on it, and the database check `biosafety.W001` lists each one in force at every
  `migrate` and with `manage.py check --database default`, until staff record its end (the day
  after the last day the paper states). Until then Home asks no notice of its end, and it
  carries no other permit on (R-QEND-01).

### RAT notices to SÚJB

#### R-RAT-01 A RAT is handled only 14 days after the lab's notice that names it

- Kind: law
- Source: act 281/2002 Sb., § 17a(1), (3) a)
- Quote: „V případě, že fyzická nebo právnická osoba hodlá poprvé nakládat s rizikovým biologickým agens nebo toxinem, je povinna ohlásit tuto skutečnost Úřadu 14 dnů před uskutečněním tohoto nakládání.“ and „Ohlášení podle odstavce 1 musí obsahovat a) druh rizikového biologického agens nebo toxinu“
- English: a person who intends to handle a risky agent or toxin for the first time notifies the
  Office 14 days before; the notice names the kind of agent.
- Code: `backend/cultures/biosafety/policy.py::require_notified`, `backend/cultures/biosafety/policy.py::notice_since`, `backend/cultures/strains/services/accession.py::strain_create`, `backend/cultures/strains/services/restrictions.py::strain_restriction_add`, `backend/cultures/lineage/services/_shared.py::require_permit_scope`, `backend/cultures/overview/selectors.py::_rat_without_notice`
- Tests: `backend/cultures/biosafety/tests/test_rat_notice.py::test_no_notice_refuses_the_rat_with_its_code_on_the_field`, `backend/cultures/biosafety/tests/test_rat_notice.py::test_a_notice_lets_its_agents_in_14_days_after_its_delivery`, `backend/cultures/biosafety/tests/test_rat_notice.py::test_the_fourteen_days_count_in_czech_days`, `backend/cultures/biosafety/tests/test_rat_notice.py::test_a_notice_covers_only_its_agents`, `backend/cultures/biosafety/tests/test_rat_notice.py::test_an_ended_notice_covers_nothing_from_its_end`, `backend/cultures/biosafety/tests/test_rat_notice.py::test_a_rat_without_its_entry_is_refused_with_an_example`, `backend/cultures/lineage/tests/test_register.py::test_a_rat_held_after_its_notice_ended_takes_no_new_work`, `backend/cultures/overview/tests/test_waiting.py::test_a_rat_held_without_a_notice_in_force_waits_for_managers`, `backend/cultures/biosafety/tests/test_api.py::test_a_manager_reads_a_notice_with_its_day_of_handling_and_agents`, `backend/cultures/strains/tests/test_services.py::test_an_added_rat_needs_the_labs_notice`
- How: a notice (biosafety.RatNotice) names its agents by their entry of annex 2 of decree
  474/2002 Sb. and the day it reached SÚJB. Accession, a new restriction, a passage, a revival
  and a preservation of a RAT are refused, with the entry and the day on the field, until a
  notice of the lab in force names the agent and 14 days have passed since its delivery,
  counted by the administrative code (act 500/2004 Sb., § 40(1) a), the delivery day not
  counted: delivered 1 December, handled from 15 December). Mirek's decision of 2026-12-05
  (#352) gives the RAT notice the count of the GMO notification (R-GMO-03), one count for every
  period (`policy.period_end`); it replaces his day-14 count of 2026-12-02. How SÚJB counts is
  Q-SUJB-10. A RAT
  restriction must name its entry, so the notice can be matched. RAT held without such a notice
  takes no new work: shipment and destruction stay open (Mirek's decision of 2026-12-01), and
  Home shows the managers each strain.
- Limits: the notice is recorded by staff in the admin (#320 brings a manager form). The app
  does not send the notice; it records the one the lab made. The receipt of a deposit does not ask
  whether it is a RAT: the first gate is its acceptance (#455).

#### R-RAT-02 A notice belongs to a workplace, and a RAT with a place needs the notice of its workplace

- Kind: law
- Source: act 281/2002 Sb., § 17a(3) b) with § 17(3) b)
- Quote: „Ohlášení podle odstavce 1 musí obsahovat ... b) údaje podle § 17 odst. 3 písm. b) a c)“, § 17(3) b): „pracoviště, kde se deklarovaná činnost provádí“
- English: the notice names the workplace where the activity takes place.
- Code: `backend/cultures/biosafety/models.py::RatNotice`, `backend/cultures/lineage/services/register.py::_vial_workplace_id`, `backend/cultures/lineage/services/register.py::_new_vials_workplace_id`, `backend/cultures/lineage/services/passages.py::batch_preserve`, `backend/cultures/lineage/services/passages.py::vial_revive`
- Tests: `backend/cultures/biosafety/tests/test_rat_notice.py::test_with_a_place_only_the_notice_of_that_workplace_counts`, `backend/cultures/lineage/tests/test_register.py::test_a_rat_is_preserved_only_into_a_workplace_whose_notice_names_it`
- How: Mirek's decision of 2026-12-01 ties a notice to one workplace of the lab (#171). A
  preservation asks the notice of the workplace its vials go to, a revival the workplace its vial
  counts in; an accession, a new restriction and a passage have no place yet and ask a notice at
  any workplace of the lab.

#### R-RAT-03 A reference or diagnostic workplace holds a diagnostic culture without a notice for less than 30 days

- Kind: law
- Source: act 281/2002 Sb., § 17a(4) b)
- Quote: „Ohlašovací povinnost podle odstavce 1 se nevztahuje na nakládání s ... b) diagnostickým vzorkem obsahujícím rizikové biologické agens nebo kulturou rizikového biologického agens získanou z tohoto vzorku po dobu kratší než 30 dnů v referenční nebo diagnostické laboratoři podle zvláštního právního předpisu“
- English: the duty to notify does not cover a diagnostic sample with a RAT, or a culture of it
  obtained from that sample, for less than 30 days in a reference or diagnostic laboratory under
  a special act.
- Code: `backend/cultures/biosafety/policy.py::require_notified`, `backend/cultures/biosafety/policy.py::designated`, `backend/cultures/biosafety/policy.py::require_designated_for`, `backend/cultures/biosafety/models.py::DiagnosticDesignation`, `backend/cultures/overview/selectors.py::_diagnostic_cultures_due`
- Tests: `backend/cultures/biosafety/tests/test_rat_notice.py::test_a_diagnostic_culture_of_a_designated_lab_is_held_for_less_than_30_days`, `backend/cultures/biosafety/tests/test_rat_notice.py::test_a_notice_covers_a_diagnostic_culture_after_its_30_days`, `backend/cultures/biosafety/tests/test_rat_notice.py::test_without_a_designation_a_diagnostic_culture_needs_a_notice`, `backend/cultures/lineage/tests/test_register.py::test_a_diagnostic_culture_is_grown_without_a_notice_for_30_days`, `backend/cultures/overview/tests/test_waiting.py::test_a_diagnostic_culture_waits_for_managers_14_days_before_its_30_days_end`, `backend/cultures/biosafety/tests/test_rat_notice.py::test_a_designation_belongs_to_a_workplace`, `backend/cultures/strains/tests/test_services.py::test_an_added_diagnostic_culture_needs_a_designated_workplace`, `backend/cultures/strains/tests/test_services.py::test_an_added_diagnostic_culture_counts_its_30_days_from_the_deposit`
- How: Mirek's decision of 2026-12-01 builds the exception, and his decisions of 2026-12-02 give
  the designation to a workplace of the lab (the act names the laboratory, a workplace is the
  lab's site) and count the 30 days from the Czech day the lab received the sample (its
  deposit). A lab with a designated workplace may record a RAT as a culture from a diagnostic
  sample, at accession or with a new restriction; it is handled without a notice on days 0 to
  29, at the designated workplace where the use has a place, and from day 30 nothing new is done
  with it until a notice covers it. Home warns the managers 14 days before and lists the overdue
  ones.
- Limits: what makes a workplace such a laboratory is Q-SUJB-9; the designation stores its basis
  as written. A strain accessioned without a deposit counts from the day its restriction was
  recorded (an assumption, ADR 0009). The 14 days of warning are an assumption too.

#### R-RAT-04 A notice and its agents are kept as recorded

- Kind: own control
- Source: ADR 0005 and ADR 0009: regulated records are append-only, with their audit.
- Code: `backend/cultures/biosafety/migrations/0010_rat_notice_audit_and_guards.py::"biosafety_ratnotice_guard"`, `backend/cultures/biosafety/migrations/0010_rat_notice_audit_and_guards.py::"biosafety_ratnoticeagent_guard"`, `backend/cultures/biosafety/services.py::rat_notice_create`, `backend/cultures/biosafety/services.py::rat_notice_end`
- Tests: `backend/cultures/biosafety/tests/test_rat_notice.py::test_the_database_keeps_a_notice_and_its_agents`, `backend/cultures/biosafety/tests/test_rat_notice.py::test_ending_a_notice_or_a_designation_takes_a_reason`
- How: a notice and a designation are never deleted and only get their end, once, with a
  reason the audit catalogue demands (rat_notice_ended, diagnostic_designation_ended, audit 0049;
  Mirek's decision of 2026-12-02); a notice's agents never change, another scope is another
  notice; the database refuses an agent that is no RAT and a workplace of another lab.

#### R-RAT-05 Everyone who handles a RAT holds a RAT security training from the last year

- Kind: law
- Source: act 281/2002 Sb., § 17c(1) d); the offence § 21b(1) h). Mirek's decision of
  2026-12-14 (#397, ADR 0009 amendment): gated like the VRAT security training of #330 (R-ACCESS-07) and the GMO
  training of #354 (R-GMO-13).
- Quote: „Každý, kdo nakládá s rizikovým biologickým agens nebo toxinem, je povinen“ and „d) zajistit, aby osoba, která má přístup k rizikovému biologickému agens nebo toxinu, byla každoročně proškolena v oblasti zabezpečení rizikových biologických agens a toxinů proti zneužití, krádeži a ztrátě, a“
- English: whoever handles a risky agent or toxin ensures that every person with access to it
  is trained every year in securing risky agents and toxins against misuse, theft and loss.
- Code: `backend/cultures/lineage/services/_shared.py::_require_rat_training`, `backend/cultures/lineage/services/_shared.py::_require_hands`, `backend/cultures/lineage/services/_shared.py::_require_hands_at_each`, `backend/cultures/lineage/services/checks.py::_consumed_vial`, `backend/cultures/lineage/services/destructions.py::_require_recorder_hands`, `backend/cultures/labs/models.py::TrainingKind`, `backend/cultures/labs/selectors.py::is_trained`, `backend/cultures/overview/selectors.py::_rat_training_to_renew`
- Tests: `backend/cultures/lineage/tests/test_rat_hands.py::test_a_rat_vial_is_handled_only_with_a_rat_training_of_the_last_year`, `backend/cultures/lineage/tests/test_rat_hands.py::test_a_rat_training_counts_its_last_day_and_stops_the_next`, `backend/cultures/lineage/tests/test_rat_hands.py::test_a_strain_that_is_no_rat_asks_no_rat_training`, `backend/cultures/lineage/tests/test_rat_hands.py::test_a_batch_check_that_uses_a_rat_vial_asks_the_hands_of_whoever_records_it`, `backend/cultures/lineage/tests/test_rat_hands.py::test_a_destruction_of_a_rat_vial_asks_the_hands_of_whoever_records_it`, `backend/cultures/lineage/tests/test_rat_hands.py::test_home_warns_30_days_before_a_rat_training_runs_out_and_lists_who_stopped`
- How: the people with access to a lab's RAT are the members who handle its vials (technician
  and up) while the lab holds a strain with an active RAT restriction. Placing, moving, a status
  change, a revival, a passage, a preservation, a batch check that consumes the vial and the
  recording of its destruction need the person's RAT security
  training (`Training`, kind `rat_security`) counting on the Czech day, a calendar year by
  `training_valid_until`: trained on 7 December 2026, it counts through 7 December 2027 and not
  on the 8th. Without one the step is refused with `rat_training_required`. A VRAT or GMO
  training does not count. Home warns managers 30 days before a handler's training runs out and
  lists the handlers who hold none.
- Limits: the act asks no list of the people with access to a RAT (§ 14a(4) is for VRAT), so
  the app counts the lab's handlers; a person with access who is no member (a visitor, a
  cleaner) is the lab's to train. Distribution's steps (reserve, ship) and a destruction's
  witness do not ask the training, as for VRAT (R-ACCESS-06).

### Notices to the public health authority

#### R-KHS-01 A strain of risk group 2 to 4 is used only 30 days after the lab's notice that covers its group

- Kind: law
- Source: act 258/2000 Sb., § 41(1)
- Quote: „Zaměstnavatel je povinen ohlásit příslušnému orgánu ochrany veřejného zdraví, že budou poprvé používány biologické činitele skupin 2 až 4, upravené zvláštním právním předpisem, a změny ve výkonu takové práce ... Hlášení je zaměstnavatel povinen učinit nejméně 30 dnů před zahájením práce a dále vždy, když dojde ke změně ohlášených údajů“
- English: the employer notifies the public health authority that agents of risk groups 2 to 4
  will be used for the first time, at least 30 days before the work starts, and again whenever
  the notified facts change.
- Code: `backend/cultures/biosafety/policy.py::require_health_notice`, `backend/cultures/biosafety/policy.py::health_from`, `backend/cultures/strains/services/accession.py::strain_create`, `backend/cultures/lineage/services/_shared.py::require_permit_scope`, `backend/cultures/overview/selectors.py::_health_notice_missing`
- Tests: `backend/cultures/biosafety/tests/test_health_notice.py::test_no_notice_refuses_a_group_2_strain_with_its_text`, `backend/cultures/biosafety/tests/test_health_notice.py::test_a_notice_covers_from_30_days_after_its_delivery`, `backend/cultures/biosafety/tests/test_health_notice.py::test_the_30_days_count_in_czech_days`, `backend/cultures/biosafety/tests/test_health_notice.py::test_a_notice_covers_its_group_and_those_below`, `backend/cultures/strains/tests/test_services.py::test_an_accession_of_group_2_needs_the_labs_health_notice`
- How: Mirek's decision of 2026-12-06 gates the notice like the RAT notice (R-RAT-01). A notice
  (biosafety.HealthNotice) names the authority, its reference, the day it reached the authority
  and the highest risk group it covers. Accession, a passage, a revival and a preservation of a
  strain of group 2 to 4 are refused, with the group and the day on the field, until a notice of
  the lab in force covers the group and 30 days have passed since its delivery, counted as every
  period (`policy.period_end`, #352: delivered 1 December, used from 31 December). A strain held
  without such a notice takes no new work; shipment and destruction stay open, and Home shows
  the managers each strain. Group 1 needs no notice.
- Limits: what the authority counts as „změna ohlášených údajů“ (a new strain of a group already
  notified?) is Q-KHS-1; the app asks no new notice for it. A raise of a held strain's risk group
  is not gated; the next use of the strain is. Recorded by staff in the admin (#320 brings a
  manager form). The app does not send the notice.

#### R-KHS-02 A notice belongs to a workplace, and a use with a place needs the notice of its workplace

- Kind: law
- Source: act 258/2000 Sb., § 41(1)
- Quote: „Zaměstnavatel je povinen ohlásit příslušnému orgánu ochrany veřejného zdraví, že budou poprvé používány biologické činitele skupin 2 až 4“
- English: the notice is of the work, which is done at a workplace.
- Code: `backend/cultures/biosafety/models.py::HealthNotice`, `backend/cultures/biosafety/policy.py::require_health_notice`
- Tests: `backend/cultures/biosafety/tests/test_health_notice.py::test_with_a_place_only_the_notice_of_that_workplace_counts`, `backend/cultures/lineage/tests/test_escape_notices.py::test_a_new_use_of_a_group_2_strain_needs_the_health_notice`
- How: as the RAT notice (R-RAT-02): preservation and revival ask the notice of the vials'
  workplace; accession and a passage, which have no place, take a notice at any workplace of the
  lab.

#### R-KHS-03 A notice is kept as recorded and ends once with its reason

- Kind: own control
- Source: ADR 0005, ADR 0009
- Code: `backend/cultures/biosafety/services.py::health_notice_create`, `backend/cultures/biosafety/services.py::health_notice_end`
- Tests: `backend/cultures/biosafety/tests/test_health_notice.py::test_a_notice_is_recorded_with_one_event`, `backend/cultures/biosafety/tests/test_health_notice.py::test_a_notice_ends_once_with_its_reason`, `backend/cultures/biosafety/tests/test_health_notice.py::test_the_database_keeps_a_notice`
- How: never deleted (the trigger, biosafety 0014); once written only its end is set, once, with
  a reason the audit catalogue requires (audit 0053).

### Escapes notified to the authority

#### R-ESC-01 Every loss of a VRAT, RAT or quarantine pest vial is an escape its authority is told of

- Kind: law
- Source: act 281/2002 Sb., § 13 l), § 17c(1) c) (the offence § 21b(1) a)); Implementing
  Regulation (EU) 2019/829, Art. 8(b)
- Quote: „bez zbytečného odkladu oznámit Úřadu únik vysoce rizikového biologického agens nebo toxinu do životního prostředí.“ and „c) oznámit bez zbytečného odkladu Úřadu únik rizikového biologického agens nebo toxinu do životního prostředí,“ and "any event resulting in the escape, or likelihood of escape, of pests referred to in point (a) into the environment, is notified immediately to the competent authority by the person responsible for the activities."
- English: report to SÚJB without undue delay an escape of a highly risky agent or toxin, and
  of a risky agent or toxin, into the environment; notify the competent authority immediately of any escape or likely escape of
  quarantine material.
- Code: `backend/cultures/lineage/services/losses.py::vial_escape_notice`, `backend/cultures/lineage/selectors.py::escape_due`, `backend/cultures/lineage/models.py::ESCAPE_NOTIFIED_KINDS`, `backend/cultures/lineage/migrations/0029_rat_escape_guard.py::"lineage_vialescapenotice_guard"`
- Tests: `backend/cultures/lineage/tests/test_escape_notices.py::test_a_lost_vrat_vial_is_notified_to_sujb_once_with_its_event`, `backend/cultures/lineage/tests/test_escape_notices.py::test_a_lost_quarantine_vial_is_notified_to_ukzuz_not_sujb`, `backend/cultures/lineage/tests/test_escape_notices.py::test_a_lost_rat_vial_is_notified_to_sujb_not_ukzuz`, `backend/cultures/lineage/tests/test_escape_notices.py::test_the_trigger_agrees_with_escape_due`, `backend/cultures/lineage/tests/test_escape_notices.py::test_the_day_of_the_loss_a_notice_follows_is_the_czech_day`
- How: Mirek's decision of 2026-12-06: a lost vial cannot be shown to stay contained, so every
  loss of a VRAT vial is notified to SÚJB and of a quarantine pest vial to ÚKZÚZ; a strain that
  is both owes both. Mirek's decision of 2026-12-14 (#397) adds RAT: § 17c(1) c) asks the same
  notice for a risky agent, so a lost RAT vial owes SÚJB the notice too, beside its police
  report (R-END-04). Whether SÚJB counts a lost vial as an escape „do životního prostředí" is
  Q-SUJB-11. A manager records the day and the authority's reference once per loss and
  authority (lineage.VialEscapeNotice), with a reason; the trigger of lineage 0020 holds the
  same rule as `escape_due` (lineage 0029 for RAT). Neither source sets a number of days, so the app counts none.
- Limits: an escape without a loss (a spill, a broken container) is not recorded here; the app
  does not send the notice.

#### R-ESC-02 Home and the vial list show the notice an escape owes until it is recorded

- Kind: own control
- Source: R-ESC-01
- Code: `backend/cultures/overview/selectors.py::_escapes_to_notify`, `backend/cultures/lineage/selectors.py::vial_list`
- Tests: `backend/cultures/lineage/tests/test_escape_notices.py::test_the_vial_list_and_home_show_the_notice_owed`
- How: the lab's managers see each lost vial and authority on Home; the vial row lists the
  notices owed with their day and reference once recorded.

#### R-BORDER-01 A GMO leaves for another state only after its notice to the ministry, made at the latest 5 days before

- Kind: law
- Source: act 78/2004 Sb., § 25(5)
- Quote: „Osoba, která hodlá dovézt nebo vyvézt geneticky modifikované organismy podle odstavce 3 nebo 4, je povinna ministerstvu nejpozději 5 dnů před uskutečněním dovozu nebo vývozu poskytnout informaci o druhu a množství geneticky modifikovaných organismů, které budou dovezeny nebo vyvezeny, a o předpokládaném vstupním nebo výstupním místě…“
- English: whoever intends to import or export GMOs tells the ministry, at the latest 5 days
  before, the kind and quantity of the GMOs and the expected entry or exit point.
- Code: `backend/cultures/distribution/services/border.py::check_gmo_notice`, `backend/cultures/distribution/services/border.py::request_border_notice`, `backend/cultures/distribution/services/two_person.py::request_confirm_shipment`
- Tests: `backend/cultures/distribution/tests/test_border_notices.py::test_a_gmo_leaves_only_5_days_after_its_notice_to_the_ministry`, `backend/cultures/distribution/tests/test_border_notices.py::test_a_notice_5_days_before_lets_the_gmo_leave`, `backend/cultures/distribution/tests/test_border_notices.py::test_a_gmo_staying_in_the_czech_republic_needs_no_notice`, `backend/cultures/distribution/tests/test_border_notices.py::test_the_notice_to_the_ministry_says_what_and_is_owed_only_for_a_gmo_abroad`
- How: every recipient outside the Czech Republic counts, EU states included (Mirek's decision
  of 2026-12-08, Q-MZP-3). A GMO request bound abroad is confirmed (dispatched) only when its
  notice to the ministry is recorded (day, reference, what it said) and today is at least the
  5th day after it, counted by the administrative code (`policy.period_end`): a notice made on
  1 December lets the GMO leave from 6 December. The notice is recorded before the shipment and
  never after (the trigger of distribution 0022). A GMO staying in the country owes nothing.
- Limits: the import of a GMO in a deposit is R-BORDER-04; the app does not send the notice.

#### R-BORDER-02 SÚJB is told within 5 days after a VRAT or RAT left or entered the Czech Republic

- Kind: law
- Source: act 281/2002 Sb., § 14(5), § 17b(1)
- Quote: „Držitel povolení je povinen oznámit Úřadu vstup vysoce rizikových biologických agens nebo toxinů na území České republiky nebo jejich opuštění území České republiky do 5 dnů ode dne uskutečnění.“ and „Právnická nebo fyzická osoba, která nakládá s rizikovým biologickým agens nebo toxinem, oznámí Úřadu vstup rizikového biologického agens nebo toxinu na území České republiky nebo jeho opuštění území České republiky do 5 dnů ode dne uskutečnění.“
- English: the holder tells the Office within 5 days of a VRAT or a RAT entering or leaving the
  Czech Republic.
- Code: `backend/cultures/distribution/services/border.py::exports_owed`, `backend/cultures/distribution/services/border.py::imports_owed`, `backend/cultures/distribution/services/border.py::deposit_border_notice`, `backend/cultures/overview/selectors.py::_border_notices_owed`
- Tests: `backend/cultures/distribution/tests/test_border_notices.py::test_a_rat_shipped_abroad_owes_its_notice_to_sujb_and_home_shows_it`, `backend/cultures/distribution/tests/test_border_notices.py::test_a_late_notice_to_sujb_is_recorded_and_marked_late`, `backend/cultures/distribution/tests/test_border_notices.py::test_a_notice_to_sujb_is_not_dated_before_the_shipment_and_is_owed_only_once_shipped`, `backend/cultures/distribution/tests/test_border_notices.py::test_a_rat_shipped_within_the_czech_republic_owes_nothing`, `backend/cultures/distribution/tests/test_border_notices.py::test_a_rat_deposited_from_abroad_owes_its_notice_to_sujb`, `backend/cultures/distribution/tests/test_border_notices.py::test_a_deposit_from_home_or_of_unrecorded_origin_owes_nothing`, `backend/cultures/distribution/tests/test_border_notices.py::test_a_notice_to_sujb_of_a_deposit_is_owed_only_after_it_came_and_not_dated_before`, `backend/cultures/deposits/tests/test_api.py::test_a_receipt_without_its_country_is_refused_with_the_fields_words`
- How: every foreign recipient or sender counts, EU states included (Mirek's decision of
  2026-12-08, Q-SUJB-6). The crossing is the shipment's Czech day, or a deposit's received_on
  when the deposit records the country it was sent from (`Deposit.sent_from`); a VRAT or RAT
  restriction in force then makes the notice owed. The last day is the 5th day after the
  crossing (`policy.period_end`). Home lists what is owed with its last day until a manager
  records the day and the reference; a notice after the last day is recorded and marked late,
  never refused. One notice per request or deposit (a unique index), never changed or deleted
  (the trigger of distribution 0022).
- Limits: every new deposit records the country it was sent from (decision of 2026-12-09); one
  received before #172 or imported from the former catalogue may hold none and owes nothing; the
  app does not send the notice.

#### R-BORDER-03 The carrier of a VRAT is informed of the goods and their safe handling, and that is documented

- Kind: law
- Source: act 281/2002 Sb., § 13 i)
- Quote: „informovat dopravce vysoce rizikového biologického agens nebo toxinu o povaze zboží, které mu bylo svěřeno, a o bezpečném způsobu nakládání s ním a toto informování dokumentovat,“
- English: inform the carrier of a highly risky agent of the nature of the goods and their safe
  handling, and document it.
- Code: `backend/cultures/distribution/services/border.py::check_carrier_input`, `backend/cultures/distribution/services/border.py::check_carrier_informed`, `backend/cultures/distribution/services/two_person.py::request_prepare_shipment`
- Tests: `backend/cultures/distribution/tests/test_border_notices.py::test_a_vrat_shipment_records_how_its_carrier_was_informed`, `backend/cultures/distribution/tests/test_border_notices.py::test_a_vrat_preparation_without_carrier_information_is_not_confirmed`
- How: the preparation of a shipment with a VRAT line records the Czech day the carrier was
  informed and how that is documented (`ShipmentPreparation.carrier_informed_on`,
  `carrier_information`, both or neither by a check constraint); its confirmation is refused
  when the preparation holds none (one prepared before #172 is withdrawn and prepared again).
  Every VRAT shipment, inside the country too.
- Limits: the documentation itself (a signed sheet) is kept outside the app.

### The end of the quarantine activity

#### R-QEND-01 ÚKZÚZ is told of the end of a quarantine pest permit's activity a month before

- Kind: law
- Source: ÚKZÚZ guide for confinement facilities (2022), on the holder's duties
- Quote: „oznámit ukončení činnosti alespoň 1 měsíc před plánovaným termínem ukončení“
- English: notify the end of the activity at least one month before its planned end.
- Code: `backend/cultures/lineage/quarantine_end.py::end_notices_due`, `backend/cultures/lineage/quarantine_end.py::month_before`, `backend/cultures/lineage/quarantine_end.py::_carried_on`, `backend/cultures/overview/selectors.py::_quarantine_ends_to_notify`
- Tests: `backend/cultures/lineage/tests/test_quarantine_end.py::test_a_permit_ending_is_owed_its_notice_from_45_days_before`, `backend/cultures/lineage/tests/test_quarantine_end.py::test_an_early_end_counts_from_its_day_before`, `backend/cultures/lineage/tests/test_quarantine_end.py::test_a_permit_is_carried_on_only_by_one_that_covers_its_pests`, `backend/cultures/lineage/tests/test_quarantine_end.py::test_a_permit_without_an_end_carries_nothing_on`, `backend/cultures/lineage/tests/test_quarantine_end.py::test_a_permit_without_its_agents_is_carried_on_by_none`, `backend/cultures/lineage/tests/test_quarantine_end.py::test_home_asks_the_managers`
- How: the planned end is the permit's last valid day: its expiry, or the day before a recorded
  end (`ended_on` is the first day it no longer holds; a recorded end in the future is the
  planned one). From 45 Czech days before it, Home asks the lab's managers for the notice, with
  the last day to send it: the same day of the month before (31 March gives the end of February),
  counted back by the calendar month as the Administrative Procedure Code § 40(1) c) counts
  months forward (Q-UKZUZ-6). A permit that another quarantine pest permit of the lab carries
  on owes nothing: the activity does not end. Since #394 the other permit carries it on only
  when it is in force on the day after the last day and covers every agent of the ending one,
  by list and code (R-PERMIT-08), and states its last day: a permit with no agent recorded is
  carried on by none, and one without its last day carries none on. A permit is granted for
  its pests and for a limited period (2016/2031, Art. 8(3): "limited as to the quantity of the pest … and the length of time that are adequate for the activity
  concerned"; 2019/829, Art. 5: "shall be granted by the Member States for a limited period of
  time"), so a permit for other pests does not continue the activity, and every new permit
  states its last day (R-PERMIT-11).
- Limits: the app does not send the notice. One other permit must cover all the agents: two
  permits that cover them only together do not carry it on, so the notice is asked (the
  stricter reading). A permit recorded before #394 with no expiry and no recorded end owes
  nothing until its end is recorded and carries no other permit on; the database check
  `biosafety.W001` lists it (R-PERMIT-11).

#### R-QEND-02 ÚKZÚZ is told when the last material of a quarantine pest strain is destroyed

- Kind: own control
- Source: R-QEND-01; issue #162
- Code: `backend/cultures/lineage/quarantine_end.py::end_notices_due`
- Tests: `backend/cultures/lineage/tests/test_quarantine_end.py::test_the_last_material_destroyed_owes_a_notice`
- How: a strain with a quarantine pest restriction in force, at least one destroyed vial and
  none held (available, reserved, quarantined, to destroy) owes a notice from the Czech day of
  its last destruction, on the lab's quarantine pest permit in force that day (else the one that
  started last).
- Limits: the item is per strain, as the issue asks; whether ÚKZÚZ wants it per strain or only
  when the lab's whole activity ends is Q-UKZUZ-1.

#### R-QEND-03 The notice is recorded once, by a named manager, with ÚKZÚZ's reference

- Kind: own control
- Source: R-QEND-01; #351 (names kept on retained records)
- Code: `backend/cultures/lineage/services/quarantine_end.py::quarantine_end_notice_record`, `backend/cultures/lineage/migrations/0028_quarantine_end_notice_audit_and_guard.py::"lineage_quarantineendnotice_guard"`
- Tests: `backend/cultures/lineage/tests/test_quarantine_end.py::test_a_notice_is_recorded_once_with_its_event_and_settles_it`, `backend/cultures/lineage/tests/test_quarantine_end.py::test_a_wrong_notice_is_refused_on_its_field`, `backend/cultures/lineage/tests/test_quarantine_end.py::test_only_a_named_manager_records_it`, `backend/cultures/lineage/tests/test_quarantine_end.py::test_the_recorder_s_name_stays_after_an_erasure`
- How: a manager records the day ÚKZÚZ was told (not in the future) and ÚKZÚZ's reference, with
  a reason (lineage.QuarantineEndNotice, event `quarantine_end_notified`); only a notice Home
  asks for, once. The reference must carry a digit: ÚKZÚZ numbers its references, and a value
  without one is most likely a name, which the field must not hold. The recorder's first and
  last name are kept on the record (#351); the row is never changed or deleted (trigger).

#### R-QEND-04 Only ends and destructions from the day the reminders started are asked

- Kind: own control
- Source: R-QEND-01; Mirek's decision of 2026-12-09
- Code: `backend/cultures/lineage/quarantine_end.py::_watch_since`, `backend/cultures/lineage/migrations/0028_quarantine_end_notice_audit_and_guard.py::"lineage_quarantineendwatch"`
- Tests: `backend/cultures/lineage/tests/test_quarantine_end.py::test_an_end_before_the_day_the_reminders_start_raises_nothing`, `backend/cultures/lineage/tests/test_quarantine_end.py::test_the_last_material_destroyed_owes_a_notice`
- How: the migration that deploys the feature writes the Czech day it runs into the one row of
  lineage.QuarantineEndWatch; the runtime role only reads it. A permit whose last valid day, or a
  strain whose last destruction, falls before that day raises nothing; on that day it counts.
  Without the row nothing is asked.
- Limits: an end before deployment that was never notified is not found by the app.

### GMO authorisations for contained use

#### R-BORDER-04 A GMO deposited from abroad is accepted only after its notice to the ministry, late ones marked

- Kind: law
- Source: act 78/2004 Sb., § 25(5)
- Quote: „Osoba, která hodlá dovézt nebo vyvézt geneticky modifikované organismy podle odstavce 3 nebo 4, je povinna ministerstvu nejpozději 5 dnů před uskutečněním dovozu nebo vývozu poskytnout informaci o druhu a množství geneticky modifikovaných organismů, které budou dovezeny nebo vyvezeny, a o předpokládaném vstupním nebo výstupním místě…“
- English: whoever intends to import GMOs tells the ministry, at the latest 5 days before, the
  kind and quantity of the GMOs and the expected entry point.
- Code: `backend/cultures/distribution/services/border.py::check_gmo_import_notice`, `backend/cultures/distribution/services/border.py::deposit_border_notice`, `backend/cultures/deposits/services.py::deposit_accept`
- Tests: `backend/cultures/distribution/tests/test_border_notices.py::test_a_gmo_from_abroad_is_not_accepted_before_its_notice_to_the_ministry`, `backend/cultures/distribution/tests/test_border_notices.py::test_a_notice_fewer_than_5_days_before_the_receipt_is_recorded_late`, `backend/cultures/distribution/tests/test_border_notices.py::test_a_gmo_from_home_needs_no_notice_and_a_decided_deposit_takes_none`
- How: Mirek's decision of 2026-12-09: a deposit sent from another country is an import. The
  app learns that the material is a GMO when the deposit is accepted with a GMO restriction, so
  the acceptance is refused until the notice to the ministry is recorded on the deposit (day,
  reference, what it said: the GMOs, their quantity and the entry point). The notice is in time
  when its 5th day after it (`policy.period_end`) is at most the received day: received on
  6 December, made by 1 December. One made later is recorded and marked late, not refused. It is
  recorded while the deposit is undecided (the trigger of distribution 0022), once.
- Limits: Home lists nothing for it, since nothing marks a deposit as a GMO before its
  acceptance; the page of an undecided deposit from abroad offers the record.

#### R-GMO-01 A GMO is used only under an authorisation that names it, of its category or higher

- Kind: law
- Source: act 78/2004 Sb., § 4(2), § 15(2), § 16(4) b)
- Quote: „Oprávnění k uzavřenému nakládání vzniká na základě povolení k uzavřenému nakládání, popřípadě oznámení.“ and „Uzavřeně nakládat lze pouze v takovém uzavřeném prostoru, který splňuje požadavky na uzavření a ochranná opatření stanovená pro příslušnou nebo vyšší kategorii rizika.“ and „... musí ... vždy obsahovat ... b) informace o geneticky modifikovaných organismech“
- English: the authorisation for contained use arises from a permit, or a notification; contained
  use is only in a space that meets the requirements of its risk category or a higher one; the
  notification or application names the GMOs.
- Code: `backend/cultures/biosafety/policy.py::require_contained`, `backend/cultures/biosafety/policy.py::gmo_covers`, `backend/cultures/strains/services/accession.py::strain_create`, `backend/cultures/strains/services/restrictions.py::_require_notice_or_authorisation`, `backend/cultures/lineage/services/_shared.py::require_permit_scope`
- Tests: `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_no_authorisation_refuses_the_gmo_with_its_code_on_the_field`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_an_authorisation_covers_only_the_gmos_it_names`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_gmo_above_the_category_it_is_named_with_is_refused`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_restriction_without_a_gmo_of_the_list_is_refused`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_two_authorisations_name_one_gmo_of_the_list`, `backend/cultures/strains/tests/test_services.py::test_a_gmo_restriction_points_to_the_gmo_picked_from_the_lab_list`, `backend/cultures/biosafety/tests/test_api.py::test_a_member_reads_the_lab_gmo_list_by_name`, `backend/cultures/strains/tests/test_services.py::test_an_added_gmo_needs_an_authorisation_naming_it_and_keeps_its_gmo`, `backend/cultures/strains/tests/test_services.py::test_an_added_gmo_above_the_category_it_is_named_with_is_refused`
- How: the lab keeps a list of its GMOs (biosafety.LabGmo). An authorisation
  (biosafety.GmoAuthorisation) names GMOs of that list (GmoOrganism), each with its risk
  category; it covers a named GMO, never a whole category (Mirek's decision of 2026-12-02). A
  strain's GMO restriction points to a GMO of the list, picked from it, not typed (Mirek's
  decision of 2026-12-03), with its category. Accession, a new restriction, a passage, a revival
  and a preservation of a GMO are refused, with the reason on the field, unless an authorisation
  of the lab names that record with a category at least the restriction's and covers it today. A
  GMO restriction recorded before #182 points to no record and is covered by nothing.
- Limits: a GMO joins the list with the authorisation or risk assessment that first names it;
  two names of one lab that differ only in case are one GMO. The authorisation is recorded by
  staff in the admin (#320 brings a manager form). The app does not file the notification; it
  records the one the lab filed.

#### R-GMO-02 An authorisation belongs to a workplace, and a GMO with a place needs the one of its workplace

- Kind: law
- Source: act 78/2004 Sb., § 16(3), § 16(4) d)
- Quote: „Oznámení nebo žádost o povolení pro uzavřené nakládání musí být ministerstvu podány před prvním uzavřeným nakládáním v uzavřeném prostoru podle § 15 odst. 2.“
- English: the notification or the permit application is filed before the first contained use in
  the contained space.
- Code: `backend/cultures/biosafety/models.py::GmoAuthorisation`, `backend/cultures/lineage/services/_shared.py::_require_gmo_authorisations`, `backend/cultures/lineage/services/passages.py::batch_preserve`, `backend/cultures/lineage/services/passages.py::vial_revive`
- Tests: `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_with_a_place_only_the_authorisation_of_that_workplace_counts`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_another_labs_authorisation_covers_nothing`, `backend/cultures/lineage/tests/test_register.py::test_a_gmo_is_preserved_only_into_a_workplace_whose_authorisation_names_it`
- How: Mirek's decision of 2026-12-02 ties an authorisation to one workplace of the lab (#171),
  the contained space. A preservation asks the authorisation of the workplace its vials go to, a
  revival the workplace its vial counts in; an accession, a new restriction and a passage have no
  place yet and ask one at any workplace of the lab.

#### R-GMO-03 An authorisation covers its GMOs from the day the act lets the use start

- Kind: law
- Source: act 78/2004 Sb., § 16(2), § 16a(3)
- Quote: „Uzavřené nakládání první kategorie rizika může být zahájeno ihned po podání oznámení. Uzavřené nakládání druhé kategorie rizika může být zahájeno po uplynutí 45 dnů ode dne podání oznámení, ... Se souhlasem ministerstva lze uzavřené nakládání druhé kategorie rizika zahájit i před uplynutím této lhůty“ and „Oprávnění k uzavřenému nakládání, které bylo ... zařazeno do třetí nebo čtvrté kategorie rizika, vzniká dnem nabytí právní moci povolení pro uzavřené nakládání.“
- English: category 1 starts at once after the notification; category 2 after 45 days from the
  day of the notification, or earlier with the ministry's consent; categories 3 and 4 on the day
  the permit takes legal effect.
- Code: `backend/cultures/biosafety/policy.py::gmo_start`, `backend/cultures/biosafety/services.py::gmo_authorisation_check`
- Tests: `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_category_1_starts_on_its_filing_day`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_category_2_starts_the_day_after_its_45_days`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_the_45_days_count_in_czech_days`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_the_ministrys_consent_starts_category_2_earlier`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_permit_covers_from_its_legal_effect`
- How: Mirek's decision of 2026-12-03 counts the 45 days by the administrative code (act
  500/2004 Sb., § 40(1) a): a period starts on the day after the event): they end on the 45th
  day after filing and a category 2 notification covers its GMOs from the day after (filed on 1
  October: from 16 November), or from the ministry's consent when earlier. The consent is entered
  with the notification and never later (decision of 2026-12-03). Czech days.
- Limits: the ministry's own count is Q-MZP-1, open for confirmation.

#### R-GMO-04 A permit covers to its last day, and after it while a renewal asked in time waits

- Kind: law
- Source: act 78/2004 Sb., § 16c(4)
- Quote: „Platnost povolení pro uzavřené nakládání musí být časově omezena. Ministerstvo může na základě žádosti oprávněného, podané nejpozději do 60 dnů přede dnem uplynutí platnosti povolení, ... dobu platnosti povolení prodloužit. Oprávněná osoba může pokračovat v uzavřeném nakládání v rozsahu a v souladu s podmínkami stanovenými v povolení až do vydání rozhodnutí o žádosti o jeho prodloužení.“
- English: a permit is always limited in time; a renewal asked at least 60 days before its expiry
  lets the use go on until the decision.
- Code: `backend/cultures/biosafety/policy.py::gmo_last_day`, `backend/cultures/biosafety/services.py::gmo_permit_renewal_request`, `backend/cultures/biosafety/services.py::gmo_permit_renewal_decide`, `backend/cultures/overview/selectors.py::_gmo_permits_expiring`
- Tests: `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_permit_covers_to_its_last_day`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_renewal_asked_in_time_keeps_the_permit_until_the_decision`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_renewal_asked_late_keeps_nothing`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_decision_moves_the_last_day_or_ends_the_wait`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_permit_takes_one_renewal_request`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_wrong_renewal_request_or_decision_is_refused`, `backend/cultures/overview/tests/test_waiting.py::test_a_gmo_permit_waits_for_managers_90_days_before_its_last_day`, `backend/cultures/biosafety/tests/test_api.py::test_a_manager_reads_an_authorisation_with_its_days_gmos_and_renewals`
- How: a permit states its last day. A renewal request (GmoPermitRenewal) filed at least 60 days
  before it keeps the permit covering after it until the decision is recorded: granted, the last
  day moves to the new one; refused, the permit covers to the day before the decision. A request
  filed later keeps nothing. One request a permit, waiting or decided (Mirek's decision of
  2026-12-03): another scope or term is a new permit. Home shows the managers a permit 90 days before its last day, while
  no renewal asked in time waits (Mirek's decision of 2026-12-02).

#### R-GMO-05 A notified workplace takes a new category 1 GMO by its risk assessment, nothing more

- Kind: law
- Source: act 78/2004 Sb., § 16a(4), (5), § 16c(1)
- Quote: „Jestliže se má následně v uzavřeném prostoru oznámeném podle odstavce 1 nakládat s geneticky modifikovanými organismy, které v tomto oznámení nebyly uvedeny, a výsledkem hodnocení rizika ... je jeho zařazení do první kategorie rizika, předloží oznamovatel ministerstvu pouze příslušné hodnocení rizika s odkazem na předchozí oznámení ... Uzavřené nakládání s těmito organismy může být zahájeno ihned po předložení hodnocení rizika.“ and „... je jeho zařazení do druhé kategorie rizika, je oznamovatel povinen podat ministerstvu nové oznámení.“
- English: a new GMO of category 1 in a notified space needs only its risk assessment, referring
  to the notification, and may be used at once; a new one of category 2 needs a new notification.
- Code: `backend/cultures/biosafety/services.py::gmo_organism_add`, `backend/cultures/biosafety/migrations/0012_gmo_authorisation_audit_and_guards.py::"biosafety_gmoorganism_guard"`
- Tests: `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_risk_assessment_adds_a_category_1_gmo_usable_at_once`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_gmo_added_later_is_not_used_before_its_risk_assessment`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_a_permit_takes_no_gmo_by_a_risk_assessment`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_the_database_adds_by_a_risk_assessment_only_category_1_to_a_notification`
- How: staff add the GMO with its risk assessment's reference and day; it is category 1 and
  usable from that day. A permit covers only the GMOs it names (§ 16c(1)): a new GMO needs a
  new permit, and a new category 2 GMO a new notification.

#### R-GMO-06 An authorisation, its GMOs and its renewals are kept as recorded

- Kind: own control
- Source: ADR 0005 and ADR 0009: regulated records are append-only, with their audit.
- Code: `backend/cultures/biosafety/migrations/0012_gmo_authorisation_audit_and_guards.py::"biosafety_gmoauthorisation_guard"`, `backend/cultures/biosafety/migrations/0012_gmo_authorisation_audit_and_guards.py::"biosafety_gmopermitrenewal_guard"`, `backend/cultures/biosafety/services.py::gmo_authorisation_end`
- Tests: `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_an_authorisation_ends_once_with_its_reason`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_the_database_keeps_an_authorisation_its_gmos_and_renewals`, `backend/cultures/biosafety/tests/test_gmo_authorisation.py::test_the_database_keeps_the_lab_gmo_list`
- How: an authorisation is never deleted; it gets only its end, once, with a reason the audit
  catalogue demands (gmo_authorisation_ended, audit 0051; Mirek's decision of 2026-12-02). Its
  GMOs never change and are of its own lab's list; a GMO of the list is never renamed or deleted;
  a renewal gets its decision once; the database refuses a workplace of another lab.

#### R-GMO-07 A GMO held without an authorisation takes no new work and is shown to the managers

- Kind: law
- Source: act 78/2004 Sb., § 4(2)
- Quote: „Oprávnění k uzavřenému nakládání vzniká na základě povolení k uzavřenému nakládání, popřípadě oznámení.“
- English: no contained use without the authorisation.
- Code: `backend/cultures/lineage/services/_shared.py::require_permit_scope`, `backend/cultures/overview/selectors.py::_gmo_without_authorisation`
- Tests: `backend/cultures/lineage/tests/test_register.py::test_a_gmo_held_after_its_authorisation_ended_takes_no_new_work_but_leaves`, `backend/cultures/overview/tests/test_waiting.py::test_a_gmo_held_without_an_authorisation_in_force_waits_for_managers`
- How: a GMO the lab holds that no authorisation covers today (none recorded, ended, ran out)
  takes no passage, revival or preservation; marking it to destroy, destruction and shipment stay
  open (Mirek's decision of 2026-12-02, as for a permit's agent in #170 and a RAT in #181). Home
  shows the managers each strain. A GMO strain recorded before #182 points to no GMO of the list,
  so it stops until a curator ends its restriction and records it again with the GMO picked from
  the list (kept by Mirek on 2026-12-03).

#### R-GMO-08 Every movement of a GMO's material writes an entry in its authorisation's diary

- Kind: law
- Source: decree 209/2004 Sb., § 8(3) a), b), f); act 78/2004 Sb., § 19 b)
- Quote: „Provozní deník, který se vede v průběhu nakládání s geneticky modifikovanými organismy, obsahuje a) popis nakládání s geneticky modifikovanými organismy, b) údaje o průběhu nakládání s geneticky modifikovanými organismy, zejména každou odlišnost od popisu uvedeného v písmenu a), ... f) datum každého záznamu, jméno a podpis osoby, která jej provedla.“ and „vést dokumentaci o nakládání s geneticky modifikovanými organismy pro každé pracoviště“
- English: the operating diary, kept during the handling, holds the description of the handling,
  its course and every deviation from the description, and the day, name and signature of each
  entry; the documentation is kept per workplace.
- Code: `backend/cultures/lineage/services/diary.py::diary_movement_locked`, `backend/cultures/lineage/services/diary.py::diary_accession_locked`, `backend/cultures/lineage/services/diary.py::diary_transfer_locked`, `backend/cultures/lineage/services/diary.py::gmo_diary_describe`
- Tests: `backend/cultures/lineage/tests/test_gmo_diary.py::test_an_accession_and_a_preservation_write_their_entries_in_the_authorisations_diary`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_material_leaving_writes_an_issue_entry`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_the_handling_is_described_once_by_a_keeper`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_a_gmo_vial_moved_to_another_workplace_leaves_one_diary_and_enters_the_other`
- How: one diary per GMO authorisation (#182), so per workplace (Mirek's decision of
  2026-12-05). A GMO strain's accession and every movement of its vials (preservation, a revival
  or passage that uses vials, shipment, loss, destruction, entered in error) write an entry by
  themselves, in the transaction of the movement and beside its SÚJB register lines: the day, the
  strain, its GMO, the vials and their direction, and who moved them. The entry goes in the
  diary of each authorisation that names the GMO at the vials' workplace and covers it, or, for
  material no authorisation covers any more (shipment and destruction stay open, R-GMO-07), the
  latest that named it.
  A vial moved to another workplace, another contained space, writes "moved to" in the old
  authorisation's diary and "moved from" in the new one's, in the move's transaction, like the
  register's transfer lines (Mirek's decision of 2026-12-06). A keeper writes the description of the handling once; a later change is
  a deviation entry (§ 8(5)).

#### R-GMO-09 People write inspections, incidents, deviations and primary data

- Kind: law
- Source: decree 209/2004 Sb., § 8(3) b) to e), (5)
- Quote: „c) primární údaje získané během nakládání s geneticky modifikovanými organismy, d) zápisy o veškerých provedených inspekcích, kontrolách a jejich výsledcích, e) zápisy o veškerých mimořádných událostech a haváriích“ and „Pokud během nakládání s geneticky modifikovanými organismy dojde ke změně oproti popisu nakládání, je třeba uvést v provozním deníku důvod změny a datum, kdy bylo o změně rozhodnuto nebo kdy nastala.“
- English: the diary holds primary data, every inspection and check with its result, and every
  incident and accident; a change from the description is entered with its reason and the day it
  was decided or happened.
- Code: `backend/cultures/lineage/services/diary.py::gmo_diary_entry_write`
- Tests: `backend/cultures/lineage/tests/test_gmo_diary.py::test_people_write_inspections_incidents_deviations_and_data`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_a_manual_entry_takes_the_fields_of_its_kind`
- How: a member who handles the lab's vials, or a register keeper, writes an entry of one of
  four kinds: an inspection with its result, an incident, a deviation with its reason and day, or
  primary data and notes. Each kind takes only its fields.

#### R-GMO-10 A register keeper signs each entry; a correction keeps the original readable

- Kind: law
- Source: decree 209/2004 Sb., § 8(3) f), (6), (7); decision of 2026-12-05 (signed like the SÚJB register)
- Quote: „V záznamu musí být uvedeno jméno a podpis osoby, která záznam učinila, a datum záznamu. Jakékoli změny v původních údajích ... se zapisují tak, aby byl čitelný původní záznam, v takovém případě musí být připojen důvod změny údaje, jméno a podpis osoby, která o změně rozhodla a která změnu provedla, a datum“
- English: an entry carries the name and signature of who made it and its day; a change keeps the
  original readable and states the reason, who decided it, who made it and the day.
- Code: `backend/cultures/lineage/services/diary.py::gmo_diary_entry_sign`, `backend/cultures/lineage/services/diary.py::gmo_diary_entry_correct`, `backend/cultures/overview/selectors.py::_gmo_handlers_without_name`
- Tests: `backend/cultures/lineage/tests/test_gmo_diary.py::test_a_register_keeper_signs_each_entry_once_in_any_order`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_a_correction_names_the_entry_and_keeps_it_readable`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_the_names_stay_on_the_entry_when_the_person_is_erased`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_signing_or_writing_by_hand_needs_a_recorded_name`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_a_signature_without_a_fresh_second_factor_is_refused`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_a_member_without_a_name_moves_no_gmo_and_home_tells_the_managers`
- How: every entry is written unsigned, then a register keeper of the lab (#171) signs it with a
  fresh second factor, in any order, once (Mirek's decision of 2026-12-05: like the register;
  Q-MZP-2 asks the ministry whether this counts as „podpis“). Home shows the keepers the
  entries to sign. A correction is a new entry that names the corrected one, with its reason and
  the member who decided it; who made it is its writer. The first and last names of who wrote,
  decided and signed are kept on the entry as they were then (Mirek's decision of 2026-12-05):
  erasing the person later (users.services.user_erase) clears the user's names, never the
  diary's, kept for the five years the law asks (GDPR Art. 6(1)(c), 17(3)(b), as for a shipment
  recipient's contact). Moving a GMO, a hand-written entry, a decision on a correction, signing,
  describing and closing all need a recorded first and last name, refused with `name_missing`
  otherwise (Mirek's decision of 2026-12-06: no username in its place); Home shows the managers
  each member who handles the vials of a lab with a GMO authorisation and has no name. The
  service checks the signer's fresh second factor itself, as the register's since #353. The
  diary shows and prints the kept names, never a username.

#### R-GMO-11 The diary closes once with the final report and is kept five years

- Kind: law
- Source: decree 209/2004 Sb., § 8(8); act 78/2004 Sb., § 19 b)
- Quote: „Dokumentace nakládání s geneticky modifikovanými organismy se ukončí závěrečnou zprávou ... kladně posouzenou odborným poradcem.“ and „uchovávat ji po dobu nejméně 5 let od ukončení nakládání v případě uzavřeného nakládání“
- English: the documentation ends with a final report the expert adviser assessed positively; it
  is kept at least five years after the contained use ends.
- Code: `backend/cultures/lineage/services/diary.py::gmo_diary_close`, `backend/cultures/lineage/services/diary.py::keep_until`
- Tests: `backend/cultures/lineage/tests/test_gmo_diary.py::test_the_diary_closes_once_with_its_final_report_and_is_kept_five_years`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_the_database_keeps_every_entry_and_the_diary`
- How: a keeper closes the diary with the day, the final report's reference and the adviser's
  assessment, every entry signed; a closed diary takes no entry and never changes. The diary
  shows its keep-until day, five years from the close (a close on 29 February keeps to 1 March).
  Nothing is ever deleted (triggers).

#### R-GMO-12 The final report reaches the ministry within 60 days of the end

- Kind: law
- Source: act 78/2004 Sb., § 19 d); decree 209/2004 Sb., § 8(1) j), (8)
- Quote: „zaslat ministerstvu do 60 dnů od ukončení nakládání s geneticky modifikovanými organismy závěrečnou zprávu o průběhu a důsledcích této činnosti, zejména s ohledem na rizika ohrožení zdraví a životního prostředí“
- English: within 60 days of the end of the contained use, the final report on its course and
  consequences goes to the ministry.
- Code: `backend/cultures/biosafety/policy.py::gmo_end_day`, `backend/cultures/biosafety/policy.py::gmo_final_report_due`, `backend/cultures/biosafety/services.py::gmo_final_report_record`, `backend/cultures/overview/selectors.py::_gmo_final_reports_due`
- Tests: `backend/cultures/lineage/tests/test_gmo_diary.py::test_the_final_report_is_due_60_days_after_the_use_ended_and_recorded_once`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_the_recorder_s_name_stays_on_the_report_through_an_erasure`
- How: the use ends on the authorisation's recorded end, or for a permit on its last day once
  passed with no renewal keeping it (`gmo_end_day`). Home lists the report to managers from that
  day, due 60 days after it counted by the administrative code (`policy.period_end`, #352).
  A manager records the day sent and the reference once, after the use ended and after the GMO
  diary closed with its final report (that report is the one sent, § 8(8)); the recorder's name
  stays on the row through an erasure (#351); the row never changes (trigger, biosafety 0016).
  Nothing else waits for it (Mirek's decision of 2026-12-08).

#### R-GMO-13 Who moves a GMO or writes its diary holds a GMO training of the last year

- Kind: law
- Source: act 78/2004 Sb., § 19 g); decree 209/2004 Sb., § 8(1) k)
- Quote: „zajistit školení zaměstnanců před zahájením nakládání s geneticky modifikovanými organismy a jejich proškolování při každé změně pracovních postupů, nejméně však jedenkrát za rok“
- English: staff are trained before contained use starts, again at every change of the working
  procedures, and at least once a year.
- Code: `backend/cultures/lineage/services/diary.py::_require_gmo_training`, `backend/cultures/labs/selectors.py::is_trained`, `backend/cultures/overview/selectors.py::_gmo_training_to_renew`
- Tests: `backend/cultures/lineage/tests/test_gmo_diary.py::test_a_member_without_a_gmo_training_moves_no_gmo_and_writes_nothing`, `backend/cultures/lineage/tests/test_gmo_diary.py::test_home_warns_30_days_before_a_gmo_training_runs_out_and_lists_who_stopped`
- How: gated like the VRAT security training of #330 (Mirek's decision of 2026-12-08): every
  entry of the GMO diary, which every movement of GMO material writes (R-GMO-08), needs its
  writer's GMO training (`Training`, kind GMO) counting on the Czech day, a calendar year by
  `training_valid_until`; without one the movement is refused with `gmo_training_required`.
  Home warns managers 30 days before a handler's training runs out and lists handlers whose GMO
  work stopped. A training at a change of the working procedures is recorded the same way; the
  app does not know when procedures change.

### Where regulated material is stored

#### R-MASK-01 A regulated vial's location is masked in every list, detail and write answer

- Kind: own control
- Source: ADR 0009, amendment 2026-10-19. WHO Laboratory biosecurity guidance (2024), 6.3.1:
  "The inventory of high-consequence material should be treated as sensitive information" (a
  guidance, not a law).
- Code: `backend/cultures/lineage/services/locations.py::is_regulated`, `backend/cultures/lineage/services/locations.py::location_of`, `backend/cultures/lineage/selectors.py::_regulated`
- Tests: `backend/cultures/lineage/tests/test_masking.py::test_lists_and_details_never_carry_a_regulated_location`, `backend/cultures/lineage/tests/test_masking.py::test_moving_a_regulated_vial_shows_neither_where_it_was_nor_where_it_went`, `backend/cultures/lineage/tests/test_masking.py::test_one_ended_and_one_active_restriction_stay_masked`

#### R-MASK-02 A reveal needs a location grant of the person, and its event is committed before the location is read

- Kind: own control
- Source: ADR 0009, amendment 2026-10-19.
- Code: `backend/cultures/lineage/services/locations.py::vial_reveal_location`, `backend/cultures/labs/services.py::holds_location_grant`
- Tests: `backend/cultures/lineage/tests/test_masking.py::test_without_the_grant_no_role_reveals`, `backend/cultures/lineage/tests/test_masking.py::test_a_holder_of_the_grant_reveals_and_the_reveal_is_recorded`, `backend/cultures/lineage/tests/test_masking.py::test_a_failed_event_write_fails_the_reveal_without_the_location`, `backend/cultures/lineage/tests/test_masking.py::test_the_reveal_is_committed_before_the_location_is_read`, `backend/cultures/lineage/tests/test_masking.py::test_no_role_implies_the_grant`

#### R-MASK-03 Location grants are rows, revoked once and never deleted, and revoked with the membership and with the deactivation

- Kind: own control
- Source: ADR 0009, amendment 2026-10-19; addendum 2026-12-26 (#508), Mirek's decision: a
  location grant ends when its user is deactivated, as the VRAT access and the keeper
  designation do.
- How: leaving the lab ends the grant with the membership. Deactivating the account ends every
  open grant of the person, proposed or confirmed, in the same transaction, each with its
  `location_grant_revoked` event. Activating the account again brings none back: a new grant is
  proposed and confirmed by two managers. The table refuses at commit an inactive account with an
  open grant, so a write past the services cannot leave one. Grants left open for accounts
  deactivated before #508 ended in labs 0018, with their events.
- Code: `backend/cultures/labs/services.py::location_grant_revoke`, `backend/cultures/labs/services.py::membership_delete`, `backend/cultures/labs/services.py::location_grants_end_for_users`, `backend/cultures/users/services.py::user_deactivate`, `backend/cultures/users/services.py::users_deactivate`, `backend/cultures/labs/migrations/0008_locationgrant_confirmation_guard.py::"labs_locationgrant_guard"`, `backend/cultures/labs/migrations/0018_locationgrant_holder_deactivated.py::"labs_locationgrant_holder_deactivated"`
- Tests: `backend/cultures/labs/tests/test_location_grants.py::test_a_grant_is_revoked_once`, `backend/cultures/labs/tests/test_location_grants.py::test_removing_the_member_revokes_the_grant_in_the_same_transaction`, `backend/cultures/labs/tests/test_location_grants.py::test_one_open_grant_per_person_and_lab`, `backend/cultures/labs/tests/test_location_grants.py::test_deactivating_the_user_ends_every_grant_and_activating_brings_none_back`, `backend/cultures/labs/tests/test_location_grants.py::test_deactivating_many_users_ends_their_grants`, `backend/cultures/labs/tests/test_location_grants.py::test_a_refused_deactivation_ends_no_grant_and_another_deactivation_ends_only_its_own`, `backend/cultures/labs/tests/test_location_grants.py::test_the_table_refuses_a_deactivation_exactly_when_the_service_ends_a_grant`, `backend/cultures/labs/tests/test_location_grant_migration.py::test_a_grant_of_an_inactive_account_ends_with_its_event_and_others_stay`
- Limits: this is the grant to see a stored location, not the list of people with access to the
  agent (act 281/2002 Sb., § 14a(4)): that is R-ACCESS-01. The two are not linked. A membership
  deleted past the services leaves its grant open; `holds_location_grant` then answers no, as it
  does for an inactive account.

#### R-MASK-04 The box grid shows a regulated position as taken and names nothing

- Kind: own control
- Source: ADR 0009, amendment 2026-10-20 (#15).
- Code: `backend/cultures/lineage/selectors.py::box_positions`, `backend/cultures/strains/selectors.py::is_regulated`
- Tests: `backend/cultures/lineage/tests/test_box_grid.py::test_a_regulated_position_is_taken_but_names_nothing`, `backend/cultures/lineage/tests/test_box_grid.py::test_a_regulated_vial_found_by_its_code_keeps_its_place_masked`, `backend/cultures/lineage/tests/test_box_grid.py::test_the_selector_itself_leaves_the_vial_of_a_regulated_position_out`

#### R-MASK-05 Only managers read the reveal log

- Kind: own control
- Source: ADR 0009, amendment 2026-10-27 (#83).
- Code: `backend/cultures/lineage/selectors.py::reveal_list`, `backend/cultures/labs/permissions.py::Perm.VIEW_REVEALS`
- Tests: `backend/cultures/lineage/tests/test_reveal_log.py::test_only_managers_read_the_log`, `backend/cultures/lineage/tests/test_reveal_log.py::test_a_holder_of_the_grant_does_not_read_the_log`, `backend/cultures/lineage/tests/test_reveal_log.py::test_the_answer_holds_no_location_anywhere`, `backend/cultures/lineage/tests/test_reveal_log.py::TestFilters::test_a_month_is_its_czech_days`

#### R-MASK-06 A location grant reveals only once a second manager confirmed it

- Kind: own control
- Source: ADR 0009, amendment 2026-11-16 (#267): every grant, to anyone, takes two people.
- Code: `backend/cultures/labs/services.py::location_grant_confirm`, `backend/cultures/labs/services.py::holds_location_grant`, `backend/cultures/labs/models.py::"labs_locationgrant_second_person"`, `backend/cultures/labs/models.py::"labs_locationgrant_confirmation_complete"`, `backend/cultures/labs/migrations/0008_locationgrant_confirmation_guard.py::"labs_locationgrant_guard"`
- Tests: `backend/cultures/labs/tests/test_location_grants.py::test_a_manager_proposes_another_confirms_and_any_revokes_with_reasons_and_events`, `backend/cultures/labs/tests/test_location_grants.py::test_the_proposer_does_not_confirm`, `backend/cultures/labs/tests/test_location_grants.py::test_nobody_confirms_a_grant_to_themselves`, `backend/cultures/labs/tests/test_location_grants.py::test_a_manager_who_proposed_it_for_themselves_does_not_confirm_it`, `backend/cultures/labs/tests/test_location_grants.py::test_the_database_lets_a_second_manager_confirm_once`, `backend/cultures/labs/tests/test_location_grants.py::test_the_database_refuses_a_bad_confirmation`, `backend/cultures/labs/tests/test_location_grants.py::test_the_database_refuses_a_manager_confirming_their_own_grant`, `backend/cultures/labs/tests/test_location_grants.py::test_a_second_manager_confirms_through_the_api`
- Limits: a lab with one manager cannot give the grant; it names a second manager first.

### Who has access to VRAT agents

#### R-ACCESS-01 The lab keeps the list of the people with access to its VRAT agents, with its history

- Kind: law in part
- Source: act 281/2002 Sb., § 14a(4); the offence § 21a(2) f). ADR 0009, amendment 2026-11-03
  (#167). What an entry holds (from, until, who decided, a reason both ways) is our own choice:
  the act states no form or content. Addendum 2026-12-27 (#518), Mirek's decision of
  2026-12-26: a manager's own entry is confirmed by another manager of the lab.
- Quote: „Držitel povolení je povinen vytvořit a aktualizovat seznam osob, které mají přístup k vysoce rizikovému biologickému agens nebo toxinu.“
- English: the permit holder makes and keeps up to date a list of the people who have access to
  a highly risky agent or toxin.
- How: a manager puts a member on the list with a reason; a manager who puts themselves on it
  waits for another manager of the lab, who confirms the entry with a reason
  (`vrat_access_confirm`, event `vrat_access_confirmed`). Until then the entry counts for
  nothing, and afterwards from the moment of the confirmation (`entry_counts_at`). The holder is
  refused (`confirm_own_entry`, 422), so is an entry for another person or one confirmed already
  (`nothing_to_confirm`, 409), and an entry whose holder has no training of the year
  (`training_required`). The list shows such an entry as waiting with a Confirm action for the
  other managers, and Home lists it as counting for nothing until it is confirmed. The table takes
  a confirmation only once, of an open own entry, by another active manager of the lab.
- Code: `backend/cultures/labs/services.py::vrat_access_grant`, `backend/cultures/labs/services.py::vrat_access_confirm`, `backend/cultures/labs/services.py::vrat_access_end`, `backend/cultures/labs/selectors.py::vrat_access_list`, `backend/cultures/labs/selectors.py::has_vrat_access`, `backend/cultures/labs/selectors.py::entry_counts_at`, `backend/cultures/overview/selectors.py::_vrat_renewal`, `backend/cultures/labs/migrations/0006_vrataccess_audit_and_guards.py::"labs_vrataccess_guard"`, `backend/cultures/labs/migrations/0020_vrataccess_training_confirmation_guards.py::"labs_vrataccess_guard"`, `backend/cultures/labs/models.py::"labs_vrataccess_one_open"`, `backend/cultures/labs/models.py::"labs_vrataccess_second_person"`, `backend/cultures/labs/models.py::"labs_vrataccess_confirmation_complete"`
- Tests: `backend/cultures/labs/tests/test_vrat_access.py::test_a_manager_puts_a_member_on_the_list_and_takes_them_off_with_reasons_and_events`, `backend/cultures/labs/tests/test_vrat_access.py::test_only_a_manager_puts_on_and_takes_off`, `backend/cultures/labs/tests/test_vrat_access.py::test_a_reason_is_required_both_ways`, `backend/cultures/labs/tests/test_vrat_access.py::test_an_entry_ends_once`, `backend/cultures/labs/tests/test_vrat_access.py::test_one_open_entry_per_person_and_lab`, `backend/cultures/labs/tests/test_vrat_access.py::test_an_entry_changes_only_when_it_ends_and_is_never_deleted`, `backend/cultures/labs/tests/test_vrat_access.py::test_an_ended_entry_is_never_reopened`, `backend/cultures/labs/tests/test_vrat_access.py::test_the_runtime_role_puts_on_and_ends_but_deletes_nothing`, `backend/cultures/labs/tests/test_vrat_access.py::test_has_vrat_access_answers_for_a_moment_before_during_and_after`, `backend/cultures/labs/tests/test_vrat_access.py::test_only_managers_see_and_change_the_list`, `backend/cultures/labs/tests/test_vrat_access.py::test_an_entry_keeps_the_names_through_an_erasure`, `backend/cultures/labs/tests/test_vrat_access.py::test_a_member_without_a_name_is_not_put_on_the_list`, `backend/cultures/labs/tests/test_own_records.py::test_a_managers_own_entry_counts_once_a_second_manager_confirms_it`, `backend/cultures/labs/tests/test_own_records.py::test_an_entry_for_another_person_counts_at_once_and_waits_for_nobody`, `backend/cultures/labs/tests/test_own_records.py::test_nobody_confirms_their_own_entry_and_only_a_manager_of_the_lab_confirms`, `backend/cultures/labs/tests/test_own_records.py::test_an_entry_is_confirmed_once_while_open_with_a_reason`, `backend/cultures/labs/tests/test_own_records.py::test_the_confirmation_asks_for_the_training_of_the_year`, `backend/cultures/labs/tests/test_own_records.py::test_the_table_confirms_an_entry_exactly_when_the_service_does`, `backend/cultures/labs/tests/test_own_records.py::test_the_runtime_role_confirms_an_own_training_and_an_own_entry`, `backend/cultures/labs/tests/test_own_records.py::test_the_list_shows_an_own_entry_waiting_and_a_second_manager_confirms_it`, `backend/cultures/labs/tests/test_own_records.py::test_home_tells_the_managers_an_own_entry_counts_for_nothing_yet`
- Limits: the list per workplace (§ 14a(5)) is R-ACCESS-06, the yearly training (§ 14a(6))
  R-ACCESS-07. Nothing requires the lab to hold a VRAT permit to keep the list. A lab with one
  manager cannot put that manager on the list; it names a second manager first. An own entry made
  before #518 waits for its confirmation too, for past moments as well (the ADR addendum lists
  them). The confirmer is named through the account, not by a name kept on the entry.

#### R-ACCESS-02 Only an active member of the lab is on the list: leaving the lab, deactivation and erasure end the entry

- Kind: own control
- Source: ADR 0009, amendment 2026-11-03 (#167). The act names no condition; a person without an
  account or outside the lab cannot be checked by the app.
- Code: `backend/cultures/labs/services.py::vrat_access_end_for_users`, `backend/cultures/labs/services.py::membership_delete`, `backend/cultures/users/services.py::user_deactivate`, `backend/cultures/users/services.py::users_deactivate`, `backend/cultures/users/services.py::user_erase`, `backend/cultures/labs/migrations/0006_vrataccess_audit_and_guards.py::"labs_vrataccess_holder_deactivated"`, `backend/cultures/labs/migrations/0006_vrataccess_audit_and_guards.py::"labs_vrataccess_member_left"`
- Tests: `backend/cultures/labs/tests/test_vrat_access.py::test_only_an_active_member_goes_on_the_list`, `backend/cultures/labs/tests/test_vrat_access.py::test_removing_the_member_ends_the_entry_in_the_same_transaction`, `backend/cultures/labs/tests/test_vrat_access.py::test_deactivating_the_user_ends_every_entry_in_the_same_transaction`, `backend/cultures/labs/tests/test_vrat_access.py::test_deactivating_many_users_ends_their_entries`, `backend/cultures/labs/tests/test_vrat_access.py::test_erasing_the_user_ends_the_entry_and_keeps_it_under_the_tombstone`, `backend/cultures/labs/tests/test_vrat_access.py::test_the_database_puts_only_an_active_member_on_the_list`, `backend/cultures/labs/tests/test_vrat_access.py::test_a_deactivation_past_the_service_with_an_open_entry_fails_at_commit`, `backend/cultures/labs/tests/test_vrat_access.py::test_a_membership_deleted_past_the_service_with_an_open_entry_fails_at_commit`, `backend/cultures/labs/tests/test_vrat_access.py::test_removing_the_member_ends_the_entries_of_every_workplace`

#### R-ACCESS-06 Each workplace keeps its own list, and a VRAT is handled only by someone on its workplace's list

- Kind: law in part
- Source: act 281/2002 Sb., § 14a(5); the offence § 21a(2) g). Mirek's decision of 2026-12-06
  (#329): the list is kept per workplace and a VRAT vial is taken only by a person on the list of
  its workplace; a use without a place (a passage) takes the list of any workplace of the lab.
- Quote: „Držitel povolení, který provozuje pracoviště podle § 5 odst. 6, kde se nakládá s vysoce rizikovým biologickým agens nebo toxinem, je povinen vytvořit seznam osob, které mají na toto pracoviště přístup.“
- English: a permit holder who runs a workplace where a highly risky agent or toxin is handled
  makes a list of the people who have access to that workplace.
- Code: `backend/cultures/labs/services.py::vrat_access_grant`, `backend/cultures/labs/selectors.py::has_vrat_access`, `backend/cultures/labs/selectors.py::vrat_access_list`, `backend/cultures/lineage/services/_shared.py::_require_vrat_hands`, `backend/cultures/lineage/services/_shared.py::_require_hands_at_each`, `backend/cultures/lineage/services/vials.py::vials_place`, `backend/cultures/lineage/services/destructions.py::_witness_had_access`, `backend/cultures/labs/migrations/0016_vrat_access_workplace_training_guards.py::"labs_vrataccess_guard"`, `backend/cultures/lineage/migrations/0023_witness_access_workplace_training.py::"lineage_destructionrecord_guard"`, `backend/cultures/lineage/migrations/0032_witness_access_confirmed.py::"lineage_destructionrecord_guard"`
- Tests: `backend/cultures/labs/tests/test_training.py::test_an_entry_counts_for_its_own_workplace_only`, `backend/cultures/labs/tests/test_training.py::test_a_workplace_of_another_lab_is_refused`, `backend/cultures/labs/tests/test_training.py::test_an_entry_without_a_workplace_never_counts`, `backend/cultures/labs/tests/test_training.py::test_the_list_of_one_workplace_through_the_api`, `backend/cultures/labs/tests/test_vrat_access_migration.py::test_an_entry_moves_to_the_one_workplace_of_its_lab_with_its_event`, `backend/cultures/lineage/tests/test_vrat_hands.py::test_a_vrat_vial_is_handled_only_from_its_workplaces_list`, `backend/cultures/lineage/tests/test_vrat_hands.py::test_a_strain_that_is_no_vrat_asks_no_list`, `backend/cultures/lineage/tests/test_vrat_hands.py::test_several_vials_placed_at_once_ask_the_list_of_the_workplace_each_comes_from`, `backend/cultures/labs/tests/test_vrat_access.py::test_removing_the_member_ends_the_entries_of_every_workplace`
- How: an entry names one workplace of its lab; one open entry per person and workplace. Placing,
  moving, a status change, a revival, a preservation, a batch check that consumes the vial and the
  recording of its destruction ask the list of the vial's workplace (both workplaces of a move,
  also when several vials are placed at once); a passage asks any. The witness of a VRAT
  destruction is on the list of every workplace of its vials on that day; the database guard holds
  the floor (some workplace of the lab and a training).
- Limits: an entry made before #329 in a lab with no workplace or several keeps none and counts
  nowhere; Home asks the manager to enter it again. Distribution's steps (reserve, ship) and the
  confirmation of a destruction do not ask the list: they are a manager's decision, not hands on
  the vial. The recorder's list is read when the record is made, not on the day of the
  destruction, and the database does not ask it (Python only, as every step above).

#### R-ACCESS-07 Everyone with VRAT access holds a security training from the last year

- Kind: law
- Source: act 281/2002 Sb., § 14a(6); the offence § 21a(2) h). Mirek's decision of 2026-12-06
  (#330): without a training from the last year nobody goes on a list, and an access stops
  counting from the day after the training's year; Home warns managers 30 days ahead. Addendum
  2026-12-27 (#518), Mirek's decision of 2026-12-26: a manager's own yearly training record is
  confirmed by another manager of the lab.
- Quote: „Držitel povolení je povinen zajistit, aby všechny osoby, které mají přístup k vysoce rizikovému biologickému agens nebo toxinu, byly každoročně proškoleny v oblasti zabezpečení vysoce rizikového biologického agens a toxinu proti zneužití, ztrátě a krádeži.“
- English: the permit holder ensures that everyone with access to a highly risky agent or toxin
  is trained every year in securing it against misuse, loss and theft.
- Code: `backend/cultures/labs/services.py::training_record`, `backend/cultures/labs/services.py::training_confirm`, `backend/cultures/labs/services.py::training_withdraw`, `backend/cultures/labs/selectors.py::training_valid_until`, `backend/cultures/labs/selectors.py::is_trained`, `backend/cultures/labs/selectors.py::COUNTED_TRAINING`, `backend/cultures/overview/selectors.py::_vrat_access_to_renew`, `backend/cultures/labs/migrations/0016_vrat_access_workplace_training_guards.py::"labs_training_guard"`, `backend/cultures/labs/migrations/0020_vrataccess_training_confirmation_guards.py::"labs_training_guard"`, `backend/cultures/labs/models.py::"labs_training_second_person"`, `backend/cultures/lineage/migrations/0032_witness_access_confirmed.py::"lineage_destructionrecord_guard"`
- Tests: `backend/cultures/labs/tests/test_training.py::test_a_training_counts_a_year_by_the_calendar`, `backend/cultures/labs/tests/test_training.py::test_access_stops_counting_the_day_after_the_training_year_by_the_czech_day`, `backend/cultures/labs/tests/test_training.py::test_nobody_goes_on_the_list_without_a_training_from_the_last_year`, `backend/cultures/labs/tests/test_training.py::test_a_withdrawn_training_never_counts`, `backend/cultures/labs/tests/test_training.py::test_a_manager_records_a_training_with_the_names_and_an_event`, `backend/cultures/labs/tests/test_training.py::test_a_wrong_training_is_refused_on_its_field`, `backend/cultures/labs/tests/test_training.py::test_only_a_manager_records_and_only_for_a_member_with_a_name`, `backend/cultures/labs/tests/test_training.py::test_a_manager_records_lists_and_withdraws_trainings_through_the_api`, `backend/cultures/labs/tests/test_training.py::test_home_warns_30_days_ahead_and_lists_the_access_that_stopped`, `backend/cultures/labs/tests/test_own_records.py::test_a_managers_own_training_counts_once_a_second_manager_confirms_it`, `backend/cultures/labs/tests/test_own_records.py::test_every_kind_of_own_training_waits_for_the_second_manager`, `backend/cultures/labs/tests/test_own_records.py::test_a_training_of_another_person_counts_at_once_and_waits_for_nobody`, `backend/cultures/labs/tests/test_own_records.py::test_nobody_confirms_their_own_training_and_only_a_manager_of_the_lab_confirms`, `backend/cultures/labs/tests/test_own_records.py::test_a_withdrawn_training_or_one_of_a_person_who_left_is_not_confirmed`, `backend/cultures/labs/tests/test_own_records.py::test_the_table_confirms_a_training_exactly_when_the_service_does`, `backend/cultures/labs/tests/test_own_records.py::test_the_runtime_role_confirms_an_own_training_and_an_own_entry`, `backend/cultures/labs/tests/test_own_records.py::test_the_trainings_show_an_own_record_waiting_and_a_second_manager_confirms_it`
- How: a year by the calendar on the Czech day: trained on 7 December 2026, it counts through
  7 December 2027 (29 February through 28 February, the stricter reading); not policy.period_end,
  which counts days. A training is recorded with its day, topic and trainer and the names of the
  person and of who recorded it (#351); never changed or deleted, withdrawn once with a reason
  when recorded in error, and then it never counted. A kind tells VRAT security from GMO (#354
  reads it) and other trainings. A training a manager records of themselves counts only once
  another manager of the lab confirmed it with a reason (`training_confirm`, event
  `training_confirmed`); the person is refused (`confirm_own_training`), so is a record of another
  person or one confirmed already (`nothing_to_confirm`) and a person who left the lab. The rule
  holds for every kind, because a GMO or RAT security training lets its holder work alone as the
  VRAT one does. The table takes a confirmation only once, of an own record not withdrawn, by
  another active manager of the lab, for an active member of it; the guard of a VRAT
  destruction's witness counts the same records (lineage 0032).
- Limits: what a training must cover is the lab's (the act names the subject, not a syllabus).
  An own record made before #518 waits for its confirmation too (the ADR addendum lists them). The
  confirmer is named through the account, not by a name kept on the record.

#### R-ACCESS-03 Every sign-in takes a second factor: a security key first, an authenticator app as the fallback

- Kind: own control
- Source: ADR 0009 (second factor), #176. OWASP ASVS 5.0 level 3 (V6.3.3: a second factor for
  every user, V6.5: no factor taken twice). The acts name none: a VRAT record and the location
  of a regulated agent are behind a password and something the person holds.
- Code: `backend/cultures/users/api/views.py::login_view`, `backend/cultures/users/signin.py::begin`, `backend/cultures/users/signin.py::finish`, `backend/cultures/users/middleware.py::SecondFactorMiddleware`, `backend/cultures/users/factors.py::totp_verify`, `backend/cultures/users/factors.py::key_verify`, `backend/cultures/users/factors.py::recovery_code_use`, `backend/cultures/users/factors.py::key_remove`, `backend/cultures/users/factors.py::totp_remove`, `backend/cultures/users/admin_site.py::AdminSite`, `backend/cultures/users/migrations/0009_second_factor_audit_and_guards.py::"users_totpdevice_guard"`, `backend/cultures/users/migrations/0009_second_factor_audit_and_guards.py::"users_recoverycode_guard"`, `backend/cultures/users/migrations/0009_second_factor_audit_and_guards.py::"users_securitykey_guard"`
- Tests: `backend/cultures/users/tests/test_second_factor.py::test_the_password_alone_signs_nobody_in`, `backend/cultures/users/tests/test_second_factor.py::test_an_account_without_a_factor_reaches_only_the_enrolment`, `backend/cultures/users/tests/test_second_factor.py::test_a_totp_code_is_taken_once`, `backend/cultures/users/tests/test_second_factor.py::test_a_wrong_totp_code_is_refused_and_counted`, `backend/cultures/users/tests/test_second_factor.py::test_a_recovery_code_signs_in_once`, `backend/cultures/users/tests/test_second_factor.py::test_a_key_answer_from_another_origin_is_refused`, `backend/cultures/users/tests/test_second_factor.py::test_a_cloned_key_is_refused_by_its_counter`, `backend/cultures/users/tests/test_second_factor.py::test_a_session_signed_in_without_the_second_factor_is_ended`, `backend/cultures/users/tests/test_second_factor.py::test_the_admin_sends_every_sign_in_to_the_app`, `backend/cultures/users/tests/test_second_factor.py::test_the_last_factor_stays`, `backend/cultures/users/tests/test_second_factor.py::test_removal_needs_a_fresh_second_factor`, `backend/cultures/users/tests/test_second_factor.py::test_a_user_removes_one_of_their_keys`, `backend/cultures/users/tests/test_login_entry_points.py::test_each_entry_point_counts_a_wrong_password`, `backend/cultures/users/tests/test_second_factor.py::test_one_key_enrols_for_one_person_once`, `backend/cultures/users/tests/test_second_factor.py::test_a_key_answers_only_for_its_own_person`, `backend/cultures/users/tests/test_second_factor.py::test_an_answer_that_is_no_credential_is_refused`, `backend/cultures/users/tests/test_second_factor.py::test_a_key_of_another_person_is_not_found`, `backend/cultures/users/tests/test_second_factor.py::test_the_last_key_stays`, `backend/cultures/users/tests/test_second_factor.py::test_a_code_two_steps_ahead_is_refused`, `backend/cultures/users/tests/test_second_factor.py::test_the_code_that_enrolled_the_app_does_not_sign_in`, `backend/cultures/users/tests/test_second_factor.py::test_an_app_sealed_with_another_key_takes_no_code`, `backend/cultures/users/tests/test_second_factor.py::test_an_empty_recovery_code_is_refused`, `backend/cultures/users/tests/test_second_factor.py::test_a_recovery_code_of_another_person_is_refused`, `backend/cultures/users/tests/test_second_factor.py::test_a_totp_code_in_non_ascii_digits_is_a_wrong_code`, `backend/cultures/users/tests/test_second_factor.py::test_a_deactivated_account_gets_no_second_step`, `backend/cultures/users/tests/test_second_factor.py::test_a_password_changed_after_the_first_step_ends_it`, `backend/cultures/users/tests/test_second_factor.py::test_the_last_step_asks_the_account_again`, `backend/cultures/users/tests/test_second_factor.py::test_a_deactivated_account_uses_no_enrolment_code`, `backend/cultures/users/tests/test_second_factor.py::test_with_nobody_signed_in_a_sign_out_only_clears_the_session`
- Limits: a key needs user verification only where the key offers it (preferred, not
  required, ADR 0009 amendment 2026-11-21).

#### R-ACCESS-05 The first factor is enrolled only with a manager's one-time code

- Kind: own control
- Source: ADR 0009, amendment 2026-11-21 (#176): the password alone never gets in. A manager of
  a lab the person belongs to (a superuser for a person in no lab) issues the code with a reason,
  valid ENROLMENT_CODE_HOURS, used once, hashed, shown once; a confirmed reset issues one to its
  confirmer. Addendum 2026-12-27 (#518), Mirek's decision of 2026-12-27: the code of a superuser
  or of a manager of another lab than the issuer's is issued only by superusers, as their reset
  (R-ACCESS-04).
- How: a manager's code in a lab is refused with `code_by_superusers` (422) when the person is a
  superuser or manages a lab other than the code's (`_needs_superusers`, the reset's own reading),
  under the person's row lock; the screen shows the server's words. Two superusers then reset the
  person through the admin, and the confirmation hands over a code that names no lab. The table
  refuses the same codes (`users_factorreset_by_superusers` in its guard).
- Code: `backend/cultures/users/factors.py::enrolment_code_issue`, `backend/cultures/users/factors.py::CodeBySuperusers`, `backend/cultures/users/migrations/0016_enrolmentcode_by_superusers.py::"users_enrolmentcode_guard"`, `backend/cultures/users/factors.py::enrolment_code_use`, `backend/cultures/users/api/factor_views.py::enrolment_code`, `backend/cultures/users/api/factor_views.py::EnrolmentCodeRequired`, `backend/cultures/users/migrations/0011_enrolment_code_audit_and_guard.py::"users_enrolmentcode_guard"`, `backend/cultures/users/models.py::"users_enrolmentcode_not_by_the_user"`
- Tests: `backend/cultures/users/tests/test_enrolment_code.py::test_a_manager_issues_a_code_and_the_newcomer_enrols_with_it`, `backend/cultures/users/tests/test_enrolment_code.py::test_without_a_code_the_password_enrols_nothing`, `backend/cultures/users/tests/test_enrolment_code.py::test_a_used_code_is_refused`, `backend/cultures/users/tests/test_enrolment_code.py::test_an_expired_code_is_refused`, `backend/cultures/users/tests/test_enrolment_code.py::test_a_code_of_another_person_is_refused`, `backend/cultures/users/tests/test_enrolment_code.py::test_a_curator_does_not_issue_a_code`, `backend/cultures/users/tests/test_enrolment_code.py::test_the_database_uses_a_code_once`, `backend/cultures/users/tests/test_enrolment_code.py::test_the_database_refuses_a_use_after_the_code_expired`, `backend/cultures/users/tests/test_enrolment_code.py::test_the_database_refuses_a_code_from_a_non_manager`, `backend/cultures/users/tests/test_enrolment_code.py::test_an_empty_enrolment_code_is_refused`, `backend/cultures/users/tests/test_enrolment_code.py::test_the_table_takes_a_managers_code_exactly_when_the_service_does`, `backend/cultures/users/tests/test_enrolment_code.py::test_managers_get_the_reason_and_superusers_hand_over_the_code`
- Limits: a superuser issues no code alone: the code of such a person comes with a reset by two
  superusers.

#### R-ACCESS-04 Two people reset a lost second factor, never the person whose factor it is

- Kind: own control
- Source: ADR 0009 (two-person rule, second factor), #176. A manager of a lab the person belongs
  to proposes with a reason, another manager of that lab confirms with a reason; for a person in
  no lab, two superusers. Addendum 2026-12-26 (#508), Mirek's decision: a superuser's factors,
  and those of a manager of another lab than the proposers', are reset by two superusers. The confirmation ends the person's sessions, and a sign-in confirms
  the account state under the user's row lock when its session is created: a sign-in that meets
  a confirmed reset is refused, and a reset after it ends the new session. A password step begun
  before a confirmed reset ends with it.
- How: in a lab, the proposal and the confirmation are refused with `reset_by_superusers` (422)
  when the person is a superuser or a manager of a lab other than the reset's, read under the
  person's row lock at each step; the screen shows the server's words. Two different superusers
  then reset through the admin, with a reset that names no lab. Everyone else is reset as
  before, by two managers of a lab the person is a member of, staff included. A withdrawal stays
  with the managers of the reset's lab. The table refuses the same proposals and confirmations.
- Code: `backend/cultures/users/factors.py::factor_reset_propose`, `backend/cultures/users/factors.py::factor_reset_confirm`, `backend/cultures/users/factors.py::_needs_superusers`, `backend/cultures/users/signin.py::finish`, `backend/cultures/users/factors.py::factor_reset_withdraw`, `backend/cultures/users/models.py::"users_factorreset_confirmed_by_another"`, `backend/cultures/users/models.py::"users_factorreset_not_by_the_user"`, `backend/cultures/users/migrations/0015_factorreset_by_superusers.py::"users_factorreset_guard"`, `backend/cultures/users/migrations/0015_factorreset_by_superusers.py::"users_factorreset_by_superusers"`
- Tests: `backend/cultures/users/tests/test_factor_reset.py::test_two_managers_take_every_factor_away`, `backend/cultures/users/tests/test_factor_reset.py::test_the_proposer_does_not_confirm`, `backend/cultures/users/tests/test_factor_reset.py::test_nobody_resets_their_own_factor`, `backend/cultures/users/tests/test_factor_reset.py::test_a_curator_does_not_propose`, `backend/cultures/users/tests/test_factor_reset.py::test_the_database_refuses_a_confirmation_by_the_proposer`, `backend/cultures/users/tests/test_factor_reset.py::test_the_database_refuses_a_confirmation_by_the_user`, `backend/cultures/users/tests/test_factor_reset.py::test_the_database_refuses_a_confirmation_by_a_non_manager`, `backend/cultures/users/tests/test_factor_reset.py::test_the_database_refuses_a_proposal_by_a_non_manager`, `backend/cultures/users/tests/test_factor_reset.py::test_each_step_of_a_reset_leaves_its_exact_trail`, `backend/cultures/users/tests/test_factor_reset.py::test_an_inactive_manager_decides_nothing`, `backend/cultures/users/tests/test_factor_reset.py::test_a_manager_decides_only_for_a_member_of_the_lab`, `backend/cultures/users/tests/test_factor_reset.py::test_a_curator_of_the_lab_decides_nothing`, `backend/cultures/users/tests/test_signin_reset.py::test_a_reset_and_a_sign_in_leave_no_session`, `backend/cultures/users/tests/test_signin_reset.py::test_a_reset_confirmed_during_the_first_enrolment_ends_it`, `backend/cultures/users/tests/test_signin_reset.py::test_a_password_step_from_before_a_reset_enrols_nothing`, `backend/cultures/users/tests/test_signin_reset.py::test_a_reset_waits_for_the_session_being_created`, `backend/cultures/users/tests/test_factor_reset.py::test_the_table_refuses_a_proposal_exactly_when_the_service_does`, `backend/cultures/users/tests/test_factor_reset.py::test_the_table_refuses_a_confirmation_exactly_when_the_service_does`, `backend/cultures/users/tests/test_factor_reset.py::test_managers_get_the_reason_and_superusers_reset_a_superuser`, `backend/cultures/users/tests/test_factor_reset.py::test_an_open_reset_of_someone_who_now_needs_superusers_is_withdrawn_not_confirmed`, `backend/cultures/users/tests/test_factor_reset.py::test_a_manager_of_another_lab_who_is_someone_else_asks_for_no_superusers`, `backend/cultures/users/tests/test_signin_reset.py::test_a_reset_only_proposed_leaves_the_password_step`, `backend/cultures/users/tests/test_signin_reset.py::test_a_reset_of_another_person_leaves_the_password_step`
- Limits: a lab reset proposed before #508 for such a person stays open until a manager of its
  lab withdraws it; the ADR addendum lists them. The enrolment code (R-ACCESS-05) follows the same
  rule since #518.

#### R-ACCESS-08 A change of privileges or of a password in the admin takes a fresh second factor

- Kind: own control
- Source: ADR 0009 (second factor), addendum 2026-12-27 (#518), Mirek's decision of 2026-12-26:
  a change of a user's staff or superuser status, groups, per-user permissions or password in
  the Django admin needs a second factor of the last MFA_STEP_UP_SECONDS, as removing a factor
  does (R-ACCESS-03).
- How: the user change form refuses such a change without a fresh second factor (`signin.fresh`)
  with a link to the Security page of the account, where the person confirms the factor, and
  the password forms (another user's and the own) answer 403 with the same link. Nothing is saved
  or recorded. Profile fields, the active flag and the login limits need none.
- Code: `backend/cultures/users/admin.py::STEP_UP_FIELDS`, `backend/cultures/users/admin.py::UserChangeForm`, `backend/cultures/users/admin.py::UserAdmin.get_form`, `backend/cultures/users/admin.py::UserAdmin.user_change_password`, `backend/cultures/users/admin_site.py::AdminSite.password_change`, `backend/cultures/users/admin_site.py::step_up_refused`
- Tests: `backend/cultures/users/tests/test_admin_step_up.py::test_a_privilege_change_needs_a_fresh_second_factor`, `backend/cultures/users/tests/test_admin_step_up.py::test_a_profile_or_active_change_needs_no_fresh_second_factor`, `backend/cultures/users/tests/test_admin_step_up.py::test_groups_and_permissions_are_privileges_too`, `backend/cultures/users/tests/test_admin_step_up.py::test_another_users_password_needs_a_fresh_second_factor`, `backend/cultures/users/tests/test_admin_step_up.py::test_the_own_password_needs_a_fresh_second_factor`
- Limits: Python only, as the step-up lives in the session, not in the database. The admin offers
  no groups or per-user permissions (ADR 0006); the form keeps the rule for them. A new user's
  first password, set in the add form, needs none: the account holds no privilege and enrols its
  first factor with a code (R-ACCESS-05). A command (`changepassword`, `createsuperuser`) runs on
  the server, outside the admin.

### Distribution: request, approval and gates

#### R-DIST-01 Nothing goes to a requester outside the EU

- Kind: law in part
- Source: for a dual-use item, Regulation (EU) 2021/821, Art. 3(1): the export needs an
  authorisation this collection does not hold. For VRAT, act 281/2002 Sb., § 14(8) asks an
  end-user statement the app does not record. For every other strain a scope choice (ADR 0009,
  amendment 2026-10-20), stricter than the law. The 27 member states as read on
  european-union.europa.eu on 2026-10-20.
- Quote: "An authorisation shall be required for the export of dual-use items listed in Annex I."
- Code: `backend/cultures/distribution/policy.py::EU_MEMBER_STATES`, `backend/cultures/distribution/policy.py::destination_finding`, `backend/cultures/distribution/services/requests.py::request_submit`
- Tests: `backend/cultures/distribution/tests/test_api.py::test_a_request_to_a_requester_outside_the_eu_is_refused_at_entry`, `backend/cultures/distribution/tests/test_policy.py::test_the_destination_and_an_erased_contact_block_the_whole_request`, `backend/cultures/distribution/tests/test_policy.py::test_the_eu_is_its_27_member_states`, `backend/cultures/distribution/tests/test_policy.py::test_a_destination_outside_the_eu_says_why_it_blocks`
- Gate codes: `export_of_regulated_strain`, `export_not_supported`

#### R-DIST-02 Only an institution receives material: a legal person or a natural person licensed to do business

- Kind: law in part
- Source: for a GMO, act 78/2004 Sb., § 16(1) with § 3(1) c) (a transfer to anyone not
  authorised for contained use is placing on the market). For the other kinds the practice of
  the collections read (ADR 0008, amendment 2026-10-20).
- Quote: „Oprávnění k uzavřenému nakládání může vzniknout pouze právnické osobě nebo fyzické osobě oprávněné k podnikání.“
- English: An authorisation for contained use can only be held by a legal person or a natural
  person licensed to do business.
- Code: `backend/cultures/distribution/models.py::LegalForm`, `backend/cultures/distribution/models.py::"distribution_requester_legal_form_valid"`
- Tests: `backend/cultures/distribution/tests/test_models.py::test_requester_constraints`

#### R-DIST-03 A regulated line needs a manager's approval with a reason

- Kind: own control
- Source: ADR 0009, amendment 2026-10-20. No law read asks it.
- Code: `backend/cultures/distribution/services/decisions.py::request_approve`, `backend/cultures/distribution/services/errors.py::ManagerRequired`, `backend/cultures/distribution/services/decisions.py::request_approve_again`, `backend/cultures/distribution/policy.py::undecided`, `backend/cultures/distribution/services/shipment.py::_gates_today`, `backend/cultures/distribution/models.py::FindingDecision`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_a_finding_with_nothing_more_to_name_is_decided_by_its_code_and_line_alone`, `backend/cultures/distribution/tests/test_approve_again.py::test_a_restriction_of_another_kind_is_another_finding`, `backend/cultures/distribution/tests/test_services.py::test_a_regulated_line_needs_a_manager_and_a_reason`, `backend/cultures/distribution/tests/test_services.py::test_a_regulated_approval_keeps_its_reason_in_the_event_and_says_what_is_missing`, `backend/cultures/distribution/tests/test_policy.py::test_a_regulated_strain_needs_a_manager`, `backend/cultures/distribution/tests/test_approve_again.py::test_a_restriction_added_after_the_approval_stops_the_preparation`, `backend/cultures/distribution/tests/test_approve_again.py::test_a_risk_group_raised_after_the_approval_stops_the_one_step_shipment`, `backend/cultures/distribution/tests/test_approve_again.py::test_a_work_permit_ended_after_the_approval_stops_the_one_step_shipment`, `backend/cultures/distribution/tests/test_approve_again.py::test_a_finding_decided_at_the_approval_is_not_asked_again`, `backend/cultures/distribution/tests/test_approve_again.py::test_a_finding_on_another_line_is_another_finding`, `backend/cultures/distribution/tests/test_approve_again.py::test_a_manager_approves_again_and_two_other_people_ship_it`, `backend/cultures/distribution/tests/test_approve_again.py::test_who_approved_again_does_not_confirm`, `backend/cultures/distribution/tests/test_approve_again.py::test_a_curator_does_not_approve_again_and_a_manager_gives_a_reason`, `backend/cultures/distribution/tests/test_policy.py::test_a_finding_is_decided_by_its_code_and_its_line`, `backend/cultures/distribution/tests/test_shipment.py::test_approving_again_is_asked_with_every_new_finding_in_one_refusal`
- Limits: a finding that asks for a manager and arises after the approval (a restriction added,
  a risk group raised to 3, a requester's work permit ended) is decided by a manager approving
  the request again, with a reason, before it is prepared or shipped (#263); the approval itself
  stays as it was given, and each decided finding is a row of its own, one for each restriction
  kind of a line (#468). A prepared shipment is
  withdrawn first. Who approved again does not confirm the shipment.
- Gate codes: `regulated`

#### R-DIST-04 A VRAT goes only to the holder of a valid SÚJB permit that names it, or under an SÚJB exception

- Kind: law
- Source: act 281/2002 Sb., § 13 h)
- Quote: „…poskytovat vysoce rizikové biologické agens nebo toxin pouze držiteli povolení podle § 6 odst. 1, pokud Úřad ve výjimečném odůvodněném případě na omezenou dobu rozhodnutím nestanoví jinak a pokud současně nebude ohrožen účel tohoto zákona,“
- English: The permit holder must supply a highly risky agent or toxin only to a holder of a
  permit under § 6(1), unless the Office decides otherwise for a limited time in an exceptional,
  justified case and the purpose of this act is not endangered.
- Code: `backend/cultures/distribution/policy.py::_LineCheck.vrat_permit`, `backend/cultures/distribution/policy.py::names`, `backend/cultures/distribution/models.py::NAMES_AGENTS`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_a_vrat_goes_only_to_a_holder_of_a_permit_that_names_it`, `backend/cultures/distribution/tests/test_policy.py::test_an_sujb_exception_lets_a_vrat_go_to_a_non_holder`, `backend/cultures/distribution/tests/test_policy.py::test_a_permit_counts_only_on_the_days_it_holds`, `backend/cultures/distribution/tests/test_policy.py::test_a_permit_names_a_synonym_through_its_accepted_name`
- Gate codes: `vrat_permit_missing`
- Limits: the permit names the agent in free text, matched on the taxon's name as whole words
  (#169).

#### R-DIST-05 A RAT goes only to a requester whose § 17a notice to SÚJB names that agent

- Kind: own control
- Source: the act puts the notice on the recipient (act 281/2002 Sb., § 17a(1)) and no duty on
  the sender. SÚJB asks senders to supply only notifiers, page "Přesun a předání" (guidance of
  the authority): „RAT si mohou navzájem poskytovat pouze osoby, které SÚJB ohlásily nakládání s
  RAT podle § 17a“ (RAT may be supplied only between persons who notified SÚJB of their handling
  of RAT under § 17a). What the notice reaches is the act's: § 17a(3) a) „Ohlášení podle odstavce
  1 musí obsahovat a) druh rizikového biologického agens nebo toxinu“ (the notice must state the
  kind of risky biological agent or toxin), so a notice for another agent is no notice for this
  one. The notice names its agents on the permit row, as the document writes them, and the gate
  reads the strain's taxon there (`policy.names`), as it does for a VRAT permit.
- Code: `backend/cultures/distribution/policy.py::_LineCheck.rat_notice`, `backend/cultures/distribution/models.py::NAMES_AGENTS`, `backend/cultures/distribution/models.py::"distribution_permit_names_what_it_covers"`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_a_rat_goes_only_to_a_requester_who_notified_sujb`, `backend/cultures/distribution/tests/test_policy.py::test_a_rat_notice_for_another_agent_does_not_let_this_one_go_out`, `backend/cultures/distribution/tests/test_policy.py::test_only_a_section_17a_notice_lets_a_rat_go_out`, `backend/cultures/distribution/tests/test_policy.py::test_a_rat_notice_that_names_a_highly_risky_agent_does_not_let_it_go_out`, `backend/cultures/distribution/tests/test_models.py::test_permit_constraints`, `backend/cultures/distribution/tests/test_services.py::test_permit_errors_name_their_field_and_change_nothing`
- Gate codes: `rat_notice_missing`
- Limits: the agents are read from the words a person copied from the notice, never from an
  official list, and a notice that names an older name of the taxon blocks (`policy.names`, the
  safe side). The quantity a notice covers is not part of it: § 17a(3) asks for the kind only.

#### R-DIST-06 Inside the EU only ricin and saxitoxin need a transfer licence, which this collection does not hold

- Kind: law
- Source: Regulation (EU) 2021/821, Art. 11(1) and Annex IV, Part II. Ricin and saxitoxin are
  still 1C351.d.4 and 1C351.d.5 in Annex I as replaced by Delegated Regulation (EU) 2025/2003.
- Quote: "An authorisation shall be required for intra-Union transfers of dual-use items listed in Annex IV." Annex IV, Part II: "Items of the CWC (Chemical Weapons Convention) 1C351.d.4. Ricin 1C351.d.5. Saxitoxin"
- Code: `backend/cultures/distribution/policy.py::TRANSFER_LICENCE_ENTRIES`, `backend/cultures/distribution/policy.py::_LineCheck.transfer_licence`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_only_ricin_and_saxitoxin_need_a_transfer_licence_inside_the_eu`
- Gate codes: `transfer_licence_required`

#### R-DIST-07 A quarantine pest goes only with a valid Letter of Authority that names it, with quantity and sendings left

- Kind: law
- Source: Implementing Regulation (EU) 2019/829, Art. 6(1) and (4), Annex II
- Quote: "This letter of authority shall always accompany the specified material concerned."
- Code: `backend/cultures/distribution/policy.py::_LineCheck.letter_of_authority`, `backend/cultures/distribution/policy.py::COUNTING`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_a_quarantine_pest_needs_a_letter_with_quantity_and_sendings_left`, `backend/cultures/distribution/tests/test_policy.py::test_a_letter_runs_out_of_sendings`, `backend/cultures/distribution/tests/test_policy.py::test_two_lines_of_one_request_draw_on_one_letter_together`, `backend/cultures/distribution/tests/test_policy.py::test_a_cancelled_request_gives_its_quantity_back_to_the_letter`, `backend/cultures/distribution/tests/test_policy.py::test_three_lines_of_one_request_add_up_on_one_letter`, `backend/cultures/distribution/tests/test_policy.py::test_a_sending_is_one_request_however_many_lines_it_has`
- Gate codes: `loa_missing`, `loa_exhausted`
- Limits: the quantity is counted in vials, and the letter may state another unit (not
  verified). The endorsement of Art. 6(2) is its own rule, R-DIST-15, and the authorisation of
  the isolation facility the letter follows from is R-DIST-16.

#### R-DIST-08 A GMO goes only to a holder of an authorisation for contained use of its category or higher

- Kind: law
- Source: act 78/2004 Sb., § 3(1) c): a transfer to a person not authorised for contained use is
  placing on the market. That the recipient's category must reach the strain's is our reading of
  § 15(2): contained use only in a space that meets the requirements „pro příslušnou nebo vyšší
  kategorii rizika“ (for the corresponding or a higher category of risk).
- Quote: „…uvádění geneticky modifikovaných organismů nebo genetických produktů na trh (dále jen „uvádění na trh“), za které se považuje jejich úplatné nebo bezúplatné předání jiné osobě, nejde-li o předání výlučně za účelem uzavřeného nakládání nebo uvádění do životního prostředí osobě oprávněné k tomuto způsobu nakládání.“
- English: placing GMOs or genetic products on the market is any handover to another person, paid
  or free, unless it is a handover solely for contained use or release to a person authorised for
  that use.
- Code: `backend/cultures/distribution/policy.py::_LineCheck.gmo_authorisation`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_a_gmo_needs_a_contained_use_authorisation_of_its_category_or_higher`
- Gate codes: `gmo_authorisation_missing`

#### R-DIST-09 A strain of several kinds meets the gate of each

- Kind: own control
- Source: ADR 0009, Context: one organism can be on several lists.
- Code: `backend/cultures/distribution/policy.py::_LineCheck.run`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_one_strain_with_several_kinds_meets_each`, `backend/cultures/distribution/tests/test_policy.py::test_a_strains_restrictions_are_met_in_the_order_of_their_kinds`

#### R-DIST-10 The requester's declared containment level reaches the risk group

- Kind: own control
- Source: the duty is the recipient's: Directive 2000/54/EC, Art. 16(1)(b), handling "only in
  working areas corresponding to at least containment level 2, for a group 2 biological agent"
  (level 3 for group 3, level 4 for group 4). The app checks the requester's declaration.
- Code: `backend/cultures/distribution/policy.py::_LineCheck.biosafety`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_the_declared_containment_must_reach_the_risk_group`
- Gate codes: `containment_too_low`

#### R-DIST-11 Risk group 2 or 3 without a work permit of the requester needs a manager

- Kind: own control
- Source: the practice of DSMZ (study s10).
- Code: `backend/cultures/distribution/policy.py::_LineCheck.biosafety`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_a_pathogen_without_a_work_permit_needs_a_manager`
- Gate codes: `work_permit_missing`

#### R-DIST-12 A culture of a species the ADR table of Category A names is not shipped, and risk group 3 off the table needs a manager

- Kind: law in part
- Source: ADR 2025, 2.2.62.1.4.1 (a) and note 2 below it, in the Czech text of the Ministry of
  Transport (https://md.gov.cz/getattachment/d609f52b-216d-467a-91bd-1c272b77a592/04_ADR-2025_Cast-2.pdf.aspx,
  read 2026-12-12; the ministry notes that ADR 2025 is not yet officially published in Czech in
  the Collection of international treaties, so this is its working text). The table of
  2.2.62.1.4.1 is held as an official list (R-LIST-01, `adr-2025-2-2-62-1-4-1`, 61 entries,
  the SHA-256 of the PDF in `backend/cultures/biosafety/data/manifest.json`), each entry with
  its UN number and the "(pouze kultury)" flag. That the collection ships no Category A is a
  scope choice (ADR 0009, amendment 2026-10-20). Matching an entry to a strain by the scientific
  name the table prints, the manager's decision for an entry that names only a part of a
  species (a pathotype, a serotype, the avian strains; one decision for each such entry,
  Mirek's of 2026-12-30, #524), and the manager's decision for risk
  group 3 off the table are our own (#401).
- Quote: „Infekční látky splňující tato kritéria, které způsobují nemoc u lidí, nebo u lidí i zvířat musí být přiřazeny k UN číslu 2814. Infekční látky, které způsobují nemoc jen u zvířat, musí být přiřazeny k UN číslu 2900;“ „Následující tabulka není vyčerpávající. Infekční látky, včetně nových nebo nově se objevivších původců nemocí, které nejsou uvedeny v tabulce, avšak které splňují stejná kritéria, musí být přiřazeny ke kategorii A. Kromě toho, je-li pochybnost, zda látka splňuje či nesplňuje tato kritéria, musí být začleněna do kategorie A.“
- English: Infectious substances meeting these criteria which cause disease in humans or both in
  humans and animals shall be assigned to UN No. 2814. Infectious substances which cause disease
  only in animals shall be assigned to UN No. 2900. (Note 2) The following table is not
  exhaustive. Infectious substances, including new or emerging pathogens, which do not appear
  in the table but which meet the same criteria shall be assigned to Category A. In addition,
  if there is doubt as to whether or not a substance meets the criteria it shall be included in
  Category A.
- Code: `backend/cultures/distribution/policy.py::_LineCheck.category_a`, `backend/cultures/distribution/policy.py::_LineCheck.biosafety`, `backend/cultures/biosafety/selectors.py::category_a_entries`, `backend/cultures/biosafety/models.py::CategoryAEntry`, `backend/cultures/biosafety/lists.py::category_a_rows`, `backend/cultures/biosafety/migrations/0019_category_a_guards_and_load.py::load`, `backend/tools/fetch_regulatory_lists.py::parse_adr_category_a`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_every_entry_for_a_part_of_the_species_is_asked_and_decided`, `backend/cultures/distribution/tests/test_policy.py::test_a_culture_of_clostridium_botulinum_is_category_a_at_risk_group_2`, `backend/cultures/distribution/tests/test_policy.py::test_an_agent_of_animals_only_is_category_a_as_un_2900`, `backend/cultures/distribution/tests/test_policy.py::test_a_synonym_of_a_listed_species_is_category_a_too`, `backend/cultures/distribution/tests/test_policy.py::test_an_entry_for_a_part_of_a_species_leaves_a_manager_to_decide`, `backend/cultures/distribution/tests/test_policy.py::test_a_strain_off_the_table_at_risk_group_3_is_still_warned`, `backend/cultures/distribution/tests/test_policy.py::test_risk_group_3_may_be_category_a`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_adr_table_carries_its_un_numbers_and_the_cultures_only_flag`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_adr_table_suggests_no_restriction_and_no_risk_group`, `backend/cultures/biosafety/tests/test_regulatory_lists.py::test_the_database_refuses_to_edit_what_the_adr_table_says`, `backend/cultures/distribution/tests/test_policy.py::test_a_listed_species_at_risk_group_3_is_blocked_and_not_warned_again`, `backend/cultures/distribution/tests/test_policy.py::test_a_species_listed_under_three_names_is_blocked_once`
- Gate codes: `category_a_listed`, `category_a_part_listed`, `category_a_possible`
- Limits: 18 of the 61 entries name a species by its scientific name and match a taxon; the 43
  viruses (and the hantaviruses) are named in Czech common names and match nothing, so a virus
  strain gets only the risk group 3 warning, and none below group 3. Three
  entries name a part of a species ("Escherichia coli, verotoxigenická", "Chlamydia psittaci –
  ptačí kmeny", "Shigella dysenteriae typ 1"): the record has no field for a pathotype, so a
  manager decides with a reason on every request (Mirek's decision of 2026-12-15). The footnote
  that lets cultures for diagnostic or clinical purposes be Category B (marked "*") is stored
  and not used: the collection's cultures are not diagnostic or clinical consignments, so
  M. tuberculosis is always blocked (Mirek's decision of 2026-12-15). Note 2 beyond the table (a
  pathogen not listed that meets the criteria) is left to the manager through the risk group 3
  warning, not decided by the app. Issue: none

#### R-DIST-13 Material in scope of the ABS regulation goes out only for the uses its terms cover, and an unknown scope blocks

- Kind: not verified
- Source: Regulation (EU) No 511/2014, Art. 4(3), read only through study s10. The text is not
  among the sources read.
- Code: `backend/cultures/distribution/policy.py::_LineCheck.terms`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_an_unknown_abs_scope_blocks`, `backend/cultures/distribution/tests/test_policy.py::test_material_in_scope_goes_out_only_for_uses_the_mat_covers`, `backend/cultures/distribution/tests/test_policy.py::test_the_terms_gates_say_what_the_terms_do_not_allow`
- Gate codes: `abs_scope_unknown`, `abs_use_not_covered`

#### R-DIST-14 The gates run again on the Czech day of shipment

- Kind: own control
- Source: study s10, section 8: permits expire between approval and shipment.
- Code: `backend/cultures/distribution/services/shipment.py::_gates_today`, `backend/cultures/distribution/services/two_person.py::request_confirm_shipment`
- Tests: `backend/cultures/distribution/tests/test_shipment.py::test_a_permit_that_expired_since_the_approval_blocks_the_shipment`, `backend/cultures/distribution/tests/test_shipment.py::test_the_ship_day_is_a_czech_day`, `backend/cultures/distribution/tests/test_two_person.py::test_a_permit_that_expires_between_preparation_and_confirmation_blocks_it`

#### R-DIST-15 A quarantine pest goes out only on a Letter of Authority the state of origin endorsed

- Kind: law
- Source: Implementing Regulation (EU) 2019/829, Art. 6(2). Art. 6(3) asks the same of material
  from a third country, endorsed by that country; this collection sends its own material inside
  the EU, so the gate reads the endorsement without asking which state gave it.
- Quote: "It shall be officially endorsed by the Member State of origin, for movement of the respective specified material under quarantine or confinement conditions."
- Code: `backend/cultures/distribution/policy.py::_LineCheck.letter_of_authority`, `backend/cultures/distribution/models.py::"distribution_permit_endorsement_of_loa"`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_a_letter_of_authority_without_its_endorsement_lets_nothing_out`, `backend/cultures/distribution/tests/test_policy.py::test_the_pest_goes_out_on_the_endorsed_letter_beside_an_unendorsed_one`, `backend/cultures/distribution/tests/test_models.py::test_permit_constraints`, `backend/cultures/distribution/tests/test_policy.py::test_the_letter_gates_say_what_the_letters_lack`
- Gate codes: `loa_not_endorsed`
- Limits: the endorsement is the reference and the day a person copied from the letter. Which
  state endorsed it is not recorded, so a letter endorsed by another state than the material's
  origin passes, and the endorsement itself is not verified against the authority. The gate runs
  at the approval and again on the ship day (R-DIST-14); a letter endorsed later is recorded as
  a new permit, because a permit row never changes (R-PERMIT-06).

#### R-DIST-16 A quarantine pest goes out only to a recipient whose authorisation of an isolation facility is recorded

- Kind: law
- Source: Implementing Regulation (EU) 2019/829, Art. 5 c), with Art. 6(1). The authorisation of
  the activity is granted only where the activity is confirmed to be performed in a quarantine
  station or confinement facility designated by the competent authority under Articles 60 and 61
  of Regulation (EU) 2016/2031, and the Letter of Authority is issued "following the granting of
  the authorisation referred to in Article 5". So a letter without that authorisation behind it
  is read as no letter, and the gate asks for the authorisation itself, recorded as a permit of
  the requester. The duty of Art. 5 is the member state's and the recipient's, and the gate is
  the same hard line this collection holds for a RAT without the recipient's § 17a notice
  (R-DIST-05): no manager overrides it.
- Quote: "the specified activities have been confirmed to be performed in quarantine stations or confinement facilities indicated in the application and designated by the competent authority in compliance with Articles 60 and 61 of Regulation (EU) 2016/2031;"
- Code: `backend/cultures/distribution/policy.py::isolation_facilities`, `backend/cultures/distribution/policy.py::isolation_facility_recorded`, `backend/cultures/distribution/policy.py::_LineCheck.isolation_facility`, `backend/cultures/distribution/models.py::PermitKind`, `backend/cultures/distribution/migrations/0018_isolation_facility_guards.py::"distribution_isolation_facility_recorded"`, `backend/cultures/distribution/migrations/0018_isolation_facility_guards.py::"distribution_check_quarantine_facility"`
- Tests: `backend/cultures/distribution/tests/test_policy.py::test_a_quarantine_pest_goes_only_to_a_recorded_isolation_facility`, `backend/cultures/distribution/tests/test_policy.py::test_a_letter_of_authority_is_no_authorisation_of_an_isolation_facility`, `backend/cultures/distribution/tests/test_policy.py::test_the_gate_and_the_trigger_agree_on_a_recorded_isolation_facility`, `backend/cultures/distribution/tests/test_shipment.py::test_the_table_refuses_a_quarantine_pest_package_without_its_isolation_facility`, `backend/cultures/distribution/tests/test_policy.py::test_a_line_goes_out_on_the_oldest_permits_that_hold`
- Gate codes: `isolation_facility_missing`
- Limits: the authorisation is the reference, the authority and the days a person copied from the
  document, as every recipient permit is. Which facility it is is not recorded, so it is not
  compared with the facility named in box 4 of the Letter of Authority (Annex II, Part A), and
  the authorisation is not checked to cover the pest of the line: Art. 5 c) ties the facility to
  the activity, not to a pest, and the pest is what the letter names (R-DIST-07). Whether a
  designation under Articles 60 and 61 of Regulation (EU) 2016/2031 is still in force is not
  verified against the authority. The gate runs at the approval and again on the ship day
  (R-DIST-14).

### Gates that are not about regulated material

These gate codes of `distribution.policy.gate_codes()` hold for every strain, regulated or not.
They rest on the collection's terms, the depositor's decisions, the MTA and the stock, and are
listed here so that the test can tell them from a regulated gate without a rule.

- Gate codes: `contact_erased`, `not_enough_vials`, `reserved_vials_not_distributable`, `terms_replaced`, `use_denied`, `use_on_request`, `use_declined_by_depositor`, `mta_missing`, `mta_not_accepted`

### Shipment and its documents

#### R-SHIP-01 A regulated request ships in two steps by two people, and the confirmer is neither the preparer nor anyone who approved it, also at a second approval

- Kind: own control
- Source: ADR 0009, amendments 2026-10-20 and 2026-10-22. WHO Laboratory biosecurity guidance
  (2024), 7.3.3: "the involvement of two persons in critical steps in the shipping process" (a
  guidance, not a law).
- Code: `backend/cultures/distribution/services/two_person.py::request_prepare_shipment`, `backend/cultures/distribution/services/two_person.py::request_confirm_shipment`, `backend/cultures/distribution/services/errors.py::ConfirmOwnApproval`, `backend/cultures/distribution/services/errors.py::ConfirmOwnPreparation`, `backend/cultures/distribution/migrations/0008_preparation_audit_and_guards.py::"distribution_shipment_guard"`, `backend/cultures/distribution/migrations/0025_reapprover_never_confirms.py::"nobody confirms the shipment of their own approval"`
- Tests: `backend/cultures/distribution/tests/test_two_person.py::test_the_approver_does_not_confirm`, `backend/cultures/distribution/tests/test_two_person.py::test_the_preparer_does_not_confirm`, `backend/cultures/distribution/tests/test_two_person.py::test_a_regulated_request_is_not_shipped_in_one_step`, `backend/cultures/distribution/tests/test_two_person.py::test_the_table_refuses_a_confirmation_by_the_preparer_or_the_approver`, `backend/cultures/distribution/tests/test_two_person.py::test_the_table_refuses_a_regulated_shipment_without_a_preparation`, `backend/cultures/distribution/tests/test_shipment_guard_parity.py::test_the_table_refuses_a_one_step_shipment_exactly_when_python_calls_the_strain_regulated`, `backend/cultures/distribution/tests/test_shipment_guard_parity.py::test_the_table_refuses_a_confirmation_that_changes_any_package_field`, `backend/cultures/distribution/tests/test_shipment_guard_parity.py::test_the_table_refuses_a_confirmer_exactly_when_the_service_does`, `backend/cultures/distribution/tests/test_shipment_guard_parity.py::test_a_role_on_another_request_or_a_withdrawn_preparation_shuts_nobody_out`
- Limits: the database refuses who approved the request a second time since distribution 0025
  (#417, ADR 0010); a shipment written before that migration is not read again.

#### R-SHIP-02 A shipment is exempt, UN 3373 or, for a GMO line, UN 3245, never Category A

- Kind: law in part
- Source: ADR 2025, 2.2.62.1.4, 2.2.62.1.4.2 and 2.2.9.1.11, in the Czech text of ADR 2025 the Ministry of Transport publishes (part 2, https://md.gov.cz/getattachment/d609f52b-216d-467a-91bd-1c272b77a592/04_ADR-2025_Cast-2.pdf.aspx; part 4, https://md.gov.cz/getattachment/4c2f0375-380a-4f80-8ecd-80e1e066cbea/10_ADR-2025_Cast-4.pdf.aspx;
  read 2026-12-12). The ministry notes that this text of ADR 2025 is not yet officially published in
  Czech (Sbírka mezinárodních smluv), so it is quoted as the ministry's text with that remark.
  An infectious substance is class 6.2 with one of the numbers of 2.2.62.1.4, Category B is
  UN 3373, and a GMO that is not an infectious substance is class 9, UN 3245; an infectious GMO
  is class 6.2 (2.2.9.1.11, note 1), which this collection ships as UN 3373. That Category A
  (UN 2814, UN 2900) is not shipped is a scope choice of our own, ADR 0009, amendment
  2026-10-22.
- Quote: „Infekční látky musí být zařazeny do třídy 6.2 a přiřazeny k UN číslům 2814, 2900, 3291, 3373 nebo 3549.“; „Infekční látky v kategorii B musí být přiřazeny k UN číslu 3373.“; „Jsou přiřazeny ke třídě 9 (UN číslu 3245), pokud neodpovídají definici toxických látek nebo infekčních látek, ale jsou schopné měnit zvířata, rostliny nebo mikrobiologické látky způsobem, který není normálně výsledkem přirozené reprodukce.“; „GMMO a GMO, které jsou infekční, jsou látkami třídy 6.2, UN čísel 2814, 2900 nebo 3373.“
- English: Infectious substances shall be assigned to Class 6.2 and to UN Nos. 2814, 2900, 3291,
  3373 or 3549. Infectious substances in Category B shall be assigned to UN No. 3373. They
  (genetically modified micro-organisms and organisms) are assigned to Class 9 (UN No. 3245) if
  they do not meet the definition of toxic or infectious substances but are capable of altering
  animals, plants or microbiological substances in a way not normally the result of natural
  reproduction. GMMOs and GMOs which are infectious are substances of Class 6.2, UN Nos. 2814,
  2900 or 3373.
- Code: `backend/cultures/distribution/models.py::TransportClass`, `backend/cultures/distribution/models.py::BASES`, `backend/cultures/distribution/services/shipment.py::_check_gmo`, `backend/cultures/distribution/migrations/0015_un3245_for_a_gmo.py::"distribution_shipment_class_and_basis"`, `backend/cultures/distribution/migrations/0023_un3245_for_a_gmo_only.py::"distribution_check_gmo_class"`
- Tests: `backend/cultures/distribution/tests/test_shipment.py::test_the_table_refuses_a_shipment_the_rules_refuse`, `backend/cultures/distribution/tests/test_shipment.py::test_a_gmo_line_is_not_shipped_as_exempt_and_goes_as_un_3245`, `backend/cultures/distribution/tests/test_shipment.py::test_un_3245_is_refused_for_a_request_with_no_gmo_line`, `backend/cultures/distribution/tests/test_shipment.py::test_the_table_refuses_un_3245_with_no_gmo_line_and_on_a_basis_not_its_own`, `backend/cultures/distribution/tests/test_shipment.py::test_the_table_refuses_a_gmo_package_the_records_do_not_allow`, `backend/cultures/distribution/tests/test_two_person.py::test_a_gmo_restriction_added_after_the_preparation_asks_a_manager_and_refuses_the_exemption`, `backend/cultures/distribution/tests/test_two_person.py::test_the_table_refuses_a_prepared_package_whose_class_and_basis_do_not_belong_together`, `backend/cultures/distribution/tests/test_shipment.py::test_the_gmo_exemption_refusal_names_every_gmo_strain`, `backend/cultures/distribution/tests/test_shipment_guard_parity.py::test_the_table_refuses_a_gmo_class_exactly_when_the_service_does`
- Limits: that a GMO line is never exempt and that UN 3245 is for a GMO line only is held in the
  service and in the two shipment guards. The guards took UN 3245 with no GMO line until
  distribution 0023 (found by the parity test of #125, closed on the decision of 2026-12-14 in
  ADR 0010); a package written before that migration is not read again. A GMO is a line with an
  active GMO restriction on both sides: a restriction ended after the preparation makes the
  confirmation of a UN 3245 package refused. Which of UN 3245 and UN 3373 a GMO is was the
  shipper's alone until #197: since then the record decides it where the record says something,
  and the shipper states it where the record does not (R-SHIP-10). The packing of UN 3245 is
  P904 (R-SHIP-04, #401). The Czech text is the ministry's, not yet the officially published one:
  when it is published, the quotes are compared with it.

#### R-SHIP-03 A strain pathogenic to humans, animals or plants is not shipped as exempt, non-pathogenic

- Kind: law in part
- Source: ADR 2025, 2.2.62.1.5.2, in the Czech text of ADR 2025 the Ministry of Transport publishes (part 2, https://md.gov.cz/getattachment/d609f52b-216d-467a-91bd-1c272b77a592/04_ADR-2025_Cast-2.pdf.aspx; part 4, https://md.gov.cz/getattachment/4c2f0375-380a-4f80-8ecd-80e1e066cbea/10_ADR-2025_Cast-4.pdf.aspx;
  read 2026-12-12). The ministry notes that this text of ADR 2025 is not yet officially published in
  Czech (Sbírka mezinárodních smluv), so it is quoted as the ministry's text with that remark
  (IATA DGR 3.6.2.2.3.2 says the same for air, read only through study s10). That the risk
  group alone does not answer the question is read in the original: government order 361/2007
  Sb., § 36(2) a) and Directive 2000/54/EC, Art. 2 rate human disease only, so an organism
  pathogenic to animals or to plants holds group 1 and its recorded pathogenicity is read beside
  the group (R-RISK-05).
- Quote: „Látky obsahující mikroorganismy, které jsou nepatogenní vůči lidem nebo zvířatům, nepodléhají ustanovením ADR, ledaže splňují kritéria pro zařazení do jiné třídy.“; „Biologické činitele se člení podle míry rizika infekce na biologické činitele a) skupiny 1, u nichž není pravděpodobné, že by mohly způsobit onemocnění člověka“; Directive 2000/54/EC, Art. 2: "group 1 biological agent means one that is unlikely to cause human disease"
- English: Substances containing micro-organisms which are non-pathogenic to humans or animals
  are not subject to ADR unless they meet the criteria for inclusion in another class.
  Biological agents are divided by their level of risk of infection into a) group 1, which are
  unlikely to cause human disease.
- Code: `backend/cultures/distribution/services/shipment.py::_check_exempt`, `backend/cultures/distribution/services/shipment.py::_pathogenic`
- Tests: `backend/cultures/distribution/tests/test_shipment.py::test_a_manager_finding_is_not_asked_again_at_shipment`, `backend/cultures/distribution/tests/test_shipment.py::test_a_pathogen_of_risk_group_1_is_not_shipped_as_exempt`, `backend/cultures/distribution/tests/test_shipment.py::test_a_strain_with_no_pathogenicity_known_ships_as_exempt`, `backend/cultures/distribution/tests/test_two_person.py::test_a_risk_group_raised_after_the_preparation_makes_the_exemption_refused_at_confirmation`, `backend/cultures/distribution/tests/test_shipment.py::test_the_exempt_refusal_names_each_pathogen_in_one_sentence`, `backend/cultures/distribution/tests/test_two_person.py::test_a_pathogen_is_not_prepared_as_exempt`
- Limits: an unknown pathogenicity does not refuse the exemption, and unknown is what most
  deposits state (R-RISK-05): the shipper answers for the basis. The plant half goes further than
  the source, which names humans and animals; study s10 reads a culture of a plant-only pathogen
  as outside Division 6.2, so refusing the exemption for a plant pathogen is this collection's
  own choice, the safe side: ADR 2.2.62.1.5.2 too names humans and animals only.

#### R-SHIP-04 UN 3373 is packed to P650, UN 3245 to P904 and nothing else to P904, and dry ice is shipped with its quantity

- Kind: law in part
- Source: ADR 2025, 4.1.4.1, packing instructions P650 and P904, in the Czech text of ADR 2025 the Ministry of Transport publishes (part 2, https://md.gov.cz/getattachment/d609f52b-216d-467a-91bd-1c272b77a592/04_ADR-2025_Cast-2.pdf.aspx; part 4, https://md.gov.cz/getattachment/4c2f0375-380a-4f80-8ecd-80e1e066cbea/10_ADR-2025_Cast-4.pdf.aspx;
  read 2026-12-12). The ministry notes that this text of ADR 2025 is not yet officially published in
  Czech (Sbírka mezinárodních smluv), so it is quoted as the ministry's text with that remark.
  That P904 is refused for any other number is the same sentence read the other way: the
  instruction applies to UN 3245. That dry ice is recorded with its quantity is IATA PI 650,
  read only through study s10 (ADR P650 (9) a) sends dry ice to the rules of 5.5.3), so that
  half rests on the study for now.
- Quote: P650: „Tento pokyn se použije pro UN číslo 3373.“; P904: „Tento pokyn se použije pro UN číslo 3245.“
- English: P650: This instruction applies to UN No. 3373. P904: This instruction applies to
  UN No. 3245.
- Code: `backend/cultures/distribution/services/shipment.py::_checked_class`, `backend/cultures/distribution/services/shipment.py::_checked_coolant`, `backend/cultures/distribution/models.py::PackingInstruction`, `backend/cultures/distribution/models.py::package_constraints`, `backend/cultures/distribution/migrations/0024_un3245_in_p904.py::"distribution_shipment_un3245_in_p904"`
- Tests: `backend/cultures/distribution/tests/test_shipment.py::test_shipment_errors_name_their_field_and_change_nothing`, `backend/cultures/distribution/tests/test_shipment.py::test_the_table_refuses_a_shipment_the_rules_refuse`, `backend/cultures/distribution/tests/test_shipment.py::test_a_coolant_quantity_above_0_and_up_to_the_limit_is_accepted`, `backend/cultures/distribution/tests/test_shipment.py::test_un_3245_is_packed_to_p904_and_to_nothing_else`, `backend/cultures/distribution/tests/test_shipment.py::test_p904_is_refused_for_any_class_but_un_3245`, `backend/cultures/distribution/tests/test_shipment.py::test_the_table_refuses_un_3245_off_p904`, `backend/cultures/distribution/tests/test_shipment.py::test_the_table_refuses_p904_off_un_3245`, `backend/cultures/distribution/tests/test_p904_migration.py::test_the_migration_stops_on_un_3245_in_another_packing_and_the_query_finds_it`
- Limits: the app records which instruction the package follows, not that the packaging meets
  it: that is the shipper's. The Czech text is the ministry's, not yet the
  officially published one. Migration distribution 0024 adds the check and fails on a database
  that already holds a shipment or a preparation of UN 3245 in another packing, a withdrawn
  preparation included: a shipping record is never rewritten, so nothing repairs such a row by
  itself. ADR 0009, addendum 2026-12-15 (#401) has the query that finds these rows; run it
  before the upgrade.

#### R-SHIP-05 The delivery note of a dual-use line says the item is subject to controls if exported

- Kind: law
- Source: Regulation (EU) 2021/821, Art. 11(9)
- Quote: "The relevant commercial documents relating to intra-Union transfers of dual-use items listed in Annex I shall indicate clearly that those items are subject to controls if exported from the customs territory of the Union."
- Code: `backend/cultures/distribution/documents.py::DUAL_USE_NOTICE`, `backend/cultures/distribution/documents.py::_notices`
- Tests: `backend/cultures/distribution/tests/test_documents.py::test_only_a_dual_use_line_carries_the_notice_of_art_11_9`, `backend/cultures/distribution/tests/test_documents.py::test_the_dual_use_notice_is_the_sentence_of_the_regulation`, `backend/cultures/distribution/tests/test_documents.py::test_an_ended_dual_use_restriction_prints_no_notice`

#### R-SHIP-06 The delivery note of a quarantine pest says its Letter of Authority travels with the package

- Kind: law
- Source: Implementing Regulation (EU) 2019/829, Art. 6(1)
- Quote: "This letter of authority shall always accompany the specified material concerned."
- Code: `backend/cultures/distribution/documents.py::_notices`
- Tests: `backend/cultures/distribution/tests/test_documents.py::test_a_quarantine_pest_line_says_its_letter_of_authority_travels_with_it`

#### R-SHIP-07 A VRAT or RAT line gets a register entry and a handover protocol, written in the transaction of the shipment

- Kind: law
- Source: act 281/2002 Sb., § 16(1), with § 17(4) for RAT; decree 474/2002 Sb., Annex 3 (the
  columns). SÚJB, page "Přesun a předání": „každý pohyb VRAT nebo RAT musí být zapsán v evidenční
  knize poskytovatele i příjemce“ (every movement of VRAT or RAT is entered in the register of
  both the supplier and the recipient).
- Quote: „Držitel povolení je povinen průběžně vést evidenci o nakládání s vysoce rizikovými biologickými agens nebo toxiny a na požádání je předložit Úřadu.“
- English: The permit holder must keep a continuous register of the handling of highly risky
  agents or toxins and show it to the Office on request.
- Code: `backend/cultures/distribution/documents.py::register_entry`, `backend/cultures/distribution/documents.py::REGISTERED`, `backend/cultures/distribution/documents.py::needs`, `backend/cultures/distribution/migrations/0010_shipment_document_audit_and_guards.py::"distribution_shipment_documented"`
- Tests: `backend/cultures/distribution/tests/test_documents.py::test_a_register_entry_and_handover_protocol_for_a_vrat_line`, `backend/cultures/distribution/tests/test_documents.py::test_a_rat_line_gets_a_register_entry_and_a_dual_use_line_none`, `backend/cultures/distribution/tests/test_documents.py::test_a_register_entry_without_a_known_seat_says_so_and_never_prints_the_delivery_address`, `backend/cultures/distribution/tests/test_documents.py::test_at_commit_a_shipment_without_its_documents_is_refused`, `backend/cultures/distribution/tests/test_shipment_documents_parity.py::test_the_table_asks_for_a_document_exactly_when_python_does`, `backend/cultures/distribution/tests/test_shipment_documents_parity.py::test_each_line_needs_its_own_documents_on_both_sides`, `backend/cultures/distribution/tests/test_shipment_documents_parity.py::test_both_sides_read_the_terms_the_line_was_pinned_to`
- Limits: since #171 the register line of the shipment is the app's own (R-REG-01, its stock per
  agent); this entry stays the handover protocol both sides sign. The unit "vials" is not on
  SÚJB's list of units (Q-SUJB-2). The database asks for the same documents as the service
  (#418, ADR 0010), but it holds only that the entry exists, not what it says.

#### R-SHIP-08 A shipment document is rendered once, stored with its SHA-256, and never changed or deleted

- Kind: own control
- Source: ADR 0009, amendment 2026-10-23 (#90). Decree 474/2002 Sb., § 5(2) a) asks it of the
  register book itself: „údaje v ní evidované nemohly být odstraněny nebo změněny“ (its entries
  cannot be removed or changed).
- Code: `backend/cultures/distribution/migrations/0010_shipment_document_audit_and_guards.py::"distribution_shipmentdocument_guard"`
- Tests: `backend/cultures/distribution/tests/test_documents.py::test_a_document_is_never_changed_or_deleted`, `backend/cultures/distribution/tests/test_documents.py::test_a_document_whose_sha256_is_not_of_its_text_is_refused`, `backend/cultures/distribution/tests/test_documents.py::test_the_stored_text_stays_after_the_strain_is_renamed_and_its_restriction_ends`

#### R-SHIP-09 The delivery note of a GMO line carries the words "Geneticky modifikovaný organismus"

- Kind: law
- Source: act 78/2004 Sb., § 11(1). The collection supplies a GMO only to a holder of an
  authorisation for contained use (R-DIST-08), which is the handover this section is about, and
  the delivery note is the accompanying document (s10, section 6).
- Quote: „Osoba poskytující geneticky modifikovaný organismus výlučně pro účely uzavřeného nakládání nebo uvádění do životního prostředí je povinna zajistit, aby na štítku nebo v průvodním dokumentu geneticky modifikovaného organismu byla zřetelně uvedena slova „Geneticky modifikovaný organismus“…“
- English: whoever supplies a GMO solely for contained use or release ensures that its label or
  accompanying document clearly carries the words "Geneticky modifikovaný organismus".
- Code: `backend/cultures/distribution/documents.py::GMO_NOTICE`, `backend/cultures/distribution/documents.py::_notices`
- Tests: `backend/cultures/distribution/tests/test_documents.py::test_only_a_gmo_line_carries_the_words_of_section_11_1`, `backend/cultures/distribution/tests/test_documents.py::test_the_gmo_notice_holds_the_words_of_the_act`, `backend/cultures/distribution/tests/test_documents.py::test_an_ended_gmo_restriction_prints_no_notice`
- Limits: the words go on the delivery note, the accompanying document; the app prints no vial
  label, so „na štítku“ is the lab's to do. The same sentence also asks for whatever else the
  permit for contained use requires on the labelling (§ 16c(3) g)); the lab's authorisation
  (R-GMO-01) records no such requirement, so nothing else is printed.

#### R-SHIP-10 The number a GMO shipment travels under follows the strains' own records, and an unknown pathogenicity leaves the class to the shipper

- Kind: law in part
- Source: ADR 0009, amendment 2026-11-12 (#197). The two numbers themselves are R-SHIP-02: ADR
  2025, 2.2.9.1.11 and its note 1, in the Czech text of ADR 2025 the Ministry of Transport publishes (part 2, https://md.gov.cz/getattachment/d609f52b-216d-467a-91bd-1c272b77a592/04_ADR-2025_Cast-2.pdf.aspx; part 4, https://md.gov.cz/getattachment/4c2f0375-380a-4f80-8ecd-80e1e066cbea/10_ADR-2025_Cast-4.pdf.aspx;
  read 2026-12-12). The ministry notes that this text of ADR 2025 is not yet officially published in
  Czech (Sbírka mezinárodních smluv), so it is quoted as the ministry's text with that remark: a GMO
  that is not an infectious substance is UN 3245, an infectious one class 6.2. Reading the
  strain's record as that answer is our own control. What is read in the original is the
  reading of the record: the risk group rates human disease only (government order 361/2007 Sb., § 36(2) a),
  Directive 2000/54/EC, Art. 2), so group 2 or higher is the record "pathogenic to humans",
  group 1 is the record that it is not, and animals are the strain's own recorded pathogenicity
  beside the group (R-RISK-05). Three cases: a strain recorded as pathogenic to humans or to
  animals forces UN 3373 and refuses UN 3245; every strain recorded as pathogenic to neither
  forces UN 3245 and refuses UN 3373; an unknown pathogenicity on either side forces nothing and
  the shipper states the class with its basis, which the delivery note carries.
- Quote: „GMMO a GMO, které jsou infekční, jsou látkami třídy 6.2, UN čísel 2814, 2900 nebo 3373.“; „Biologické činitele se člení podle míry rizika infekce na biologické činitele a) skupiny 1, u nichž není pravděpodobné, že by mohly způsobit onemocnění člověka“; Directive 2000/54/EC, Art. 2: "group 1 biological agent means one that is unlikely to cause human disease"
- English: GMMOs and GMOs which are infectious are substances of Class 6.2, UN Nos. 2814, 2900
  or 3373. Biological agents are divided by their level of risk of infection into a) group 1,
  which are unlikely to cause human disease.
- Code: `backend/cultures/distribution/policy.py::Infectiousness`, `backend/cultures/distribution/policy.py::pathogenic_for_transport`, `backend/cultures/distribution/policy.py::recorded_transport_class`, `backend/cultures/distribution/services/shipment.py::_check_gmo_number`, `backend/cultures/distribution/documents.py::delivery_note`, `backend/cultures/distribution/migrations/0016_gmo_transport_class.py::"distribution_recorded_transport_class"`, `backend/cultures/distribution/migrations/0023_un3245_for_a_gmo_only.py::"distribution_check_gmo_class"`
- Tests: `backend/cultures/distribution/tests/test_shipment.py::test_a_gmo_recorded_as_a_pathogen_travels_as_un_3373_and_never_as_un_3245`, `backend/cultures/distribution/tests/test_shipment.py::test_a_gmo_recorded_as_pathogenic_to_neither_travels_as_un_3245_and_never_as_un_3373`, `backend/cultures/distribution/tests/test_shipment.py::test_a_gmo_of_unknown_pathogenicity_is_classified_by_the_shipper`, `backend/cultures/distribution/tests/test_shipment.py::test_the_service_and_the_trigger_read_the_same_class_from_the_records`, `backend/cultures/distribution/tests/test_shipment.py::test_the_table_refuses_a_gmo_package_the_records_do_not_allow`, `backend/cultures/distribution/tests/test_shipment.py::test_the_un_3245_refusal_names_each_pathogen_in_one_sentence`, `backend/cultures/distribution/tests/test_shipment.py::test_the_un_3373_refusal_for_a_non_pathogen_says_why_word_for_word`, `backend/cultures/distribution/tests/test_shipment_guard_parity.py::test_the_table_refuses_a_gmo_class_exactly_when_the_service_does`
- Limits: unknown is what most deposits record (R-RISK-05), so the third case is the common one
  and nothing is forced there. A plant pathogen is read by neither case: the transport rules ask
  about humans and animals, and the wider plant half of R-SHIP-03 is about the exemption only. A
  strain recorded as group 1 with no pathogenicity known for animals is read as a record that
  the culture is not an infectious substance, which is the record, not a proof. The Czech ADR text
  is the ministry's, not yet the officially published one. Whether a
  culture is an infectious substance in the sense of the transport rules is still the shipper's
  statement wherever the record is silent (WHO 2.1).

### The VRAT and RAT register

#### R-REG-01 Every movement of a VRAT or RAT writes a numbered line on its agent's sheet

- Kind: law
- Source: act 281/2002 Sb., § 16(1), (2), § 17(4); decree 474/2002 Sb., § 5(2) c), § 5(3) c), Annex 3
- Quote: „Držitel povolení je povinen průběžně vést evidenci o nakládání s vysoce rizikovými biologickými agens nebo toxiny“ and „Evidence musí být vedena podle pracoviště, kde se evidovaná činnost provádí, podle jednotlivých druhů a množství vysoce rizikových biologických agens nebo toxinů.“ and „jednotlivé záznamy v evidenční knize byly průběžně číslovány“
- English: the holder keeps a continuous register of the handling, per workplace and per kind and
  quantity of agent, its records numbered continuously.
- Code: `backend/cultures/lineage/services/register.py::register_movement_locked`, `backend/cultures/lineage/services/register.py::moves_stock`, `backend/cultures/lineage/services/_shared.py::_transition`, `backend/cultures/lineage/services/passages.py::batch_preserve`, `backend/cultures/lineage/services/destructions.py::_complete`, `backend/cultures/distribution/services/shipment.py::_send`, `backend/cultures/lineage/migrations/0016_register_audit_and_guards.py::"lineage_registerline_guard"`
- Tests: `backend/cultures/lineage/tests/test_register.py::test_a_movement_writes_a_numbered_line_with_its_stock_on_the_agents_sheet`, `backend/cultures/lineage/tests/test_register.py::test_a_sheet_opens_with_the_stock_held_before_the_movement_that_opened_it`, `backend/cultures/lineage/tests/test_register.py::test_a_strain_without_vrat_or_rat_writes_nothing`, `backend/cultures/distribution/tests/test_shipment.py::test_a_shipment_writes_an_issue_line_naming_the_recipient_and_the_delivery_note`, `backend/cultures/lineage/tests/test_destructions.py::test_a_confirmed_destruction_writes_an_issue_line_with_its_record`
- How: the stock is the vials held of the agent (available, reserved, quarantined, marked to
  destroy); a movement out of it is an issue (consumed, distributed, lost, destroyed, entered in
  error) and back into it a receipt (preserved, found again). One line per movement, per agent of
  the strain and per workplace, with the vials it moved, the Czech day, the note, and for a
  shipment the recipient's name, seat and IČO and the request. A sheet opens with line 1, the
  stock held before the movement that opened it. The sheet is the agent's, not the strain's: two
  strains of one agent share it.

#### R-REG-02 The register is kept per workplace, a vial counted where it is stored

- Kind: law in part
- Source: act 281/2002 Sb., § 16(2) (quoted in R-REG-01); SÚJB, "Vedení evidence"
- Quote: „Evidence musí být vedena podle pracoviště, kde se evidovaná činnost provádí“ and „budou na pracovišti vedeny dvě evidenční knihy, jedna pro vysoce riziková agens a druhá pro riziková agens“
- English: the register is kept per workplace, a book for VRAT and another for RAT on one
  workplace.
- Code: `backend/cultures/labs/models.py::Workplace`, `backend/cultures/storage/services.py::unit_set_workplace`, `backend/cultures/storage/migrations/0005_unit_workplace_guard.py::"storage_unit_workplace_guard"`, `backend/cultures/lineage/services/register.py::_workplace_of`, `backend/cultures/lineage/services/register.py::_resolve`, `backend/cultures/lineage/services/register.py::register_transfer_locked`, `backend/cultures/lineage/services/vials.py::vial_place`, `backend/cultures/storage/services.py::unit_move`, `backend/cultures/lineage/models.py::RegisterSheet`, `backend/cultures/lineage/selectors.py::register_sheets`, `backend/cultures/lineage/register_csv.py::register_csv`
- Tests: `backend/cultures/lineage/tests/test_register.py::test_each_workplace_keeps_its_own_sheet`, `backend/cultures/lineage/tests/test_register.py::TestWithoutWorkplace::test_a_lab_without_a_workplace_preserves_no_vrat_or_rat`, `backend/cultures/lineage/tests/test_register.py::test_with_several_workplaces_a_vrat_vial_is_kept_in_a_box_under_one`, `backend/cultures/lineage/tests/test_register.py::test_a_vial_moved_to_another_workplace_leaves_one_sheet_and_enters_the_other`, `backend/cultures/lineage/tests/test_register.py::test_a_unit_moved_under_another_workplace_takes_its_vials_with_transfer_lines`, `backend/cultures/lineage/tests/test_register.py::test_the_register_is_read_by_curators_managers_and_keepers_and_exported_as_csv`, `backend/cultures/labs/tests/test_admin.py::test_staff_record_a_workplace_once`
- How: a lab records its workplaces (name and place as the permit names them, Django admin); a
  storage unit names its workplace once, and a vial counts in the workplace of the nearest unit
  up its tree that names one (decision of 2026-11-30); a found vial counts where it was kept
  last. Mirek's decision of 2026-12-01: every sheet is of a workplace. In a lab with exactly one
  workplace a vial outside a box counts there; with several, a VRAT or RAT vial is kept in a box
  under one of them, and a lab with none records one first: a preservation or a move that would
  leave the vial in no workplace is refused, with its reason on the field (box, parent,
  status). A vial or a storage unit moved to a place of another workplace writes an issue on the
  old workplace's sheet and a receipt on the new one, each naming the other, in the move's
  transaction.

#### R-REG-03 A register keeper signs every line, with a fresh second factor

- Kind: law
- Source: decree 474/2002 Sb., § 4(1) and Annex 3, column „Podpis určené osoby"
- Quote: „Podpis určené osoby“
- English: each record carries the signature of the person designated to keep the register.
- Code: `backend/cultures/labs/models.py::RegisterKeeper`, `backend/cultures/labs/services.py::register_keeper_designate`, `backend/cultures/labs/services.py::register_keeper_end`, `backend/cultures/lineage/services/register.py::register_line_sign`, `backend/cultures/lineage/selectors.py::is_keeper`, `backend/cultures/lineage/api/views.py::_fresh_factor`, `backend/cultures/overview/selectors.py::_register_to_sign`
- Tests: `backend/cultures/lineage/tests/test_register.py::test_a_keeper_signs_each_line_once_and_pieces_in_any_order`, `backend/cultures/lineage/tests/test_register.py::test_an_ended_designation_signs_nothing`, `backend/cultures/lineage/tests/test_register.py::test_signing_needs_a_fresh_second_factor`, `backend/cultures/lineage/tests/test_register.py::test_home_shows_a_keeper_each_sheet_with_lines_to_sign`, `backend/cultures/labs/tests/test_admin.py::test_staff_designate_a_register_keeper_and_end_the_designation`, `backend/cultures/labs/tests/test_admin.py::test_a_non_member_is_refused_on_the_form_not_with_a_server_error`, `backend/cultures/lineage/tests/test_register.py::test_leaving_the_lab_ends_the_designation_and_coming_back_does_not_restore_it`, `backend/cultures/lineage/tests/test_register.py::test_deactivation_and_erasure_end_the_designation`, `backend/cultures/lineage/tests/test_register.py::test_a_signed_line_keeps_the_keepers_name_through_an_erasure`, `backend/cultures/lineage/tests/test_register.py::test_a_keeper_without_a_recorded_name_signs_nothing`
- How: staff designate keepers per lab (an active member, any role) and end them with a reason. Names: the people's first and last names stay on the record through an erasure (#351, ADR 0009 addendum of 2026-12-06).
  The app writes each line unsigned; a keeper signs each line once, after a second factor
  within the step-up window (decision of 2026-11-30). Mirek's decision of 2026-12-01: lines in a
  counted unit are signed in any order; in a measured unit in order, since the quantity given
  at signing sets the stock. Home shows a keeper each sheet with lines to sign.

#### R-REG-04 In a unit the app does not measure, the keeper gives the quantity when signing

- Kind: own control
- Source: decisions of 2026-11-30 and Mirek's of 2026-12-01 (#171): the register's unit is the permit's (R-PERMIT-09); Mirek's of 2026-12-27, 2026-12-28 and 2026-12-30 (#521): a correction below signed lines only, or when the first unsigned line is an issue, then on a closed sheet too (2026-12-30, #526)
- Code: `backend/cultures/lineage/services/register.py::_unit_for`, `backend/cultures/lineage/services/register.py::_sheet`, `backend/cultures/lineage/services/register.py::_close`, `backend/cultures/lineage/services/register.py::_measured`, `backend/cultures/lineage/services/register.py::_corrected`, `backend/cultures/lineage/services/register.py::_given`, `backend/cultures/lineage/services/register.py::register_line_correct`, `backend/cultures/lineage/services/register.py::_may_correct_measured`, `backend/cultures/lineage/services/register.py::_in_order`, `backend/cultures/lineage/services/register.py::_correction_waits`, `backend/cultures/lineage/services/register.py::_measured_stock`, `backend/cultures/lineage/selectors.py::register_sheets`, `backend/cultures/lineage/migrations/0033_register_correction_below_signed_lines.py::add_block`, `backend/cultures/lineage/services/register.py::_past_an_issue`, `backend/cultures/lineage/migrations/0034_closed_sheet_correction.py::allow_past_an_issue`
- Tests: `backend/cultures/lineage/tests/test_register.py::test_in_a_measured_unit_the_keeper_gives_each_quantity_when_signing`, `backend/cultures/lineage/tests/test_register.py::test_on_a_measured_sheet_a_correction_waits_for_the_lines_above_it_and_the_book_closes`, `backend/cultures/lineage/tests/test_register.py::test_a_correction_that_would_take_the_stock_below_zero_is_refused_when_written`, `backend/cultures/lineage/tests/test_register.py::test_a_measured_sheet_reaches_its_close_whenever_a_correction_is_tried`, `backend/cultures/lineage/tests/test_register.py::test_an_issue_above_the_stock_takes_a_correction_first_and_the_book_closes`, `backend/cultures/lineage/tests/test_register.py::test_a_refused_issue_with_more_lines_after_it_still_reaches_the_close`, `backend/cultures/lineage/tests/test_register.py::test_a_closed_sheet_with_an_issue_above_its_stock_still_reaches_the_handover`, `backend/cultures/lineage/tests/test_register.py::test_a_closed_sheet_with_no_unsigned_issue_first_takes_no_correction`, `backend/cultures/lineage/tests/test_register.py::test_on_a_counted_sheet_a_correction_is_written_below_unsigned_lines`, `backend/cultures/lineage/tests/test_register_correction_parity.py::test_the_table_takes_a_correction_exactly_when_the_service_does`, `backend/cultures/lineage/tests/test_register_correction_parity.py::test_both_sides_build_on_one_stock_when_the_signatures_share_a_time`, `backend/cultures/lineage/tests/test_register_correction_parity.py::test_the_table_wants_a_measured_correction_with_the_stock_that_follows`, `backend/cultures/lineage/tests/test_register_correction_parity.py::test_a_closed_sheet_takes_no_line_of_a_movement_even_past_an_issue`, `backend/cultures/lineage/tests/test_register_correction_migration.py::test_older_corrections_sign_as_before_and_the_same_write_is_refused`, `backend/cultures/lineage/tests/test_register_correction_migration.py::test_a_closed_sheet_takes_a_correction_past_an_issue_since_lineage_0034`, `backend/cultures/lineage/tests/test_register.py::test_a_new_permit_in_another_unit_closes_the_sheet_and_opens_one_in_its_unit`, `backend/cultures/lineage/tests/test_register.py::test_the_service_refuses_a_signature_without_a_fresh_second_factor`
- How: a sheet takes the unit of the permit that covers its agent (a counted one first), and for
  RAT, which no permit covers, ampule counted as vials. In a counted unit the app writes
  received, issued and stock from the vials; in a mass, a volume or CFU they stay empty until the
  keeper signs the line and gives its quantity from the paper book, and the stock follows. An
  issue above the stock is refused on its quantity, with the stock the sheet holds.
  Mirek's decision of 2026-12-27 (#521): in a measured unit a correction is written only when
  every line of the sheet is signed, else it is refused on its quantity with the reason, and the
  sheet says so in place of the action. So it is written with its stock, one below zero is
  refused then, and it is signed in its turn with no quantity (a quantity given is refused,
  #464). His decisions of 2026-12-28 and 2026-12-30 make one exception: when the first unsigned
  line is an issue, a correction of a wrong line above it may come first, whatever lines follow
  the issue. It only receives, and is signed before the issue, which then takes from its stock.
  The next such correction is written once the last one is signed, because both would build on
  one stock. Everything else signs in number order. The stock of a measured sheet is its opening
  with what its signed lines received and issued, so neither the numbers nor the time of a
  signature decide it. The database refuses the same corrections (lineage 0033). A counted sheet
  takes a correction below unsigned lines as before.
  Mirek's decision of 2026-12-01: when the permit's unit for the agent changes, the next
  movement closes the agent's sheet (readable, no new line) and opens a new one in the new unit
  with its own opening stock for a keeper to confirm. The lines of the closed sheet are still
  signed. His decision of 2026-12-30 (#526): a closed measured sheet whose first unsigned line is
  an issue takes a correction past it, under the rules of an open one, and no other line. A
  closed counted sheet takes none. The database refuses the same (lineage 0034).
- Limits: on a sheet with corrections written since lineage 0033, open or closed, every line can
  be signed: an issue above the stock waits for corrections written past it, and a correction no
  longer falls below zero at its signature. A closed sheet takes no correction of a mistake found
  once no issue waits first. A correction written before lineage 0033 while a line above it was
  unsigned has no stock: it takes the stock of the lines signed before it (#464), and one that
  would fall below zero then is refused and stays unsigned, and so do the lines after it. The app does not know
  whether the sheet holds too little for an issue before its quantity is given, so the exception
  holds for any issue that is the first unsigned line. The order of the signatures is held by the
  service only, not by the database.

#### R-REG-05 A line never changes; a mistake is corrected by a new line that names it

- Kind: law
- Source: decree 474/2002 Sb., § 5(2) a), § 5(4)
- Quote: „údaje v ní evidované nemohly být odstraněny nebo změněny, s výjimkou oprav podle odstavce 4“ and „Opravy chybných záznamů v evidenční knize se provádějí tak, aby bylo možno zjistit obsah původního záznamu. Opravený záznam se opatří datem a jménem, popřípadě jmény, a příjmením osoby určené k provádění záznamů v evidenční knize, která opravu záznamu provedla.“
- English: the records are never removed or changed but by a correction that keeps the original
  readable and carries the date and the name of the designated person who made it.
- Code: `backend/cultures/lineage/services/register.py::register_line_correct`, `backend/cultures/lineage/migrations/0016_register_audit_and_guards.py::"lineage_registerline_guard"`, `backend/cultures/lineage/migrations/0016_register_audit_and_guards.py::"lineage_registersheet_guard"`
- Tests: `backend/cultures/lineage/tests/test_register.py::test_a_correction_is_a_new_line_that_names_the_one_it_corrects`, `backend/cultures/lineage/tests/test_register.py::test_the_database_keeps_lines_as_written`, `backend/cultures/lineage/tests/test_register.py::test_a_correction_through_the_api_says_what_is_missing_on_its_field`
- How: the database refuses every change of a line but its one signature, every delete and every
  insert out of number; a keeper writes a correction as a new line, with what more was received
  or issued and why, naming the line it corrects, and signs it like any other.

#### R-REG-06 Each sheet starts with an opening stock a keeper compares with the paper book

- Kind: own control
- Source: decision of 2026-11-30 (#171)
- Code: `backend/cultures/lineage/services/register.py::_open_sheet`, `backend/cultures/lineage/services/register.py::register_open`
- Tests: `backend/cultures/lineage/tests/test_register.py::test_a_keeper_opens_a_sheet_for_every_agent_held_with_its_stock`, `backend/cultures/lineage/tests/test_register.py::test_a_sheet_opens_with_the_stock_held_before_the_movement_that_opened_it`
- How: line 1 of a sheet is the opening stock: written by the first movement of the agent, or by
  a keeper who opens the sheets of every agent the lab holds. The keeper compares it with the
  paper book and signs it; a difference is a correction line.

#### R-REG-07 A book of a workplace and group opens with its first sheet; its opening page names the holder, the statutory body and the designated persons who signed it

- Kind: law
- Source: decree 474/2002 Sb., § 5(1), § 5(3) a) and b); SÚJB, "Vedení evidence" (two books on a
  workplace that handles both groups)
- Quote: „Evidenční kniha se skládá z úvodních informací, seznamu evidovaných biologických agens nebo toxinů a jednotlivých evidenčních listů.“ and „údaje o identifikaci právnické nebo fyzické osoby ... v rozsahu obchodní firma nebo název, sídlo a identifikační číslo ... datum, od kdy se záznamy provádějí ... jméno ... místo trvalého pobytu ... a podpis statutárního orgánu nebo jeho zástupce a ... jméno ... místo trvalého pobytu ... a podpis osoby, která je určena pro vedení evidence“
- English: the book consists of the opening information, the list of registered agents and the
  sheets; the opening information names the holder (name, seat, IČO), the day records start, and
  the statutory body and the designated persons with their permanent address and signature.
- Code: `backend/cultures/lineage/services/register.py::open_book`, `backend/cultures/lineage/services/register_book.py::register_book_opening`, `backend/cultures/lineage/services/register_book.py::register_book_sign`, `backend/cultures/lineage/services/register_book.py::register_book_statutory_sign`, `backend/cultures/lineage/services/register_book.py::statutory_designate`, `backend/cultures/overview/selectors.py::_books_to_sign_statutory`, `backend/cultures/lineage/migrations/0025_register_book_fill_and_guards.py::"lineage_registerbookkeeper_guard"`, `backend/cultures/lineage/migrations/0025_register_book_fill_and_guards.py::"lineage_statutoryrepresentative_guard"`
- Tests: `backend/cultures/lineage/tests/test_register_book.py::test_the_first_sheet_opens_the_book_of_its_workplace_and_group`, `backend/cultures/lineage/tests/test_register_book.py::test_a_keeper_records_the_opening_page_and_signs_it_with_an_address`, `backend/cultures/lineage/tests/test_register_book.py::test_a_wrong_opening_page_is_refused_on_its_field`, `backend/cultures/lineage/tests/test_register_book.py::test_only_a_keeper_with_a_fresh_factor_a_name_and_an_address_signs`, `backend/cultures/lineage/tests/test_register_book.py::test_the_statutory_representative_signs_once_and_home_asks_until_then`, `backend/cultures/lineage/tests/test_register_book.py::test_only_a_statutory_representative_with_a_fresh_factor_a_name_and_an_address_signs`, `backend/cultures/lineage/tests/test_register_book.py::test_a_statutory_representative_is_an_active_member_once_and_ends_once`, `backend/cultures/lineage/tests/test_statutory_admin.py::test_staff_designate_a_statutory_representative_and_end_it_once`, `backend/cultures/lineage/tests/test_register_book.py::test_home_asks_a_keeper_to_complete_the_opening_page`, `backend/cultures/lineage/tests/test_register_book.py::test_names_and_addresses_stay_on_the_book_and_its_export_after_an_erasure`, `backend/cultures/lineage/tests/test_register_book.py::test_the_api_records_signs_and_exports_a_book`
- How: Mirek's decisions of 2026-12-06 and 2026-12-07: the app keeps the opening page whole. A
  keeper records the holder and the day records start; each keeper signs the page with their own
  permanent address and a fresh second factor. The statutory body signs as a user of the app: an
  administrator records an active member of the lab as its statutory representative (with a
  reason, ended once, never deleted), who signs the page once with their name, permanent address
  and a fresh second factor; a missing name, address or factor is refused. Names and addresses
  stay on the book through an erasure (GDPR Art. 6(1)(c), 17(3)(b)). The list of registered
  agents is the book's sheets in their order. Until the page is complete Home asks the keepers
  for their part and the statutory representatives for theirs; nothing is refused meanwhile.
- Limits: the statutory representative is recorded per lab, not per institution: the app knows
  no institution above a lab. An administrator checks that the person does represent the
  statutory body; the app cannot.

#### R-REG-08 A keeper closes a book, every line signed; a closed book takes no record and is kept ten years

- Kind: law
- Source: decree 474/2002 Sb., § 5(3) a) 3, § 5(5), § 6a
- Quote: „Po ukončení vedení záznamů v evidenční knize se vyplní údaj podle odstavce 3 písm. a) bodu 3 a musí být zajištěno, aby jednotlivé evidenční listy nebo jejich části, které zůstaly nevyplněny, byly znehodnoceny nebo bylo znemožněno do nich přidat další údaj.“ and „Uzavřenou evidenční knihu je držitel povolení nebo osoba nakládající s rizikovými biologickými agens nebo toxiny povinna uchovávat po dobu 10 let od data jejího uzavření.“
- English: when a book's records end the day of the last record is filled in and no further
  record can be added; a closed book is kept ten years from its close.
- Code: `backend/cultures/lineage/services/register_book.py::register_book_close`, `backend/cultures/lineage/services/register_book.py::book_keep_until`, `backend/cultures/lineage/migrations/0025_register_book_fill_and_guards.py::"lineage_registerbook_guard"`, `backend/cultures/lineage/migrations/0025_register_book_fill_and_guards.py::"lineage_registerline_guard"`
- Tests: `backend/cultures/lineage/tests/test_register_book.py::test_a_book_closes_with_every_line_signed_and_takes_no_record_after`, `backend/cultures/lineage/tests/test_register_book.py::test_a_book_is_kept_ten_years_and_a_close_on_29_february_to_1_march`, `backend/cultures/lineage/tests/test_register_book.py::test_a_close_before_the_last_record_is_refused`
- How: Mirek's decision of 2026-12-06: a designated person closes the book with a fresh second
  factor, the day and a reason, every line signed; the day of the last record and the keep-until
  day are stored. The triggers refuse a new sheet or line in a closed book and any change of it
  but its handover. The next movement of the workplace and group opens the next book.

#### R-REG-09 When the VRAT permit ends the whole register is handed to SÚJB

- Kind: law
- Source: act 281/2002 Sb., § 16(3)
- Quote: „Při zániku nebo zrušení povolení je držitel povolení povinen odevzdat Úřadu celou evidenci o nakládání s vysoce rizikovými biologickými agens nebo toxiny.“
- English: when the permit ends or is revoked the holder hands the whole register to SÚJB.
- Code: `backend/cultures/lineage/services/register_book.py::register_book_handover`, `backend/cultures/lineage/selectors.py::vrat_permit_ended`, `backend/cultures/overview/selectors.py::_books_to_hand_over`, `backend/cultures/lineage/register_csv.py::book_csv`
- Tests: `backend/cultures/lineage/tests/test_register_book.py::test_a_closed_vrat_book_is_handed_over_once_and_home_asks_for_it`, `backend/cultures/lineage/tests/test_register_book.py::test_names_and_addresses_stay_on_the_book_and_its_export_after_an_erasure`
- How: when a lab held a VRAT permit and holds none valid today, Home asks its managers to close
  each VRAT book and hand it over; a keeper records the handover's day and reference once, after
  the close. The whole book exports as CSV: the opening page, the list of agents and every sheet.

### Deaccession, destruction and loss

#### R-END-01 A regulated strain leaves the collection only by a proposal and a confirmation by another manager

- Kind: own control
- Source: ADR 0009, amendment 2026-10-27. WHO Laboratory biosecurity guidance (2024), 6.3.1:
  "removal of biological material from the inventory by two employees" (a guidance, not a law).
- Code: `backend/cultures/strains/services/deaccession.py::strain_deaccession`, `backend/cultures/strains/services/deaccession.py::strain_deaccession_confirm`, `backend/cultures/strains/services/deaccession.py::DeaccessionNeedsSecondPerson`, `backend/cultures/strains/services/deaccession.py::ConfirmOwnDeaccession`, `backend/cultures/strains/migrations/0009_deaccession_audit_and_guards.py::"strains_strain_guard"`, `backend/cultures/strains/migrations/0010_confirmed_proposal_outcome.py::"strains_deaccessionproposal_confirmed"`
- Tests: `backend/cultures/strains/tests/test_deaccession.py::test_one_person_does_not_deaccession_a_regulated_strain`, `backend/cultures/strains/tests/test_deaccession.py::test_nobody_confirms_their_own_proposal`, `backend/cultures/strains/tests/test_deaccession.py::test_the_database_refuses_a_one_person_deaccession_of_a_regulated_strain`, `backend/cultures/strains/tests/test_deaccession.py::test_the_runtime_role_cannot_confirm_a_deaccession_that_did_not_happen`, `backend/cultures/strains/tests/test_deaccession.py::test_a_curator_alone_cannot_take_a_vrat_strain_out`

#### R-END-02 A quarantine pest states its final use when it leaves: destruction, collection or storage

- Kind: law
- Source: Implementing Regulation (EU) 2019/829, Annex I (h) and Art. 5(d). Collection and
  storage keep the vials.
- Quote: "the final use of the specified material on completion of the specified activity e.g.; destruction, collection or storage;"
- Code: `backend/cultures/strains/services/deaccession.py::_check_final_use`, `backend/cultures/strains/models.py::FinalUse`, `backend/cultures/strains/models.py::KEEPS_MATERIAL`, `backend/cultures/strains/migrations/0009_deaccession_audit_and_guards.py::"strains_strain_guard"`
- Tests: `backend/cultures/strains/tests/test_deaccession.py::test_a_quarantine_pest_states_its_final_use`, `backend/cultures/strains/tests/test_deaccession.py::test_only_a_quarantine_pest_states_a_final_use`, `backend/cultures/strains/tests/test_deaccession.py::test_a_proposal_whose_final_use_no_longer_fits_is_not_confirmed`, `backend/cultures/strains/tests/test_deaccession.py::test_the_database_asks_a_quarantine_pest_for_its_final_use`

#### R-END-03 A vial is destroyed only with a destruction record, never by a state change

- Kind: own control
- Source: ADR 0008 and ADR 0009, amendments 2026-11-03 (#160); the amendment of 2026-11-02
  (#158) blocked a regulated strain until this record existed. Study s12: no law read asks a
  record of this shape, and WHO's Laboratory biosafety manual (4th ed., 2020), 8.2, asks the
  inventory to document "an inactivation and/or disposal of the materials".
- Code: `backend/cultures/lineage/models.py::vial_edges`, `backend/cultures/lineage/services/errors.py::DestructionNeedsRecord`, `backend/cultures/lineage/services/destructions.py::destruction_record`, `backend/cultures/lineage/migrations/0014_destruction_audit_and_guards.py::"lineage_vial_destroyed_by_record"`
- Tests: `backend/cultures/lineage/tests/test_vial_states.py::test_no_state_change_destroys_a_vial_of_any_strain`, `backend/cultures/lineage/tests/test_api.py::test_no_vial_is_destroyed_through_the_status_endpoint`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_a_vial_is_destroyed_only_with_its_record`, `backend/cultures/lineage/tests/test_destructions.py::test_a_strain_without_restrictions_is_destroyed_at_once_and_leaves_its_places`, `backend/cultures/lineage/tests/test_destructions.py::test_records_are_numbered_per_lab_and_from_one_each_year`, `backend/cultures/lineage/tests/test_destructions.py::test_the_day_a_vial_was_marked_to_destroy_is_the_czech_day`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_the_trigger_asks_a_second_person_exactly_when_python_does`
- Limits: which strain is regulated, so that its vial is destroyed only by a confirmed record,
  is asked of the service and of `lineage_vial_destroyed_by_record` for every restriction kind,
  an ended one and none (ADR 0010, #420); a vial destroyed with no record or with a record of
  another moment is held by example tests.

#### R-END-04 A lost vial of a strain that was a VRAT or RAT at the loss owes a report to the police

- Kind: law
- Source: act 281/2002 Sb., § 5(5). That a manager records the report is our own choice.
- Quote: „Každý, kdo zjistí ztrátu vysoce rizikového nebo rizikového biologického agens nebo toxinu … je povinen oznámit tuto skutečnost bez zbytečného odkladu Policii České republiky, která tyto informace bez zbytečného odkladu sdělí Úřadu.“
- English: Anyone who finds that a highly risky or risky agent or toxin is lost must report it to
  the Police of the Czech Republic without undue delay, and the police pass it on to the Office.
- Code: `backend/cultures/lineage/selectors.py::reportable_loss`, `backend/cultures/lineage/models.py::LOSS_REPORTED_KINDS`, `backend/cultures/lineage/services/losses.py::vial_loss_report`, `backend/cultures/lineage/migrations/0012_vial_loss_report_audit_and_guard.py::"lineage_viallossreport_guard"`
- Tests: `backend/cultures/lineage/tests/test_loss_reports.py::test_a_manager_records_the_report_once_with_its_event`, `backend/cultures/lineage/tests/test_loss_reports.py::test_the_trigger_and_the_service_agree_with_the_python_definition`, `backend/cultures/lineage/tests/test_loss_reports.py::test_a_vial_found_and_lost_again_owes_a_new_report`, `backend/cultures/lineage/tests/test_loss_reports.py::test_only_a_manager_records_it`, `backend/cultures/lineage/tests/test_loss_reports.py::test_the_reference_and_the_day_are_checked`, `backend/cultures/lineage/tests/test_loss_reports.py::test_each_refusal_of_the_form_says_what_to_fix`, `backend/cultures/lineage/tests/test_loss_reports.py::test_the_day_of_the_loss_is_the_czech_day`, `backend/cultures/lineage/tests/test_loss_reports.py::test_two_vials_lost_at_one_moment_owe_a_report_each`

#### R-END-05 A destruction record is one strain's vials with the day and the method, never changed, and a wrong one is entered in error with a reason

- Kind: law in part
- Source: decree 474/2002 Sb., § 5(4) (a correction keeps the original readable) and § 5(3) c)
  (a sheet per agent, quoted in R-REG-01); decree 209/2004 Sb., § 8(8) h) (the day and the
  description of a GMO's destruction). That the record is a row per strain and destruction, with
  a method code and a run, is our own choice (ADR 0008, amendment 2026-11-03).
- Quote: „Opravy chybných záznamů v evidenční knize se provádějí tak, aby bylo možno zjistit obsah původního záznamu.“ and „popis a datum likvidace použitých geneticky modifikovaných organismů , jakož i ověření účinnosti likvidace“
- English: corrections of wrong entries in the register book are made so that the content of the
  original entry can still be found; and: the description and date of the destruction of the
  genetically modified organisms used, as well as the verification of its effect.
- Code: `backend/cultures/lineage/models.py::DestructionRecord`, `backend/cultures/lineage/models.py::DestructionVial`, `backend/cultures/lineage/services/destructions.py::destruction_enter_in_error`, `backend/cultures/lineage/services/destructions.py::destruction_confirm`, `backend/cultures/lineage/migrations/0014_destruction_audit_and_guards.py::"lineage_destructionrecord_guard"`, `backend/cultures/lineage/migrations/0014_destruction_audit_and_guards.py::"lineage_destruction_complete"`, `backend/cultures/lineage/migrations/0031_destruction_confirmation_rules.py::"lineage_destructionrecord_guard"`
- Tests: `backend/cultures/lineage/tests/test_destructions.py::test_a_strain_without_restrictions_is_destroyed_at_once_and_leaves_its_places`, `backend/cultures/lineage/tests/test_destructions.py::test_input_is_checked_before_anything`, `backend/cultures/lineage/tests/test_destructions.py::test_the_vials_are_of_the_strain_to_destroy_and_in_no_waiting_record`, `backend/cultures/lineage/tests/test_destructions.py::test_a_waiting_record_entered_in_error_frees_its_vials_for_a_new_one`, `backend/cultures/lineage/tests/test_destructions.py::test_a_confirmed_record_is_entered_in_error_by_a_manager_and_its_vials_stay_destroyed`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_a_record_never_changes_but_once_and_is_never_deleted`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_an_entry_in_error_is_once_and_then_nothing_changes`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_a_record_holds_vials_destroyed_with_it`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_a_record_takes_vials_to_destroy_of_its_strain_in_no_other_valid_record`, `backend/cultures/lineage/tests/test_destructions.py::test_the_texts_are_stored_trimmed_and_up_to_their_limit`, `backend/cultures/lineage/tests/test_destructions.py::test_a_confirmation_takes_the_vials_out_of_their_places_by_the_manager`, `backend/cultures/lineage/tests/test_destructions.py::test_entered_in_error_is_an_event_of_the_strain_and_its_lab`, `backend/cultures/lineage/tests/test_destructions.py::test_a_regulated_record_keeps_its_peoples_names_through_an_erasure`, `backend/cultures/lineage/tests/test_destructions.py::test_a_regulated_record_is_refused_to_a_recorder_without_a_name`, `backend/cultures/lineage/tests/test_destruction_confirm_parity.py::test_the_table_confirms_a_record_exactly_when_the_service_does`, `backend/cultures/lineage/tests/test_destruction_confirm_parity.py::test_the_table_reads_the_workplace_of_each_vial_at_the_confirmation`, `backend/cultures/lineage/tests/test_destruction_confirm_parity.py::test_the_table_asks_the_permit_the_service_declares_at_the_confirmation`, `backend/cultures/lineage/tests/test_destruction_confirm_parity.py::test_the_table_counts_an_own_entry_of_the_new_workplace_as_the_service_does`, `backend/cultures/lineage/tests/test_destructions.py::test_a_record_keeps_its_witnesss_name_and_none_without_a_witness`, `backend/cultures/lineage/tests/test_destructions.py::test_a_regulated_record_is_refused_to_a_witness_without_a_name`
- Limits: its completion writes the issue line of the register (R-REG-01); the yearly
  declaration (D-06) and the frozen protocol per VRAT or RAT record wait for part 2 of #160.
  A confirmation asks the kinds' rules again with the strain's restrictions as they are then,
  in the service and in the record's guard (lineage 0031): a record they no longer hold is
  refused, and a new record is made.

#### R-END-06 A regulated strain's vials are destroyed only when a manager other than the recorder confirms the record

- Kind: own control
- Source: ADR 0009, amendment 2026-11-03 (#160): "No single account can destroy, deaccession or
  ship a regulated strain". WHO Laboratory biosecurity guidance (2024), 6.3.1: "removal of
  biological material from the inventory by two employees" (a guidance, not a law). Study s12
  found no law that asks a second person at a destruction, for any kind.
- Code: `backend/cultures/lineage/services/destructions.py::Required.confirmation`, `backend/cultures/lineage/services/destructions.py::destruction_confirm`, `backend/cultures/lineage/services/errors.py::ConfirmOwnDestruction`, `backend/cultures/lineage/models.py::"lineage_destructionrecord_confirmer_not_recorder"`, `backend/cultures/lineage/migrations/0014_destruction_audit_and_guards.py::"lineage_destructionrecord_guard"`
- Tests: `backend/cultures/lineage/tests/test_destructions.py::test_each_kind_asks_exactly_its_rules`, `backend/cultures/lineage/tests/test_destructions.py::test_a_manager_other_than_the_recorder_confirms_and_the_vials_go_then`, `backend/cultures/lineage/tests/test_destructions.py::test_the_recorder_does_not_confirm_even_as_a_manager`, `backend/cultures/lineage/tests/test_destructions.py::test_only_a_manager_confirms`, `backend/cultures/lineage/tests/test_destructions.py::test_a_manager_demoted_since_the_request_began_is_refused`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_the_trigger_asks_a_second_person_exactly_when_python_does`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_the_recorder_never_confirms_also_past_the_service`, `backend/cultures/lineage/tests/test_destructions.py::test_a_firm_that_took_it_alive_outdates_a_record_whose_strain_became_a_rat`, `backend/cultures/lineage/tests/test_destructions.py::test_a_confirmation_takes_the_vials_out_of_their_places_by_the_manager`, `backend/cultures/lineage/tests/test_destruction_confirm_parity.py::test_the_table_confirms_a_record_exactly_when_the_service_does`

#### R-END-07 A VRAT destruction names a witness who was on the VRAT access list of the vials' workplace that day

- Kind: law in part
- Source: act 281/2002 Sb., § 14a(4) keeps the list of the people with access (R-ACCESS-01).
  That a VRAT destruction is witnessed, and that the witness comes from that list and is not the
  recorder, is our own control (ADR 0009, amendment 2026-11-03, the owner's decisions of
  2026-11-02 and 2026-11-03). The list is kept per workplace (§ 14a(5), addendum of 2026-12-07,
  #329), so the witness is on the list of each workplace the vials count in.
- Quote: „Držitel povolení je povinen vytvořit a aktualizovat seznam osob, které mají přístup k vysoce rizikovému biologickému agens nebo toxinu.“
- English: the permit holder makes and keeps up to date a list of the people who have access to a
  highly risky agent or toxin.
- Code: `backend/cultures/lineage/services/destructions.py::Required.witness`, `backend/cultures/lineage/services/destructions.py::Required.witness_with_access`, `backend/cultures/lineage/services/destructions.py::_check_witness_rules`, `backend/cultures/lineage/services/destructions.py::_end_of_czech_day`, `backend/cultures/lineage/models.py::"lineage_destructionrecord_witness_not_recorder"`, `backend/cultures/lineage/migrations/0014_destruction_audit_and_guards.py::"lineage_destructionrecord_guard"`, `backend/cultures/lineage/migrations/0030_destruction_witness_workplace_and_permit.py::"lineage_destructionvial_guard"`, `backend/cultures/lineage/migrations/0030_destruction_witness_workplace_and_permit.py::"lineage_vial_workplace"`, `backend/cultures/lineage/migrations/0031_destruction_confirmation_rules.py::"lineage_destructionrecord_guard"`, `backend/cultures/lineage/migrations/0032_witness_access_confirmed.py::"lineage_destructionrecord_guard"`, `backend/cultures/lineage/migrations/0032_witness_access_confirmed.py::"lineage_destructionvial_guard"`
- Tests: `backend/cultures/lineage/tests/test_destructions.py::test_each_kind_asks_exactly_its_rules`, `backend/cultures/lineage/tests/test_destructions.py::test_a_vrat_names_a_witness_other_than_the_recorder`, `backend/cultures/lineage/tests/test_destructions.py::test_a_vrat_witness_was_on_the_vrat_access_list_on_the_day`, `backend/cultures/lineage/tests/test_destructions.py::test_the_witness_access_is_read_at_the_end_of_the_day_of_the_destruction`, `backend/cultures/lineage/tests/test_destructions.py::test_a_record_of_a_past_day_asks_the_access_list_of_that_day_not_of_today`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_the_trigger_reads_the_witness_access_of_the_records_own_lab_and_day`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_the_trigger_reads_the_access_list_of_the_day_of_the_destruction_not_of_today`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_the_trigger_holds_each_kinds_rule_exactly_when_python_does`, `backend/cultures/lineage/tests/test_destructions.py::test_a_deactivated_member_witnesses_nothing`, `backend/cultures/lineage/tests/test_destructions.py::test_the_day_of_the_destruction_ends_at_midnight_in_prague`, `backend/cultures/lineage/tests/test_destruction_guard_parity.py::test_the_tables_take_a_witness_exactly_when_the_service_does`, `backend/cultures/lineage/tests/test_destruction_guard_migration.py::test_older_records_stay_listed_and_the_same_writes_are_refused`, `backend/cultures/lineage/tests/test_destruction_confirm_parity.py::test_the_table_reads_the_workplace_of_each_vial_at_the_confirmation`, `backend/cultures/lineage/tests/test_destruction_guard_parity.py::test_the_tables_count_an_own_entry_and_an_own_training_as_the_service_does`, `backend/cultures/lineage/tests/test_destruction_confirm_parity.py::test_the_table_counts_an_own_entry_of_the_new_workplace_as_the_service_does`, `backend/cultures/lineage/tests/test_destructions.py::test_a_vrat_witness_is_on_the_list_of_the_workplace_the_vials_are_in`
- Limits: the record holds the day of the destruction, not its time, so the list is read at the
  end of that Czech day, never as the list stands when the record is entered (a destruction of a
  past day is recorded after the fact). The witness select offers the lab's members who handle vials, because
  reading the access list needs `labs.manage_members`; the server refuses a witness without
  access. The workplace of a vial is the one it counts in when the record is made and again
  when it is confirmed; the database asks it as each vial joins the record (lineage 0030) and at
  the confirmation (lineage 0031). A record written past the
  services before lineage 0030 is not read again: a query in ADR 0010 lists it.

#### R-END-08 A VRAT or RAT goes to an outside firm only inactivated in the lab

- Kind: law in part
- Source: act 281/2002 Sb., § 13 h) for a VRAT (a permit holder only). For a RAT, SÚJB's page
  "Přesun a předání VRAT nebo RAT v rámci ČR" (guidance of the authority): „RAT si mohou
  navzájem poskytovat pouze osoby, které SÚJB ohlásily nakládání s RAT podle § 17a“ (RAT may be
  supplied only between persons who notified SÚJB of their handling of RAT). A waste firm holds
  no permit and made no notice, so the material is inactivated first (the owner's decisions of
  2026-11-02 and 2026-11-03). Whether SÚJB accepts inactivated material as ordinary infectious
  waste is Q-SUJB-3.
- Quote: „…poskytovat vysoce rizikové biologické agens nebo toxin pouze držiteli povolení podle § 6 odst. 1, pokud Úřad ve výjimečném odůvodněném případě na omezenou dobu rozhodnutím nestanoví jinak a pokud současně nebude ohrožen účel tohoto zákona,“
- English: The permit holder must supply a highly risky agent or toxin only to a holder of a
  permit under § 6(1), unless the Office decides otherwise for a limited time in an exceptional,
  justified case and the purpose of this act is not endangered.
- Code: `backend/cultures/lineage/services/destructions.py::Required.inactivated_before_handover`, `backend/cultures/lineage/services/destructions.py::_check_handover_rules`, `backend/cultures/lineage/models.py::DestructionRecord.inactivated_in_lab`, `backend/cultures/lineage/migrations/0014_destruction_audit_and_guards.py::"lineage_destructionrecord_guard"`
- Tests: `backend/cultures/lineage/tests/test_destructions.py::test_each_kind_asks_exactly_its_rules`, `backend/cultures/lineage/tests/test_destructions.py::test_a_vrat_goes_to_a_firm_only_inactivated`, `backend/cultures/lineage/tests/test_destructions.py::test_a_rat_goes_to_a_firm_only_inactivated`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_the_trigger_holds_each_kinds_rule_exactly_when_python_does`, `backend/cultures/lineage/tests/test_destructions.py::test_a_firm_that_took_it_alive_outdates_a_record_whose_strain_became_a_rat`
- Limits: an SÚJB exception under § 13 h) for live material is not recorded: every VRAT or RAT
  handed to a firm is inactivated first.

#### R-END-09 A quarantine pest is destroyed by the method its ÚKZÚZ authorisation declares

- Kind: law
- Source: Implementing Regulation (EU) 2019/829, Annex I (i); ÚKZÚZ's application forms ask for
  the method ("Navrhovaná metoda případné likvidace nebo ošetření karanténního materiálu po
  ukončení povolených činností"). Which permit a record of a past day uses (the one in force
  that day, else the last one started before it) follows Art. 5(d), under which the material is
  destroyed when the activity ends.
- Quote: "the method of destruction or treatment of the specified material on completion of the specified activity where applicable."
- Code: `backend/cultures/lineage/services/destructions.py::Required.authorised_method`, `backend/cultures/lineage/services/destructions.py::_permits_of_the_day`, `backend/cultures/lineage/services/destructions.py::_declaring_authorisation`, `backend/cultures/lineage/migrations/0030_destruction_witness_workplace_and_permit.py::"lineage_permit_of_the_day"`, `backend/cultures/lineage/migrations/0031_destruction_confirmation_rules.py::"lineage_declaring_permit"`, `backend/cultures/biosafety/models.py::DestructionMethod`, `backend/cultures/biosafety/models.py::"biosafety_labauthorisation_destruction_method_of_kind"`, `backend/cultures/biosafety/services.py::authorisation_create`, `backend/cultures/lineage/migrations/0014_destruction_audit_and_guards.py::"lineage_destructionrecord_guard"`
- Tests: `backend/cultures/lineage/tests/test_destructions.py::test_each_kind_asks_exactly_its_rules`, `backend/cultures/lineage/tests/test_destructions.py::test_a_quarantine_pest_is_destroyed_by_the_method_its_permit_declares`, `backend/cultures/lineage/tests/test_destructions.py::test_a_permit_without_a_declared_method_refuses_and_a_lab_without_one_too`, `backend/cultures/biosafety/tests/test_services.py::test_a_quarantine_permit_declares_its_destruction_method_and_only_it`, `backend/cultures/biosafety/tests/test_models.py::test_only_a_quarantine_permit_declares_a_destruction_method`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_the_trigger_holds_each_kinds_rule_exactly_when_python_does`, `backend/cultures/lineage/tests/test_destructions.py::test_after_its_permit_a_quarantine_pest_takes_the_method_of_the_last_one_that_started`, `backend/cultures/lineage/tests/test_destructions.py::test_of_two_permits_that_started_the_same_day_the_later_entered_declares_the_method`, `backend/cultures/lineage/tests/test_destructions.py::test_only_the_labs_own_quarantine_permit_declares_the_method`, `backend/cultures/lineage/tests/test_destruction_guard_parity.py::test_the_table_takes_a_permit_exactly_when_the_service_does`, `backend/cultures/lineage/tests/test_destruction_guard_migration.py::test_older_records_stay_listed_and_the_same_writes_are_refused`, `backend/cultures/lineage/tests/test_destruction_confirm_parity.py::test_the_table_asks_the_permit_the_service_declares_at_the_confirmation`
- Limits: the declared method is one of four codes, not the words of the decision. Whether
  another method needs a changed decision first is Q-UKZUZ-4; the record refuses it either way.
  A permit recorded before #160 without a method refuses every destruction until staff record
  it again with its method. The database takes only the permit of the day since lineage 0030;
  a record written past the services before it is not read again: a query in ADR 0010 lists
  it.

#### R-END-10 Every regulated strain's destruction says how the inactivation was verified

- Kind: law in part
- Source: decree 209/2004 Sb., § 8(8) h) asks it for a GMO. For the other kinds it is our own
  control (the owner's decision Q4 of 2026-11-02), backed by WHO's Laboratory biosafety manual
  (4th ed., 2020), monograph "Decontamination and waste management", which asks a validated
  method with indicators.
- Quote: „popis a datum likvidace použitých geneticky modifikovaných organismů , jakož i ověření účinnosti likvidace, včetně jména (názvu nebo obchodní firmy) osoby, která pro osobu oprávněnou k nakládání s geneticky modifikovaným organismem likvidaci prováděla nebo ověřovala její účinnost, neprováděla-li tyto činnosti oprávněná osoba sama,“
- English: the description and date of the destruction of the genetically modified organisms
  used, as well as the verification of its effect, including the name (or business name) of the
  person who carried out the destruction or verified its effect for the authorised person, where
  the authorised person did not do it itself.
- Code: `backend/cultures/lineage/services/destructions.py::Required.verification`, `backend/cultures/lineage/services/destructions.py::_check_verification`, `backend/cultures/lineage/models.py::DestructionRecord.verification`, `backend/cultures/lineage/migrations/0014_destruction_audit_and_guards.py::"lineage_destructionrecord_guard"`
- Tests: `backend/cultures/lineage/tests/test_destructions.py::test_each_kind_asks_exactly_its_rules`, `backend/cultures/lineage/tests/test_destruction_guards.py::test_the_trigger_holds_each_kinds_rule_exactly_when_python_does`
- Limits: the verification is free text, not an indicator type with its result. The outside firm
  is a name and the number of its handover document, and the person who carried out the
  destruction inside the lab is the recorder, not a separate field.

#### R-END-11 A vial of a strain whose material was destroyed is never held for use again, and a found one goes to destruction

- Kind: own control
- Source: ADR 0008, amendment of 2026-10-31 (#150), and his decision on #20: a strain may leave
  the collection with its material destroyed, and a vial that was lost at that moment turns up
  later. No law read asks for this edge: the duty is to destroy the material (study s12), and
  the control is that the record cannot quietly put such a vial back into use.
- Code: `backend/cultures/lineage/models.py::EDGES_MATERIAL_DESTROYED`, `backend/cultures/lineage/models.py::material_destroyed`, `backend/cultures/lineage/models.py::vial_edges`, `backend/cultures/lineage/migrations/0009_vial_guard_material_destroyed.py::"lineage_vial_guard"`
- Tests: `backend/cultures/lineage/tests/test_found_vials.py::test_a_found_vial_of_a_strain_whose_material_was_destroyed_goes_to_destruction`, `backend/cultures/lineage/tests/test_found_vials.py::test_such_a_vial_is_never_available_again`, `backend/cultures/lineage/tests/test_found_vials.py::test_a_found_vial_of_a_strain_whose_material_was_kept_is_available_as_before`, `backend/cultures/lineage/tests/test_found_vials.py::test_the_api_names_the_refusal_on_the_status`, `backend/cultures/lineage/tests/test_vial_states.py::test_a_strain_whose_material_was_destroyed_sends_its_vials_only_to_destruction`
- Limits: the edge to destroyed is still taken only by a destruction record (R-END-03), so a
  found vial waits in to_destroy until that record exists.

### The audit trail's integrity

#### R-AUDIT-01 Every audit row carries the hash of its content and of the row before it, written by the database

- Kind: own control
- Source: ADR 0009, Decision, Tamper evidence: "Every audit row (service events and row changes)
  joins a hash chain: each row's hash covers its content and the previous hash, so a row edited,
  removed or inserted inside the database breaks the chain from that point." No legal text read
  asks it of the collection.
- Code: `backend/cultures/audit/chain.py::CHAINS`, `backend/cultures/audit/chain.py::hash_sql`, `backend/cultures/audit/migrations/0034_hash_chain.py::APPEND`, `backend/cultures/audit/migrations/0034_hash_chain.py::BACKFILL`, `backend/cultures/audit/context.py::audited_atomic`
- Tests: `backend/cultures/audit/tests/test_chain.py::test_a_service_write_is_chained_on_both_tables`, `backend/cultures/audit/tests/test_chain.py::test_every_row_of_one_insert_statement_gets_its_own_place`, `backend/cultures/audit/tests/test_chain.py::test_an_admin_write_is_chained`, `backend/cultures/audit/tests/test_chain.py::test_a_data_migration_write_is_chained`, `backend/cultures/audit/tests/test_chain.py::test_raw_sql_as_the_runtime_role_is_chained`, `backend/cultures/audit/tests/test_chain.py::test_the_chain_adds_no_query_per_audit_row`, `backend/cultures/audit/tests/test_chain.py::test_the_hash_does_not_depend_on_the_sessions_time_settings`, `backend/cultures/audit/tests/test_chain.py::test_the_canonical_content_of_a_row_is_the_documented_text`, `backend/cultures/audit/tests/test_migration_hash_chain.py::test_the_chain_migration_covers_the_rows_already_there_and_goes_back`
- Limits: one chain per table, not one over both, because nothing records how the two tables'
  rows interleaved inside a transaction. The chain covers the rows that were already in the
  database when migration 0034 ran, hashed from their content at that moment, so it says nothing
  about what happened to those rows earlier; that is why ADR 0009 asks for the chain before the
  first production data. The chain alone is evidence only against someone who cannot recompute
  it; the anchors are R-AUDIT-04. What is pinned of the payload's form: version 1's exact text
  for both chains, with its UTC timestamps, sorted jsonb keys, `null` for a NULL and its
  escaping, and that the digest is sha256 of exactly those UTF-8 bytes, checked against Python's
  hashlib so a verifier outside PostgreSQL can reproduce it. What is not: which columns a future
  version covers and in what order, which is a decision per version, and that the trigger and
  `cultures.audit.chain` say the same thing for a version other than 1 (only version 1 exists).

#### R-AUDIT-02 No writer chooses an audit row's place in the chain, its hash, its transaction id or its time

- Kind: own control
- Source: ADR 0009, Decision, Tamper evidence (the chain must cover every audit row) with
  ADR 0005 (the runtime role owns nothing and may only insert events). A trigger is the only
  place a write past the services cannot skip.
- Code: `backend/cultures/audit/migrations/0034_hash_chain.py::APPEND`, `backend/cultures/audit/chain.py::LOCK`, `backend/cultures/audit/migrations/0061_chain_order_follows_the_lock.py::FORWARD`, `backend/cultures/audit/migrations/0062_chain_refuses_snapshot_isolation.py::CHECK`, `backend/cultures/audit/migrations/0063_audit_values_set_by_the_database.py::VALUES`
- Tests: `backend/cultures/audit/tests/test_chain.py::test_the_runtime_role_cannot_choose_the_chain_columns`, `backend/cultures/audit/tests/test_chain.py::test_two_transactions_appending_at_once_make_one_chain`, `backend/cultures/audit/tests/test_chain.py::test_a_multi_row_insert_outside_the_services_is_still_one_chain`, `backend/cultures/audit/tests/test_chain.py::test_every_column_of_a_chained_table_is_in_the_chain`, `backend/cultures/audit/tests/test_chain.py::test_a_write_outside_audited_atomic_joins_the_chain_after_the_lock`, `backend/cultures/audit/tests/test_chain.py::test_an_id_passed_in_does_not_choose_the_rows_place`, `backend/cultures/audit/tests/test_migration_chain_order.py::test_chains_written_before_the_order_migration_walk_clean_both_ways`, `backend/cultures/audit/tests/test_chain.py::test_a_write_in_a_snapshot_isolation_level_is_refused_before_the_lock`, `backend/cultures/audit/tests/test_chain.py::test_a_write_in_read_committed_joins_the_chain`, `backend/cultures/audit/tests/test_migration_chain_isolation.py::test_the_isolation_check_comes_before_the_lock_and_goes_back_exactly`, `backend/cultures/audit/tests/test_chain.py::test_the_database_sets_the_transaction_id_and_the_time_of_an_event`, `backend/cultures/audit/tests/test_chain.py::test_the_database_sets_the_transaction_id_and_the_times_of_a_row_change`, `backend/cultures/audit/tests/test_migration_audit_values.py::test_the_values_are_set_after_the_lock_and_go_back_exactly`
- Limits: every audited write serialises on one advisory lock, held until commit. Appending
  2001 events in one statement takes 0.43 to 0.54 s on PostgreSQL 18.6, but the lock's effect on
  concurrent writers has not been measured under load. A write that reaches a regulated table
  without passing audited_atomic() (psql, a script) takes the lock only in the trigger, after
  any lock of its own, so it can deadlock with an application write; PostgreSQL ends one of the
  two and nothing is written half way. The chain's order is the id, and the triggers draw it
  after the lock (#436), so such a write joins the chain in id order. Rows written before
  audit 0061 are not rewritten: a break the old order left on a database stays reported. A
  writer in REPEATABLE READ or SERIALIZABLE would read the head from a snapshot older than the
  lock and fork the chain, so both triggers refuse a write outside READ COMMITTED before they
  take the lock (#443, SQLSTATE 25000). READ UNCOMMITTED is refused too. The application writes
  in READ COMMITTED. The triggers set the transaction id and the time of every row after the id
  (#461, audit 0063), from the expressions of the column defaults, so audit_reconcile and the
  timelines read the values of the transaction that wrote the row. Rows written before 0063 are
  not rewritten.

#### R-AUDIT-03 A changed, removed, reordered or re-hashed audit row breaks the chain, and the break is reported with the row's id

- Kind: own control
- Source: ADR 0009, Consequences: "An edit of the history is detectable from outside the
  database", and Decision, Tamper evidence: "A command verifies the chain."
- Code: `backend/cultures/audit/chain.py::walk`, `backend/cultures/audit/chain.py::Break`
- Tests: `backend/cultures/audit/tests/test_chain.py::test_a_changed_column_is_found`, `backend/cultures/audit/tests/test_chain.py::test_a_removed_row_is_found`, `backend/cultures/audit/tests/test_chain.py::test_a_forged_hash_is_found`, `backend/cultures/audit/tests/test_chain.py::test_a_changed_row_whose_hash_was_recomputed_breaks_the_next_row`, `backend/cultures/audit/tests/test_chain.py::test_a_reordered_pair_is_found`, `backend/cultures/audit/tests/test_chain.py::test_a_row_with_no_hash_is_found`, `backend/cultures/audit/tests/test_chain.py::test_a_chain_version_this_build_does_not_know_is_found`, `backend/cultures/audit/tests/test_chain.py::test_the_hash_does_not_depend_on_the_sessions_time_settings`
- Limits: the walk reports the first break of each chain, not every one, and it reads the rows
  through the same database it checks. Somebody who can replace rows and recompute the whole
  chain from the change onwards leaves it intact; only a stamped head catches that (R-AUDIT-04).
  A session that sets a non-ISO DateStyle cannot be used at all: psycopg refuses to parse any
  timestamptz under one, so the walk, which reads back no timestamp, still works, but nothing
  else of the app does.

#### R-AUDIT-04 Each chain's head is stamped once a day by a qualified timestamp authority, and a day without one leaves a gap in the anchors only

- Kind: own control
- Source: ADR 0009, Decision, Tamper evidence: "Once a day the head of the chain gets a qualified
  electronic timestamp from a qualified trust service provider (eIDAS, Regulation (EU) No
  910/2014, Article 41), which carries a legal presumption of its date and of the integrity of the
  data it covers", and Consequences: "A missed day leaves a gap in the anchors, not in the chain."
  No legal text read asks it of the collection.
- Code: `backend/cultures/audit/anchors.py::anchor`, `backend/cultures/audit/models.py::ChainAnchor`, `backend/cultures/audit/timestamping.py::authority`, `backend/cultures/audit/management/commands/audit_chain_anchor.py::Command`, `backend/cultures/audit/timestamping.py::Rfc3161Authority`, `backend/cultures/audit/timestamping.py::token_problem`, `backend/cultures/audit/chain.py::_token_finding`, `backend/cultures/audit/anchors.py::_covered`, `backend/cultures/audit/timestamping.py::vouches`
- Tests: `backend/cultures/audit/tests/test_anchors.py::test_the_job_stamps_each_chains_head`, `backend/cultures/audit/tests/test_anchors.py::test_the_job_twice_writes_no_second_anchor`, `backend/cultures/audit/tests/test_anchors.py::test_a_failing_authority_leaves_the_head_unanchored_and_alerts`, `backend/cultures/audit/tests/test_anchors.py::test_the_default_authority_stamps_nothing`, `backend/cultures/audit/tests/test_anchors.py::test_a_missed_run_leaves_a_gap_in_the_anchors_only`, `backend/cultures/audit/tests/test_anchors.py::test_the_anchors_verify_in_a_session_with_other_time_settings`, `backend/cultures/audit/tests/test_anchors.py::test_an_anchor_holds_no_personal_value`, `backend/cultures/audit/tests/test_anchors.py::test_help_builds`, `backend/cultures/audit/tests/test_rfc3161.py::test_the_daily_job_stores_tokens_that_the_verifier_checks`, `backend/cultures/audit/tests/test_rfc3161.py::test_the_verifier_fails_an_anchor_whose_token_the_bundle_no_longer_trusts`, `backend/cultures/audit/tests/test_anchors.py::test_only_an_anchor_the_configured_authority_vouches_for_covers_the_head`, `backend/cultures/audit/tests/test_anchors.py::test_without_an_authority_no_anchor_covers_the_head`, `backend/cultures/audit/tests/test_rfc3161.py::test_an_anchor_whose_token_does_not_verify_leaves_the_head_to_the_job`
- Limits: the RFC 3161 client is built (#283) and tested against a TSA of the test's own
  (`openssl ts`), but no qualified provider is contracted, so until one is configured production
  leaves every day unanchored and the job alerts. A token is kept only when it verifies: status
  granted, our nonce and hash, the signature and chain against `AUDIT_TIMESTAMP_CA_FILE`, the
  critical extended key usage timeStamping (rfc3161-client checks the last; openssl refuses to
  sign without it, so no test token lacks it). Revocation of the TSA certificate is not checked.
  Whether a provider's token is qualified is the provider's status on the EU trust list, not
  something the token proves. The anchors live in the same database as the rows they vouch for,
  and exporting them is not built. The job counts a head as covered only by an anchor whose
  token the configured authority vouches for (#461): one that verifies against
  `AUDIT_TIMESTAMP_CA_FILE`, or the fake authority's own token while it is configured. Any other
  anchor of the head stays in the table and the job stamps the head again. The runtime role may
  call `audit_chain_anchor_record`, and the job runs as that role: a role of its own for the job
  is not built.

#### R-AUDIT-05 A command verifies the chains and the anchors from outside the application and exits non-zero on the first break

- Kind: own control
- Source: ADR 0009, Decision, Tamper evidence: "A command verifies the chain", and Consequences:
  "An edit of the history is detectable from outside the database."
- Code: `backend/cultures/audit/management/commands/audit_chain_verify.py::Command`, `backend/cultures/audit/chain.py::verify`, `backend/cultures/audit/migrations/0035_chain_anchor.py::FORWARD`, `backend/cultures/audit/roles.py::APP_ROLE_FUNCTIONS`
- Tests: `backend/cultures/audit/tests/test_chain_commands.py::test_intact_chains_are_reported_and_the_command_exits_zero`, `backend/cultures/audit/tests/test_chain_commands.py::test_a_break_exits_one_and_names_the_row`, `backend/cultures/audit/tests/test_chain_commands.py::test_a_removed_row_exits_one_and_names_the_next_row`, `backend/cultures/audit/tests/test_chain_commands.py::test_a_break_inside_stamped_history_exits_one`, `backend/cultures/audit/tests/test_chain_commands.py::test_an_anchor_catches_a_rewrite_the_chain_itself_cannot`, `backend/cultures/audit/tests/test_chain_commands.py::test_the_command_says_what_it_did_not_check_about_a_token`, `backend/cultures/audit/tests/test_chain_commands.py::test_the_command_runs_as_the_runtime_role`, `backend/cultures/audit/tests/test_anchors.py::test_an_anchor_over_a_head_that_never_held_that_hash_is_refused`, `backend/cultures/audit/tests/test_anchors.py::test_an_anchor_over_a_row_that_does_not_exist_is_refused`, `backend/cultures/audit/tests/test_anchors.py::test_the_runtime_role_cannot_write_the_anchor_table`, `backend/cultures/audit/tests/test_anchors.py::test_the_runtime_role_may_record_an_anchor_through_the_function`, `backend/cultures/audit/tests/test_anchors.py::test_an_anchor_is_never_changed_or_deleted`, `backend/cultures/audit/tests/test_chain_commands.py::test_an_empty_database_has_nothing_to_report`
- Limits: the command reads the rows through the same database it checks, and it cannot check a
  token's own signature: no RFC 3161 verifier is installed, so it prints that the token was not
  verified here. It reports the first break of each chain, not every one. Someone who can replace
  rows and recompute the whole chain from the change onwards is caught only by an anchor over a
  head that is older than the change.

#### R-AUDIT-06 Sign-in and sign-out are events of the person, with nothing secret in them

- Kind: own control
- Source: ADR 0005 (every change of state is a service event with its actor, channel and request
  id) and ADR 0009, addendum of 2026-12-26 (#461). No legal text read asks it of the collection.
- Code: `backend/cultures/users/signin.py::finish`, `backend/cultures/users/signin.py::sign_out`, `backend/cultures/users/signin.py::end_session`, `backend/cultures/users/signin.py::begin`, `backend/cultures/users/middleware.py::SecondFactorMiddleware`, `backend/cultures/users/api/views.py::logout_view`, `backend/cultures/users/admin_site.py::AdminSite.logout`, `backend/cultures/audit/registry.py::USER_SIGNED_IN`, `backend/cultures/audit/registry.py::USER_SIGNED_OUT`, `backend/cultures/audit/registry.py::USER_SESSION_ENDED`
- Tests: `backend/cultures/users/tests/test_signin_events.py::test_each_sign_in_path_records_the_sign_in`, `backend/cultures/users/tests/test_signin_events.py::test_a_wrong_password_or_code_records_no_event`, `backend/cultures/users/tests/test_signin_events.py::test_signing_out_records_it`, `backend/cultures/users/tests/test_signin_events.py::test_signing_out_of_the_admin_records_it`, `backend/cultures/users/tests/test_signin_events.py::test_a_session_ended_for_want_of_a_second_factor_is_recorded`, `backend/cultures/users/tests/test_signin_events.py::test_a_new_password_step_records_the_end_of_the_session_before_it`
- Limits: an event is written when the app signs a person in or out or ends a session itself
  (no second factor, a new password step in the same browser). A failed attempt is not an event:
  it is the `login_failed` log line of the login limits (ADR 0007). A session that expires, or
  that a factor reset, a deactivation or an erasure ends, writes no event of its own. The act
  that ended it has one. The events hold no session key, so they do not say which of a person's
  sessions ended.

### Retention and erasure

#### R-RET-01 A record past the period the law keeps it is anonymised, never deleted

- Kind: law
- Source: decree 474/2002 Sb., § 6a; act 78/2004 Sb., § 19 b); Regulation (EU) 2016/679 (GDPR),
  Art. 5(1)(e). Mirek's decision of 2026-12-08 (#356): after the period nothing is deleted; an
  administrator may anonymise the record with a reason and an event; the record and its trail stay.
- Quote: „Uzavřenou evidenční knihu je držitel povolení nebo osoba nakládající s rizikovými biologickými agens nebo toxiny povinna uchovávat po dobu 10 let od data jejího uzavření.“ and „vést dokumentaci o nakládání s geneticky modifikovanými organismy pro každé pracoviště ... a uchovávat ji po dobu nejméně 5 let od ukončení nakládání v případě uzavřeného nakládání“ and "kept in a form which permits identification of data subjects for no longer than is necessary for the purposes for which the personal data are processed"
- English: a closed register book is kept ten years from its close; the GMO documentation at
  least five years from the end of contained use; personal data no longer than needed.
- Code: `backend/cultures/lineage/services/retention.py::record_anonymise`, `backend/cultures/lineage/services/retention.py::retention_overview`, `backend/cultures/lineage/services/retention.py::years_after`
- Tests: `backend/cultures/lineage/tests/test_retention.py::test_a_book_past_ten_years_is_anonymised_with_its_keepers_and_lines`, `backend/cultures/lineage/tests/test_retention.py::test_a_book_the_law_still_keeps_is_not_anonymised`, `backend/cultures/lineage/tests/test_retention_diary.py::test_a_diary_past_five_years_is_anonymised_with_its_entries`, `backend/cultures/lineage/tests/test_destruction_retention.py::test_a_record_ten_years_after_its_completion_is_anonymised`, `backend/cultures/labs/tests/test_vrat_access_retention.py::test_an_entry_ten_years_after_its_end_is_anonymised_and_an_open_one_never`
- How: per record class the app computes the last day the law keeps the record: the register
  book's keep-until (ten years from its close), the GMO diary's (five years), a destruction
  record ten years from its completion or entry in error and a VRAT access entry ten years from
  its end (both decided 2026-12-08: the register's ten years, as both belong with the register).
  `manage.py retention list` shows each class and the records past their period;
  `manage.py retention anonymise <class> <id> --by <staff> --reason` replaces the names and
  addresses of one such record, and of the rows that go with it (a book's keepers and lines, a
  diary's entries), with "(anonymised)", in one transaction with one `record_anonymised` event.
  Refused while the law keeps the record. The holder's name and every other value stay.
- Limits: quarantine records (three years, D-14) are not built, so they have no class yet. The
  audit trail is never anonymised by this path: its row changes store a marker for personal
  columns already (ADR 0005), and the events name people by a pseudonym.

#### R-RET-02 The guards of retained records let through exactly that anonymisation

- Kind: own control
- Source: ADR 0005 (records are not rewritten); R-RET-01.
- Code: `backend/cultures/lineage/migrations/0026_anonymisation_path.py::HELPER`, `backend/cultures/lineage/migrations/0026_anonymisation_path.py::add_hook`
- Tests: `backend/cultures/lineage/tests/test_retention.py::test_the_guards_let_through_only_the_marker_on_a_record_past_its_period`
- How: `lineage_anonymisation_only` (lineage 0026) answers, for an UPDATE of one of the seven
  tables, whether it changes nothing but the name and address columns, each changed one to the
  marker, and the record's period is over by the Czech day; each guard asks it first. Another
  name, the marker with any other change, or the marker before the period ends meet the guard
  as before.
- Limits: the hook sits in each guard's current definition; a later migration that rewrites a
  guard from its source must keep it, and the tests above fail without it.

#### R-RET-03 Every erasure outlives a restore of an older backup

- Kind: law
- Source: GDPR Art. 17(1); Mirek's decision of 2026-12-08 (#356): a list outside the database
  backup, replayed by the restore.
- Quote: "The data subject shall have the right to obtain from the controller the erasure of personal data concerning him or her without undue delay"
- English: an erased person stays erased, also after a restore.
- Code: `backend/cultures/users/erasures.py::note_erasure`, `backend/cultures/users/management/commands/erasures_replay.py::Command`, `backend/cultures/users/management/commands/erasures_check.py::Command`
- Tests: `backend/cultures/users/tests/test_erasures.py::test_an_erasure_is_listed_once_it_commits_and_a_restore_replays_it`, `backend/cultures/users/tests/test_erasures.py::test_a_rolled_back_erasure_leaves_no_line`, `backend/cultures/users/tests/test_erasures.py::test_the_check_names_an_erasure_the_list_lacks_and_adds_it_on_request`, `backend/cultures/users/tests/test_erasures.py::test_a_replay_erases_a_contact_again_skips_a_missing_row_and_names_a_failure`
- How: each user or contact erasure appends its kind, public id and Czech day (no name) to
  `ERASURE_LIST` once it commits; the list lives on the host beside the backups and in the
  repository under its own tag, never in a set. `deploy/backup.sh restore` replays it after the
  restore verified (`erasures_replay`, idempotent); every scheduled backup runs `erasures_check`,
  which fails when an erasure event has no line. The restore drill erases a person after a
  backup and finds them erased after the restore.
- Limits: a line lost between the commit and the write is found by the next backup's check,
  not at once.

## Legal duties the app does not enforce yet

Each duty is the law's. Until its issue is built it is the lab's to keep outside the app.

### D-06 A yearly declaration to SÚJB by 31 January

- Source: act 281/2002 Sb., § 16(4), (5), § 17(2), (3)
- Quote: „Držitel povolení je povinen předložit Úřadu deklaraci za uplynulý kalendářní rok nejpozději do 31. ledna následujícího roku.“
- English: the permit holder submits to the Office a declaration for the past calendar year by
  31 January of the following year (§ 17(2) the same for RAT).
- Today: no export. The register's sheets hold every movement and the stock after it (R-REG-01),
  and export as CSV per sheet and period; the declaration's form itself, with the largest
  quantity held at any moment, is still to be written.
- Issue: #160 (part 2, the export), #171

### D-12 GMO documentation per workplace and a yearly overview by 15 February

- Source: act 78/2004 Sb., § 19 b), c); decree 209/2004 Sb., § 8(3) (the operating diary)
- Quote: „zaslat ministerstvu vždy k 15. únoru kalendářního roku přehled geneticky modifikovaných organismů, údaje o jejich množství, o způsobu nakládání s nimi a vyjádření k přezkoumání hodnocení rizika za uplynulý kalendářní rok,“
- English: send the ministry by 15 February each year an overview of the GMOs, their quantities,
  how they were handled, and a statement on the review of the risk assessment, for the past year.
- Today: no export. A GMO's destruction records the day, the description and the verification of
  the inactivation that § 8(8) h) asks for (R-END-05, R-END-10).
- Issue: #160 (part 2, the yearly export only). The operating diary is kept since #183
  (R-GMO-08 to R-GMO-13).

### D-14 A confinement facility keeps records of quarantine material in and out for three years, and notifies the end of its activity a month before

- Source: Regulation (EU) 2016/2031, Art. 62(3) c); ÚKZÚZ guide for confinement facilities (2022)
- Quote: "the pests, plants, plant products and other objects entering and leaving the station or facility;" with "Those records shall be kept for three years." The ÚKZÚZ guide: „vést evidenční knihu práce s karanténním materiálem“ and „oznámit ukončení činnosti alespoň 1 měsíc před plánovaným termínem ukončení“
- English (ÚKZÚZ): keep a register book of the work with quarantine material, and notify the end
  of the activity at least one month before the planned end.
- Today: the notice of the end of the activity is asked and recorded (R-QEND-01 to R-QEND-03,
  #162). A destruction of quarantine material is recorded with its authorised method (R-END-09);
  the export of the three years of records is not. Whether destroyed material "leaves" the
  facility is Q-UKZUZ-3.
- Issue: #162 (the end notice), #160 (part 2, the export for quarantine pests)

## Rules that break a source

None at present.

## Own controls decided and not built

Not legal duties, listed so that a reader sees what the ADRs promise and the code does not hold
yet.

- Every classification from an official list, with its source and version: #169.
- The audit hash chain with a daily qualified timestamp (ADR 0009, Tamper evidence): #175.
- A second factor on every account (ADR 0009, Second factor): #176.

## Trusted, not checked here

The rules above hold if these parts do what they are documented to do. This project does not
test them, it pins them: the versions are the ones locked in `backend/uv.lock` and
`frontend/package-lock.json` and the image digests in `compose.yaml`, `deploy/compose.yaml` and
the Dockerfiles. No version is written here, so none goes stale.

- PostgreSQL runs the triggers, constraints and grants as written. Many rules hold in the
  database only, or in the database and in Python, see `docs/rules-written-twice.md`.
- Django, Django REST framework and psycopg apply transactions, locks and permissions as
  documented.
- The roles of ADR 0005: the app connects as `cultures_app`, which owns nothing. The migration
  role is as privileged as the owner, and a privileged role can switch triggers off
  (`DISABLE TRIGGER`, `session_replication_role = replica`) or drop them. Who holds those
  roles is a matter of the hosting, not of the app (ADR 0009, hosting requirements).
- The official lists and legal texts: `backend/tools/fetch_regulatory_lists.py` copies them from
  e-Sbírka, the EU publication office and the ministry, by hand. The manifest proves a file is
  the one the fetch wrote, not that the source says it (#187). Their consolidated versions are
  named at the top of this document.
- The browser shows what the server sends. The server decides every rule here, so a changed
  screen can hide an action, never allow one.
- The TLS proxy, its certificate and the host's disk encryption (`deploy/`, `docs/runbook.md`).

## Assumptions nothing checks at run time

- The server clock is right. Deadlines, permit days and the ship day read it in Europe/Prague
  (`biosafety/policy.py::permit_today`), and no check compares it with a time source.
- Nobody writes to the database past the app with a privileged role. The row triggers record
  such a write, but nothing stops it, and without a stamped head a writer who recomputes the
  audit chain is not caught (R-AUDIT rules above).
- A restore follows `docs/runbook.md`, including the replay of erasures (R-RET-03).
- The lab acts on what the app records: the app does not send a notice to an authority, it
  records the one the lab made.
- The official lists in the database are the current ones. Nothing compares their date with
  the source or alerts when a list is old.
- The app runs on one host with the administrators the hosting names (ADR 0009, hosting
  requirements).

## Not claimed

- Availability, response times or a recovery time. `docs/performance.md` measures one seed, it
  promises nothing.
- Any browser or device. No supported browser is named.
- A qualified timestamp of the audit chain in production: the client exists, no qualified
  provider is contracted, so every day stays unanchored until one is (R-AUDIT rules above).
- Protection against an administrator of the host or of the database.
- Rules for anything not listed in this document, and for data entered before the rule that
  covers it was built.

## Open questions to the authorities

Written on 2026-11-02 for SÚJB and ÚKZÚZ, no answer recorded yet. Nothing in the app takes an
answer for granted: each question names what waits for it. When an answer comes, write it here with the day and the
reference, and change what it decides.

### SÚJB

- Q-SUJB-1 How is a destruction in the lab written in the register book (decree 474/2002 Sb.,
  Annex 3): the quantity under "Výdej", the supplier or recipient column empty or the own
  workplace, "zničení" with the method in the note, the protocol number in the document column,
  and a reference to the protocols on the first page? Waits: the destruction protocol (part 2 of
  #160); the record it is written from exists (R-END-05).
- Q-SUJB-2 Which unit does a collection of cryovials use in the declaration, whose form has a
  fixed list of units without a vial, and is a destruction in the year "použití (spotřeba)"?
  Waits: the declaration export (part 2 of #160) and the unit "vials" on every register entry
  (R-SHIP-07).
- Q-SUJB-3 May material from work with VRAT or RAT, inactivated in the lab by a validated
  autoclave run, go to an authorised firm as ordinary infectious waste, and what proof of the
  inactivation is wanted? Waits: nothing in the app. A record already names the firm, its
  handover document and the in-lab inactivation it asks for (R-END-08); the answer decides
  whether that is enough for SÚJB.
- Q-SUJB-4 May the register be kept electronically, or does the bound book with numbered sheets
  stay the register and the app only its source? Waits: whether the app's register is the
  register or a copy (#171, ADR 0009 open question). Until then every register page says the
  bound book is the legal register (R-SHIP-07).
- Q-SUJB-5 Does SÚJB expect the register to check, at each receipt and handling, that the agent
  and its quantity are within the permit (§ 11(3) d)), or is that the lab's to watch? Waits:
  nothing in the app since #170: the app checks both (R-PERMIT-08, R-PERMIT-09); the answer
  decides whether that is enough.
- Q-SUJB-8 Is a register keeper's signature with a second factor in the app the signature
  „Podpis určené osoby" asks, and may the app's sheets be the register (Q-SUJB-4)? Waits: nothing
  in the app; it writes and signs the lines (R-REG-03), and the bound book stays the register
  until SÚJB answers.
- Q-SUJB-9 Which laboratories are "referenční nebo diagnostická laboratoř podle zvláštního právního
  předpisu" (§ 17a(4) b)): one designated under act 258/2000 Sb. or a ministry's decision, an
  accredited clinical laboratory, or another? Waits: nothing in the app; staff record a
  workplace's designation with its basis as written, and the exception holds only there
  (R-RAT-03, decisions of 2026-12-01 and 2026-12-02).
- Q-SUJB-10 How does SÚJB count „14 dnů před uskutečněním tohoto nakládání" (§ 17a(1)): may a
  notice delivered on 1 December be followed by handling on 14 December, or only on 15 December?
  Waits: nothing in the app; it counts by the administrative code and lets the agents in from
  15 December (R-RAT-01, decision of 2026-12-05, #352).
- Q-SUJB-11 Is the loss of a closed vial of a VRAT or RAT an escape „do životního prostředí"
  (§ 13 l), § 17c(1) c)), or only a release where the agent can spread (a spill outside
  containment, a broken container)? Waits: nothing in the app; it treats every loss as an
  escape and asks the notice to SÚJB beside the police report (R-ESC-01, decisions of 2026-12-06
  and 2026-12-14, #397).
- Q-SUJB-7 Is the quantity of a permit stated in ampule or another piece compared with the
  vials the lab holds, one vial one piece, and is a quantity in a mass, a volume or CFU the
  lab's to keep within? Waits: nothing in the app; it counts vials against pieces and asks a
  person to confirm the rest (R-PERMIT-09, decision of 2026-11-30).
- Q-SUJB-6 Does the notice of § 14(5) and § 17b(1) reach a VRAT or RAT sent to or from another
  member state of the EU? Waits: nothing in the app; it asks the notice for every foreign
  recipient and sender (R-BORDER-02, decision of 2026-12-08).

### MŽP

- Q-KHS-1 What does the public health authority count as „změna ohlášených údajů“ (act 258/2000
  Sb., § 41(1)): a new strain of a risk group the notice already covers, a new workplace, a new
  kind of work? Waits: nothing in the app asks a new notice for a change (R-KHS-01).
- Q-MZP-1 Does the ministry count „po uplynutí 45 dnů ode dne podání oznámení" (act 78/2004 Sb.,
  § 16a(3)) as the administrative code does (act 500/2004 Sb., § 40(1) a)): the 45 days from the
  day after filing, the use from the day after the 45th (filed on 1 October: from 16 November)?
  Waits: nothing in the app; it counts so (R-GMO-03, decision of 2026-12-03), for confirmation.
- Q-MZP-3 Does § 25(5) of act 78/2004 Sb. reach a GMO sent to or from another member state of
  the EU, or only one crossing the Union's border? Waits: nothing in the app; it asks the notice
  for every recipient and sender abroad (R-BORDER-01, R-BORDER-04, decisions of 2026-12-08 and
  2026-12-09).
- Q-MZP-2 Is an operating diary kept in the app, each entry signed by a register keeper with a
  second factor and printed with names, the diary „jméno a podpis osoby" of decree 209/2004
  Sb., § 8(3) f) and (6) asks? Waits: nothing in the app; it writes and signs the entries
  (R-GMO-10), and the paper diary stays the documentation until the ministry answers.

### ÚKZÚZ

- Q-UKZUZ-5 Is the quantity an authorisation states (Regulation (EU) 2019/829, Annex I (c)) the
  most held at one time or the whole of the activity, and in which unit? Waits: nothing in the
  app; it reads it as the most held at one time in the units of SÚJB's form (R-PERMIT-09).
- Q-UKZUZ-6 How is "alespoň 1 měsíc před plánovaným termínem ukončení" counted: back from the last
  day of the activity by the calendar month (31 March gives 28 February), and is the planned end
  the permit's last valid day? Waits: nothing in the app; it reads both that way (R-QEND-01).
- Q-UKZUZ-1 Is each destruction of quarantine material notified, or are the register book entry
  and the notice of the end of the activity a month before enough? Waits: part 2 of #160, #162.
- Q-UKZUZ-2 What does the register book entry of a destruction hold (day, quantity, method, who,
  check of the effect), and how long is the book kept? Waits: part 2 of #160. The record holds
  all five (R-END-05, R-END-10); what the book's entry prints is the open part.
- Q-UKZUZ-3 Does destroyed material count as material that leaves the facility, so that the
  three years of Regulation (EU) 2016/2031, Art. 62(3) apply to its records? Waits: D-14.
- Q-UKZUZ-4 Does a destruction by a method other than the one in the authorisation need a changed
  decision first? Waits: nothing in the app: a record with another method is refused (R-END-09).
  The answer decides whether the lab must hold a changed decision before it uses another method.
