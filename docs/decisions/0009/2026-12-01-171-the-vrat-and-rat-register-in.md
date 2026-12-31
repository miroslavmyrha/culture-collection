# Amendment 2026-12-01: the VRAT and RAT register in the app (#171)

Only a shipment printed a register entry, with a stock per strain; accession, passages,
consumption, loss and destruction wrote nothing, and a lab had no workplace. Act 281/2002 Sb.
asks a continuous register "podle pracoviště ... podle jednotlivých druhů a množství" (§ 16(1),
(2), § 17(4) for RAT); decree 474/2002 Sb. a sheet per agent (§ 5(3) c)), records numbered
continuously and never changed but by a correction that keeps the original readable (§ 5(2),
(4)), and the columns of Annex 3 with the signature of the designated person.

- **Workplaces.** `labs.Workplace`, a name and a place as the permit names them, recorded by
  staff and never changed. Decided by Mirek on 2026-11-30: a lab may have several, and a vial
  counts in the workplace of its storage place: `StorageUnit.workplace`, set once, inherited down
  the tree; a found vial counts where it was kept last. Decided by Mirek on 2026-12-01: every
  sheet is of a workplace. In a lab with exactly one workplace a vial outside a box counts there;
  with several, a VRAT or RAT vial is kept in a box under one of them, and a lab with none records
  one first: a preservation or move that would leave the vial in no workplace is refused, with
  the reason on the field.
- **Sheets and lines.** `lineage.RegisterSheet` per lab, workplace, book (VRAT or RAT, two books
  on one workplace as SÚJB asks) and agent (its list and code, so two strains of one agent share
  a sheet), with its ordinal in the book and its unit. `lineage.RegisterLine`, numbered on per
  sheet, never changed or deleted (lineage 0016) but by one signature. The lines are written by
  the movements themselves: a vial that leaves the stock (consumed, distributed, lost,
  destroyed, entered in error) is an issue, one that comes back (preserved, found) a receipt; a
  shipment writes one line per request line with the recipient's name, seat and IČO. The stock
  is the vials held (available, reserved, quarantined, marked to destroy).
- **Unit.** Decided on 2026-11-30: the permit's unit (#170), a counted one first. Counted units
  are written from the vials; a mass, a volume or CFU the keeper gives when signing. RAT has no
  permit: its sheets count ampule, one vial one piece (kept by Mirek on 2026-12-01, asked as
  Q-SUJB-2). Decided by Mirek on 2026-12-01: when the permit's unit for the agent changes, the
  next movement closes the agent's sheet (it stays readable and takes no new line, the trigger
  of lineage 0016, but since #526 a correction past an unsigned issue, R-REG-04) and opens a new sheet in the new unit with its own opening stock.
- **Signature.** Decided on 2026-11-30: `labs.RegisterKeeper`, persons designated per lab by
  staff (any role, like the location grant a person and not a role), sign each line once,
  after a second factor within the step-up window. Decided by Mirek on 2026-12-01: lines in a
  counted unit in any order, lines in a measured unit in order (the quantity given sets the
  stock). Home shows a keeper the sheets with lines to
  sign. A correction is a new line by a keeper naming the line it corrects.
- **Opening.** Decided on 2026-11-30: a sheet starts with an opening stock, the vials held when
  it opens, which the keeper compares with the paper book and signs; a keeper can open the
  sheets of every agent held at once.
- **Reading.** Curators and managers (`vials.view_register`) and the keepers; a sheet exports
  as CSV for a period, in the columns of Annex 3. The bound book stays the legal register until
  SÚJB answers Q-SUJB-4 and Q-SUJB-8.
- **Transfers.** A vial or a storage unit moved to a place of another workplace writes an issue
  on the old workplace's sheet and a receipt on the new one, each naming the other, in the
  move's transaction.
- **Kept by Mirek on 2026-12-01.** A stock that would fall below zero writes the line without
  a stock, waiting for a correction; the readers are curators, managers and the keepers; the
  register's events stay off Home's activity; a vial entered in error writes an issue;
  workplaces and keepers are entered by staff in the admin until a manager form (#320).
- **Not built.** The yearly declaration (D-06) and a printed page per sheet in SÚJB's layout wait for
  part 2 of #160; workplaces and keepers are recorded in the admin, not by managers in the app.
