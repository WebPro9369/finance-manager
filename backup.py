"""Copies of the database, so a mistake or a damaged file can be undone.

One copy is made on the first use of the app each day and the last KEEP_DAYS of those
are kept. A copy can also be made by hand on the Settings page; those are never removed
automatically. The copies sit next to the database, in backups/daily and backups/manual.

Screenshots are separate image files, so each backup also copies the new ones into
backups/screenshots. A file there is never removed: an old copy of the database can
then still find the screenshots it had.

The admin can name a second folder, best on another disk or a network share. Everything
in backups is then copied there as well, so a dead disk does not take the copies with it.

restore() puts a copy back in place of the database.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import db
import network
from i18n import tr

KEEP_DAYS = 14
SECOND_KEY = "backup_folder"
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


def _copy_missing(source: Path, target: Path, pattern: str = "*") -> int:
    """Copy the files of `source` that `target` does not have yet. Returns how many."""
    if not source.is_dir():
        return 0
    target.mkdir(parents=True, exist_ok=True)
    copied = 0
    for file in source.glob(pattern):
        if file.is_file() and not (target / file.name).exists():
            partial = target / (file.name + ".partial")
            shutil.copy2(file, partial)
            partial.replace(target / file.name)
            copied += 1
    return copied


def _drop_old_daily(daily: Path) -> None:
    if daily.is_dir():
        for old in sorted(p for p in daily.iterdir() if _DAILY.fullmatch(p.name))[:-KEEP_DAYS]:
            old.unlink()


def get_second_folder(path: Path | str | None = None) -> Path | None:
    """The second folder the copies also go to, or None if the admin named none."""
    with db.connect(path) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (SECOND_KEY,)).fetchone()
    return Path(row[0]) if row and row[0] else None


def set_second_folder(text: str | None, path: Path | str | None = None) -> Path | None:
    """Name the second folder (a full path on the computer that runs the app), or none
    with an empty text. The folder is made if needed and must be writable."""
    text = str(text or "").strip()
    second = Path(text).expanduser() if text else None
    if second is not None:
        if not second.is_absolute():
            raise ValueError(tr("Give the full path of the folder, like D:\\Backups or /mnt/backup"))
        if second.resolve() == folder(path).resolve():
            raise ValueError(tr("That is the folder the copies are already in. Name another one."))
        try:
            second.mkdir(parents=True, exist_ok=True)
            probe = second / ".write-test"
            probe.write_text("ok")
            probe.unlink()
        except OSError as err:
            raise ValueError(tr("That folder cannot be written to: {0}", err)) from None
    with db.connect(path) as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (SECOND_KEY, str(second) if second else ""),
        )
    return second


def _after_copy(source: Path) -> None:
    """Once a copy of the database is made: copy the new screenshots too, and bring the
    second folder up to date. It catches up on anything it missed while unreachable."""
    here = folder(source)
    _copy_missing(db.screenshots_dir(source), here / "screenshots")
    second = get_second_folder(source)
    if second is None:
        return
    try:
        for kind in ("daily", "manual"):
            _copy_missing(here / kind, second / kind, "finance-*.db")
        _copy_missing(here / "screenshots", second / "screenshots")
        _drop_old_daily(second / "daily")
    except OSError as err:
        raise OSError(tr("The copy was made, but not in the second folder {0}: {1}", second, err)) from None


def backup_if_due(path: Path | str | None = None, today: date | None = None) -> Path | None:
    """Make today's copy unless it exists already, and drop the ones past KEEP_DAYS."""
    source = Path(path or db.DB_PATH)
    if not source.exists():
        return None
    target = folder(source) / "daily" / f"finance-{(today or date.today()).isoformat()}.db"
    if target.exists():
        return None
    _copy(source, target)
    _drop_old_daily(target.parent)
    _after_copy(source)
    return target


def backup_now(path: Path | str | None = None, now: datetime | None = None) -> Path:
    """Make a copy by hand. These are kept until someone deletes the file."""
    source = Path(path or db.DB_PATH)
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    made = _copy(source, folder(source) / "manual" / f"finance-{stamp}.db")
    _after_copy(source)
    return made


def restore(copy: Path | str, path: Path | str | None = None, keep_login: int | None = None) -> dict:
    """Put a copy back in place of the database. Everything changed since is undone.

    The database as it is now is first saved as a copy made by hand, so the restore can
    itself be undone. Screenshots the copy refers to are brought back from the backups.
    Every login is ended. `keep_login` is the id of the admin doing this: their name,
    password, device and address are carried over as they are now, so going back to a
    copy from before a password change does not shut them out. For the same reason the
    list of allowed computers and the second backup folder stay as they are now.

    Returns {"saved": the copy made of the present state, "screenshots": how many were
    brought back, "missing": how many could not be found, "user_id": the admin's id in
    the restored database or None}.
    """
    copy, target = Path(copy), Path(path or db.DB_PATH)
    origin = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
    try:
        (ok,) = origin.execute("PRAGMA integrity_check").fetchone()
        if ok != "ok":
            raise sqlite3.DatabaseError(tr("The copy did not pass its check: {0}", ok))
        admin = None
        with db.connect(target) as conn:
            if keep_login is not None:
                admin = conn.execute(
                    "SELECT name, password, device, address FROM users WHERE id = ?",
                    (int(keep_login),),
                ).fetchone()
            kept = conn.execute(
                "SELECT key, value FROM settings WHERE key IN (?, ?)", (SECOND_KEY, network.KEY)
            ).fetchall()
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        saved = _copy(target, folder(target) / "manual" / f"finance-{stamp}.db")
        try:
            _after_copy(target)
        except OSError:
            pass  # an unreachable second folder must not stop a restore
        live = sqlite3.connect(target)
        try:
            origin.backup(live)
        finally:
            live.close()
    finally:
        origin.close()

    db.forget_prepared(target)  # the copy may be from an older version of the app
    user_id = None
    with db.connect(target) as conn:
        conn.execute("DELETE FROM sessions")
        conn.execute("DELETE FROM login_failures")
        conn.execute("DELETE FROM settings WHERE key IN (?, ?)", (SECOND_KEY, network.KEY))
        conn.executemany("INSERT INTO settings (key, value) VALUES (?, ?)", kept)
        if admin:
            name, password, device, address = admin
            changed = conn.execute(
                "UPDATE users SET role = 'admin', password = ?, device = ?, address = ?"
                " WHERE name = ?",
                (password, device, address, name),
            ).rowcount
            if not changed:
                conn.execute(
                    "INSERT INTO users (name, role, password, device, address)"
                    " VALUES (?, 'admin', ?, ?, ?)",
                    (name, password, device, address),
                )
            (user_id,) = conn.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()
        wanted = [r[0] for r in conn.execute("SELECT screenshot FROM entries WHERE screenshot <> ''")]

    second = get_second_folder(target)
    stores = [folder(target) / "screenshots", *([second / "screenshots"] if second else [])]
    back = missing = 0
    for name in wanted:
        file = db.screenshot_path(name, target)
        if file.exists():
            continue
        found = next((s / name for s in stores if (s / name).is_file()), None)
        if found is None:
            missing += 1
            continue
        file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(found, file)
        back += 1
    return {"saved": saved, "screenshots": back, "missing": missing, "user_id": user_id}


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
