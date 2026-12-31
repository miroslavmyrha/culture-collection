# culture-collection

A simulation, not a production application: no collection runs it, the data is invented, and nobody from a real collection or an authority has reviewed it. It is built to the quality of one that would run in production: security, audit trail, tests and deployment are part of the scope, not an afterthought. It started as a project for learning React. The domain is a culture collection: microbial strains, their storage, preservation and distribution, with a Django + DRF API (`backend/`) and a React + TypeScript SPA (`frontend/`).

## Contributing
Git flow, branch names, commit messages and releases: [CONTRIBUTING.md](CONTRIBUTING.md).

## Run
```bash
# If `id -u` is not 1000, export APP_UID=$(id -u) first: the container writes in ./backend.
docker compose up -d                 # PostgreSQL + API on :8000 (BACKEND_PORT, DB_PORT to change), creates the cache table
docker compose exec backend python manage.py migrate
docker compose exec backend python manage.py createsuperuser
cd frontend && npm install && npm run dev   # SPA on :5173, /api proxied to the backend
```
Set `VITE_API_PROXY` when the backend is not on `http://localhost:8000`.

The API above connects as the table owner. To run it the way production does, with the
database roles of ADR 0005 (migrations as `cultures_migration`, the API as the runtime
role `cultures_app`, `/readyz` checking that it owns nothing):
```bash
tools/up-with-runtime-role.sh        # idempotent, and how CI runs the e2e suite
docker compose up -d backend         # back to the owner
```

## Development data
To click through the app with more than an empty lab, fill the local database:
```bash
docker compose exec -e DEV_PASSWORD='dev correct horse battery' backend python manage.py seed_dev
```
It creates, all through the services and the audit trail:
- four labs: Bacteriology (BAC), Mycology (MYC), Regulated agents (REG) and
  Environmental isolates (ENV), each with a manager, a curator, a technician and a
  viewer (`bac-manager`, `bac-curator`, ...);
- `dev-admin` (staff and superuser, for Django admin), `dev-two-labs` (curator of BAC,
  viewer of MYC), `dev-no-lab` and `dev-inactive` (deactivated). Every user has the
  password from `DEV_PASSWORD` (or `--password`), and the command prints the logins;
- permits with invented references: MYC holds a valid ÚKZÚZ permit and an ended one, REG
  a valid SÚJB permit, ENV only an expired SÚJB permit, so a VRAT strain is refused there;
- taxa: real bacteria and fungi with their authorities, synonyms and NCBI ids;
- strains of real taxa: some reclassified, some restricted. The seed names list entry codes
  only, and `backend/cultures/biosafety/entry_seed.py` reads the taxon, the risk group and the
  restrictions out of the official list data files. Group 1 strains are the standard laboratory
  organisms, with a basis that says annex 7 does not list them;
- three box types and a storage tree per lab: freezers and LN2 tanks with racks and
  boxes. REG has a box capped below its freezer's risk group, ENV a freezer out of service.

`backend/cultures/strains/management/commands/seed_dev.json` holds the box types, labs,
storage, taxa and strains, with the source of every fact about a real organism (LPSN, Index Fungorum, NCBI
Taxonomy, nařízení vlády 361/2007 Sb. Příloha 7 and the DSMZ catalogue for risk groups).

A second run finds what exists and changes nothing. It runs only with DEBUG on and the
development settings (`config.settings.local`), so never in production. It also refuses a
database that holds a lab neither it nor `seed_e2e` created. `--force` adds the data next
to such labs. It can run before or after `seed_e2e`.

The rules about regulated material (VRAT, RAT, dual-use, quarantine pests, GMOs, risk groups),
each with the law it rests on, the code and the tests, the legal duties not enforced yet and the
questions still open with the authorities: [docs/compliance.md](docs/compliance.md).

## Importing a former catalogue
A manager moves a lab's existing catalogue in from Strains, Import a catalogue (#70):
- download the template (CSV UTF-8, one row per strain, at most 2000 rows and 2 MB);
- check the file: every row is tried through the services and rolled back, and every error is
  listed by line and column;
- import the file that was checked, with a reason: all rows or none, one audit event with the
  file's SHA-256.

Each row is a deposit from a depositor already in the lab, received, checked and accepted, so
passage 0 comes from it. The taxon, the MTA and the list entries must exist too. A number of the
form `<lab code> <number>` is kept and the counter moves past it. Any other number is kept as
the former number, which strain search finds, and the strain gets the next number. Missing terms
are the safe ones: every use on request, ABS scope unknown. The rule: R-KIND-12.

## Check
```bash
tools/install-hooks.sh   # once per clone: secrets + ./check.sh, commit message and branch name checks
./check.sh               # secrets, static analysis (tools/semgrep), migrations, API contract, lint, types, tests
./check.sh e2e           # plus Playwright against the real API (backend running, seeded below)
./check.sh audit         # only pip-audit and npm audit (network)
./check.sh backend       # one part alone, or frontend: CI runs the two side by side
```

The audit and the regulated services are mutation-tested every night (the Mutation workflow, one
job per area of `backend/tools/mutation.py`); its summary lists any survivor outside
`backend/tools/mutation_baseline.toml`. Only a green area proves its tests that night: a red one
has a survivor nobody triaged, or failed before its first mutant and checked nothing (#391), and a
red run opens an issue (#427). Run one area from the Actions tab, or here with
`docker compose run --rm -T backend python tools/mutation.py run <area>`.
The e2e tests sign in as `e2e-user`, who manages the lab "E2E lab". Seed it the way CI does,
and again after a failed run (it resets what the tests change):
```bash
docker compose exec -e E2E_PASSWORD='e2e correct horse battery' backend python manage.py seed_e2e
```

Role walkthroughs (on demand, not part of `./check.sh`): each role's daily tasks performed in
the browser and measured (steps, page loads, requests, time), against the data of `seed_dev`.
The table per role lands in `frontend/test-results/walkthroughs/summary.md`. Findings:
`docs/walkthroughs/`.
```bash
cd frontend && DEV_PASSWORD='dev correct horse battery' npm run walkthroughs
```

## API contract
After changing the backend API run `./sync-api.sh` (regenerates openapi.yml and the TypeScript types); `./check.sh` fails while they are stale.

## Production image
`backend/Dockerfile` builds the runtime image by default: production dependencies
only (`uv sync --locked --no-dev`), code owned by root and read-only for the app
user (uid 10001), static files collected at build and served by the app itself
(WhiteNoise, hashed names, far-future cache), gunicorn configured from
`GUNICORN_*` variables (`backend/gunicorn.conf.py`). Compose uses the `dev` target.
The proxy sends `/static/` to the app with the admin path: the admin's pages load
their CSS and JS from there, under their own CSP (`ADMIN_CSP`).

```bash
docker build -t cultures-api backend
docker run --read-only --tmpfs /tmp -p 8000:8000 --env-file prod.env cultures-api
```

### One host: deploy/
`deploy/compose.yaml` runs the database, the API, the proxy and the scheduler of the jobs on one Linux host (ADR 0009
hosting). The proxy (`frontend/Dockerfile`, nginx) terminates TLS, serves the SPA with a fresh
CSP nonce per response, passes `/api`, `/static` and the admin path to gunicorn with
`X-Forwarded-For` and `X-Request-ID`, and caps the body at 11 MB. Only the proxy publishes
ports, the database network is internal, every container drops its capabilities, and the API
and the proxy run read-only.

1. `cp deploy/.env.example deploy/.env` and fill it in.
2. `deploy/deploy.sh secrets` writes random secrets to `deploy/secrets/` (the folder mode 700, the
   files 644 so the containers read them), the restic password of the backups among them. Keep
   a copy off the host: without it no backup can be read.
3. Put `fullchain.pem` and `privkey.pem` in `deploy/certs/` (or `TLS_DIR`), readable by uid
   101. Renew them outside the stack (certbot on the host, an institution's CA), then
   `docker compose -f deploy/compose.yaml exec proxy nginx -s reload`.
4. `RESTIC_REPOSITORY` in `deploy/.env`, then `deploy/backup.sh init` (once): the backups,
   [docs/runbook.md](docs/runbook.md).
5. `deploy/deploy.sh X.Y.Z` deploys a release (below): it verifies both images' signatures,
   pulls them by digest, creates the roles, takes the backup before migrate (`deploy/backup.sh`), migrates
   as the migration role and starts the API as the runtime role, then the proxy and the
   scheduler. The same
   command deploys an update. `deploy/deploy.sh` without a version builds both images on the
   host instead (trials, e2e), with no signature and no rollback.

`deploy/e2e-production.sh` runs the e2e suite once through this stack with a self-signed
certificate and throwaway secrets; `deploy/e2e-rollback.sh` deploys a release, then one whose
proxy never turns healthy, and checks that the first one runs again; `deploy/e2e-restore.sh`
backs the stack up, restores it into a second one and verifies it; `deploy/e2e-jobs.sh` runs
every scheduled job against a Healthchecks stand-in. CI runs all four on every pull request.

### Scheduled jobs and alerts
The `scheduler` service runs `backend/crontab` with supercronic, from the API's image: a
heartbeat every five minutes (the API ready, the proxy serving the app), the login counters
hourly, expired sessions, the audit reconciliation and the anchor of the audit chains daily.
Each job reports to Healthchecks (`deploy/secrets/healthchecks_ping_url`), which emails when a
job fails or its ping does not come. Application errors go to `ERROR_REPORTING_DSN` (Sentry or
GlitchTip). The checks to create, what each alert means and what to do:
[docs/runbook.md](docs/runbook.md).

### Backups
`deploy/backup.sh` backs the database up with restic: daily, before every migrate, with a daily
check, 14 daily, 8 weekly and 12 monthly sets kept, restored into a stack of its own and
verified against the row counts and the audit chains. Schedule, restore steps and the
quarterly drill: [docs/runbook.md](docs/runbook.md).

### Release and rollback
A release is cut from main, on Mirek's word:
1. Move the Unreleased lines of `CHANGELOG.md` under `## [X.Y.Z] - YYYY-MM-DD` (SemVer, 0.x
   until the pilot), merge develop into main.
2. Tag the merge `vX.Y.Z` on main and push the tag. `.github/workflows/release.yml` refuses a
   tag that is not on main or has no changelog section. It builds both images, pushes
   `ghcr.io/miroslavmyrha/culture-collection-backend:X.Y.Z` and `-proxy:X.Y.Z`, signs each by
   digest with cosign keyless, and publishes the release with the changelog section, the
   Dependabot updates since the previous tag (`backend/tools/release_notes.py`) and both
   digests. The two packages must be public on GHCR, or the host logs in first.
3. On the host: `deploy/deploy.sh X.Y.Z`. It runs nothing that release.yml of this repository
   did not sign on the tag `vX.Y.Z`.

`deploy/state/current` names the running release and its image digests, `previous` the one
before. A release whose step fails (roles, the backup, migrate, an API or proxy that does not
turn healthy in 180 s) is replaced by the running one again, and the script exits non-zero
naming the step. The rollback restores images only: migrations go forward only, and the
migration linter of `check.sh` refuses one the previous release could not run on, so the
previous release works on the new schema. A bad migration itself is undone by restoring the
backup taken before it. To go back to an older release on purpose, deploy it:
`deploy/deploy.sh <older version>`.

### Database roles (once per database)
The app never connects as the owner of its tables (ADR 0005). As a superuser, or the
database owner with CREATEROLE, create the roles and their privileges, then set the
two login passwords:
```bash
DATABASE_URL=postgres://<admin>@<host>/<db> python manage.py db_roles
psql ... -c '\password cultures_migration' -c '\password cultures_app'
```
`cultures_audit` (NOLOGIN) owns the audit tables and trigger functions,
`cultures_migration` runs migrations and owns the other tables, `cultures_app` is what
the app connects as: no TRUNCATE, ALTER or TRIGGER anywhere, only SELECT and INSERT on
the audit events, only SELECT on the row changes. Other names: `DB_AUDIT_OWNER_ROLE`,
`DB_MIGRATION_ROLE`, `DB_RUNTIME_ROLE` (set them for every step below). Run `db_roles`
again after `backend/cultures/audit/roles.py` changes. It is idempotent.

### Deploy steps, in order
1. With the new image and the real production environment of the app:
   `python manage.py check --deploy --fail-level WARNING`.
2. As the migration role, with a lock timeout so a long query cannot queue traffic
   behind a migration:
   `PGOPTIONS='-c lock_timeout=5s' DB_APPLICATION_NAME=cultures-migrate DATABASE_URL=<cultures_migration> python manage.py migrate`,
   then `python manage.py createcachetable` the same way. The end of `migrate` prints
   "Database roles: audit objects owned by cultures_audit ...": it gives new audit
   tables and functions to the audit owner and resets the app's grants. If it prints
   "privileges unchanged", migrate ran as the wrong role.
3. Start the new image with `DATABASE_URL=<cultures_app>`. `/readyz` answers 503 with
   `runtime_role` while the app connects as a role that owns a table or may TRUNCATE
   one (`DB_RUNTIME_ROLE_REQUIRED`, on by default in production).

Probes: `/healthz` (liveness, no dependencies) and `/readyz` (database, cache, no
unapplied migrations, the runtime role; 503 lists the failing checks). Both answer any
Host header, so a probe can use the pod IP.

### Audit reconciliation (scheduled)
Once a day, as `cultures_app` (it only reads):
`python manage.py audit_reconcile --since 25h`. It prints row changes that no service
event explains (a write from psql, a script or a forgotten `QuerySet.update()`) and
exits 1 when there is one. Alert on the exit code. Changes next to a system actor's
event, such as a data migration in `migration_audit()`, are printed as `known` and do
not fail it. Examples: cron `17 6 * * * ... audit_reconcile --since 25h || alert`, a
systemd timer, or a Kubernetes CronJob with the image and the app's environment.

### Second factor (#176)
Every sign-in takes two steps: the password, then a security key (WebAuthn), an authenticator
app (TOTP) or a recovery code. An account without a factor adds one after its password and a
one-time enrolment code from a manager of its lab (the password alone never gets in), and gets
ten recovery codes shown once. The admin has no login of its own: it sends to the
app's sign-in. Production needs `MFA_SECRET_KEY` (or `_FILE`, `deploy/deploy.sh secrets`
writes it), `WEBAUTHN_ORIGINS` (the https origins) and `WEBAUTHN_RP_ID` (the host keys bind
to). A lost factor: docs/runbook.md; for a person in no lab, two superusers reset it on the
user's admin page ("Second factor", #285). seed_dev and seed_e2e give their users an authenticator
app with a known secret (`DEV_TOTP_SECRET`, `E2E_TOTP_SECRET`).

### Login limits
Failed logins are counted per account and address, per address and per account
(ADR 0007, `backend/cultures/users/login_limits.py`). No account is ever locked for
everyone: while an account is under attack, a browser that signed in to it before still
may. Every failure and refusal logs a `login_failed` line (account reference, address
bucket, `surface` api or admin, `outcome`, request id), never the typed name, and an
account going under attack is an audit event. The user admin shows an account's
"Failed logins", and staff end the wait with "Clear login limits" and a reason (an
audit event). Once an hour, as `cultures_app`:
`python manage.py prune_login_failures` deletes ended counters, so a flood of made-up
names does not stay in the table.

Required environment: `DJANGO_SECRET_KEY` (or `DJANGO_SECRET_KEY_FILE`), `DATABASE_URL`
(or `DATABASE_URL_FILE`, the runtime role for the app), `DJANGO_ALLOWED_HOSTS`, `DJANGO_ADMIN_PATH` (not the default).
Behind a TLS proxy: `DJANGO_BEHIND_TLS_PROXY=true` and `DJANGO_TRUSTED_PROXIES`, the
proxies' addresses or networks, comma separated (`10.0.0.5` or `10.0.0.0/24`). The app
reads `X-Forwarded-For` only on a request that comes from one of them, from the right,
up to the first address not in the list; gunicorn takes the same list as
`forwarded_allow_ips`. Each proxy must append the address it saw (nginx
`proxy_add_x_forwarded_for`, plain addresses without ports): a hop that is not an
address ends the walk at the last trusted one. `DJANGO_NUM_PROXIES` and `GUNICORN_FORWARDED_ALLOW_IPS` are gone, and startup refuses
them. Optional: `DJANGO_SECRET_KEY_FALLBACKS` (key rotation), `LOG_FORMAT=json` (the gunicorn access log too, with no client address),
`ERROR_REPORTING_DSN` (Sentry or GlitchTip), `DB_RUNTIME_ROLE_REQUIRED=false` (only
where the host gives the app no second role), `THROTTLE_*`, `LOGIN_PAIR_*`,
`LOGIN_ADDRESS_*`, `LOGIN_ACCOUNT_*` (`backend/config/settings/base.py`),
`DATA_UPLOAD_MAX_MEMORY_SIZE`, `AUDIT_TIMESTAMP_*` (the qualified timestamp provider, docs/runbook.md), `REQUEST_MAX_BYTES`, `REQUEST_ID_FROM_PROXY=true` (only when
the proxy sets `X-Request-ID` on every request and drops the client's; otherwise the app makes
its own id). Startup refuses unsafe values; `./check.sh` runs `check --deploy` with production
settings.

The app refuses a body declared over `REQUEST_MAX_BYTES` (11 MB); the proxy caps it too
(`client_max_body_size`) as the outer line. The schema endpoint `/api/v1/schema/` answers
signed-in users only; `backend/openapi.yml` is the public copy.
