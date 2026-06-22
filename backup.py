"""Copies of the database, so a mistake or a damaged file can be undone.

One copy is made on the first use of the app each day and the last KEEP_DAYS of those
are kept. A copy can also be made by hand on the Settings page; those are never removed
automatically. The copies sit next to the database, in backups/daily and backups/manual.

Screenshots are not copied: they are separate image files in data/screenshots.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import db
from i18n import tr

KEEP_DAYS = 14
_DAILY = re.compile(r"finance-\d{4}-\d{2}-\d{2}\.db")


@dataclass
class Backup:
    path: Path
    made: datetime
    size: int
    automatic: bool


def folder(path: Path | str | None = None) -> Path:
    return Path(path or db.DB_PATH).parent / "backups"


def _copy(source: Path, target: Path) -> Path:
    """Copy the database safely even while the app is writing to it."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    origin = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        copy = sqlite3.connect(partial)
        try:
            origin.backup(copy)
            (ok,) = copy.execute("PRAGMA integrity_check").fetchone()
        finally:
            copy.close()
    finally:
        origin.close()
    if ok != "ok":
        partial.unlink(missing_ok=True)
        raise sqlite3.DatabaseError(tr("The copy did not pass its check: {0}", ok))
    partial.replace(target)  # a half-written copy never has the final name
    return target


def backup_if_due(path: Path | str | None = None, today: date | None = None) -> Path | None:
    """Make today's copy unless it exists already, and drop the ones past KEEP_DAYS."""
    source = Path(path or db.DB_PATH)
    if not source.exists():
        return None
    target = folder(source) / "daily" / f"finance-{(today or date.today()).isoformat()}.db"
    if target.exists():
        return None
    _copy(source, target)
    daily = sorted(p for p in target.parent.iterdir() if _DAILY.fullmatch(p.name))
    for old in daily[:-KEEP_DAYS]:
        old.unlink()
    return target


def backup_now(path: Path | str | None = None, now: datetime | None = None) -> Path:
    """Make a copy by hand. These are kept until someone deletes the file."""
    source = Path(path or db.DB_PATH)
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    return _copy(source, folder(source) / "manual" / f"finance-{stamp}.db")


def list_backups(path: Path | str | None = None) -> list[Backup]:
    """Every copy there is, newest first."""
    found = []
    for kind in ("daily", "manual"):
        for file in (folder(path) / kind).glob("finance-*.db"):
            stat = file.stat()
            found.append(
                Backup(file, datetime.fromtimestamp(stat.st_mtime), stat.st_size, kind == "daily")
            )
    return sorted(found, key=lambda b: b.made, reverse=True)
