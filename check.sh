#!/usr/bin/env bash
# Verification before every commit. Levels:
#   ./check.sh        secrets, static analysis and its rule tests, migrations, API contract, lint, types, tests and the
#                     code risk score of every function (both sides)
#   ./check.sh e2e    plus Playwright against the real API (backend running, test user seeded)
#   ./check.sh audit  only the known-vulnerability audit of Python and npm dependencies (network); it
#                     waits for no test, so a slow test run cannot stop it at night (#427)
#   ./check.sh backend|frontend [e2e]  one part of it, as CI runs them side by side (#416);
#                     e2e belongs to the frontend. Without a part, both run one after the other.
# Each failure says what to run to fix it.
set -euo pipefail
cd "$(dirname "$0")"
fail() { echo "FAILED: $1" >&2; exit 1; }
GITLEAKS_IMAGE=ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f
SEMGREP_IMAGE=semgrep/semgrep:1.179.0@sha256:93963d9295a366f59e4850127b1550400ee7b388f04fe144e4a1f6325d96e01b

# Every step belongs to a part, and the whole check is nothing but its parts in turn.
PARTS="backend frontend"
case "$*" in
  "" | e2e) parts=$PARTS level=$* ;;
  audit) parts= level=audit ;;
  backend | frontend) parts=$1 level= ;;
  "frontend e2e") parts=$1 level=$2 ;;
  *) fail "unknown arguments '$*': ./check.sh [e2e], ./check.sh backend, ./check.sh frontend [e2e] or ./check.sh audit" ;;
esac

# Secrets, static analysis, images, the workflow, and everything of backend/.
check_backend() {
  echo "== local ports"
  # The development stack publishes its ports on the loopback interface only (#261).
  open_ports=$(grep -nE '^ +ports:' compose.yaml | grep -vE 'ports: \["127\.0\.0\.1:[^",]+"\]' || true)
  [ -z "$open_ports" ] || fail "compose.yaml publishes a port beyond 127.0.0.1: $open_ports"

  echo "== secrets"
  if git rev-parse --git-dir >/dev/null 2>&1; then
    # In a linked worktree .git is a file that points into the main checkout's .git: mount that
    # directory too, at the same absolute paths, or gitleaks cannot open the repository.
    common=$(cd "$(git rev-parse --git-common-dir)" && pwd)
    # tracked changes, then staged ones (new files are only seen once staged; the hook scans staged)
    for mode in "" "--staged"; do
      out=$(docker run --rm -v "$PWD:$PWD" -v "$common:$common" -w "$PWD" "$GITLEAKS_IMAGE" \
        git --pre-commit $mode --no-banner --redact . 2>&1) \
        || fail "possible secret in uncommitted changes: run docker run --rm -v \"\$PWD:\$PWD\" -v \"$common:$common\" -w \"\$PWD\" $GITLEAKS_IMAGE git --pre-commit $mode --redact ."
      # gitleaks exits 0 when git fails, after scanning nothing: treat that as a failure.
      case "$out" in
        *"fatal:"* | *"not a git repository"*) fail "gitleaks could not read the git repository: $out" ;;
      esac
    done
  else
    echo "(not a git repository, skipped)"
  fi

  echo "== static analysis"
  # Rules for known Django and DRF traps (tools/semgrep). ERROR and WARNING fail, INFO findings
  # are review prompts and are not reported here. Only backend/ and the rules are mounted: in a
  # linked worktree .git points outside the mount, and Semgrep's git calls fail noisily.
  docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD/backend:/src:ro" \
    -v "$PWD/tools/semgrep:/rules:ro" -w /src "$SEMGREP_IMAGE" \
    semgrep scan --metrics=off --disable-version-check --quiet --error \
    --severity ERROR --severity WARNING --config /rules . \
    || fail "static analysis: fix the findings above, or mark one line with # nosemgrep: <rule-id> and the reason"
  # Every rule fires on its own fixture (tools/semgrep/<set>/<rule>.py: `# ruleid:` lines it must
  # flag, `# ok:` lines it must not), so a rule that stops matching, after a Semgrep upgrade for
  # example, fails here instead of passing in silence (#235).
  docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD/tools/semgrep:/rules:ro" -w /rules \
    "$SEMGREP_IMAGE" semgrep --test --metrics=off --disable-version-check --quiet /rules \
    || fail "Semgrep rule tests: a rule no longer fires as its fixture says (see above)"

  echo "== base images"
  # Every image the app is built from or runs is pinned by digest (#262, #178); stage names are not
  # images, and the production compose file names its own images by variable.
  for dockerfile in backend/Dockerfile frontend/Dockerfile; do
    stages=$(grep -oiE '^FROM .+ AS [a-z0-9_-]+' "$dockerfile" | awk '{print $NF}')
    unpinned=$(grep -iE '^FROM ' "$dockerfile" | awk '{print $2}' | grep -vxF -f <(printf '%s\n' $stages) | grep -v '@sha256:' || true)
    [ -z "$unpinned" ] || fail "$dockerfile takes an image without a digest: $unpinned"
    # A file fetched at build time (supercronic, #180) is checked against its checksum.
    unchecked=$(grep -iE '^ADD ' "$dockerfile" | grep -v -- '--checksum=sha256:' || true)
    [ -z "$unchecked" ] || fail "$dockerfile adds a file without a checksum: $unchecked"
  done
  unpinned=$(grep -E '^ +image: ' deploy/compose.yaml | grep -v '\${' | grep -v '@sha256:' || true)
  [ -z "$unpinned" ] || fail "deploy/compose.yaml runs an image without a digest: $unpinned"
  # The tools the deploy scripts run in containers (cosign, restic) are pinned the same way (#177).
  unpinned=$(grep -hE '^[A-Z_]+_IMAGE=' deploy/*.sh | grep -v '@sha256:' || true)
  [ -z "$unpinned" ] || fail "a script in deploy/ runs an image without a digest: $unpinned"
  # So are the tools of this check and of CI (gitleaks, Semgrep) and the development database (#290).
  unpinned=$({ grep -hE '^[A-Z_]+_IMAGE=' check.sh; grep -hE '^ +[A-Z_]+_IMAGE: ' .github/workflows/*.yml
    grep -E '^ +image: ' compose.yaml; } | grep -v '\${' | grep -v '@sha256:' || true)
  [ -z "$unpinned" ] || fail "check.sh, a workflow or compose.yaml takes an image without a digest: $unpinned"

  echo "== CI"
  # A gate nothing guards is a gate anyone can drop: the changelog job must stay (#206).
  grep -Eq '^  changelog:$' .github/workflows/ci.yml \
    || fail "ci.yml must keep the changelog job: a pull request that changes code adds its CHANGELOG.md line"
  # A step that pipes into tee takes tee's status under the default shell (#496): shell: bash.
  teed=$(awk '/^ +- name:/ { bash = 0 } /^ +shell: bash$/ { bash = 1 } /^ +run: .*\| *tee / && !bash { print FILENAME ":" FNR }' .github/workflows/*.yml)
  [ -z "$teed" ] || fail "a workflow step pipes into tee without shell: bash, so it cannot fail: $teed"
  # A nightly run nobody reads is no check (#427): each scheduled workflow ends in the alert job.
  for wf in ci mutation; do
    grep -Eq 'run: python3 backend/tools/nightly_alert\.py ' ".github/workflows/$wf.yml" \
      || fail "$wf.yml must end in the alert job (backend/tools/nightly_alert.py): a red night reaches nobody"
  done
  # A scheduled run must not cancel the push run a merge waits for (#252).
  grep -Eq '^  group: .*\$\{\{ github\.event_name \}\}' .github/workflows/ci.yml \
    || fail "ci.yml's concurrency group must name the event: a scheduled run cancelled a push run"

  # The pull request summary lists the test escapes a change approved (#432).
  grep -q 'escapes.py check --base-ref' .github/workflows/ci.yml \
    || fail "ci.yml must keep the test escapes step: it lists the escapes a pull request approved"

  echo "== test escapes"
  # Skips, suppressions and removed assertions in test files, against the maintainer's baseline
  # (#432). The host's Python: the scan covers backend and frontend.
  python3 backend/tools/escapes.py check \
    || fail "test escapes: remove the one named above; only the maintainer writes the baseline again (python3 backend/tools/escapes.py baseline)"

  echo "== backend"
  # The dev container writes caches into the ./backend bind mount: build it with the caller's uid.
  export APP_UID="${APP_UID:-$(id -u)}"
  docker compose up -d db >/dev/null || fail "the database did not start: docker compose logs db"
  # Each step stops the run with its own FAILED line. No `a && b` chains: set -e
  # ignores a failure inside one, so a ruff failure would skip mypy and leave the
  # exit code to pytest alone.
  # The tests create a database and roles: they connect as the owner, whatever role
  # the running API uses (the empty values select compose's defaults).
  BACKEND_DATABASE_URL='' DB_RUNTIME_ROLE_REQUIRED='' \
  docker compose run --rm -T -e DJANGO_SETTINGS_MODULE=config.settings.test -e PYTEST_ADDOPTS backend sh -c '
    set -eu
    fail() { echo "FAILED: $1" >&2; exit 1; }
    ruff format --check . || fail "ruff format: run ruff format ."
    ruff check . || fail "ruff check: fix the findings above (ruff check --fix applies the safe ones)"
    mypy . || fail "mypy: fix the type errors above"
    python manage.py makemigrations --check --dry-run >/dev/null || fail "models changed without a migration: run makemigrations"
    # --no-cache: a cached result reports warnings without failing, even with --warnings-as-errors.
    python manage.py lintmigrations --no-cache -q ok ignore --warnings-as-errors \
      || fail "risky migration (see above): split it into safe steps or mark it ignored with a reason"
    python manage.py spectacular --file /tmp/openapi.yml --validate --fail-on-warn \
      || fail "the API schema does not validate (see above)"
    cmp -s openapi.yml /tmp/openapi.yml || fail "API schema out of date: run ./sync-api.sh"
    # Production settings must load and pass the deploy checks (throwaway values, behind a TLS proxy).
    DJANGO_SETTINGS_MODULE=config.settings.production \
    DJANGO_SECRET_KEY="$(python -c "import secrets; print(secrets.token_urlsafe(64))")" \
    DJANGO_ALLOWED_HOSTS=app.example.com DJANGO_ADMIN_PATH=ops-check/ \
    DJANGO_BEHIND_TLS_PROXY=true DJANGO_TRUSTED_PROXIES=192.0.2.10 \
    MFA_SECRET_KEY="$(python -c "import secrets; print(secrets.token_urlsafe(64))")" \
    WEBAUTHN_ORIGINS=https://app.example.com WEBAUTHN_RP_ID=app.example.com \
    ERASURE_LIST=/var/lib/cultures/erasures/erasures.jsonl \
      python manage.py check --deploy --fail-level WARNING >/dev/null \
      || fail "production settings fail check --deploy: run it with DJANGO_SETTINGS_MODULE=config.settings.production"
    # The data file goes to /tmp: the working directory is the bind mount of ./backend.
    COVERAGE_FILE=/tmp/.coverage coverage run --source=. -m pytest -q -p no:cacheprovider || fail "pytest: tests failed (see above)"
    # The code risk score (#196): no function over 10, and nothing left unmeasured.
    COVERAGE_FILE=/tmp/.coverage coverage json -q -o /tmp/py-coverage.json
    radon cc -j /app > /tmp/py-radon.json
    python tools/crap.py --py-coverage /tmp/py-coverage.json --py-radon /tmp/py-radon.json --top 5 --gate 10 \
      || fail "code risk: the function named above scores over 10 or was not measured; cover its branches with tests or split it (CONTRIBUTING.md)"
  '
}

# Everything of frontend/, and with e2e Playwright against the running API.
check_frontend() {
  echo "== frontend"
  (
    cd frontend
    # The generator pinned in package.json (npm run api:types uses the same one).
    npx openapi-typescript ../backend/openapi.yml -o /tmp/schema.d.ts >/dev/null 2>&1 \
      || fail "openapi-typescript could not read backend/openapi.yml: run npm ci, then ./sync-api.sh"
    cmp -s src/api/schema.d.ts /tmp/schema.d.ts || fail "TypeScript API types out of date: run ./sync-api.sh"
    # npm run check, with the coverage the code risk score needs (#196).
    # One format for the frontend (#237): Prettier, print width 160 (.prettierrc.json).
    npm run format:check || fail "unformatted files: run (cd frontend && npm run format)"
    npm run typecheck || fail "tsc: fix the type errors above"
    npm run lint || fail "oxlint: fix the findings above"
    risk=$(mktemp -d)
    npx vitest run --coverage.enabled --coverage.provider=v8 --coverage.reporter=json \
      --coverage.include='src/**' --coverage.reportsDirectory="$risk/coverage" \
      || fail "vitest: tests failed (see above)"
    printf '{"rules":{"complexity":["warn",{"max":1}]}}' > "$risk/oxlint.json"
    npx oxlint -c "$risk/oxlint.json" -f json src > "$risk/complexity.json" || true
    python3 ../backend/tools/crap.py --ts-coverage "$risk/coverage/coverage-final.json" \
      --ts-complexity "$risk/complexity.json" --ts-root "$PWD" --top 5 --gate 10 \
      || fail "code risk: the function named above scores over 10 or was not measured; cover its branches with tests or split it (CONTRIBUTING.md)"
    rm -rf "$risk"
    if [ "$level" = "e2e" ]; then npx playwright test || fail "Playwright e2e (see above)"; fi
  )
}

# Both audits run, so a finding in one does not hide the other.
audit() {
  local found=""
  echo "== Python dependencies"
  APP_UID="${APP_UID:-$(id -u)}" docker compose run --rm -T --no-deps backend pip-audit || found="Python"
  echo "== npm dependencies"
  (cd frontend && npm audit --audit-level=high) || found="${found:+$found and }npm"
  [ -z "$found" ] || fail "vulnerable $found dependency, or the audit could not run (see above)"
  echo "audit passed"
}

echo "== parts"
# CI must run every part, for the branch and for each commit (#416). Every part looks, so a part
# dropped from ci.yml is reported by the one that is left.
defined=$(compgen -A function check_ | sort | sed 's/^check_//' | xargs)
[ "$defined" = "$PARTS" ] || fail "check.sh defines the parts '$defined' and runs '$PARTS'"
ci_job() { awk -v job="  $1:" '/^  [a-z0-9-]+:$/ { on = ($0 == job) } on && !/^ *#/' .github/workflows/ci.yml; }
ci_has() { grep -qxE "$2" <<< "$(ci_job "$1")" || fail "ci.yml, job $1: $3"; }
ci_has check ' +(- )?run: \./check\.sh backend' "it must run ./check.sh backend"
ci_has frontend ' +(- )?run: \./check\.sh frontend e2e' "it must run ./check.sh frontend e2e"
ci_has per-commit " +part: \\[${PARTS// /, }\\]" "its matrix must hold every part: [${PARTS// /, }]"
ci_has per-commit ' +(- )?run: \./check\.sh \$\{\{ matrix\.part \}\}' "it must run ./check.sh on the part of its matrix"
# The e2e tests must meet the API as the runtime role (ADR 0005), as production runs it.
ci_has frontend ' +tools/up-with-runtime-role\.sh *' "it must start the API with tools/up-with-runtime-role.sh before the e2e tests"
# Nothing else looks for a new advisory on code that does not change (#427).
ci_has audit ' +(- )?run: \./check\.sh audit' "it must run ./check.sh audit"

if [ "$level" = "audit" ]; then audit; exit; fi
for part in $parts; do "check_$part"; done
if [ "$parts" = "$PARTS" ]; then echo "all checks passed"; else echo "$parts checks passed"; fi
