# Addendum 2026-12-08: the GMO final report and the GMO training (#354)

- **The final report.** Act 78/2004 Sb., § 19 d): the final report reaches the ministry within 60
  days of the end of the contained use. The use ends on the authorisation's recorded end, or for a
  permit on its last day once passed with no renewal keeping it (`policy.gmo_end_day`); the 60
  days count by the administrative code like every period (`policy.period_end`). Mirek's decision
  of 2026-12-08: Home reminds managers with the last day and nothing is refused for it; a manager
  records the day sent and the reference once (`biosafety.GmoFinalReport`, never changed: biosafety
  0016), with the name kept through an erasure (#351). The report sent is the one the GMO diary
  closed with (decree 209/2004 Sb., § 8(8), #183), so the diary closes first. R-GMO-12.
- **The GMO training.** Act 78/2004 Sb., § 19 g): training before the work and at least once a
  year. Mirek's decision of 2026-12-08: gated like the VRAT security training (#330), with the same
  `Training` row of kind GMO and the same calendar year (`training_valid_until`): every GMO diary
  entry, which every movement of GMO material writes, needs its writer's training; Home warns
  managers 30 days ahead and lists handlers whose GMO work stopped. R-GMO-13.
- **Choices taken in building it, for Mirek to change:** a permit expired with no timely renewal
  counts its last day as the day the use ended; a designated person signs, describes and closes
  the diary without a GMO training of their own (signing is not handling); every handler in the
  test suite gets a GMO training by default.
