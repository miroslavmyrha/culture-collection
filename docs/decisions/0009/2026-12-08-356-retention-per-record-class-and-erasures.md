# Addendum 2026-12-08: retention per record class and erasures after a restore (#356)

Mirek's decisions of 2026-12-08. Sources: decree 474/2002 Sb., § 6a („Uzavřenou evidenční knihu
... povinna uchovávat po dobu 10 let od data jejího uzavření“); act 78/2004 Sb., § 19 b) (the GMO
documentation „nejméně 5 let od ukončení nakládání“); GDPR Art. 5(1)(e) and Art. 17.

| Rule | What | Source |
|---|---|---|
| R-RET-01 | Past its period a record is anonymised by an administrator with a reason and one event, never deleted | § 6a; § 19 b); GDPR Art. 5(1)(e); Mirek, 2026-12-08 |
| R-RET-02 | The guards let through exactly that: name and address columns to "(anonymised)", nothing else changed, the period over by the Czech day | ADR 0005; R-RET-01 |
| R-RET-03 | Every erasure is listed outside the database backup and replayed after a restore | GDPR Art. 17; Mirek, 2026-12-08 |

- **Periods.** The register book ten years from its close and the GMO diary five years from its
  close (their own keep-until). A destruction record ten years from its completion or entry in
  error, a VRAT access entry ten years from its end: no source names a period for these, so they
  take the register's ten years, as both belong with the register (my choice, for Mirek to
  change). Quarantine records (three years, D-14) are not built yet.
- **Anonymisation.** `cultures/lineage/services/retention.py` and `manage.py retention`: a
  record and the rows that go with it (a book's keepers and lines, a diary's entries) in one
  transaction and one `record_anonymised` event (reason required, audit 0057). The guards ask
  `lineage_anonymisation_only` (lineage 0026) first; the hook is put after each guard's BEGIN
  in its current definition, and the reverse takes it out.
- **The erasure list.** A file on the host (`deploy/erasures/`, `ERASURE_LIST`), not a named
  volume: `docker compose down -v`, the runbook's step before an in-place restore, removes named
  volumes, and a restore into another project must read the same list. The backend writes it as
  its own user (deploy.sh hands it the directory); every scheduled backup copies it to the
  repository under its own tag, never in a set; `erasures_check` fails the backup when an
  erasure has no line; `deploy/backup.sh restore` replays it after the restore verified.
- **No screen.** Retention is an administrator's task: a command, like `erase_contact`. A page
  for administrators can follow if Mirek wants one.
