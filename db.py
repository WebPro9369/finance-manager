"""SQLite storage for ledger entries."""

from __future__ import annotations

import io
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import pandas as pd
from PIL import Image, UnidentifiedImageError

DB_PATH = Path(__file__).parent / "data" / "finance.db"

# Stored columns. Balance is not stored: load_entries derives it as a running total.
COLUMNS = ["cycle", "date", "name", "content", "income", "outcome", "extra"]

_CYCLE_RE = re.compile(r"^(0[1-9]|1[0-2])/\d{4}$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle   TEXT NOT NULL,              -- MM/YYYY
    date    TEXT NOT NULL,              -- ISO YYYY-MM-DD
    name    TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    income  REAL NOT NULL DEFAULT 0,
    outcome REAL NOT NULL DEFAULT 0,
    extra   TEXT NOT NULL DEFAULT '',
    screenshot TEXT NOT NULL DEFAULT ''  -- file name inside the screenshots folder, or empty
);
CREATE TABLE IF NOT EXISTS teams (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS contents (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS users (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL UNIQUE COLLATE NOCASE,
    birthday TEXT,                              -- ISO YYYY-MM-DD, optional
    team_id  INTEGER REFERENCES teams(id)       -- optional; a user is in at most one team
);
"""


@contextmanager
def connect(path: Path | str | None = None):
    path = Path(path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(_SCHEMA)
        # Databases from before balance became a calculated value still have the column.
        if any(row[1] == "balance" for row in conn.execute("PRAGMA table_info(entries)")):
            conn.execute("ALTER TABLE entries DROP COLUMN balance")
        if not any(row[1] == "screenshot" for row in conn.execute("PRAGMA table_info(entries)")):
            conn.execute("ALTER TABLE entries ADD COLUMN screenshot TEXT NOT NULL DEFAULT ''")
        # Users tables from before birthdays and teams were added.
        user_columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
        if "birthday" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN birthday TEXT")
        if "team_id" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN team_id INTEGER REFERENCES teams(id)")
        # Entries made before the users list existed: keep their names pickable.
        conn.execute("INSERT OR IGNORE INTO users (name) SELECT DISTINCT name FROM entries")
        # Likewise for contents typed freely before the contents list existed.
        conn.execute(
            "INSERT OR IGNORE INTO contents (name)"
            " SELECT DISTINCT TRIM(content) FROM entries WHERE TRIM(content) <> ''"
        )
        yield conn
        conn.commit()
    finally:
        conn.close()


def valid_cycle(cycle: str) -> bool:
    return bool(_CYCLE_RE.match(cycle or ""))


def cycle_of(d: date) -> str:
    return f"{d.month:02d}/{d.year}"


def cycle_sort_key(cycle: str) -> tuple[int, int]:
    """Sort MM/YYYY chronologically (plain string sort would go by month)."""
    month, year = cycle.split("/")
    return int(year), int(month)


def _clean(entry: dict) -> dict:
    """Validate and normalise one entry. Raises ValueError with a readable message."""
    name = "" if _blank(entry.get("name")) else str(entry["name"]).strip()
    if not name:
        raise ValueError("Name is required")
    d = entry.get("date")
    if _blank(d):
        raise ValueError("Date is required")
    d = pd.Timestamp(d).date()
    # An empty cycle means the month of the entry's date.
    cycle = cycle_of(d) if _blank(entry.get("cycle")) else str(entry["cycle"]).strip()
    if not valid_cycle(cycle):
        raise ValueError(f"Cycle must be MM/YYYY (e.g. 12/2026), got {cycle!r}")
    d = d.isoformat()

    def money(key: str) -> float:
        v = entry.get(key)
        v = 0.0 if v is None or pd.isna(v) else round(float(v), 2)
        if v < 0:
            raise ValueError(f"{key.capitalize()} cannot be negative")
        return v

    def text(key: str) -> str:
        v = entry.get(key)
        return "" if v is None or (not isinstance(v, str) and pd.isna(v)) else str(v).strip()

    return {
        "cycle": cycle,
        "date": d,
        "name": name,
        "content": text("content"),
        "income": money("income"),
        "outcome": money("outcome"),
        "extra": text("extra"),
    }


def _user_name(conn: sqlite3.Connection, name: str) -> str:
    """The name as spelled in the users list. Raises ValueError if it is not a user."""
    row = conn.execute("SELECT name FROM users WHERE name = ?", (name,)).fetchone()
    if not row:
        raise ValueError(f"{name!r} is not in the users list. Add them under Users first.")
    return row[0]


def _blank(value) -> bool:
    return value is None or (not isinstance(value, str) and pd.isna(value)) or str(value).strip() == ""


def _unique_name(value, what: str) -> str:
    if _blank(value):
        raise ValueError(f"{what} name is required")
    return str(value).strip()


# ---------------------------------------------------------------- contents


def _content_name(conn: sqlite3.Connection, content: str) -> str:
    """The content as spelled in the contents list; empty stays empty."""
    if not content:
        return ""
    row = conn.execute("SELECT name FROM contents WHERE name = ?", (content,)).fetchone()
    if not row:
        raise ValueError(f"{content!r} is not in the contents list. Add it under Contents first.")
    return row[0]


def list_contents(path: Path | str | None = None) -> list[str]:
    return load_contents(path)["name"].tolist()


def load_contents(path: Path | str | None = None) -> pd.DataFrame:
    """Contents sorted by name."""
    with connect(path) as conn:
        return pd.read_sql_query(
            "SELECT id, name FROM contents ORDER BY name COLLATE NOCASE", conn
        )


def _add_content(conn: sqlite3.Connection, name) -> None:
    name = _unique_name(name, "Content")
    try:
        conn.execute("INSERT INTO contents (name) VALUES (?)", (name,))
    except sqlite3.IntegrityError:
        raise ValueError(f"Content {name!r} already exists") from None


def add_content(name: str, path: Path | str | None = None) -> None:
    with connect(path) as conn:
        _add_content(conn, name)


def save_contents(
    removed: list[int],
    renamed: dict[int, str],
    added: list[str],
    path: Path | str | None = None,
) -> None:
    """Apply a batch of content changes by content id. If any one is invalid, none are applied.

    A content still used by ledger entries cannot be removed. On a rename the
    entries using it follow the new name.
    """
    with connect(path) as conn:
        for content_id in removed:
            (name,) = conn.execute(
                "SELECT name FROM contents WHERE id = ?", (int(content_id),)
            ).fetchone()
            (count,) = conn.execute(
                "SELECT COUNT(*) FROM entries WHERE content = ?", (name,)
            ).fetchone()
            if count:
                raise ValueError(
                    f"{name!r} is used by {count} ledger entr{'y' if count == 1 else 'ies'}, so "
                    "cannot be removed. Delete or change those entries first."
                )
            conn.execute("DELETE FROM contents WHERE id = ?", (int(content_id),))
        for content_id, name in renamed.items():
            name = _unique_name(name, "Content")
            (old,) = conn.execute(
                "SELECT name FROM contents WHERE id = ?", (int(content_id),)
            ).fetchone()
            try:
                conn.execute("UPDATE contents SET name = ? WHERE id = ?", (name, int(content_id)))
            except sqlite3.IntegrityError:
                raise ValueError(f"Content {name!r} already exists") from None
            conn.execute("UPDATE entries SET content = ? WHERE content = ?", (name, old))
        for name in added:
            _add_content(conn, name)


# ---------------------------------------------------------------- teams


def list_teams(path: Path | str | None = None) -> list[str]:
    return load_teams(path)["name"].tolist()


def load_teams(path: Path | str | None = None) -> pd.DataFrame:
    """Teams sorted by name, with how many users each has."""
    with connect(path) as conn:
        return pd.read_sql_query(
            "SELECT t.id, t.name, COUNT(u.id) AS members FROM teams t"
            " LEFT JOIN users u ON u.team_id = t.id"
            " GROUP BY t.id ORDER BY t.name COLLATE NOCASE",
            conn,
        )


def _add_team(conn: sqlite3.Connection, name) -> None:
    name = _unique_name(name, "Team")
    try:
        conn.execute("INSERT INTO teams (name) VALUES (?)", (name,))
    except sqlite3.IntegrityError:
        raise ValueError(f"Team {name!r} already exists") from None


def add_team(name: str, path: Path | str | None = None) -> None:
    with connect(path) as conn:
        _add_team(conn, name)


def save_teams(
    removed: list[int],
    renamed: dict[int, str],
    added: list[str],
    path: Path | str | None = None,
) -> None:
    """Apply a batch of team changes by team id. If any one is invalid, none are applied.

    Removing a team leaves its members in the users list, without a team.
    """
    with connect(path) as conn:
        for team_id in removed:
            conn.execute("UPDATE users SET team_id = NULL WHERE team_id = ?", (int(team_id),))
            conn.execute("DELETE FROM teams WHERE id = ?", (int(team_id),))
        for team_id, name in renamed.items():
            name = _unique_name(name, "Team")
            try:
                conn.execute("UPDATE teams SET name = ? WHERE id = ?", (name, int(team_id)))
            except sqlite3.IntegrityError:
                raise ValueError(f"Team {name!r} already exists") from None
        for name in added:
            _add_team(conn, name)


# ---------------------------------------------------------------- users


def list_users(path: Path | str | None = None) -> list[str]:
    return load_users(path)["name"].tolist()


def load_users(path: Path | str | None = None) -> pd.DataFrame:
    """Users sorted by name: birthday (datetime64, NaT if unset), team name, entry count."""
    with connect(path) as conn:
        df = pd.read_sql_query(
            "SELECT u.id, u.name, u.birthday, t.name AS team, COUNT(e.id) AS entries"
            " FROM users u LEFT JOIN teams t ON t.id = u.team_id"
            " LEFT JOIN entries e ON e.name = u.name"
            " GROUP BY u.id ORDER BY u.name COLLATE NOCASE",
            conn,
        )
    df["birthday"] = pd.to_datetime(df["birthday"])
    df["team"] = df["team"].astype("object")
    return df


def _user_fields(conn: sqlite3.Connection, user: dict) -> tuple[str, str | None, int | None]:
    """Validate one user row into (name, birthday ISO or None, team id or None)."""
    name = _unique_name(user.get("name"), "User")

    birthday = user.get("birthday")
    if _blank(birthday):
        birthday = None
    else:
        birthday = pd.Timestamp(birthday).date()
        if birthday > date.today():
            raise ValueError(f"Birthday of {name!r} cannot be in the future")
        birthday = birthday.isoformat()

    team = user.get("team")
    if _blank(team):
        team_id = None
    else:
        row = conn.execute("SELECT id FROM teams WHERE name = ?", (str(team).strip(),)).fetchone()
        if not row:
            raise ValueError(f"{team!r} is not a team. Add it on the Teams page first.")
        team_id = row[0]
    return name, birthday, team_id


def _add_user(conn: sqlite3.Connection, user: dict) -> None:
    name, birthday, team_id = _user_fields(conn, user)
    try:
        conn.execute(
            "INSERT INTO users (name, birthday, team_id) VALUES (?, ?, ?)", (name, birthday, team_id)
        )
    except sqlite3.IntegrityError:
        raise ValueError(f"User {name!r} already exists") from None


def _update_user(conn: sqlite3.Connection, user_id: int, user: dict) -> None:
    """Change a user's details. On a rename their existing entries follow the new name."""
    name, birthday, team_id = _user_fields(conn, user)
    (old,) = conn.execute("SELECT name FROM users WHERE id = ?", (int(user_id),)).fetchone()
    try:
        conn.execute(
            "UPDATE users SET name = ?, birthday = ?, team_id = ? WHERE id = ?",
            (name, birthday, team_id, int(user_id)),
        )
    except sqlite3.IntegrityError:
        raise ValueError(f"User {name!r} already exists") from None
    conn.execute("UPDATE entries SET name = ? WHERE name = ?", (name, old))


def _delete_user(conn: sqlite3.Connection, user_id: int) -> None:
    """Remove a user. Refused while they still have entries."""
    (name,) = conn.execute("SELECT name FROM users WHERE id = ?", (int(user_id),)).fetchone()
    (count,) = conn.execute("SELECT COUNT(*) FROM entries WHERE name = ?", (name,)).fetchone()
    if count:
        raise ValueError(
            f"{name!r} has {count} ledger entr{'y' if count == 1 else 'ies'}, so cannot be "
            "removed. Delete or reassign those entries first."
        )
    conn.execute("DELETE FROM users WHERE id = ?", (int(user_id),))


def add_user(name: str, path: Path | str | None = None, birthday=None, team=None) -> None:
    with connect(path) as conn:
        _add_user(conn, {"name": name, "birthday": birthday, "team": team})


def save_users(
    removed: list[int],
    updated: dict[int, dict],
    added: list[dict],
    path: Path | str | None = None,
) -> None:
    """Apply a batch of user changes by user id. If any one is invalid, none are applied.

    User rows are dicts with `name`, and optionally `birthday` and `team` (a team name).
    """
    with connect(path) as conn:
        for user_id in removed:
            _delete_user(conn, user_id)
        for user_id, user in updated.items():
            _update_user(conn, user_id, user)
        for user in added:
            _add_user(conn, user)


# ---------------------------------------------------------------- entries


def add_entry(entry: dict, path: Path | str | None = None) -> int:
    e = _clean(entry)
    with connect(path) as conn:
        e["name"] = _user_name(conn, e["name"])
        e["content"] = _content_name(conn, e["content"])
        cur = conn.execute(
            f"INSERT INTO entries ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
            [e[c] for c in COLUMNS],
        )
        return cur.lastrowid


def update_entry(entry_id: int, entry: dict, path: Path | str | None = None) -> None:
    e = _clean(entry)
    with connect(path) as conn:
        e["name"] = _user_name(conn, e["name"])
        e["content"] = _content_name(conn, e["content"])
        conn.execute(
            f"UPDATE entries SET {', '.join(f'{c} = ?' for c in COLUMNS)} WHERE id = ?",
            [e[c] for c in COLUMNS] + [int(entry_id)],
        )


def delete_entries(ids: list[int], path: Path | str | None = None) -> None:
    """Delete entries, along with their screenshot files."""
    ids = [int(i) for i in ids]
    with connect(path) as conn:
        marks = ", ".join("?" * len(ids))
        files = [
            r[0]
            for r in conn.execute(
                f"SELECT screenshot FROM entries WHERE id IN ({marks}) AND screenshot <> ''", ids
            )
        ]
        conn.executemany("DELETE FROM entries WHERE id = ?", [(i,) for i in ids])
    for name in files:
        screenshot_path(name, path).unlink(missing_ok=True)


def load_entries(path: Path | str | None = None) -> pd.DataFrame:
    """All entries, oldest first, with `date` as datetime.date objects.

    `balance` is the running total of income - outcome up to and including each entry.
    `screenshot` is the entry's screenshot file name, or empty.
    """
    with connect(path) as conn:
        df = pd.read_sql_query(
            f"SELECT id, {', '.join(COLUMNS)}, screenshot FROM entries ORDER BY date, id", conn
        )
    df["date"] = pd.to_datetime(df["date"]).dt.date
    balance = (df["income"] - df["outcome"]).cumsum().round(2)
    df.insert(df.columns.get_loc("extra"), "balance", balance)
    return df


# ---------------------------------------------------------------- screenshots

# Pillow format name -> file extension, for the image types accepted as screenshots.
IMAGE_TYPES = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp", "GIF": ".gif"}


def screenshots_dir(path: Path | str | None = None) -> Path:
    """Folder holding screenshot files, next to the database."""
    return Path(path or DB_PATH).parent / "screenshots"


def screenshot_path(name: str, path: Path | str | None = None) -> Path:
    return screenshots_dir(path) / name


def set_screenshot(entry_id: int, data: bytes, path: Path | str | None = None) -> str:
    """Attach an image to an entry as its screenshot, replacing any earlier one.

    The file type is taken from the image data itself, not from a file name.
    Returns the stored file name.
    """
    try:
        with Image.open(io.BytesIO(data)) as image:
            kind = image.format
            image.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise ValueError("That file is not a readable image") from None
    if kind not in IMAGE_TYPES:
        raise ValueError("Screenshot must be a PNG, JPEG, WEBP or GIF image")

    entry_id = int(entry_id)
    with connect(path) as conn:
        row = conn.execute("SELECT screenshot FROM entries WHERE id = ?", (entry_id,)).fetchone()
        if row is None:
            raise ValueError("That entry no longer exists")
        name = f"{entry_id}-{uuid.uuid4().hex[:8]}{IMAGE_TYPES[kind]}"
        screenshots_dir(path).mkdir(parents=True, exist_ok=True)
        screenshot_path(name, path).write_bytes(data)
        conn.execute("UPDATE entries SET screenshot = ? WHERE id = ?", (name, entry_id))
    if row[0]:
        screenshot_path(row[0], path).unlink(missing_ok=True)
    return name


def remove_screenshot(entry_id: int, path: Path | str | None = None) -> None:
    with connect(path) as conn:
        row = conn.execute("SELECT screenshot FROM entries WHERE id = ?", (int(entry_id),)).fetchone()
        conn.execute("UPDATE entries SET screenshot = '' WHERE id = ?", (int(entry_id),))
    if row and row[0]:
        screenshot_path(row[0], path).unlink(missing_ok=True)
