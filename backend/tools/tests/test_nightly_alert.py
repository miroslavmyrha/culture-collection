"""nightly_alert.py: a red night opens or comments the workflow's issue, a green one closes it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import nightly_alert

RED = {
    "check": {"result": "success"},
    "audit": {"result": "failure"},
    "scale": {"result": "skipped"},
}
GREEN = {"check": {"result": "success"}, "scale": {"result": "skipped"}}


@pytest.fixture
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A gh that logs each call and answers `issue list` with ISSUES."""
    log = tmp_path / "calls"
    fake = tmp_path / "gh"
    fake.write_text(
        "#!/bin/sh\n"
        # One line per call: the body of an issue holds newlines.
        f'printf "%s\\n" "$(printf "%s " "$@" | tr "\\n" " ")" >> {log}\n'
        '[ "$1 $2" = "issue list" ] && printf %s "$ISSUES"\n'
        "exit 0\n"
    )
    fake.chmod(0o755)
    for key, value in {
        "GH": str(fake),
        "GITHUB_REPOSITORY": "owner/repo",
        "GITHUB_REPOSITORY_OWNER": "owner",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_RUN_ID": "7",
        "ISSUES": "[]",
    }.items():
        monkeypatch.setenv(key, value)
    return log


def calls(log: Path) -> list[str]:
    lines = log.read_text().splitlines()
    return [line.split()[0] + " " + line.split()[1] for line in lines]


def test_a_red_night_opens_an_issue_assigned_to_the_owner(gh: Path) -> None:
    assert nightly_alert.main(["CI", json.dumps(RED)]) == 0
    assert calls(gh) == ["issue list", "label create", "issue create"]
    created = gh.read_text().splitlines()[-1]
    assert "--title Nightly CI run failed" in created
    assert "--assignee owner" in created
    assert "Not green: audit failure" in created
    assert "https://github.com/owner/repo/actions/runs/7" in created


def test_a_red_night_comments_on_the_open_issue(gh: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ISSUES", json.dumps([{"number": 12, "title": "Nightly CI run failed"}]))
    nightly_alert.main(["CI", json.dumps(RED)])
    assert calls(gh) == ["issue list", "label create", "issue comment"]
    assert gh.read_text().splitlines()[-1].startswith("issue comment 12 ")


def test_a_cancelled_job_is_red(gh: Path) -> None:
    nightly_alert.main(["CI", json.dumps({"audit": {"result": "cancelled"}})])
    assert calls(gh)[-1] == "issue create"
    assert "Not green: audit cancelled" in gh.read_text()


def test_a_green_night_closes_the_open_issue(gh: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ISSUES", json.dumps([{"number": 12, "title": "Nightly CI run failed"}]))
    nightly_alert.main(["CI", json.dumps(GREEN)])
    assert calls(gh) == ["issue list", "issue close"]
    assert gh.read_text().splitlines()[-1].startswith("issue close 12 ")


def test_a_green_night_with_nothing_open_writes_nothing(gh: Path) -> None:
    nightly_alert.main(["CI", json.dumps(GREEN)])
    assert calls(gh) == ["issue list"]


def test_another_workflows_issue_is_left_alone(gh: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The search matches words, so a Mutation issue may come back for CI: only the exact title."""
    other = [{"number": 9, "title": "Nightly Mutation run failed"}]
    monkeypatch.setenv("ISSUES", json.dumps(other))
    nightly_alert.main(["CI", json.dumps(GREEN)])
    assert calls(gh) == ["issue list"]
