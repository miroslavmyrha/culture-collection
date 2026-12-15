# Addendum 2026-12-15: Category A by the ADR table, P904 for UN 3245 (#401)

The law check of 2026-12-12 found that the Category A warning rested on risk group 3 alone.
ADR 2025, 2.2.62.1.4.1 decides by its indicative table instead: Clostridium botulinum (cultures
only) is UN 2814 at group 2, and an agent of animals only (Mycoplasma mycoides) is UN 2900 at
any human group. Source: the Czech text of ADR 2025 by the Ministry of Transport, which notes it
is not yet officially published in Czech; it is cited with that remark until it is.

- **The table is an official list.** `adr-2025-2-2-62-1-4-1`, read by
  `tools/fetch_regulatory_lists.py adr-file` from the ministry's PDF (pdftotext -layout), 61
  entries (49 of UN 2814, 12 of UN 2900), each with its UN number, the "(pouze kultury)" flag,
  the footnote for diagnostic or clinical cultures and the words that narrow a species where an
  entry names only a part of one. Held like the other four (R-LIST-01), in
  `biosafety.CategoryAEntry` beside the entry, loaded by biosafety 0019 and guarded there. Its
  entries suggest no restriction and no risk group: the table is about transport.
- **Matching.** As every list: the scientific name the table prints, against the taxon, its
  accepted name and their synonyms, whole names only. 18 entries match; the viruses are named
  in Czech and match nothing.
- **The gate.** A line whose taxon an entry names is blocked (`category_a_listed`, no
  override): the collection ships no Category A (amendment 2026-10-20). An entry for a part of a
  species (E. coli verotoxigenic, C. psittaci avian strains, S. dysenteriae type 1) is a manager
  finding (`category_a_part_listed`): the record has no field for a pathotype. Risk group 3 off
  the table keeps `category_a_possible` (note 2: in doubt, Category A). R-DIST-12.
- **P904.** UN 3245 travels under packing instruction P904 (ADR 4.1.4.1). The shipment records
  P904, requires it for UN 3245 and refuses it for any other number; UN 3373 stays in P650.
  R-SHIP-04.
- **An existing database.** Migration distribution 0024 fails on a database that already holds
  UN 3245 in another packing: the app took any packing for UN 3245 before it, and a shipping
  record is never rewritten. Run this before the upgrade. No row: the migration runs. Any row,
  withdrawn preparations included: stop and decide about that record first.

  ```sql
  SELECT 'shipment' AS record, public_id, packing_instruction
    FROM distribution_shipment
   WHERE transport_class = 'un3245' AND packing_instruction <> 'p904'
  UNION ALL
  SELECT 'preparation', public_id, packing_instruction
    FROM distribution_shipmentpreparation
   WHERE transport_class = 'un3245' AND packing_instruction <> 'p904';
  ```
- **Mirek's decisions of 2026-12-15:** a species the table names only in part needs a manager's
  approval with a reason on every request. M. tuberculosis is always blocked: the footnote "*"
  (diagnostic or clinical cultures may be Category B) is stored and not used.
- **Choices taken in building it:** an entry naming a species with a disease after the dash
  (B. mallei, M. mycoides) counts as the whole species; the virus entries get no Latin name of
  our own, because a mapping we wrote would be our classification wearing the law's name.
