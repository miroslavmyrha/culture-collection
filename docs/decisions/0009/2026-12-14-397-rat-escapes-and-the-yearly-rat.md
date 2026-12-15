# Addendum 2026-12-14: RAT escapes and the yearly RAT training (#397)

The law check of 2026-12-12 found two duties of act 281/2002 Sb., § 17c(1) on everyone who
handles a risky agent (RAT) that the app held for VRAT only: c) „oznámit bez zbytečného odkladu
Úřadu únik rizikového biologického agens nebo toxinu do životního prostředí" and d) „zajistit, aby
osoba, která má přístup k rizikovému biologickému agens nebo toxinu, byla každoročně proškolena
v oblasti zabezpečení rizikových biologických agens a toxinů proti zneužití, krádeži a ztrátě"
(offences § 21b(1) a), h)). Mirek's decisions of 2026-12-14, the same he made for VRAT (#184,
#330) and GMO (#354): a lost RAT vial is an escape notified to SÚJB, and without a valid RAT
security training a person's work with RAT stops.

- **Escape.** A lost RAT vial is an escape SÚJB is told of, as #184 decided for VRAT: a lost vial
  cannot be shown to stay contained. `lineage.ESCAPE_NOTIFIED_KINDS` maps `cz_rat` to SÚJB, so
  `escape_due`, the service, the vial list and Home take it from one place; the trigger of
  lineage 0029 holds the same (SÚJB for `cz_vrat` or `cz_rat`). The police report of § 5(5)
  stays. Whether SÚJB counts a lost closed vial as an escape „do životního prostředí" is
  Q-SUJB-11. R-ESC-01.
- **Training.** A training kind `rat_security`. The people with access to a lab's RAT are its
  members who handle vials (technician and up) while the lab holds a strain with an active RAT
  restriction: the act asks no access list for RAT (§ 14a(4) is for VRAT), so the role that may
  handle the vials is the access. Every step that asks the VRAT access list (placing, moving, a
  status change, a revival, a passage, a preservation) asks a RAT strain's handler for a RAT
  security training counting on the Czech day, a calendar year by `training_valid_until` as #330
  (`lineage.services._shared._require_hands`, refusal `rat_training_required`). Home warns the
  managers 30 days before a handler's training runs out (`rat_training_runs_out`) and lists the
  handlers who hold none (`rat_work_stopped`), as #354 does for GMO. R-RAT-05.
- **Seeds.** `seed_e2e` gives e2e-user, e2e-curator and e2e-technician a RAT training, `seed_dev`
  every active handler of a lab that notified a RAT (the extra members dev-two-labs and
  reg-deputy included, named first where they have no name, as a training keeps the name).
- **Revisit** when SÚJB answers Q-SUJB-11, or if the lab wants a list of RAT access separate from
  the roles (a member who never handles RAT would then need no training).
