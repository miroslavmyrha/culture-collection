"""The nightly mutation run over the audit and the regulated services (#239, ADR 0005).

python tools/mutation.py run AREA [--max-children N] [--summary FILE]
    writes setup.cfg for the area, runs mutmut, lists the mutants that were not killed and
    compares them with tools/mutation_baseline.toml. Exit 1 when a mutant outside the baseline
    survived: a test that stopped proving its rule is a finding. A baseline entry that is now
    killed is reported, not failed: remove it.
python tools/mutation.py areas
    prints the area names, one a line (the workflow's matrix reads them).

Each area mutates its own files and runs only its own focused tests, without the slow ones
(threads and real transactions do not fit mutmut's forked runs), so one area fits a runner.
Mutant names carry their function and a number: when a function changes, its baseline entries
are rewritten from the next run's list, each with its reason.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TypeGuard

BACKEND = Path(__file__).resolve().parent.parent
BASELINE = BACKEND / "tools" / "mutation_baseline.toml"
# mutmut through the running interpreter: no PATH lookup.
MUTMUT = (sys.executable, "-m", "mutmut")
NOT_KILLED = frozenset({"survived", "no tests", "suspicious"})


@dataclass(frozen=True)
class Area:
    sources: tuple[str, ...]
    tests: tuple[str, ...]
    # Tests that read a module's own functions: mutmut adds its trampolines there, so they fail
    # before any mutant runs. They are proofs of structure, not of behaviour.
    deselect: tuple[str, ...] = ()


def _tests(app: str, *names: str) -> tuple[str, ...]:
    return tuple(f"cultures/{app}/tests/{name}" for name in names)


GROUPS: dict[str, Area] = {
    "audit": Area(
        ("cultures/audit/events.py", "cultures/audit/context.py"),
        _tests(
            "audit",
            "test_events.py",
            "test_request.py",
            "test_row_changes.py",
            "test_append_only.py",
            "test_claims.py",
            "test_strain_root.py",
        ),
    ),
    "distribution": Area(
        (
            "cultures/distribution/policy.py",
            "cultures/distribution/services/shipment.py",
            "cultures/distribution/services/two_person.py",
            "cultures/distribution/services/decisions.py",
        ),
        _tests(
            "distribution",
            "test_policy.py",
            "test_shipment.py",
            "test_two_person.py",
            "test_approve_again.py",
            "test_request_states.py",
        ),
    ),
    "lineage": Area(
        ("cultures/lineage/services/destructions.py", "cultures/lineage/services/losses.py"),
        _tests(
            "lineage", "test_destructions.py", "test_destruction_guards.py", "test_loss_reports.py"
        ),
    ),
    "strains": Area(
        ("cultures/strains/services/risk_group.py", "cultures/strains/services/restrictions.py"),
        _tests(
            "strains",
            "test_risk_group_basis.py",
            "test_risk_group_proposals.py",
            "test_end_proposals.py",
            "test_services.py",
        ),
        deselect=(
            "cultures/strains/tests/test_services.py"
            "::test_every_public_strain_service_has_a_strain_id_scenario",
        ),
    ),
    "users": Area(
        ("cultures/users/factors.py", "cultures/users/login_limits.py", "cultures/users/signin.py"),
        _tests(
            "users",
            "test_second_factor.py",
            "test_enrolment_code.py",
            "test_factor_reset.py",
            "test_login_limits.py",
            "test_auth.py",
        ),
    ),
}


# Tests one source's area runs beside its group's: they reach that source, and in the group
# they would slow its other areas (distribution-policy ran 162 of its 250 minutes, 2026-11-25).
EXTRA: dict[str, Area] = {
    "cultures/distribution/services/decisions.py": Area(
        (),
        _tests("distribution", "test_services.py", "test_deaccession.py", "test_concurrency.py"),
        deselect=(
            "cultures/distribution/tests/test_services.py::test_every_service_has_a_scenario_here",
        ),
    ),
    # The events of a sign-in and a sign-out, and a sign-in beside a factor reset (#461, #435).
    "cultures/users/signin.py": Area(
        (),
        _tests("users", "test_webauthn_site.py", "test_signin_events.py", "test_signin_reset.py"),
    ),
    "cultures/users/login_limits.py": Area((), _tests("users", "test_login_limits_clear.py")),
    # The box caps a raise must fit live with the vials (20 s), the dual-use entries that hold a
    # decree's restriction with the lists (19 s).
    "cultures/strains/services/risk_group.py": Area(
        (), _tests("lineage", "test_risk_group_caps.py")
    ),
    "cultures/strains/services/restrictions.py": Area(
        (), _tests("strains", "test_list_entries.py")
    ),
    # Who records a destruction needs the hands a RAT asks (R-RAT-05), tested beside the other
    # steps that handle a RAT vial (#391).
    "cultures/lineage/services/destructions.py": Area((), _tests("lineage", "test_rat_hands.py")),
    # The escape notice of a lost vial lives beside the police report (#184).
    "cultures/lineage/services/losses.py": Area((), _tests("lineage", "test_escape_notices.py")),
    # The carrier of a VRAT and the GMO notice are prepared and confirmed there (#172, #391).
    "cultures/distribution/services/two_person.py": Area(
        (), _tests("distribution", "test_border_notices.py")
    ),
    "cultures/distribution/services/shipment.py": Area(
        (), _tests("distribution", "test_border_notices.py")
    ),
}


def _split(groups: dict[str, Area]) -> dict[str, Area]:
    """One area a source file, each with its group's tests and its EXTRA: one child a job, the
    files of a group side by side on their own runners. Four children on one test database ran
    each other's transactions into locks and failures, which read as kills: the audit group kept
    31 survivors with one child and 1 with four (2026-11-25), so the night runs one child per
    job."""
    areas: dict[str, Area] = {}
    for name, group in groups.items():
        if len(group.sources) == 1 or name in WHOLE:
            areas[name] = group
            continue
        for source in group.sources:
            extra = EXTRA.get(source, Area((), ()))
            areas[f"{name}-{Path(source).stem}"] = Area(
                (source,), group.tests + extra.tests, group.deselect + extra.deselect
            )
    return areas


# Small enough to run as one job (174 mutants, 27 minutes on a runner, 2026-11-25).
WHOLE = frozenset({"audit"})
AREAS = _split(GROUPS)


# Each mutant runs its tests in a new pytest session. Without --reuse-db every session built the
# test database from the migrations again: 20 of the 24 seconds one test took, and the
# destructions area outgrew its job after #171 added six migrations (700 of 928 mutants in 250
# minutes, 2026-12-01). With it the first session builds the database and the rest reuse it.
# Safe while no test of an area commits: a transactional test flushes the tables, data
# migrations' rows too, and the next session would read the loss as a kill. Those tests are all
# marked slow and the night skips them; transactional_but_not_slow() keeps it so.
PYTEST_ARGS = (
    "-p",
    "no:cacheprovider",
    "--ds=config.settings.test",
    "-m",
    "not slow",
    "--reuse-db",
)

_TRANSACTIONAL = re.compile(r"django_db\([^)]*transaction\s*=\s*True")


def transactional_but_not_slow(text: str) -> list[int]:
    """Line numbers of transactional test marks whose decorators carry no slow mark."""
    lines = text.splitlines()
    found = []
    for number, line in enumerate(lines, start=1):
        if not _TRANSACTIONAL.search(line):
            continue
        start = number - 1
        while start > 0 and lines[start - 1].lstrip().startswith("@"):
            start -= 1
        end = number
        while end < len(lines) and lines[end].lstrip().startswith("@"):
            end += 1
        if not any("mark.slow" in decorator for decorator in lines[start:end]):
            found.append(number)
    return found


# mutmut runs an area's tests twice in one process before the first mutant (a clean run, then
# the run that maps tests to functions). A test that changes a parametrize value, a dict it pops
# from, finds it changed on the second run: lineage-losses failed so before any mutant from
# 2026-12-07 (#391). Plain pytest runs each case once and never shows it.
_IN_PLACE = frozenset(
    {"pop", "popitem", "clear", "update", "setdefault", "append", "extend", "insert", "remove"}
    | {"sort", "reverse", "add", "discard"}
)


def _is_parametrize(decorator: ast.expr) -> TypeGuard[ast.Call]:
    return (
        isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr == "parametrize"
        and bool(decorator.args)
    )


def _argument_names(first: ast.expr) -> set[str]:
    """parametrize's first argument: "a, b" in one string, or a tuple or list of names."""
    parts = first.elts if isinstance(first, ast.Tuple | ast.List) else [first]
    texts = [p.value for p in parts if isinstance(p, ast.Constant) and isinstance(p.value, str)]
    return {name.strip() for text in texts for name in text.split(",")}


def _parametrized_names(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    names: set[str] = set()
    for decorator in function.decorator_list:
        if _is_parametrize(decorator):
            names |= _argument_names(decorator.args[0])
    return names


def _changes_in_place(node: ast.AST, names: set[str]) -> bool:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        target = node.func.value
        return node.func.attr in _IN_PLACE and isinstance(target, ast.Name) and target.id in names
    if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store | ast.Del):
        return isinstance(node.value, ast.Name) and node.value.id in names
    return False


def parametrize_values_changed(text: str) -> list[int]:
    """Line numbers where a test changes one of its own parametrize values in place."""
    found = []
    for function in ast.walk(ast.parse(text)):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if names := _parametrized_names(function):
            found += [
                node.lineno
                for node in ast.walk(function)
                if _changes_in_place(node, names) and hasattr(node, "lineno")
            ]
    return sorted(found)


def _deselect(area: Area) -> tuple[str, ...]:
    return tuple(arg for test in area.deselect for arg in ("--deselect", test))


def setup_cfg(area: Area) -> str:
    """mutmut's config for one area. mutmut reads setup.cfg when pyproject has no
    [tool.mutmut], so the areas need no second pyproject."""

    def lines(values: tuple[str, ...]) -> str:
        return "".join(f"\n    {value}" for value in values)

    return (
        "# Written by tools/mutation.py for one area of the nightly run; not kept.\n"
        "[mutmut]\n"
        "source_paths = cultures\n"
        f"only_mutate ={lines(area.sources)}\n"
        f"also_copy ={lines(('config', 'conftest.py', 'cultures', 'tools', 'manage.py'))}\n"
        f"pytest_add_cli_args ={lines(PYTEST_ARGS + _deselect(area))}\n"
        f"pytest_add_cli_args_test_selection ={lines(area.tests)}\n"
        "use_git_change_detection = false\n"
    )


def statuses(results: str) -> dict[str, str]:
    """Every mutant `mutmut results` lists, with its status."""
    found: dict[str, str] = {}
    for line in results.splitlines():
        name, separator, status = line.strip().rpartition(": ")
        if separator and name and " " not in name:
            found[name] = status
    return found


def not_killed(results: str) -> dict[str, str]:
    """The mutants `mutmut results` lists as not killed, with their status."""
    found: dict[str, str] = {}
    for line in results.splitlines():
        name, separator, status = line.strip().rpartition(": ")
        if separator and name and status in NOT_KILLED:
            found[name] = status
    return found


def compare(found: dict[str, str], baseline: dict[str, str]) -> tuple[list[str], list[str]]:
    """New survivors (a finding) and baseline entries now killed (to remove)."""
    return sorted(set(found) - set(baseline)), sorted(set(baseline) - set(found))


def load_baseline(area: str, path: Path | None = None) -> dict[str, str]:
    """The known survivors of an area, each with its reason."""
    path = path or BASELINE
    if not path.exists():
        return {}
    section = tomllib.loads(path.read_text(encoding="utf-8")).get(area, {})
    return {str(name): str(reason) for name, reason in section.items()}


def summary(area: str, found: dict[str, str], new: list[str], gone: list[str]) -> str:
    """A Markdown section for the job page."""
    out = [f"### Mutation: {area}", ""]
    out.append(
        f"Not killed: {len(found)} ({len(new)} new, {len(found) - len(new)} in the baseline)."
    )
    if new:
        out += ["", "New, not in tools/mutation_baseline.toml:", ""]
        out += [f"- `{name}`: {found[name]}" for name in new]
    if gone:
        out += ["", "Killed now, remove from the baseline:", ""]
        out += [f"- `{name}`" for name in gone]
    return "\n".join(out) + "\n"


def run(area_name: str, max_children: int, summary_path: Path | None) -> int:
    area = AREAS[area_name]
    (BACKEND / "setup.cfg").write_text(setup_cfg(area), encoding="utf-8")
    mutmut = [*MUTMUT, "run", "--max-children", str(max_children)]
    code = subprocess.run(mutmut, cwd=BACKEND, check=False).returncode  # noqa: S603
    results = subprocess.run(  # noqa: S603  # fixed arguments
        [*MUTMUT, "results", "--all", "true"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    checked = {k: v for k, v in statuses(results).items() if v != "not checked"}
    if code != 0 or not checked:
        # 2026-11-25: a test that failed before any mutant ran left 0 survivors, a green night.
        text = (
            f"### Mutation: {area_name}\n\nmutmut did not run its mutants"
            f" (exit {code}, {len(checked)} checked).\n"
        )
        _report(text, summary_path)
        return 1
    found = not_killed(results)
    new, gone = compare(found, load_baseline(area_name))
    for name in new:  # the diff of each new survivor, in the log
        subprocess.run([*MUTMUT, "show", name], cwd=BACKEND, check=False)  # noqa: S603
    _report(summary(area_name, found, new, gone), summary_path)
    return 1 if new else 0


def _report(text: str, summary_path: Path | None) -> None:
    sys.stdout.write(text)
    if summary_path is not None:
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        with summary_path.open("a", encoding="utf-8") as handle:
            handle.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("areas")
    run_parser = commands.add_parser("run")
    run_parser.add_argument("area", choices=sorted(AREAS))
    run_parser.add_argument("--max-children", type=int, default=1)
    run_parser.add_argument("--summary", type=Path)
    args = parser.parse_args(argv)
    if args.command == "areas":
        sys.stdout.write("\n".join(sorted(AREAS)) + "\n")
        return 0
    return run(args.area, args.max_children, args.summary)


if __name__ == "__main__":
    sys.exit(main())
