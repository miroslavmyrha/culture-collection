"""The test escape gate (#432): each fault fails with its item and line, a clean tree passes.

The planted escapes are built from parts, so this file does not count them itself.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from tools.escapes import BASELINE, git_files, main

SKIP = "@pytest.mark." + "skip"
ONLY = "it" + ".only("
TS_IGNORE = "// @ts-" + "expect-error"
TYPE_IGNORE = "# type" + ": ignore"

PY_TEST = f"""import pytest

def test_total():
    assert 1 + 1 == 2
    assert 2 * 2 == 4

{SKIP}(reason="flaky on CI")
def test_later():
    assert True

def test_model():
    model.fit(data)
    assert model
"""

TS_TEST = """import { expect, it } from "vitest";

it("adds", () => {
  expect(1 + 1).toBe(2);
});
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "backend" / "tests").mkdir(parents=True)
    (tmp_path / "frontend").mkdir()
    (tmp_path / "backend" / "tests" / "test_sum.py").write_text(PY_TEST)
    (tmp_path / "frontend" / "sum.test.ts").write_text(TS_TEST)
    (tmp_path / "backend" / "views.py").write_text(f"x = 1  {TYPE_IGNORE}\n")  # not a test file
    (tmp_path / "frontend" / "node_modules").mkdir()
    (tmp_path / "frontend" / "node_modules" / "dep.test.js").write_text(f"{ONLY}'x')\n")
    return tmp_path


Show = Callable[..., str | None]


def run(
    capsys: pytest.CaptureFixture[str], root: Path, *args: str, show: Show | None = None
) -> tuple[int, str]:
    argv = [*args, "--root", str(root)]
    code = main(argv) if show is None else main(argv, show)
    return code, capsys.readouterr().out


def baseline(capsys: pytest.CaptureFixture[str], root: Path) -> None:
    code, out = run(capsys, root, "baseline")
    assert code == 0, out


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def test_list_names_escapes_of_test_files_only(
    capsys: pytest.CaptureFixture[str], repo: Path
) -> None:
    code, out = run(capsys, repo, "list")
    assert code == 0
    assert "backend/tests/test_sum.py:7  skip" in out
    assert "views.py" not in out
    assert "node_modules" not in out
    assert "only" not in out  # a Python fit() is not a focused test
    assert out.endswith("1 escapes in 2 test files\n")


def test_check_without_a_baseline_fails(capsys: pytest.CaptureFixture[str], repo: Path) -> None:
    code, out = run(capsys, repo, "check")
    assert code == 1
    assert f"error: no baseline {BASELINE}" in out


def test_a_tree_that_matches_passes(capsys: pytest.CaptureFixture[str], repo: Path) -> None:
    baseline(capsys, repo)
    assert run(capsys, repo, "check") == (0, "OK: test escapes match the baseline (1 recorded)\n")


def test_a_new_only_fails_with_its_line(capsys: pytest.CaptureFixture[str], repo: Path) -> None:
    baseline(capsys, repo)
    edit(repo / "frontend" / "sum.test.ts", 'it("adds"', ONLY + '"adds"')
    code, out = run(capsys, repo, "check")
    assert code == 1
    assert "error: frontend/sum.test.ts only\n  facts: new only: baseline 0, now 1\n" in out
    assert "  at: frontend/sum.test.ts:3" in out
    assert "FAILED: test escapes, 1 item(s)" in out


def test_a_new_test_file_with_a_suppression_fails(
    capsys: pytest.CaptureFixture[str], repo: Path
) -> None:
    baseline(capsys, repo)
    new = repo / "backend" / "tests" / "test_new.py"
    new.write_text(f"def test_x():\n    f()  {TYPE_IGNORE}\n")
    code, out = run(capsys, repo, "check")
    assert code == 1
    assert "error: backend/tests/test_new.py type-ignore" in out


def test_a_removed_assertion_fails(capsys: pytest.CaptureFixture[str], repo: Path) -> None:
    baseline(capsys, repo)
    edit(repo / "backend" / "tests" / "test_sum.py", "    assert 2 * 2 == 4\n", "")
    code, out = run(capsys, repo, "check")
    assert code == 1
    assert "facts: assertions removed: baseline 4, now 3" in out


def test_a_deleted_test_file_fails(capsys: pytest.CaptureFixture[str], repo: Path) -> None:
    baseline(capsys, repo)
    (repo / "frontend" / "sum.test.ts").unlink()
    code, out = run(capsys, repo, "check")
    assert code == 1
    assert "facts: test file removed: baseline 1, now 0" in out


def test_more_assertions_pass(capsys: pytest.CaptureFixture[str], repo: Path) -> None:
    baseline(capsys, repo)
    edit(repo / "frontend" / "sum.test.ts", "toBe(2);", "toBe(2);\n  expect(2).toBe(2);")
    assert run(capsys, repo, "check")[0] == 0


def test_a_removed_escape_asks_for_a_new_baseline(
    capsys: pytest.CaptureFixture[str], repo: Path
) -> None:
    baseline(capsys, repo)
    edit(repo / "backend" / "tests" / "test_sum.py", f'{SKIP}(reason="flaky on CI")\n', "")
    code, out = run(capsys, repo, "check")
    assert code == 1
    assert "facts: stale baseline: baseline 1, now 0" in out
    baseline(capsys, repo)
    assert run(capsys, repo, "check")[0] == 0


def test_base_ref_prints_what_the_change_approved(
    capsys: pytest.CaptureFixture[str], repo: Path
) -> None:
    baseline(capsys, repo)
    before = (repo / BASELINE).read_text()
    (repo / "frontend" / "sum.test.ts").write_text(TS_IGNORE + "\n" + TS_TEST)
    baseline(capsys, repo)
    code, out = run(capsys, repo, "check", "--base-ref", "origin/develop", show=lambda *_: before)
    assert code == 0, out
    assert "approved: frontend/sum.test.ts type-ignore (0 -> 1), read it in the diff" in out
    code, out = run(capsys, repo, "check", "--base-ref", "origin/develop", show=lambda *_: None)
    assert "approved: frontend/sum.test.ts type-ignore (0 -> 1)" in out
    now = (repo / BASELINE).read_text()
    code, out = run(capsys, repo, "check", "--base-ref", "HEAD", show=lambda *_: now)
    assert "approved: none, the baseline gained nothing against HEAD" in out


def test_an_unknown_baseline_version_stops(capsys: pytest.CaptureFixture[str], repo: Path) -> None:
    (repo / BASELINE).write_text('{"version": 2, "files": {}}')
    with pytest.raises(SystemExit, match="unknown version"):
        run(capsys, repo, "check")


def test_outside_a_repository_the_files_are_walked(tmp_path: Path) -> None:
    assert git_files(tmp_path) is None
