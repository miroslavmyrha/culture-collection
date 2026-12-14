# Addendum 2026-12-06: the notice to the public health authority and escapes (#184)

- **The public health notice.** Act 258/2000 Sb., § 41(1): the employer notifies the regional
  public health authority at least 30 days before agents of risk groups 2 to 4 are first used,
  and again when the notified facts change. Mirek's decision of 2026-12-06 gates it like the RAT
  notice (#181): `biosafety.HealthNotice` belongs to a workplace and names the authority, its
  reference, the delivery day and the highest group it covers. A strain of group 2 to 4 is
  accessioned, passaged, revived or preserved only under a notice in force covering its group,
  from the 30th day after delivery (`policy.health_from`, the count of every period,
  `policy.period_end`, #352); at the vials' workplace when the use has a place. Strains held
  without a notice take no new work; shipment and destruction stay open; Home shows managers
  each strain. Never deleted, ended once with a reason (audit 0053). R-KHS-01 to R-KHS-03.
- **Choices taken in building it, for Mirek to change:** a raise of a held strain's risk group is
  not refused itself, its next use is; a change of notified facts asks no new notice until the
  authority says what it counts (Q-KHS-1); the dev seed gives notices to the labs that have a
  workplace (BAC up to group 2, REG up to group 3), the e2e lab one up to group 2.
- **Escapes.** Act 281/2002 Sb., § 13 l) (SÚJB, "bez zbytečného odkladu") and Regulation (EU)
  2019/829, Art. 8(b) (ÚKZÚZ, "immediately"). Mirek's decision of 2026-12-06: every loss of a
  VRAT vial is an escape notified to SÚJB, of a quarantine pest vial to ÚKZÚZ; a strain that is
  both owes both. `lineage.VialEscapeNotice` records the day and reference once per loss and
  authority, by a manager with a reason, like the police report of a lost RAT vial (#159); the
  trigger of lineage 0020 holds the same rule as `selectors.escape_due`. Neither source sets a
  number of days, so Home lists the loss until the notice is recorded. R-ESC-01, R-ESC-02.
- **Recording.** Staff record a health notice in the admin, the API reads them on the permits
  page; a manager records an escape notice on the lost vial. A manager form for the health
  notice comes with #320.
- **Open.** Q-KHS-1: what the authority counts as a change of the notified facts.
