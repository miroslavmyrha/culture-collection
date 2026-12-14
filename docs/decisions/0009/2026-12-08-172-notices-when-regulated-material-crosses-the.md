# Addendum 2026-12-08: notices when regulated material crosses the border (#172)

- **Every foreign recipient or sender counts, EU states included.** Mirek's decision of
  2026-12-08, the careful reading of "opuštění území České republiky" and of "dovoz nebo vývoz";
  distribution sends to EU states only, so every shipment abroad crosses. SÚJB (Q-SUJB-6) and the
  ministry (Q-MZP-3) are asked whether a transfer inside the Union counts; the app can then
  leave EU states out.
- **A GMO leaving (act 78/2004 Sb., § 25(5)).** A request with a GMO line bound abroad is
  confirmed only when its notice to the ministry is recorded (`BorderNotice` of kind
  `ministry_gmo`: day, reference, what it said) and today is at least the 5th day after it, by
  the one count of periods (`policy.period_end`, #352): notified on 1 December, it leaves from
  6 December. R-BORDER-01.
- **A VRAT or RAT crossing (act 281/2002 Sb., § 14(5), § 17b(1)).** After a shipment abroad, or
  a deposit that records the country it was sent from (`Deposit.sent_from`, empty when not
  recorded), a notice to SÚJB is owed by the 5th day after the crossing. Home shows it with its
  last day; a later notice is recorded with `late` and never refused. R-BORDER-02.
- **The carrier of a VRAT (§ 13 i)).** A preparation with a VRAT line records when the carrier
  was informed and how that is documented; the confirmation is refused without it. R-BORDER-03.
- **A GMO coming in a deposit from abroad (the import of § 25(5)).** Mirek's decision of
  2026-12-09: the deposit is accepted as a GMO strain only after its notice to the ministry is
  recorded (`ministry_gmo_import`: day, reference, what it said). A notice whose 5th day after it
  is past the received day is recorded and marked late, not refused. The gate stands at the
  acceptance, the first moment the app knows the material is a GMO. R-BORDER-04.
- **The country a deposit was sent from is required** (decision of 2026-12-09), the Czech
  Republic one of the choices; the API refuses an empty one with the field's words. Deposits
  from before #172 and rows of the former catalogue (#70) may hold none.
- **Choices taken in building it, for Mirek to change:** the existing question Q-SUJB-6
  carries the SÚJB side instead of a new Q-SUJB-11; managers see the SÚJB notices owed on Home
  (kind `border_notice_owed`, permission to approve regulated work); the import notice to the
  ministry is offered on the page of an undecided deposit from abroad, not on Home.
