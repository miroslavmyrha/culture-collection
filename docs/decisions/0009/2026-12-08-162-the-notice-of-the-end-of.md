# Addendum 2026-12-08: the notice of the end of the quarantine activity (#162)

The ÚKZÚZ guide for confinement facilities (2022) asks the holder to "oznámit ukončení činnosti
alespoň 1 měsíc před plánovaným termínem ukončení". Nothing in the app asked for it (D-14).

- **When.** `lineage.quarantine_end.end_notices_due`: from 45 Czech days before a quarantine pest
  permit's last valid day (its expiry, or the day before a recorded end; a recorded end in the
  future is the planned one), unless another quarantine pest permit of the lab is in force on the
  day after (the activity goes on); and from the day the last material of a quarantine pest strain
  of the lab was destroyed (a destroyed vial, none held). The last day to notify is the same day
  of the month before the last valid day, or that month's last day (31 March gives 28 or 29
  February): counted back by the calendar month as the Administrative Procedure Code § 40(1) c)
  counts months forward. `policy.period_end` counts days forward and does not apply to a month
  counted back; Q-UKZUZ-6 asks ÚKZÚZ. For the last material the notice is due at once (the end
  has happened). R-QEND-01, R-QEND-02.
- **Record.** `lineage.QuarantineEndNotice` on a quarantine pest permit of the lab, with the strain
  for the last material: the Czech day, ÚKZÚZ's reference (it must carry a digit, so a name is
  refused) and the recorder's first and last name kept on the row (#351). Recorded by a manager
  with a reason (event `quarantine_end_notified`, reason required, audit 0059, 0060), only when
  owed, once per permit or strain; never changed or deleted (trigger, lineage 0028). R-QEND-03.
- **Where.** Home's `quarantine_end_to_notify` for managers, with the last day; the permits page
  lists what is owed with a button to record it, and what was recorded.
- **From the day it is deployed.** Mirek's decision of 2026-12-09: ends and destructions before
  the feature is deployed raise nothing. The migration that adds it (lineage 0028) writes the
  Czech day it runs into the one row of `lineage.QuarantineEndWatch` (`since`); the runtime role
  only reads it. A last valid day or a last destruction on or after that day counts; without the
  row nothing is asked. A row, not a constant in the code: the day is each installation's own,
  and the row audit keeps it. R-QEND-04.
- **Choices taken in building it, for Mirek to change:** the planned end is the last valid day,
  not the day after; the reminder for the last material is per strain, as the issue words it,
  even when the lab keeps other quarantine pests; the notice for a strain hangs on the permit in
  force on the day of the destruction (else the one that started last); a strain once notified
  owes nothing again if it is supplied and destroyed later.
