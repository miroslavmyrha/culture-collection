"""The erasure list kept outside the database backup (#356, GDPR Art. 17).

A restore from a backup taken before an erasure brings the person's values back. Every user or
contact erasure is therefore also appended to settings.ERASURE_LIST, a file on the host beside the
backups and never inside a database dump (deploy/compose.yaml mounts it). One JSON line per
erasure: its kind, the public id and the Czech day, never a name. The line is written after the
erasure commits, so a rolled back erasure leaves none; erasures_check compares the list with the
erasure events, and deploy/backup.sh replays the list after every restore (erasures_replay).
An empty ERASURE_LIST keeps no list (development, most tests).
"""

from __future__ import annotations

import fcntl
import json
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.utils import timezone

USER = "user"
CONTACT = "contact"
KINDS = (USER, CONTACT)
PRAGUE = ZoneInfo("Europe/Prague")


@dataclass(frozen=True)
class Erasure:
    kind: str
    public_id: UUID
    day: str


def _path() -> Path | None:
    configured = str(getattr(settings, "ERASURE_LIST", "") or "")
    return Path(configured) if configured else None


def note_erasure(kind: str, public_id: UUID) -> None:
    """Append the erasure to the list once the transaction commits (nothing on a rollback)."""
    if kind not in KINDS:
        raise ValueError(f"unknown erasure kind {kind!r}")
    path = _path()
    if path is None:
        return
    line = json.dumps(
        {
            "kind": kind,
            "id": str(public_id),
            "day": timezone.now().astimezone(PRAGUE).date().isoformat(),
        }
    )
    transaction.on_commit(lambda: _append(path, line))


def append_line(kind: str, public_id: UUID, day: date, path: Path | None = None) -> None:
    """One erasure appended now (erasures_check --add-missing); refused without a list."""
    path = path or _path()
    if path is None:
        raise ValueError("no erasure list: set ERASURE_LIST")
    _append(path, json.dumps({"kind": kind, "id": str(public_id), "day": day.isoformat()}))


def _append(path: Path, line: str) -> None:
    """One line, under an exclusive lock, flushed to disk before the request answers."""
    with path.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def read_erasures(path: Path | None = None) -> list[Erasure]:
    """The list's erasures in order; an absent list holds none. A malformed line is an error."""
    path = path or _path()
    if path is None or not path.exists():
        return []
    erasures = []
    for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not text.strip():
            continue
        try:
            data = json.loads(text)
            erasure = Erasure(str(data["kind"]), UUID(str(data["id"])), str(data["day"]))
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(f"line {number} of the erasure list is not an erasure") from error
        if erasure.kind not in KINDS:
            raise ValueError(f"line {number} of the erasure list names an unknown kind")
        erasures.append(erasure)
    return erasures
