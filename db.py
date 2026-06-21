"""SQLite storage for ledger entries."""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import pandas as pd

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
    extra   TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS users (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
-- Entries made before the users list existed: keep their names pickable.
INSERT OR IGNORE INTO users (name) SELECT DISTINCT name FROM entries;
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
    cycle = str(entry.get("cycle") or "").strip()
    if not valid_cycle(cycle):
        raise ValueError(f"Cycle must be MM/YYYY (e.g. 12/2026), got {cycle!r}")
    name = str(entry.get("name") or "").strip()
    if not name:
        raise ValueError("Name is required")
    d = entry.get("date")
    if d is None or pd.isna(d):
        raise ValueError("Date is required")
    d = pd.Timestamp(d).date().isoformat()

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


def list_users(path: Path | str | None = None) -> list[str]:
    return load_users(path)["name"].tolist()


def load_users(path: Path | str | None = None) -> pd.DataFrame:
    """Users sorted by name, with how many ledger entries each has."""
    with connect(path) as conn:
        return pd.read_sql_query(
            "SELECT u.id, u.name, COUNT(e.id) AS entries FROM users u"
            " LEFT JOIN entries e ON e.name = u.name"
            " GROUP BY u.id ORDER BY u.name COLLATE NOCASE",
            conn,
        )


def _add_user(conn: sqlite3.Connection, name: str) -> None:
    name = (name or "").strip()
    if not name:
        raise ValueError("User name is required")
    try:
        conn.execute("INSERT INTO users (name) VALUES (?)", (name,))
    except sqlite3.IntegrityError:
        raise ValueError(f"User {name!r} already exists") from None


def _rename_user(conn: sqlite3.Connection, old: str, new: str) -> None:
    new = (new or "").strip()
    if not new:
        raise ValueError("User name is required")
    old = _user_name(conn, old)
    try:
        conn.execute("UPDATE users SET name = ? WHERE name = ?", (new, old))
    except sqlite3.IntegrityError:
        raise ValueError(f"User {new!r} already exists") from None
    conn.execute("UPDATE entries SET name = ? WHERE name = ?", (new, old))


def _delete_user(conn: sqlite3.Connection, name: str) -> None:
    name = _user_name(conn, name)
    (count,) = conn.execute("SELECT COUNT(*) FROM entries WHERE name = ?", (name,)).fetchone()
    if count:
        raise ValueError(
            f"{name!r} has {count} ledger entr{'y' if count == 1 else 'ies'}, so cannot be "
            "removed. Delete or reassign those entries first."
        )
    conn.execute("DELETE FROM users WHERE name = ?", (name,))


def add_user(name: str, path: Path | str | None = None) -> None:
    with connect(path) as conn:
        _add_user(conn, name)


def rename_user(old: str, new: str, path: Path | str | None = None) -> None:
    """Rename a user; their existing entries follow the new name."""
    with connect(path) as conn:
        _rename_user(conn, old, new)


def delete_user(name: str, path: Path | str | None = None) -> None:
    """Remove a user. Refused while they still have entries."""
    with connect(path) as conn:
        _delete_user(conn, name)


def save_users(
    removed: list[str],
    renamed: dict[str, str],
    added: list[str],
    path: Path | str | None = None,
) -> None:
    """Apply a batch of user changes. If any one is invalid, none are applied."""
    with connect(path) as conn:
        for name in removed:
            _delete_user(conn, name)
        for old, new in renamed.items():
            _rename_user(conn, old, new)
        for name in added:
            _add_user(conn, name)


def add_entry(entry: dict, path: Path | str | None = None) -> int:
    e = _clean(entry)
    with connect(path) as conn:
        e["name"] = _user_name(conn, e["name"])
        cur = conn.execute(
            f"INSERT INTO entries ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
            [e[c] for c in COLUMNS],
        )
        return cur.lastrowid


def update_entry(entry_id: int, entry: dict, path: Path | str | None = None) -> None:
    e = _clean(entry)
    with connect(path) as conn:
        e["name"] = _user_name(conn, e["name"])
        conn.execute(
            f"UPDATE entries SET {', '.join(f'{c} = ?' for c in COLUMNS)} WHERE id = ?",
            [e[c] for c in COLUMNS] + [int(entry_id)],
        )


def delete_entries(ids: list[int], path: Path | str | None = None) -> None:
    with connect(path) as conn:
        conn.executemany("DELETE FROM entries WHERE id = ?", [(int(i),) for i in ids])


def load_entries(path: Path | str | None = None) -> pd.DataFrame:
    """All entries, oldest first, with `date` as datetime.date objects.

    `balance` is the running total of income - outcome up to and including each entry.
    """
    with connect(path) as conn:
        df = pd.read_sql_query(
            f"SELECT id, {', '.join(COLUMNS)} FROM entries ORDER BY date, id", conn
        )
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df.insert(len(df.columns) - 1, "balance", (df["income"] - df["outcome"]).cumsum().round(2))
    return df
