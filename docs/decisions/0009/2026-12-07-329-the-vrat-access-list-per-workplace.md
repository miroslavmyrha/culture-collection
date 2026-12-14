# Addendum 2026-12-07: the VRAT access list per workplace and the yearly training (#329, #330)

Act 281/2002 Sb., § 14a(5): „Držitel povolení, který provozuje pracoviště podle § 5 odst. 6, kde se
nakládá s vysoce rizikovým biologickým agens nebo toxinem, je povinen vytvořit seznam osob, které
mají na toto pracoviště přístup.“ § 14a(6): „Držitel povolení je povinen zajistit, aby všechny
osoby, které mají přístup k vysoce rizikovému biologickému agens nebo toxinu, byly každoročně
proškoleny v oblasti zabezpečení vysoce rizikového biologického agens a toxinu proti zneužití,
ztrátě a krádeži.“

- **Mirek's decisions of 2026-12-06.** An entry of the VRAT access list names a workplace of its
  lab (`labs.VratAccess.workplace`), one open entry per person and workplace, and the list prints
  per workplace. A VRAT vial is placed, moved, changed in status, revived or preserved only by a
  person on the list of its workplace (a move asks both); a use without a place (a passage) takes
  any workplace of the lab. A training is recorded per person (`labs.Training`: day, kind, topic,
  trainer, the names of the person and of who recorded it, as #351). Without a VRAT security
  training from the last year nobody goes on a list, and an access stops counting from the day
  after the training's year. The year runs by the Czech day: trained on 7 December 2026, it counts
  through 7 December 2027. Home warns managers 30 days before a training runs out and lists the
  entries that stopped counting. Kinds: VRAT security, GMO (#354), other. Managers record trainings
  in the app, staff in the admin too. R-ACCESS-06, R-ACCESS-07.
- **The count.** `labs.selectors.training_valid_until`: a year by the calendar, not
  `policy.period_end`, which counts days. `has_vrat_access` asks an open entry at the moment and a
  training that counts on its Czech day; the destruction guard of lineage 0023 asks the same of
  the witness at the end of the record's Czech day.
- **The floor in the database.** labs 0016: an entry is inserted only with a workplace of its lab
  and changes only its end; a training is never deleted, inserted only for an active member and
  changed once, when withdrawn with a reason (audit 0055/0056). The witness guard checks some
  workplace of the lab and a training; the service checks the workplaces of the vials.
- **Choices taken in building it, for Mirek to change:**
  - the migration moved the open entries of a lab with exactly one workplace to it; in a lab with
    none or several an entry keeps no workplace, counts nowhere, and Home asks the manager to
    enter it again for a workplace (guessing a workplace would put people on a list nobody chose);
  - a training of 29 February counts through 28 February of the next year, the stricter reading;
  - a training recorded in error is withdrawn with a reason and never counts; it is never edited;
  - the trainer's name is personal data in the row audit;
  - reserving and shipping a VRAT vial ask no list: a manager's decision, not hands on the vial;
  - a VRAT vial in a lab with no workplace is refused with the register's message (record the
    workplace first), not with the list's;
  - the dev seed trains REG's manager, curator and technician and puts them on its workplace's
    list; the e2e seed trains e2e-technician.
