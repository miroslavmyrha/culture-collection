# Contributing

## Branches
| Branch | From | Into | Purpose |
|---|---|---|---|
| `main` | | | released code, tagged `vX.Y.Z`, protected |
| `develop` | `main` | | integration branch, default, protected |
| `feature/#<issue>-<description>` | `develop` | `develop` | new functionality |
| `fix/#<issue>-<description>` | `develop` | `develop` | bug fix |
| `release/<x.y.z>` | `develop` | `main` and `develop` | release preparation |
| `hotfix/#<issue>-<description>` | `main` | `main` and `develop` | urgent production fix |

Descriptions are lowercase words joined by hyphens. Every change starts with an issue.

## Commits
`<type>(#<issue>) - <description>`, type is one of `feat`, `refactor`, `fix`, `chore`, `test`.
Example: `feat(#10) - add sample intake form`.

## Pull requests
- Target `develop` (releases and hotfixes target `main`).
- Title like a commit message, body: one sentence and `Closes #<issue>`.
- `./check.sh` passes before pushing; run `./check.sh e2e` for critical paths.
- A pull request that changes code adds its line to `CHANGELOG.md`, and an entry that changes a
  regulated rule names that rule's id from `docs/compliance.md`.

## Code risk score
`./check.sh` scores every function, backend and frontend, with
`complexity^2 * (1 - coverage)^3 + complexity` (`backend/tools/crap.py`, #196) and fails when one
scores over 10. A fully covered function passes up to complexity 10, an untested one only up to
2, so a third branch asks for a test. The limit came from the measured distribution: on
2026-11-08 the quartiles were 1 to 3 and 4.2% of the functions were over 10. There is no list of
excused functions. Over the limit, cover the branches with tests or split the function: a flat
dispatch of codes becomes a table, a component with many JSX branches comes apart into named
pieces. The check also fails on anything it could not measure, a file with no coverage data or
a complexity that lands on no function.

What it cannot see: coverage comes from the unit tests only, so code that only the e2e suite
runs reads as untested. Every function over the limit on 2026-11-08 was brought under it by unit
tests or a split, none needed e2e coverage, so e2e coverage is not merged in.

## Test escapes
A test can pass without checking: a skip, an xfail, an `.only`, a todo, a type or lint
suppression, a coverage pragma, a removed assertion or a deleted test file. `./check.sh` counts
them per test file (`backend/tools/escapes.py`, #432) against `test-escapes.json` and fails on a
new one, on fewer assertions than recorded, and on a count that went down. More assertions pass.
Remove the escape, or, when it is right, the maintainer writes the baseline again
(`python3 backend/tools/escapes.py baseline`) and the diff of `test-escapes.json` shows it.
A contributor never rewrites the baseline to make a check pass. In a pull request the `check`
job lists every escape the baseline gained against the base. `python3 backend/tools/escapes.py
list` prints them all with their lines.

GitHub refuses to merge into `develop` or `main` until these jobs of the pull request are green,
for the maintainer too: `check` (secrets, static analysis and the backend), `frontend` (with the
Playwright suite), `changelog`, `commits`, `locks`, `production`, `rollback`, `restore`, `scale`
and `jobs` (#495). `per-commit` runs each commit alone and cannot be required by name, since its
name carries the commit.

## Releases
1. `release/<x.y.z>` from `develop`; only version bumps and release fixes.
2. Pull request into `main`; after merge tag `v<x.y.z>` on `main`.
3. Merge `main` back into `develop`.

Hotfixes follow the same path from `main`.

## Hooks
`tools/install-hooks.sh` installs:
- pre-commit: secrets in staged changes, then `./check.sh`
- commit-msg: the commit message format
- pre-push: the branch name format

## Decision records
One decision per file in `docs/decisions/` (ADR rules: the adr skill). ADR 0009 keeps its
amendments and addenda apart from the decision: a new one is a new file
`docs/decisions/0009/YYYY-MM-DD-<first issue>-<short slug>.md` plus one line in the
"Amendments" index of `0009-regulated-agents-and-security-level.md`, in date order. It is never
appended to the decision file, because parallel branches would conflict there.
