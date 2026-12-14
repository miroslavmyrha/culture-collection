# Addendum 2026-12-05: the GMO operating diary (#183)

Decree 209/2004 Sb., § 8(3): the operating diary kept during the handling holds the description of
the handling, its course and every deviation, primary data, every inspection and check with its
result, every incident, and the day, name and signature of each entry; § 8(6): a change keeps the
original readable with its reason, who decided and who made it; § 8(8): the documentation ends
with a final report the expert adviser assessed positively. Act 78/2004 Sb., § 19 b): the
documentation is kept per workplace, at least five years after the contained use ends.

| Rule | Source | Decision |
|---|---|---|
| R-GMO-08 | § 8(3) a), b), f); § 19 b) | Mirek, 2026-12-05: one diary (`lineage.GmoDiary`) per GMO authorisation, so per workplace. A GMO strain's accession and every movement of its vials write their entry (`GmoDiaryEntry`) by themselves, in the movement's transaction beside its register lines (#171). A keeper describes the handling once; a later change is a deviation. |
| R-GMO-09 | § 8(3) b) to e), (5) | Mirek, 2026-12-05: people write inspections with their result, incidents, deviations with their reason and day, and primary data or notes. |
| R-GMO-10 | § 8(3) f), (6), (7) | Mirek, 2026-12-05: like the register, a keeper of the lab (#171) signs each entry with a fresh second factor; entries are signed in any order (no quantity follows from the one before). A correction is a new entry naming the corrected one, with its reason and the member who decided it. |
| R-GMO-11 | § 8(8); § 19 b) | Mirek, 2026-12-05: a keeper closes the diary with the day, the final report's reference and the adviser's assessment, every entry signed; the diary shows its keep-until day, five years from the close. Nothing is deleted (lineage 0018). |

- **Which diary a movement goes to.** The diary of each authorisation that names the strain's GMO
  at the vials' workplace (any of the lab when they count in none, an accession) and covers it
  today; when none covers it any more (a shipment or a destruction R-GMO-07 lets go), the latest
  that named it. A GMO no authorisation ever named writes nothing: Home shows it (R-GMO-07).
- **A move between workplaces.** Mirek, 2026-12-06: a GMO vial moved to another workplace writes
  "moved to" in the old authorisation's diary and "moved from" in the new one's, in the move's
  transaction, like the register's transfer lines (#171).
- **Signatures in the service.** Signing, describing and closing check the fresh second factor in
  the service, as the register's signature since #353.
- **Who writes and reads.** Members who handle the lab's vials (technicians and up) and its
  register keepers read the diaries and write entries; only a keeper signs, describes and closes.
- **Opened by its first entry.** A diary opens by itself with the first movement of its GMO, or
  staff open it before; Home asks the keepers to describe the handling of a diary with none.
- **Names kept on the record.** Mirek, 2026-12-05, after an audit: an entry keeps the first and
  last names of who wrote, decided and signed it, as they were then (`written_by_name`,
  `decided_by_name`, `signed_by_name`; the diary `described_by_name`, `closed_by_name`); the user
  keys stay for the access checks. Erasing a person (`users.services.user_erase`) replaces the
  username and clears the names on the user, never on the diary, which the law keeps five years
  with „jméno a podpis" (decree 209/2004 Sb., § 8(3) f), (6), (7)); legal basis GDPR Art. 6(1)(c)
  and 17(3)(b), the reasoning this ADR already uses for a shipment recipient's contact. Signing,
  writing by hand, deciding a correction, describing and closing need a recorded first and last
  name (refused with `name_missing`), and so does moving a GMO (Mirek, 2026-12-06: no username
  in its place); Home shows the lab's managers each member who handles its vials with no name
  recorded, the simplest place where someone who can ask an administrator sees it.
  The row trigger stores the names as personal. The same pattern comes to the SÚJB register
  (#171), destruction records (#160) and the VRAT access list in a separate issue.
- **Open.** Q-MZP-2: whether the app's signed entries are the diary the decree asks; until the
  ministry answers, the paper diary stays the documentation.
