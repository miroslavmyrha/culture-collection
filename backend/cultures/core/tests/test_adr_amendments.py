"""ADR 0009 keeps each amendment in its own file, listed once in the index of the decision (#390).

A new amendment is a file in docs/decisions/0009/ plus one index line, so parallel branches do
not conflict at the end of one long file. This test fails for a file that no index line names
and for an index line whose link points to no file.
"""

import re
from pathlib import Path

from django.conf import settings

DECISIONS = Path(settings.BASE_DIR).parent / "docs" / "decisions"
ADR = DECISIONS / "0009-regulated-agents-and-security-level.md"
LINK = re.compile(r"^- \[[^\]]+\]\((0009/[^)]+\.md)\)$", re.MULTILINE)


def listed(text: str) -> list[str]:
    return LINK.findall(text.split("\n## Amendments\n", 1)[1])


def problems(text: str, files: set[str]) -> list[str]:
    links = listed(text)
    found = [f"{f}: in no index line" for f in sorted(files - set(links))]
    found += [f"{link}: no such file" for link in links if link not in files]
    found += [f"{link}: listed twice" for link in sorted(set(links)) if links.count(link) > 1]
    return found


def files() -> set[str]:
    return {f"0009/{p.name}" for p in (DECISIONS / "0009").glob("*.md")}


def test_every_amendment_file_is_in_the_index_and_every_line_has_its_file() -> None:
    assert ADR.is_file(), f"{ADR} not found: compose mounts ./docs at /docs"
    assert len(files()) > 40  # the walk is not empty
    assert problems(ADR.read_text(encoding="utf-8"), files()) == []


def test_the_index_is_in_date_order() -> None:
    names = [link.split("/")[1][:10] for link in listed(ADR.read_text(encoding="utf-8"))]
    assert names == sorted(names)


def test_a_file_without_a_line_and_a_line_without_a_file_are_refused() -> None:
    text = ADR.read_text(encoding="utf-8")
    first = LINK.search(text.split("\n## Amendments\n", 1)[1])
    assert first is not None
    cut = text.replace(first.group(0) + "\n", "", 1)
    assert problems(cut, files()) == [f"{first.group(1)}: in no index line"]
    assert problems(text, files() - {first.group(1)}) == [f"{first.group(1)}: no such file"]
