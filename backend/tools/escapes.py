"""The test escapes, gated against a baseline the maintainer keeps (#432).

A green suite can rest on things that let a test pass without checking: a skip, an xfail, an
.only, a type or lint suppression, a coverage pragma, or simply fewer assertions. This tool
counts them per test file and compares the counts with ``test-escapes.json``.

  python3 backend/tools/escapes.py list               every escape as path:line kind text
  python3 backend/tools/escapes.py baseline           write the baseline (the maintainer only)
  python3 backend/tools/escapes.py check [--base-ref REF]

``check`` fails on a new escape, on fewer assertions than recorded (an assertion or a whole
test file removed) and on a stale count (one is gone, so a new one would hide in the gap). More
assertions than recorded pass. ``--base-ref`` also prints what the baseline gained against that
git ref, so the review reads every escape a pull request approved. Standard library only, so
check.sh and CI run it with the host's Python from the repository root.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # git with fixed arguments, no shell
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

BASELINE = "test-escapes.json"
SKIP_DIRS = frozenset({".git", "node_modules", ".venv", "venv", "dist", "build", "__pycache__"})
TEST_FILE = re.compile(
    r"(^|/)(test_[^/]*\.py|[^/]*_test\.py|conftest\.py|tests?/.*\.py"
    r"|[^/]*\.(test|spec|cy)\.[cm]?[jt]sx?)$"
)
ASSERT = "assert"
PY = {
    "skip": [
        r"pytest\.mark\.skip(if)?\b",
        r"\bpytest\.skip\(",
        r"@unittest\.skip",
        r"\.skipTest\(",
    ],
    "xfail": [r"pytest\.mark\.xfail\b", r"\bpytest\.xfail\("],
    "type-ignore": [r"#\s*type:\s*ignore", r"#\s*pyright:\s*ignore"],
    "lint-off": [r"#\s*noqa\b", r"#\s*nosemgrep\b"],
    "no-cover": [r"pragma:\s*no\s*cover"],
    ASSERT: [r"^\s*assert\b", r"\bself\.assert\w+\(", r"\bpytest\.raises\("],
}
JS = {
    "skip": [
        r"\b(it|test|describe|context|suite)\.skip(If)?\b",
        r"\bx(it|describe|test|context)\(",
    ],
    "xfail": [r"\b(it|test)\.fails\b", r"\btest\.(fixme|fail)\b"],
    "only": [r"\b(it|test|describe|context|suite)\.only\b", r"\bf(it|describe)\("],
    "todo": [r"\b(it|test)\.todo\b"],
    "type-ignore": [r"@ts-(ignore|expect-error|nocheck)\b"],
    "lint-off": [r"\b(eslint|oxlint)-disable"],
    "no-cover": [r"\b(istanbul|c8|v8)\s+ignore\b"],
    ASSERT: [r"\bexpect\(", r"\.should\(", r"\bassert\.\w+\("],
}
RULES = {
    lang: {kind: [re.compile(p) for p in patterns] for kind, patterns in table.items()}
    for lang, table in (("py", PY), ("js", JS))
}

Counts = dict[str, dict[str, int]]


@dataclass
class Scan:
    counts: Counts = field(default_factory=dict)
    hits: list[tuple[str, int, str, str]] = field(default_factory=list)


@dataclass
class Problem:
    item: str
    facts: str
    do: str
    at: list[str] = field(default_factory=list)


def say(text: str) -> None:
    sys.stdout.write(text + "\n")


def git_files(root: Path) -> list[str] | None:
    """Tracked and untracked files git does not ignore, or None without git or a repository."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],  # noqa: S607
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return [p for p in out.split("\0") if p and (root / p).is_file()]


def walked_files(root: Path) -> list[str]:
    paths = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        paths += [os.path.relpath(os.path.join(dirpath, name), root) for name in files]
    return paths


def find_test_files(root: Path) -> list[str]:
    found = git_files(root)
    paths = [p.replace(os.sep, "/") for p in (walked_files(root) if found is None else found)]
    return sorted(p for p in paths if TEST_FILE.search(p) and not set(p.split("/")) & SKIP_DIRS)


def scan_file(result: Scan, root: Path, rel: str) -> None:
    rules = RULES["py" if rel.endswith(".py") else "js"]
    per: dict[str, int] = {}
    for no, line in enumerate((root / rel).read_text(errors="ignore").splitlines(), 1):
        for kind, regs in rules.items():
            n = sum(len(r.findall(line)) for r in regs)
            if n:
                per[kind] = per.get(kind, 0) + n
                if kind != ASSERT:
                    result.hits.append((rel, no, kind, line.strip()))
    if per:
        result.counts[rel] = per


def scan(root: Path) -> Scan:
    result = Scan()
    for rel in find_test_files(root):
        scan_file(result, root, rel)
    return result


def load(text: str) -> Counts:
    data = json.loads(text)
    if data.get("version") != 1:
        raise SystemExit(f"error: {BASELINE} has an unknown version")
    files: Counts = data["files"]
    return files


def dump(counts: Counts) -> str:
    files = {path: dict(sorted(kinds.items())) for path, kinds in sorted(counts.items())}
    return json.dumps({"version": 1, "files": files}, indent=2) + "\n"


def assert_problem(path: str, was: int, got: int, present: bool) -> Problem | None:
    if got >= was:
        return None
    what = "assertions removed" if present else "test file removed"
    return Problem(
        f"{path} {ASSERT}",
        f"{what}: baseline {was}, now {got}",
        "restore them, or the maintainer approves the removal with a new baseline",
    )


def escape_problem(path: str, kind: str, was: int, got: int, found: Scan) -> Problem | None:
    if got > was:
        at = [f"{p}:{no}  {text}" for p, no, k, text in found.hits if p == path and k == kind]
        return Problem(
            f"{path} {kind}",
            f"new {kind}: baseline {was}, now {got}",
            f"remove the {kind}, or the maintainer approves it with a new baseline",
            at,
        )
    if got < was:
        return Problem(
            f"{path} {kind}",
            f"stale baseline: baseline {was}, now {got}",
            "one is gone: the maintainer writes the baseline again to record it",
        )
    return None


def compare(base: Counts, found: Scan) -> list[Problem]:
    problems = []
    for path in sorted(set(base) | set(found.counts)):
        before, now = base.get(path, {}), found.counts.get(path, {})
        for kind in sorted(set(before) | set(now)):
            was, got = before.get(kind, 0), now.get(kind, 0)
            if kind == ASSERT:
                problem = assert_problem(path, was, got, path in found.counts)
            else:
                problem = escape_problem(path, kind, was, got, found)
            if problem:
                problems.append(problem)
    return problems


def git_show(root: Path, ref: str, rel: str) -> str | None:
    res = subprocess.run(  # noqa: S603 (the ref comes from check.sh or CI)
        ["git", "show", f"{ref}:{rel}"],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout if res.returncode == 0 else None


def approved(base: Counts, old: Counts) -> list[str]:
    """What the baseline gained against an older one: the escapes a change approved."""
    lines = []
    for path, kinds in sorted(base.items()):
        for kind, count in sorted(kinds.items()):
            was = old.get(path, {}).get(kind, 0)
            if kind != ASSERT and count > was:
                lines.append(f"approved: {path} {kind} ({was} -> {count}), read it in the diff")
    return lines


def print_problems(problems: list[Problem]) -> None:
    for p in problems:
        say(f"error: {p.item}\n  facts: {p.facts}")
        for line in p.at:
            say(f"  at: {line}")
        say(f"  do: {p.do}")


def check(root: Path, rel: str, base_ref: str | None, show: Callable[..., str | None]) -> int:
    path = root / rel
    if not path.exists():
        say(f"error: no baseline {rel}\n  do: the maintainer runs `escapes.py baseline` once")
        return 1
    base = load(path.read_text())
    found = scan(root)
    if base_ref:
        old_text = show(root, base_ref, rel)
        lines = approved(base, load(old_text) if old_text else {})
        say("\n".join(lines) or f"approved: none, the baseline gained nothing against {base_ref}")
    problems = compare(base, found)
    print_problems(problems)
    if problems:
        say(
            f"FAILED: test escapes, {len(problems)} item(s). `escapes.py list` prints them all, "
            "and only the maintainer runs `escapes.py baseline`."
        )
        return 1
    total = sum(n for kinds in found.counts.values() for k, n in kinds.items() if k != ASSERT)
    say(f"OK: test escapes match the baseline ({total} recorded)")
    return 0


def main(argv: list[str] | None = None, show: Callable[..., str | None] = git_show) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("command", choices=["list", "baseline", "check"])
    parser.add_argument("--root", default=".")
    parser.add_argument("--file", default=BASELINE, help="baseline path relative to the root")
    parser.add_argument("--base-ref", help="git ref to compare the baseline with (check only)")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "check":
        return check(root, args.file, args.base_ref, show)
    found = scan(root)
    if args.command == "baseline":
        (root / args.file).write_text(dump(found.counts))
        say(f"wrote {args.file}: {len(found.hits)} escapes in {len(found.counts)} test files")
        return 0
    for rel, no, kind, text in found.hits:
        say(f"{rel}:{no}  {kind}  {text}")
    say(f"{len(found.hits)} escapes in {len(found.counts)} test files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
