"""A scheduled run reaches the maintainer (#427).

    python3 backend/tools/nightly_alert.py CI "$NEEDS"

The last job of each scheduled workflow passes the results of the jobs it needs (toJSON(needs)).
A night with a job that did not end green or skipped opens an issue assigned to the repository
owner, so GitHub mails him, or comments on the one of that workflow still open. The next green
night closes it. Before this, the audit failed four nights in a row and nobody read it. Talks to
GitHub through the gh command line (GH names another binary in the tests). Standard library only.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Sequence

LABEL = "nightly red"
GREEN = frozenset({"success", "skipped"})


def not_green(needs: dict[str, dict[str, object]]) -> list[str]:
    """Each needed job that did not end green or skipped, with how it ended."""
    return [f"{job} {v['result']}" for job, v in sorted(needs.items()) if v["result"] not in GREEN]


def gh(*args: str) -> str:
    binary = os.environ.get("GH", "gh")
    repo = os.environ["GITHUB_REPOSITORY"]
    command = [binary, *args, "--repo", repo]
    done = subprocess.run(command, capture_output=True, text=True, check=True)  # noqa: S603
    return done.stdout.strip()


def say(text: str) -> None:
    sys.stdout.write(text + "\n")


def main(argv: Sequence[str]) -> int:
    workflow, needs = argv[0], json.loads(argv[1])
    title = f"Nightly {workflow} run failed"
    env = os.environ
    repo = f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}"
    run = f"{repo}/actions/runs/{env['GITHUB_RUN_ID']}"
    found = gh(
        "issue",
        "list",
        "--state",
        "open",
        "--label",
        LABEL,
        "--search",
        f'in:title "{title}"',
        "--json",
        "number,title",
    )
    open_ = next((i["number"] for i in json.loads(found or "[]") if i["title"] == title), None)
    red = not_green(needs)
    if red:
        body = f"{run}\nNot green: {', '.join(red)}"
        gh(
            "label",
            "create",
            LABEL,
            "--color",
            "B60205",
            "--force",
            "--description",
            "A scheduled run failed (backend/tools/nightly_alert.py)",
        )
        if open_ is not None:
            gh("issue", "comment", str(open_), "--body", body)
            say(f"red: commented on #{open_}")
        else:
            gh(
                "issue",
                "create",
                "--title",
                title,
                "--label",
                LABEL,
                "--assignee",
                env["GITHUB_REPOSITORY_OWNER"],
                "--body",
                body,
            )
            say("red: opened an issue")
    elif open_ is not None:
        gh("issue", "close", str(open_), "--comment", f"Green again: {run}")
        say(f"green: closed #{open_}")
    else:
        say("green")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
