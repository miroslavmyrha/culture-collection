# Changelog

Notable changes to this project, in the shape of
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Every entry names the issue it comes from. An entry that changes a rule about regulated material
also names that rule's id in [docs/compliance.md](docs/compliance.md), so the path from a version
to the law the rule rests on is one hop.

## Unreleased
- A member on the VRAT access lists of two workplaces can be removed from the lab: every open entry ends with the membership, where one left open refused the removal with a server error (#540, R-ACCESS-02).
- A test that shipped at the end of 2026 no longer fails from 2027 on: its moment lies ahead in every year (#538).
- js-yaml 4.3.3 (GHSA-2xrw-5p2q-h55j), by an override: it comes with openapi-typescript, which writes the API types and is no part of the built app (#533).
- A register sheet in a measured unit that closed because the permit's unit changed takes a correction when its first unsigned line is an issue, as an open one does, so an issue above its stock no longer keeps the book from closing. It takes no other line (R-REG-04, #526).
- The receipt of a deposit asks what the depositor states: a VRAT or a quarantine pest, by its entry of the list, or neither. One that no valid permit of the lab covers is refused there, with the acceptance's codes on its fields, and the database refuses the same. The acceptance starts from the stated restrictions and asks the permit again for what the check found. `POST deposits/` requires `stated_restrictions`. Deposits received before read as not recorded, and a query in ADR 0009 lists the undecided ones (R-PERMIT-08, #455).
- A manager decides each restriction kind of a line and each partly listed ADR entry on its own: a restriction of another kind added after the approval asks for a new one, where the first decision used to cover it, and a strain that two entries name in part asks about both (R-DIST-03, R-DIST-12, #468, #524). A request approved before the upgrade with a regulated line is approved again before it ships.
- develop and main require the CI jobs of a pull request to be green before a merge, for the maintainer too; CONTRIBUTING.md names them (#495).
- The nightly mutation run checks the lost-vial area again: since 2026-12-07 a test that changed its own parametrize values failed the area before its first mutant, and a tools test now refuses such a test. The survivors of the six red areas and of the second factor are killed by new tests or kept with a checked reason. README and ADR 0005 say that a night proves only its green areas (#391).
- On a register sheet in a measured unit a correction is written only once every line above it is signed, or when the first unsigned line is an issue: then it only receives, one at a time, and is signed before that issue. It carries its stock, and one below zero is refused when written. An issue above the stock no longer stops an open sheet, whatever lines follow it. The sheet says why in place of an action it does not offer, the database refuses the same, and a refused quantity of a signature shows on its field (R-REG-04, #521).
- The scale job and the escape summary run under bash with pipefail, so they fail with their command and not with tee; check.sh fails on a workflow step that pipes into tee without it. The scale job could not fail before (#496).
- A correction on a register sheet in a measured unit is signed without a quantity, the stock follows from what it corrects, so the lines after it can be signed and the book can close; before, its signature was always refused (R-REG-04, #464).
- Second factor checks run before the transaction: recovery and enrolment codes are hashed and compared, TOTP codes checked and security key signatures verified outside it, so no audited write waits on them; inside, the row is locked and the state the check read is checked again, so two uses of one code or one key answer give one success. Sessions are stored with their signed-in user (`SESSION_ENGINE = cultures.users.sessions`), so an erasure or a second factor reset ends a user's sessions in one indexed delete. The sessions of Django's own table end with the migration, and everyone signs in again once (#460).
- The database sets the transaction id and the time of every audit row, the anchor job counts a head as covered only by an anchor whose token the configured authority vouches for, and sign-in and sign-out are recorded as events of the person (R-AUDIT-02, R-AUDIT-04, R-AUDIT-06, #461).
- A batch check that consumes a vial and the recording of a destruction ask the hands of whoever records them, as a status change does, and placing several vials at once asks the list of the workplace each vial counts in, as placing one does. At a destruction's confirmation the database asks the rules the service asks again, and a parity test asks both sides (R-RAT-05, R-ACCESS-06, R-END-05, #509).
- A manager's own entry on the VRAT access list and a manager's own training count once another manager of the lab confirms them, and the screens show them waiting; a change of privileges or of a password in the admin takes a fresh second factor; the enrolment code of a superuser or of a manager of another lab is issued by superusers. The database holds the confirmation and the code rule, each with a parity test (R-ACCESS-01, R-ACCESS-05, R-ACCESS-07, R-ACCESS-08, #518).
- A location grant ends when its user is deactivated, and activating the user again brings none back; grants still open for inactive accounts end in a migration with their events. A second factor reset of a superuser, or of a manager of another lab, is proposed and confirmed by two superusers. The database holds both rules, each with a parity test (R-MASK-03, R-ACCESS-04, #508).
- sqlparse 0.6.1 (CVE-2026-112307), parse5 8.1.1 and semver 6.3.2, which the nightly audit reported from 2026-12-22 (#450).
- A scheduled or manual CI or Mutation run that ends red opens an issue assigned to the maintainer, comments on it while red and closes it when green; check.sh fails if the alert job is gone. The audit was red four nights in a row and nobody read it (#427).
- The dependency groups of 2026-12-22 (#440, #441) with django-stubs 6.1.4, which mypy needs for the Django plugin, and zod's `error` in place of the deprecated `message`; @axe-core/playwright stays at 4.13 until #377 and oxlint-tsgolint at 7.0 until #510 (#456).
- Both audit chain triggers refuse a write outside READ COMMITTED (SQLSTATE 25000), before the chain lock: a session in REPEATABLE READ or SERIALIZABLE could read an old head and fork the chain. The application writes in READ COMMITTED (R-AUDIT-02, #443).
- The database now asks what the service asks of a destruction, also for a write past the services: a VRAT's witness was on the access list of each vial's workplace, and a quarantine pest's record names the permit in force that day, or the last one started before it, not any earlier permit with the same method. A parity test asks both sides every case. Older records stay, and queries in ADR 0010 list them (#420, R-END-07, R-END-09).
- The sign-in confirms the account state under the user's row lock when the session is created, so a confirmed second factor reset and a sign-in of the same person leave no session after the reset; a password step begun before a confirmed reset ends with it (R-ACCESS-04, #435).
- A row written outside `audited_atomic()` (psql, a script) while an audited write runs no longer breaks the audit chain: both chain triggers draw the row's id after the chain lock, so the id order is the chain's order. Rows already written are not rewritten (R-AUDIT-02, #436).
- `./check.sh` counts the test escapes per test file (skips, xfails, `.only`, todos, type and lint suppressions, coverage pragmas, assertions) against `test-escapes.json`, which only the maintainer writes, and fails on a new escape, a removed assertion or a deleted test file; the pull request summary lists every escape a change approved. `docs/compliance.md` states what its rules trust and nobody here checks, the assumptions nothing checks at run time and what is not claimed, and its test fails when one of the three is missing or empty (#432).
- The database now refuses a VRAT, RAT or quarantine pest restriction that does not name the entry of its list, as the services do, also for a write past the services; a parity test asks both sides for every restriction kind against every list. A RAT that names a VRAT entry, also as a diagnostic culture, is refused on its reference instead of with a server error. A restriction recorded earlier in words stays and can still end, and a query in ADR 0010 lists it (#419, R-KIND-10, R-KIND-11).
- `./check.sh audit` runs only pip-audit and npm audit, and the nightly CI run has them in a job of their own beside the tests: on 2026-12-13 and 2026-12-14 the tests before them ran into the limit, so nothing was audited (#427).
- A parity test asks the service and the database which documents a shipment needs, for every set of restriction kinds and every ABS scope: the two agree, no rule changes (R-SHIP-07, #418).
- CI runs `./check.sh` in two parts side by side, the backend in the `check` job and the frontend with Playwright in a new `frontend` job, and the same for every commit of a pull request; `check.sh` fails when a part is missing in the workflow, and without arguments runs the whole check as before (#416).
- The race tests prove the lock they name: the second call is seen waiting at it in PostgreSQL, so each test fails when its lock is removed. They no longer sit out a timeout (#426).
- The database now refuses a shipment confirmed by someone who approved the request a second time, as the service does, also for a write past the services; a parity test asks both sides for every set of the approver, re-approver and preparer roles. ADR 0010 is accepted (R-SHIP-01, #417).
- ADR 0010 decides which side holds each rule written both in Python and in the database, how the other follows, and which parity test proves they agree, regulated material first; the rules are listed in docs/rules-written-twice.md. It records the decision of 2026-12-14 that the database refuses risk group 4 and UN 3245 with no GMO line, as Python does (#122).
- A quarantine pest permit must state its last day of validity (service, admin form, database trigger); one recorded before without it is listed by the database check biosafety.W001 until its end is recorded; the end of a permit's activity is carried on only by a permit that covers all its pests, so an open-ended or unrelated permit no longer hides the notice to ÚKZÚZ (#394, R-PERMIT-11, R-QEND-01).
- Parity tests ask the service and the shipment guards the same question: a one-step shipment is refused on both sides exactly when the strain is regulated, a confirmation repeats every package fact, and a GMO line's transport class is refused by both or by neither (R-SHIP-01, R-SHIP-02, R-SHIP-10) (#125).
- The database now refuses what the services refuse in two places the parity work found open: UN 3245 for a request with no GMO line, and a strain of risk group 4, also for a write past the services. A migration fails on a strain of group 4 already in the table (R-SHIP-02, R-RISK-02, #125).
- Dependency updates in a second batch: the frontend minor and patch group (TanStack Query and Router, react-hook-form, Playwright 1.65, Vite 8.4, Vitest coverage, MSW, oxlint, Prettier 3.10.2 and others; axe stays 4.13.0 for #377), uv 0.13.13 and Node 26.14.0 images. Dependabot offers no Python minor or pre-release for the backend image and groups image patches (#383).
- ADR 0009 keeps its 43 amendments and addenda one per file in `docs/decisions/0009/`, listed in an index at the end of the decision, so parallel branches no longer conflict at the end of one file; a test checks that every file is listed and every line has its file (#390).
- A lost RAT vial owes SÚJB the notice of an escape, as a VRAT one does (R-ESC-01), and nobody handles a RAT vial without a RAT security training of the last year; Home warns managers 30 days before one runs out and lists the handlers who hold none (R-RAT-05) (#397).
- Category A by the ADR 2025 table, not by risk group: the indicative table of 2.2.62.1.4.1 is held as an official list (61 entries with their UN number and the cultures-only flag) and a request line whose strain's species it names is blocked as UN 2814 or UN 2900, an entry for part of a species goes to a manager, and risk group 3 off the table still warns; UN 3245 is packed to P904, required there and refused for any other number (#401, R-DIST-12, R-SHIP-02, R-SHIP-04).
- The keyboard walk e2e no longer fails when a run crosses midnight: it takes the seeded training's withdraw button on any day (#386).
- A record past the period the law keeps it (the register book ten years, the GMO diary five, destruction records and VRAT access entries ten) is never deleted: an administrator anonymises its names and addresses with a reason and an event, and the guards let only that through. Every erasure also goes to a list outside the database backup, and a restore replays it (#356).
- Home asks the managers to tell ÚKZÚZ of the end of the quarantine activity a month before a quarantine pest permit ends (from 45 days before, unless another permit carries it on) and when the last material of a quarantine pest strain is destroyed; the permits page records the notice once, with ÚKZÚZ's reference and the recorder's name; ends and destructions before the deployment raise nothing, and the dev seed's MYC permit no longer leaves a day without one (#162).
- The name fills of #351 and the book fill of #355 migrate on a database with rows and record their events: they failed on pending trigger events, and audit_reconcile would have reported their row changes (#365).
- The GMO final report: Home reminds managers when contained use under an authorisation ended, due 60 days after, and a manager records the day it was sent; nobody moves a GMO or writes its diary without a GMO training of the last year, and Home warns 30 days before one runs out (#354).
- Dependency updates in one batch: uv 0.13.12, ruff 0.17.6, pytest 9.2.0, mypy 2.4.1, coverage 7.18.0, filelock 4.3.0 (30 advisories against 4.2.4), the python base image digest, react-hook-form 7.92.0, oxlint 1.95.0, @mui/material 9.6.0; Dependabot now groups minor and patch updates per ecosystem and leaves postgres majors to #370 (#371).
- Notices when regulated material crosses the border: a GMO leaves for another state only after its notice to the ministry, made at the latest 5 days before; SÚJB is told within 5 days after a VRAT or RAT left or entered, shown on Home with its last day and a late notice marked; the carrier of a VRAT is informed and that is recorded; a GMO deposited from abroad is accepted only after its notice to the ministry, a late one marked; every new deposit records the country it was sent from (#172, R-BORDER-01, R-BORDER-02, R-BORDER-03, R-BORDER-04).
- The register keeper admin opens its add page and refuses a non-member on the form instead of with a server error (#367).
- The VRAT access list is kept per workplace and a VRAT vial is placed, moved, changed, revived or preserved only by a person on the list of its workplace; a person goes on a list only with a VRAT security training from the last year, and the access stops counting the day after that year by the Czech day. Managers record trainings (VRAT security, GMO, other) on the lab page, the list prints per workplace, and Home warns 30 days before a training runs out and lists access that stopped (R-ACCESS-06, R-ACCESS-07) (#329, #330).
- The SÚJB register book: a book per workplace and group with its opening page (holder, the statutory body signed by a statutory representative of the lab, designated persons, with names and addresses that outlast an erasure), a close by a keeper (kept ten years, no record after it) and the handover to SÚJB when the VRAT permit ends, with a whole-book export (#355).
- The SÚJB register, destruction records and the VRAT access list keep the first and last name of who signed, recorded, witnessed, confirmed or was listed, through an erasure; prints and the register export show names, never usernames; signing, recording and listing need a recorded name (#351).
- The GMO operating diary of each authorisation: movements write their entries (a move between workplaces in both diaries), people write inspections, incidents, deviations and primary data, a register keeper signs each entry, a correction keeps the original, every entry keeps the names of who wrote, decided and signed it even after the person is erased (a GMO moves only by someone with a recorded name; Home shows managers who lacks one), and the diary closes with the final report and is kept five years (#183).
- A strain of risk group 2 to 4 is used only under the lab's notice to the public health authority, from its 30th day (R-KHS-01 to R-KHS-03), and every loss of a VRAT or quarantine pest vial asks the notice of an escape to SÚJB or ÚKZÚZ, shown on Home until recorded (R-ESC-01, R-ESC-02) (#184).
- A sign-in by a security key no longer leaves a row change without an event: its sign count and updated_at join the per-use columns kept out of the row audit, as a TOTP device's last step (#333).
- A restriction added after accession is tested against the RAT notice, the diagnostic culture's 30 days from the deposit and the GMO authorisation: the 30 survivors of the night in the strains restrictions area are killed (#308).
- Fixes from the audit of 2026-12-05 (#353): leaving the lab, deactivation and erasure end a register keeper's designation; `audit_chain_verify` runs daily with its Healthchecks ping; the register signature's second factor is checked in the service and recorded in its event; docs/compliance.md names the issues of D-12 and D-15 to D-18, and its test refuses "none" for a duty an open issue takes.
- A RAT notice is counted like a GMO notification, by the administrative code: delivered on 1 December, it covers its agents from 15 December, not 14 December (#352).
- A lab records its authorisation for contained use of GMOs per workplace, by notification or permit, naming GMOs of the lab's list: a GMO strain picks its GMO from that list and is accepted, grown, revived and preserved only under an authorisation that names it of its category, a category 2 notification from the day after its 45 days or with the ministry's consent, a permit to its last day or while its one renewal asked 60 days ahead waits; Home shows GMO held without one and a permit 90 days before its last day (#182).
- Moments show in Prague time and the reveal log's month follows the Czech day whatever the browser's zone: a VRAT access list printed after midnight on a UTC machine showed the day before (#337).
- Django 6.1.4, with the security fixes of 6.1.3 and 6.1.4 (multipart memory, admin changelist lookups, SQL injection in range and in lookups among them); Dependabot now proposes Python and npm package updates too (#335).
- A confirmed destruction's register line is tested: an issue with the destruction record as its document (#308).
- A RAT is accepted, grown and preserved only from day 14 of the lab's notice to SÚJB that names it, at the workplace it is handled; a workplace designated a reference or diagnostic laboratory holds a culture from a diagnostic sample without a notice for less than 30 days from its receipt. Ending a notice or a designation takes a reason. Notices and designations show on the permits page; Home lists RAT held without a notice and diagnostic cultures 14 days before their 30 days end (R-RAT-01 to R-RAT-04) (#181).
- The nightly mutation run reuses the test database between mutants: each had spent about 20 s building it again from the migrations, and the destructions area outgrew its job after #171. A tools test keeps every transactional test of an area marked slow, so none flushes the reused database. The shipment's register line is checked word for word: the recipient's name, seat and IČO, the delivery note and the note (#308).
- The VRAT and RAT register is kept in the app: a sheet per agent, book and workplace, a numbered line for every movement of its vials written as they move, an opening stock, signatures of the lab's register keepers with a second factor, corrections as new lines, and a CSV export per sheet. Labs record their workplaces and storage units name theirs (#171).
- The e2e run id takes six random bytes: with three, two specs could name their data alike about once in a thousand runs (#322).
- The nightly mutation run is green again: the full-width digit check renumbered three known survivors of the TOTP step in the baseline (#308).
- A lab permit covers the agents recorded with it and the most of each the lab may hold at one time, in the units of SÚJB's form. Accession, an added restriction, a passage, a revival and a preservation are refused for an agent no valid permit covers; a batch is refused when the vials held would exceed a quantity in pieces, and a quantity the app does not measure is confirmed by the person and kept in the batch's event. Permits recorded before cover nothing until staff record their agents in the admin. After a permit ends its agents are only shipped or destroyed. Home tells managers which permits have no agents, how many vials an expiring permit covers, and which strains' vials are held after their permit ended (#170).
- The last four areas of the nightly mutation run are triaged, so no survivor is left untriaged: of 131 survivors in risk groups, restrictions, loss reports and the two-person shipment, 100 are killed and 31 stay with their reasons. New tests check that a raise fits every box holding the strain, the entry a raise and a lowering proposal record, that only the strain's own active dual-use entry of the same agent holds a decree's restriction, the restriction events and the duplicate text, the loss report texts, its Czech day and one report per vial, and that each request awaiting confirmation finds its own preparation, a submitted request has nothing to withdraw, a pathogen is not prepared as exempt and the two-step events stay under the lab (#308).
- Date fields default to the Czech day and dates show as Czech days, the day the server dates losses, destructions and permits by: a browser in another zone, or a UTC machine after 23:00 in winter, filled a day the server refused (#317).
- The mutation run of the sign-in steps, the login limits and the audit writers keeps only survivors with their reasons: new tests check that a deactivated account or a changed password ends a password step, that the step keeps its surface and starts from nothing, that the pending step, a fresh second factor, a key challenge and an app set-up hold to their last second, the secure known-device cookie, the back-off cap, the one-second wait, the account's own counter, the refusal texts of the audit, a user actor recorded as a user, a personal field stored as changed, a batch's explicit reason and a new request id outside a request (#308).
- A TOTP code typed in full-width digits is refused as a wrong code instead of failing the sign-in with a server error (#308).
- The mutation run of the second factor keeps 19 of its 158 survivors, each with its reason: new tests check that a key answers only for its own person and either of their keys does, that a code two steps ahead, the code that enrolled the app and an app sealed with another key take no sign-in, that another person's key or recovery code is refused, the registration and sign-in options, a key's counter, name and transports, the recovery code format and every event of a factor or a reset with its lab, and that an inactive manager, a curator or a manager of another lab decides no reset (#308).
- The nightly mutation run proves the shipment too: exact refusal texts, the coolant bounds, the package, line and document events, a session with its checks immediate and the query count of a shipment; of 119 survivors 113 are killed and 6 stay with their reasons (#308).
- The mutation run of the request policy keeps 14 of its 119 survivors, each with its reason: every finding's sentence is checked word for word, and new tests check a depositor's yes and no on a use on request, an MTA accepted for another request, vials of a batch held after the approval, the kinds of a strain's restrictions in their order, the oldest permits a line goes out on, three lines adding up on one letter, a sending counted once per request and the gates' queries fixed whatever the number of lines (R-DIST-01, R-DIST-03, R-DIST-07, R-DIST-09, R-DIST-13, R-DIST-15, R-DIST-16) (Part of #308).
- The mutation run of the destruction record keeps 27 of its 174 survivors, each with its reason: every field error of a destruction is checked word for word, and new tests check the texts stored trimmed and up to their limit, a deactivated witness, the witness's access read to Prague's midnight, the quarantine permit that declares the method after its end and of two started the same day, only the lab's own quarantine permit, numbering per lab and year, a firm that outdates a record whose strain became a RAT, the places a confirmation closes and the strain and lab of its events (R-END-03, R-END-05 to R-END-09) (Part of #308).
- The mutation run of a request's decisions (approval, rejection, cancellation, deaccession) keeps 18 of its 164 survivors, each with its reason: its area also runs test_services, test_deaccession and test_concurrency, and new tests check each event's change and reason, each refusal's text, that only vials of the request's lab are reserved, that a deaccession cancels only the requests for its strain and that a cancellation locks only its own reservations (#308).
- The audit and the regulated services are mutation-tested every night, one job per area; a survivor outside the baseline fails the run and is listed in its summary. The first run checked 5,089 mutants and 977 survived, kept as not triaged (#308) (#239).
- Performance at collection scale (#71): `seed_scale` adds thousands of strains with placed vials through the services (5,000 strains and 50,000 vials in about 11 minutes, `audit_reconcile` clean); `tools/measure_scale.py` and a Playwright timing script measure the main screens; the CI job `scale` fails when a screen's query count grows from 50 to 500 strains or a screen takes over 1.5 s. The numbers are in docs/performance.md.
- The frontend has one format: Prettier 3.10.1 with a print width of 160, single quotes and no semicolons as before, run once over `src`, `e2e` and `tools`; `check.sh` fails on an unformatted file (`npm run format` fixes it) (#237).
- Shared building blocks in place of copies (#67): `useDialogSlot` for the open dialog and its focus return (11 copies), `placeError` and `REASON_HINT` in `lib/forms.ts` (3 and 7), `Section` and `Facts` in `components/DetailParts.tsx` (3 each), `day` and `today` in `lib/dates.ts` (9), `DetailUnavailable` for the loading, not found and error states of a detail page (4); every feature keeps its error mapper in `<feature>/<name>Errors.ts`. Behaviour, texts and focus handling unchanged.
- A manager imports a former catalogue from a CSV file: a check lists every row error and writes nothing, then the checked file is imported all or nothing with a reason. Each row is a deposit accepted through the services, a lab number is kept, any other number becomes the strain's former number, which search finds and the strain page shows (#70, R-KIND-12).
- A viewer opening the MTA templates or the new deposit page no longer sends the API a request for the templates it would refuse: the loaders ask for them only for curators and managers (#65).
- Frontend tests check what lists ask for (the strain of passages, batches and vials, the depositor search), who handles vials and manages strains for every role, the no-match and retry states their names promise, the MTA form refused to a curator and offered to a manager, a refresh counted only after the first load; the redirect sink walk scans the api folders of features and skips only the generated src/api (#65).
- A failing page load is fetched and reported once (no second fetch on mount), a server failure names its reference (the request id) to quote, the login page says when a session ended, and a security token that did not load before a write says so instead of a general failure (#43).
- Lab names are stored trimmed: the services trim them and the database refuses leading or trailing whitespace, so " Mycology" cannot pass as another lab (#40).
- The gunicorn access log names no client address (behind the proxy it was the proxy's, and the app's logs never name one), and writes JSON lines with `LOG_FORMAT=json` (#42).
- The audit events lose the actor's single-column index, which their (actor, time) index covers; dropped concurrently (#42).
- A test takes every app's migrations to zero and back on the test database, and another refuses a migration operation without its reverse (#42).
- The CI check job writes a summary of the pytest and Playwright results to the job page (#42).
- Paging or filtering a list no longer swaps in the router's pending screen when the server answers after a second: the page keeps its rows and the focused Next button. The loaders wait for a list on entering its page only (#292).
- CI runs are grouped by event and branch, so the nightly run no longer cancels the push run of a merge on develop; `check.sh` keeps it so (#252).
- The e2e test of the VRAT refusal picks its taxon with the keyboard and checks the field shows it: a click as the list appeared was lost now and then, and the form refused an empty taxon before the API was asked (#244).
- The daily anchor of the audit chains can use a qualified timestamp provider: an RFC 3161 client (rfc3161-client) keeps a token only when it verifies against the provider's roots, and `audit_chain_verify` checks every stored token again; production refuses the client without an https URL and roots (#283, R-AUDIT-04).
- gitleaks and the development database are pinned by version and digest, and the digest guard of `check.sh` also reads `check.sh`, the workflows and `compose.yaml` (#290).
- Superusers reset the second factor of a person in no lab in the admin: one proposes with a reason, another who is not that person confirms and sees the enrolment code once, either withdraws; staff who are not superusers see nothing of it (#285).
- e2e spec files name their data with `runId()`, the clock plus a random part: two files loaded in the same millisecond took the same id and one test found the other's deposit; a test refuses a spec that makes its own id from the clock (#288).
- Every sign-in takes a second factor: a security key (WebAuthn), an authenticator app (TOTP) or a single-use recovery code after the password. Accounts without one add it at their next sign-in with a manager's one-time enrolment code, sessions without it are signed out, the admin sends to the app's sign-in, both steps count in the login limits, and a lost factor is reset by two managers, never by the person (#176, R-ACCESS-03, R-ACCESS-04, R-ACCESS-05).
- Scheduled jobs and alerts: a `scheduler` service runs `backend/crontab` with supercronic (heartbeat, login counters, sessions, audit reconciliation, chain anchor), each job reports to Healthchecks through `tools/run_job.py`, the backups on the host report the same way, `sentry-sdk` ships for `ERROR_REPORTING_DSN`, `deploy/e2e-jobs.sh` checks it all, and `docs/runbook.md` covers start, stop, upgrade, rollback, secrets and every alert (#180).
- Backups with restic: `deploy/backup.sh` backs up the roles, the database and a manifest of row counts from one snapshot, daily and before every migrate, keeps 14 daily, 8 weekly and 12 monthly sets, checks the repository and the age of the newest set, and restores into an empty stack verified against the counts and the audit chains; `deploy/e2e-restore.sh` and a CI job prove the restore and its refusals, and docs/runbook.md has the schedule and the restore steps (#177).
- The CI jobs get time limits with room for a slow runner, measured: check 45, per-commit 40, audit 30 minutes; a slow runner had cancelled a green check at 30 (#280).
- The frontend builds and is tested on Node 26 LTS, and dependency update pull requests from Dependabot need no changelog line (#277).
- Releases: a tag vX.Y.Z on main builds both images, pushes them to GHCR, signs them with cosign keyless and publishes the notes, and `deploy/deploy.sh X.Y.Z` runs only images release.yml signed, rolling back to the running release when a step fails (#179).
- The schema endpoint answers signed-in users only, and a client's `X-Request-ID` is ignored unless `REQUEST_ID_FROM_PROXY` says a proxy in front sets it, so a client cannot choose the request id its audit rows carry (#41).
- The development stack publishes the database and the API on 127.0.0.1 only, and `check.sh` fails on a port in `compose.yaml` open beyond it (#261).
- The backend image is built from Python 3.14.10 pinned by digest, Dependabot proposes each new base image as a pull request, and `check.sh` fails on an unpinned base image (#262).
- A location grant is proposed by one manager and confirmed by another who neither proposed nor holds it, each with a reason, and reveals nothing before the confirmation; the database holds the same rules. Grants open before the change stay proposals until a second manager confirms them. The e2e check that the last manager stays runs in a lab of its own, E2E solo lab, so a temporary second manager of another spec cannot let the removal through, and the e2e specs accept the production CSRF cookie name (#267, R-MASK-06).
- A production stack for one host: `deploy/compose.yaml` with the database, the API and an nginx proxy (`frontend/Dockerfile`) that terminates TLS, serves the SPA with a CSP nonce per response and caps the body, `deploy/deploy.sh` to deploy and update, and the e2e suite once through it on CI (#178).
- The API reads multipart bodies only on the three views that take a file and JSON everywhere else, and refuses with 413 any body declared over 11 MB before reading it, whatever the proxy in front does (#41).
- A finding that asks for a manager and arises after a request was approved stops its preparation and shipment until a manager approves it again with a reason; the vials stay reserved, and who approved again does not confirm the shipment (#263, R-DIST-03).
- A JSON body nested deeper than 32 levels is refused with 400; one deep enough to exhaust the decoder ended as a server error (#41).
- The unused HTML renderer, its sanitiser (DOMPurify) and the unused external-open helper are gone, and the CSP now allows no Trusted Types policy at all, so no string can reach an HTML sink (#238).
- End-to-end tests run without retries on CI too, so a flaky test fails and is named instead of passing on its second try; none needed a retry in the last 15 CI runs (#236).
- Every Semgrep rule has a fixture of what it must and must not flag, and `check.sh` runs `semgrep --test` on them, so a rule that stops matching fails the check (#235).
- The three two-person proposals of a strain (lowering a risk group, ending a restriction, deaccessioning a regulated strain) share one set of steps in `strains.proposals`, and the strain services are split into a module per workflow (#234).
- Every service checks the actor's committed role through one `require_committed`, which refuses to run without the lab lock, and turns a violated constraint into its domain error through one `save_arbitrated`; the seven and eleven copies are gone (#232).
- The waiting items of the home overview no longer list a lab-page target that none of them used; the activity feed keeps its own (#228).
- The code risk report names a method with its class once, whichever order radon lists them in (#196).
- The last active superuser can no longer be deactivated, alone or with others, or lose the superuser flag, in the services and in the admin form, and two such changes at once leave one; erasing it was refused before (#225).
- A signed-in user who opens an unknown address directly keeps the top bar with the lab picker, the search and the account menu on the not-found page (#227).
- Which batches may go out is defined in a module of its own, so the strain and lineage selectors no longer import each other and no import waits inside a function (#229).
- A genus-wide entry of a list that a strain reaches only through a synonym of another genus is still suggested on the strain page, with the synonym named, but is no longer a disagreement in the Classification view; it still counts as naming a restriction the strain carries (#220, R-MATCH-01, R-MATCH-02, R-RISK-10).
- The frontend no longer calls the TanStack Query methods marked for removal (`prefetchQuery`, `ensureQueryData`, `fetchQuery`) nor the React type `FormEvent`, and the linter refuses any deprecated API from now on (#226).
- A frontend test no longer ends while a page it opened is still loading: the teardown waits for every router the test rendered, and fails the test by name when a navigation never ends. Five tests ended that way, and one of them failed a commit check once (#224).
- The development seed demonstrates a Union quarantine pest again: Fusarium circinatum in Mycology, read from its plant health list entry and at group 1 as the collection's own assessment, with a request that went out to a recorded isolation facility and one refused without it (#221, R-SEED-01, R-DIST-16).
- The common name of a virus in an official list ("Rift Valley fever virus") no longer reads as a genus, so an entry of decree 474/2002 Sb. or of the dual-use annex no longer reaches every taxon whose name starts with the same word; 6 and 13 such entries now suggest nothing (#242, R-LIST-03).
- The API checks the object of a detail action, its scope and the permission on it, before the action runs, so an action that never loads its object can no longer write anything first (#231).
- The box grid selector leaves the vial of a regulated strain out itself, so no caller can show it, and every read that masks decides by one definition of a regulated strain (#233, R-MASK-04).
- `./check.sh` fails when a function of the backend or the frontend scores over 10 on the code risk score, or when something could not be measured. A callback the coverage tool leaves out now adds its branches to the function that holds it. The functions that were over the limit came apart or got tests, among them the taxon rules, the lab authorisation, the classification read for the seeds and the printable VRAT access list, and an unused taxonomy selector went (#196).
- A shipment of a Union quarantine pest is refused, with no override, while the recipient has no recorded authorisation of an isolation facility: the Letter of Authority follows that authorisation and is no substitute for it (#197, R-DIST-16).
- The UN number of a shipment with a GMO line follows the strains' own recorded pathogenicity, never the GMO flag: a record of pathogenic to humans or animals forces UN 3373, a record of neither forces UN 3245, and an unknown pathogenicity leaves the class to the shipper with its basis, which the delivery note now carries (#197, R-SHIP-10, R-SHIP-02).
- The refusal that keeps a found vial of a strain whose material was destroyed out of use, and sends it to destruction, has its rule id in the compliance table and its tests carry it (#209, R-END-11).
- The development and e2e seeds hold real taxa and name list entry codes only: a script reads the taxon, the risk group, the entry pointer and the restrictions out of the official list data files, group 1 is used only for four standard laboratory organisms with a basis that says annex 7 does not list them, and the Classification view shows the reason recorded for a group that differs from its entry (#211, R-SEED-01, R-RISK-10).
- What the production settings refuse is a module a test can import, with tests for a weak secret, a secret listed in its own fallbacks, an open host list, the default admin path, the fake timestamp authority and a proxy without its addresses (#205).
- The four official lists of regulated agents live in the app, loaded from the data files by a command with their source, version date, fetch date and checksums, and no write of the app edits a list row (#169, R-LIST-01, R-LIST-02, R-LIST-03, R-LIST-04).
- A restriction points at the list entry it rests on, and a dual-use reference must be an entry code the current reading holds (#169, R-KIND-10).
- An entry of 1C351.a, .c, .e or 1C354 that is also a VRAT or a RAT requires that restriction, and the decree's restriction cannot end while the dual-use entry asks for it (#169, R-KIND-11).
- The lists suggest a classification for a strain, by taxon, accepted taxon, synonyms and genus-wide entries, never by a part of a name, and a person records a suggestion with a reason (#169, R-MATCH-01).
- Managers read, per lab, every strain whose classification differs from the current readings of the lists, computed on every read rather than stored (#169, R-MATCH-02).
- Every risk group says what it rests on, from the accession on, and may name the annex 7 entry it was read in. The words stay required even when an entry is named, because an agent the annex does not list is not thereby group 1 (#169, R-RISK-07, R-RISK-09).
- Every commit of a pull request is checked on its own runner, in parallel, instead of one at a time on one machine (#213).
- Frontend screens over the code risk limit come apart into named pieces and lookup tables, with the same accessible names and texts, and the conflict answers of the mutations that no test reached are tested (#203).
- The distribution screens come under the code risk limit: the dialogs share one error dispatch, the cross-field rules of a permit and a shipment are lists of small rules in the same order, and the conflict answers of the dialogs are tested (#203).

Everything below is the first development of the app. Nothing is released and no version is
tagged yet.

### Added

- Strain registry: a global taxon tree, an accession number per lab that is never reused, an
  identification history, risk groups, and restrictions of five kinds (#11, R-KIND-01 to
  R-KIND-09, R-RISK-01 to R-RISK-05).
- Lab authorisations: a SÚJB permit for highly risky agents and an ÚKZÚZ authorisation for
  quarantine pests, valid on Czech days, never deleted, and required before such a strain enters
  the lab (#11, R-PERMIT-01 to R-PERMIT-06).
- Permits screen per lab with each permit's issuer, reference, validity and status, what expires
  within 30 days first (#82, R-PERMIT-07).
- Deposit intake: depositors, access terms per deposit with every use decided, numbered MTA
  template versions with a checked SHA-256, and receipt, checking and the decision (#10, #12).
- The depositor's answer to a use left on request, recorded once with a note or the letter, which
  lets that line pass or rejects the request (#144).
- Storage hierarchy per lab: freezers, nitrogen tanks, racks and boxes, each root stating the
  highest risk group it may hold (#14).
- Batches and vials: subculture and revival passages, preservation batches with their method and
  purpose, vials with a label and an optional barcode, and their placement in boxes (#16).
- Box grid: a box's positions as a keyboard grid, with placing, moving and scanning a vial
  (#15, R-MASK-04).
- Several vials placed into one box in one step, all or nothing (#77).
- What a storage unit holds: boxes, vials and free positions per unit, and the organism on a box
  position (#80).
- Batch checks and release: identity, purity and viability checks as append-only rows, release
  only while the latest valid check of every kind passed (#17).
- Distribution requests: requesters with their recipient permits, the terms and the MTA pinned
  per line, one gate policy that blocks a line or asks a manager for a reason, and an approval
  that reserves named vials (#18, R-DIST-01 to R-DIST-13).
- Shipment of an approved request with its transport class, packing instruction, coolant, carrier
  and responsible person, with the gates run again on the Czech day of shipment (#88, R-DIST-14,
  R-SHIP-02, R-SHIP-04).
- Shipment documents written in the transaction that ships and kept as sent, with their SHA-256:
  a delivery note, an ABS sheet per line in scope, and a register entry with a handover protocol
  for each VRAT or RAT line (#90, R-SHIP-05 to R-SHIP-08).
- Where the reserved vials of a request lie, in the order of one walk through the storage (#143).
- Deaccession with a cause and a reason, settling the open requests, reservations and vials of the
  strain, and the final use a quarantine pest states when it leaves (#20, R-END-01, R-END-02).
- Destruction records: one strain's vials with the day, the method code and how the inactivation
  was verified, a second manager's confirmation for a regulated strain, a witness from the lab's
  VRAT access list for a VRAT, and an outside firm only after inactivation in the lab (#158,
  #160, R-END-03, R-END-05 to R-END-10).
- The police report of a lost VRAT or RAT vial, stated in the dialog with the section of the act
  and listed for managers until the day and the reference are recorded (#159, R-END-04).
- The lab's list of the people with access to its VRAT agents, with its history and a printable
  list for SÚJB (#167, R-ACCESS-01, R-ACCESS-02).
- Reveal log: which regulated vial each person revealed and when, for managers, filtered by Czech
  days and by person, and never the place (#83, R-MASK-05).
- Home: what waits for the signed-in person by role and lab, their labs with figures, recent
  activity and quick actions (#69).
- Vials by state on a manager's lab card (#81).
- Search from the top bar over strains, vials, deposits and requests, with an exact match opening
  at once (#76).
- Strain page by task: a header with the accession number, taxon, risk group, restrictions and
  status, and Overview, Material, Terms and History tabs with their own URLs (#19, #72).
- Strain list: the vials available for distribution per strain, as a column and a filter (#13).
- Strain filters by isolation source, country of origin and depositor (#84).
- The deposit a strain came from, on the strain page, for readers who may open deposits (#154).
- Growth conditions: media per lab, a temperature range and an atmosphere per strain, recorded
  again at each revival or subculture (#79).
- Labs and memberships with one role per lab (viewer, technician, curator, manager), and every
  lab-owned record scoped to the reader's labs (#9).
- App shell and visual base: navigation with a lab picker, sign-in and sign-out, light and dark
  schemes, status chips, and a layout that works at 320 px (#6, #7, #30).
- Audit trail: an event per write with its actor and reason, and a row trigger that records
  changes made past the application (#8).
- `docs/compliance.md`: every rule the app enforces about regulated material with its source, the
  quoted sentence, the code and the tests, the legal duties not enforced yet, and the questions
  put to SÚJB and ÚKZÚZ (#168).
- Data files of the official regulatory lists with a manifest naming each source, its version and
  its checksums, produced from the official texts and never edited by hand (#187, #201).
- Decision records for the domain model, the regulated-agent security level and the requirements
  a host must meet (#50, #198).
- `README.md` states what this is: a culture collection built to production quality as a
  simulation, with invented data and no review by a real collection or an authority (#2, #91).
- Development and end-to-end seed data per app, where a real taxon carries checked facts only
  (#56, #119, #121).
- Role walkthroughs: real tasks of the four roles walked in the browser and measured in steps,
  page loads and requests (#68).
- The checks every commit and every pull request runs: secrets, static analysis for known Django
  traps, migrations, deploy checks, the API contract, lint, types, tests, end to end, and a
  dependency audit daily and on a pull request that changes a lock file (#1, #4, #5, #132, #191,
  #192).
- This changelog, and a pull request that changes code adds its line to it (#206).

### Changed

- A strain is created only by accepting a deposit. The direct create endpoint and screen are gone
  (#12).
- A found vial of a strain whose material was destroyed can only go to destruction, never back
  into use (#150).
- The delivery note of a GMO line carries the words act 78/2004 Sb. § 11(1) asks for, with the
  category and the reference of the contained use (#173, R-SHIP-09).
- Distribution and lineage services are packages with one module per task, with the same public
  names and the same behaviour (#103).
- Frontend dependencies: react-hook-form 7.91, TanStack query and router, Vite above the three
  dev server advisories, oxlint 1.89, and filelock and certifi off their advisories (#109, #110,
  #131).

### Fixed

- A lab keeps at least one active manager: deactivation, batch deactivation and the admin form
  refuse the last one (#35).
- Sign-out says what happened: a 5xx, a network error or a CSRF 403 keeps the session, the caches
  and the page (#38).
- Accessibility: a focus ring on every control, one title per page and state, focus on the new
  page's heading after a navigation, and no sideways scroll at 320 px (#39).
- Screens keep their data, their open dialogs and typed text when a refresh fails, and a write
  refreshes what other features show (#63, #64).
- The deposit, request and strain lists keep the chosen filter when Search is pressed at once
  (#85).
- An invalid typed value stops the submit in every form with a number, date or code field, so no
  form saves the last valid value while the field shows an error (#111).
- One arrow key in a box grid renders the two cells that changed instead of all 81 (#128).
- Server errors shown on another field, the system setting for reduced motion followed, a prompt
  before the deposit form is left with unsaved changes, notices inside the shell, a failed box or
  taxon load that says so, and long lists saying how many rows are not listed (#66).
- An expiring lab permit on Home links to the lab's permits screen (#148).
- The register entry prints the request number people read and the requester's registered office,
  never the delivery address (#90).
- The production image runs `migrate` and serves the admin with its styles (#104).
- Sanitized HTML keeps `colspan` and `rowspan` (#3).
- Tests take the day in Czech time, read the day when they run, and hold one measured budget per
  suite, so a night run and a busy machine no longer fail them (#60).
- Role walkthroughs follow the app after the features and the seed data changed (#68, #82, #84).

### Security

- A risk group 4 agent is refused at accession and on every later change (#54, R-RISK-02).
- A restriction ends only by two people: a proposal and a confirmation by another manager (#105,
  R-KIND-07).
- Lowering a risk group takes two people, every risk group change names the basis of the new
  group, and a raise goes one step at a time (#174, R-RISK-03, R-RISK-06 to R-RISK-08).
- A regulated request ships in two steps by two people, and the confirmer is neither the approver
  nor the preparer (#89, R-SHIP-01).
- A confirmed proposal is refused at commit unless the strain left the collection or the
  restriction ended as the proposal said (#151, R-KIND-07, R-END-01).
- A regulated vial's location is masked in every answer, revealed only to a person holding a
  location grant, and each reveal is recorded before the location is read (#16, R-MASK-01 to
  R-MASK-03).
- A quarantine pest goes out only on a Letter of Authority the state of origin endorsed (#173,
  R-DIST-15).
- A requester's § 17a notice to SÚJB lets out only the agent it names (#173, R-DIST-05).
- A strain pathogenic to humans, animals or plants is not shipped as exempt, non-pathogenic
  (#173, R-SHIP-03).
- A GMO line ships as UN 3245 or UN 3373 with the basis the shipper states, never as exempt
  (#173, R-SHIP-02).
- The audit trail carries a hash chain written by the database with a daily qualified timestamp,
  and a command verifies both chains and their anchors from outside the application (#175,
  R-AUDIT-01 to R-AUDIT-05).
- The application runs as a database role that owns nothing and cannot truncate or alter, and the
  readiness check refuses to report ready otherwise (#34).
- No personal value enters an append-only audit row, and a person is erased to a tombstone (#37).
- Login limits per account and address with a doubling back-off and a known-device cookie, in
  place of a lock that shut out every other user of the account (#36).
- Django admin and the user commands write through the audited services, and a password change
  leaves a redacted marker, never the hash (#33).
- A list or a detail no longer loses its scope through an overridden `filter_queryset` (#3).
- gunicorn trusts `X-Forwarded-Proto` alone, so a client header passed on by the proxy cannot
  make a plain request https (#108).
- A redirect target is checked after it is built, so dot segments cannot turn a path into a
  protocol-relative URL (#38).
- A failed CSRF ask stops the write instead of sending it without a token (#66).
