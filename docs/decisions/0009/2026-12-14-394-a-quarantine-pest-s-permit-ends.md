# Addendum 2026-12-14: a quarantine pest's permit ends, and only its pests carry it on (#394)

The law check of 2026-12-12 found that one open-ended quarantine pest permit silenced every end
notice of the lab: a permit could be recorded without an expiry, and `_carried_on` took any other
quarantine pest permit valid the next day as the activity going on, whatever pests it named.
ÚKZÚZ grants the permit for its pests and for a limited period: Regulation (EU) 2016/2031, Art.
8(3) "limited as to the quantity of the pest … and the length of time that are adequate for the
activity concerned", Delegated Regulation (EU) 2019/829, Art. 5 "shall be granted by the Member
States for a limited period of time".

- **The last day is required.** `biosafety.services.authorisation_create` and the admin form
  refuse a quarantine pest's permit without `expires_on`, on that field; the trigger of biosafety
  0017 refuses the row for every writer (insert, an update that clears the day or turns a permit
  into a quarantine one). A VRAT permit may still state none. R-PERMIT-11.
- **Older rows.** A CHECK constraint would fail the migration on a permit recorded without the
  day, so the trigger holds new rows only and the old row keeps its end path (`authorisation_end`
  updates `ended_on` only). The database check `biosafety.W001` lists each such permit in force
  at every `migrate` and with `manage.py check --database default`, with the way out: staff
  record its end, the day after the last day the paper states. Until then Home asks no notice of
  its end, and it carries no other permit on.
- **Carried on by the same pests.** `lineage.quarantine_end._carried_on` counts another permit of
  the lab only when it is in force on the day after the last day and covers every agent of the
  ending one, by list and code (the matching of R-PERMIT-08). What is unknown carries nothing
  on, so the notice is asked: a permit with no agent recorded is carried on by none, and an older
  permit without its last day carries none on. The agents come in the same query as the
  permits. R-QEND-01.
- **Choices taken in building it, for Mirek to change:** one other permit must cover all the
  agents (two that cover them only together do not carry it on: the stricter reading, the notice
  is asked); an old open-ended permit carries nothing on, so a lab that keeps one is asked for
  the notice of a permit it may in fact continue, until staff record the older permit's end; the
  check warns and never stops a deploy.
