# Addendum 2026-12-07: the register book (#355)

Decree 474/2002 Sb., § 5(1): the book is its opening information, the list of registered agents
and the sheets; § 5(3) a) the opening information, § 5(5) its close, § 6a ten years of keeping
from the close; act 281/2002 Sb., § 16(3) the whole register to SÚJB when the permit ends.
Mirek's decisions of 2026-12-06 and 2026-12-07:

| Rule | What the app does | Source |
|---|---|---|
| R-REG-07 | `lineage.RegisterBook` per workplace and group (VRAT, RAT), opened by its first sheet and numbered from 1; a sheet's ordinal counts within its book. A keeper records the opening page (holder name, seat, IČO, the day records start); each keeper signs it in `RegisterBookKeeper` with their name and permanent address and a fresh second factor (checked in the service). The statutory body signs as a user: an administrator records an active member as the lab's `StatutoryRepresentative` (reason, ended once, never deleted), who signs the page once with their name, permanent address and a fresh second factor, stored on the book. Names and addresses stay on the book through an erasure (personal columns of the row audit). | decree 474/2002 Sb. § 5(1), (3) a), b) |
| R-REG-08 | A keeper closes a book with a fresh second factor, a day not before the last record and a reason, every line signed; the last record's day and the keep-until day (ten years, 29 February to 1 March) are stored. The triggers refuse a new sheet or line in a closed book and any change of it but its handover, once. The next movement opens the next book. | § 5(3) a) 3, (5), § 6a |
| R-REG-09 | A lab that held a VRAT permit and holds none valid today: Home asks its managers to close each VRAT book and hand it over; a keeper records the handover's day and reference. `register-books/<id>/export/` gives the whole book as CSV (opening page, agent list, every sheet). | act 281/2002 Sb. § 16(3) |

Existing sheets got one book per workplace and group (lineage 0025), its opening page empty.
Choices taken in building it, for Mirek to change: an incomplete opening page refuses nothing, it
only shows on Home, to the keepers for their part and to the statutory representatives for the
statutory signature; the statutory representative is recorded per lab, not per institution,
because the app knows no institution above a lab and each lab's books are its own; the opening page may be rewritten while the book is open (the row
audit keeps every version); a close needs every line of its sheets signed; the handover is a
keeper's act, like the close.
