"""SQLite storage for ledger entries."""

from __future__ import annotations

import hashlib
import hmac
import io
import math
import os
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
from PIL import Image, UnidentifiedImageError

import network
from i18n import later, plural, tr

# FINANCE_DB points the app at another database file, e.g. a throwaway copy for testing.
DB_PATH = Path(os.environ.get("FINANCE_DB") or Path(__file__).parent / "data" / "finance.db")

# What a person may do once logged in. See access.py for what each role can see.
ROLES = ["admin", "manager", "user"]
MIN_PASSWORD = 8
SESSION_DAYS = 30

# Stored columns. Balance is not stored: load_entries derives it as a running total.
COLUMNS = ["cycle", "date", "name", "content", "income", "outcome", "extra"]

# Entries with these contents (lower case) belong to nobody, so they may have no name.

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
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    organized TEXT                              -- cycle (MM/YYYY) the team was organized in; its
                                                -- manager sees no finance records of earlier cycles
);
CREATE TABLE IF NOT EXISTS contents (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name_optional INTEGER NOT NULL DEFAULT 0    -- 1: an entry with this content may have no name
);
CREATE TABLE IF NOT EXISTS users (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL UNIQUE COLLATE NOCASE,
    birthday TEXT,                              -- ISO YYYY-MM-DD, optional
    team_id  INTEGER REFERENCES teams(id),      -- optional; a user is in at most one team
    role     TEXT NOT NULL DEFAULT 'user',      -- admin, manager or user
    password TEXT,                              -- scrypt hash; NULL means they cannot log in
    device   TEXT,                              -- SHA-256 of the id of their one registered device
    address  TEXT,                              -- network addresses they may log in from; NULL: any
    shown    INTEGER NOT NULL DEFAULT 1         -- 0: left out of the finance tables and the reports
);
CREATE TABLE IF NOT EXISTS sessions (
    token   TEXT PRIMARY KEY,                   -- SHA-256 of the token kept in the browser
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires TEXT NOT NULL                       -- ISO date-time
);
CREATE TABLE IF NOT EXISTS reports (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    date    TEXT NOT NULL,                      -- ISO YYYY-MM-DD: the day the report is for
    text    TEXT NOT NULL,                      -- the whole report, before it had parts
    updated TEXT NOT NULL,                      -- ISO date-time it was last handed in
    admin_note TEXT NOT NULL DEFAULT '',        -- a message only the admin reads
    approved TEXT,                              -- ISO date-time the admin approved it; NULL: not yet
    UNIQUE (user_id, date)
);
CREATE TABLE IF NOT EXISTS jobs (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title   TEXT NOT NULL,
    salary  REAL,                               -- optional
    started TEXT,                               -- ISO YYYY-MM-DD, optional
    stack    TEXT NOT NULL DEFAULT '',          -- the technologies used on the job
    platform TEXT NOT NULL DEFAULT ''           -- where the job is from, e.g. a freelance site
);
CREATE TABLE IF NOT EXISTS report_topics (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS report_items (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    kind      TEXT NOT NULL,                    -- 'job' or 'topic'
    ref_id    INTEGER,                          -- the job or topic it was written under
    title     TEXT NOT NULL,                    -- its name then, kept if it is later removed
    text      TEXT NOT NULL,
    hours     REAL                              -- hours worked on it that day; NULL if not given
);
CREATE TABLE IF NOT EXISTS languages (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE    -- as the admin wrote it; English is built in
);
CREATE TABLE IF NOT EXISTS translations (
    language_id INTEGER NOT NULL REFERENCES languages(id) ON DELETE CASCADE,
    source      TEXT NOT NULL,                  -- the English text, as in the code
    text        TEXT NOT NULL,                  -- its wording in that language
    PRIMARY KEY (language_id, source)
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_failures (
    key   TEXT PRIMARY KEY,                     -- "name|address", or "|address" for any name
    count INTEGER NOT NULL,                     -- wrong passwords in a row
    last  REAL NOT NULL                         -- when the latest one was (seconds, time.time())
);
"""

# Database files this run of the app has already brought up to date; see connect().
_prepared: set[str] = set()


def forget_prepared(path: Path | str | None = None) -> None:
    """Have the next connect() bring the file up to date again, e.g. after it was
    replaced by an older copy."""
    _prepared.discard(str(Path(path or DB_PATH)))



@contextmanager
def connect(path: Path | str | None = None):
    """A connection to the database, committed when the block ends without an error.

    The tables are created and older files brought up to date the first time a file is
    opened in this run of the app, not on every call.
    """
    path = Path(path or DB_PATH)
    if not path.exists():
        _prepared.discard(str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        if str(path) not in _prepared:
            _prepare(conn)
            conn.commit()
            _prepared.add(str(path))
        yield conn
        conn.commit()
    finally:
        conn.close()


def _prepare(conn: sqlite3.Connection) -> None:
    """Create the tables and bring a file from an older version of the app up to date."""
    conn.executescript(_SCHEMA)
    # A list of locked cycles existed briefly; the active cycle replaced it.
    conn.execute("DROP TABLE IF EXISTS locked_cycles")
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
    # Users tables from before logins were added.
    if "role" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")
    if "password" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN password TEXT")
    if "device" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN device TEXT")
    if "address" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN address TEXT")
    if "shown" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN shown INTEGER NOT NULL DEFAULT 1")
    if "organized" not in {r[1] for r in conn.execute("PRAGMA table_info(teams)")}:
        conn.execute("ALTER TABLE teams ADD COLUMN organized TEXT")
    # Jobs tables from before the tech stack and platform were added.
    job_columns = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
    if "stack" not in job_columns:
        conn.execute("ALTER TABLE jobs ADD COLUMN stack TEXT NOT NULL DEFAULT ''")
    if "platform" not in job_columns:
        conn.execute("ALTER TABLE jobs ADD COLUMN platform TEXT NOT NULL DEFAULT ''")
    if "hours" not in {r[1] for r in conn.execute("PRAGMA table_info(report_items)")}:
        conn.execute("ALTER TABLE report_items ADD COLUMN hours REAL")
    if "approved" not in {r[1] for r in conn.execute("PRAGMA table_info(reports)")}:
        conn.execute("ALTER TABLE reports ADD COLUMN approved TEXT")
    # Reports from before they were split into parts.
    if "admin_note" not in {r[1] for r in conn.execute("PRAGMA table_info(reports)")}:
        conn.execute("ALTER TABLE reports ADD COLUMN admin_note TEXT NOT NULL DEFAULT ''")
    if "name_optional" not in {r[1] for r in conn.execute("PRAGMA table_info(contents)")}:
        conn.execute("ALTER TABLE contents ADD COLUMN name_optional INTEGER NOT NULL DEFAULT 0")
        # Until this setting existed, "sent to DS" was the one content allowed no name.
        conn.execute("UPDATE contents SET name_optional = 1 WHERE name = 'sent to DS'")
    # Entries made before the users list existed: keep their names pickable.
    conn.execute(
        "INSERT OR IGNORE INTO users (name)"
        " SELECT DISTINCT name FROM entries WHERE TRIM(name) <> ''"
    )
    # Likewise for contents typed freely before the contents list existed.
    conn.execute(
        "INSERT OR IGNORE INTO contents (name)"
        " SELECT DISTINCT TRIM(content) FROM entries WHERE TRIM(content) <> ''"
    )


def valid_cycle(cycle: str) -> bool:
    return bool(_CYCLE_RE.match(cycle or ""))


def cycle_of(d: date) -> str:
    return f"{d.month:02d}/{d.year}"


def cycle_sort_key(cycle: str) -> tuple[int, int]:
    """Sort MM/YYYY chronologically (plain string sort would go by month)."""
    month, year = cycle.split("/")
    return int(year), int(month)


def next_cycle(cycle: str) -> str:
    year, month = cycle_sort_key(cycle)
    return f"01/{year + 1}" if month == 12 else f"{month + 1:02d}/{year}"


def current_cycle(path: Path | str | None = None) -> str:
    """The latest cycle the ledger has entries in; this month's while it is empty."""
    with connect(path) as conn:
        cycles = [row[0] for row in conn.execute("SELECT DISTINCT cycle FROM entries")]
    return max(cycles, key=cycle_sort_key) if cycles else cycle_of(date.today())


def get_active_cycle(path: Path | str | None = None) -> str:
    """The cycle new entries go in. The admin sets it; until then it is current_cycle()."""
    with connect(path) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = 'active_cycle'").fetchone()
    return row[0] if row and valid_cycle(row[0]) else current_cycle(path)


def set_active_cycle(cycle: str, path: Path | str | None = None) -> None:
    cycle = str(cycle or "").strip()
    if not valid_cycle(cycle):
        raise ValueError(tr("Cycle must be MM/YYYY (e.g. 12/2026), got {0!r}", cycle))
    with connect(path) as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('active_cycle', ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (cycle,),
        )


def new_entry_cycles(path: Path | str | None = None) -> list[str]:
    """The cycles an admin may put a new entry in: the active one and the one after it.

    A team manager's new entries always go in the first, the active cycle.
    """
    active = get_active_cycle(path)
    return [active, next_cycle(active)]



def _clean(entry: dict) -> dict:
    """Validate and normalise one entry. Raises ValueError with a readable message.

    Whether the name may be empty depends on the content, so that is _check_name.
    """
    name = "" if _blank(entry.get("name")) else str(entry["name"]).strip()
    d = entry.get("date")
    if _blank(d):
        raise ValueError(tr("Date is required"))
    d = pd.Timestamp(d).date()
    # An empty cycle means the month of the entry's date.
    cycle = cycle_of(d) if _blank(entry.get("cycle")) else str(entry["cycle"]).strip()
    if not valid_cycle(cycle):
        raise ValueError(tr("Cycle must be MM/YYYY (e.g. 12/2026), got {0!r}", cycle))
    d = d.isoformat()

    def money(key: str) -> float:
        v = entry.get(key)
        v = 0.0 if v is None or pd.isna(v) else round(float(v), 2)
        if v < 0:
            raise ValueError(tr("{0} cannot be negative", tr(key.capitalize())))
        return v

    def text(key: str) -> str:
        v = entry.get(key)
        return "" if v is None or (not isinstance(v, str) and pd.isna(v)) else str(v).strip()

    content = text("content")
    if not content:
        raise ValueError(tr("Content is required"))

    if not (money("income") or money("outcome")):
        raise ValueError(tr("Enter an income or an outcome: one of them must be more than 0"))

    return {
        "cycle": cycle,
        "date": d,
        "name": name,
        "content": content,
        "income": money("income"),
        "outcome": money("outcome"),
        "extra": text("extra"),
    }


def _check_name(entry: dict, name_optional: set[str]) -> None:
    """An entry needs a name unless its content is one that allows going without."""
    if not entry["name"] and entry["content"].casefold() not in name_optional:
        raise ValueError(
            tr(
                "Name is required: content {0!r} does not allow an entry without a name (that is "
                "set on the Contents page)",
                entry['content'],
            )
        )


def _name_optional(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM contents WHERE name_optional = 1")
    return {row[0].casefold() for row in rows}


def name_optional_contents(path: Path | str | None = None) -> set[str]:
    """The contents, lower-cased, whose entries may have no name."""
    with connect(path) as conn:
        return _name_optional(conn)


def clean_entry(entry: dict, name_optional: set[str] | None) -> dict:
    """Validate one entry without saving it. `name_optional` is name_optional_contents();
    None skips the name rule, as an import does."""
    cleaned = _clean(entry)
    if name_optional is not None:
        _check_name(cleaned, name_optional)
    return cleaned


def _user_name(conn: sqlite3.Connection, name: str) -> str:
    """The name as spelled in the users list; empty stays empty.

    Raises ValueError if it is not a user.
    """
    if not name:
        return ""
    row = conn.execute("SELECT name FROM users WHERE name = ?", (name,)).fetchone()
    if not row:
        raise ValueError(tr("{0!r} is not in the users list. Add them under Users first.", name))
    return row[0]


def _blank(value) -> bool:
    return value is None or (not isinstance(value, str) and pd.isna(value)) or str(value).strip() == ""


def _unique_name(value, what: str) -> str:
    if _blank(value):
        raise ValueError(tr("{0} name is required", tr(what)))
    return str(value).strip()


# ---------------------------------------------------------------- contents


def _content_name(conn: sqlite3.Connection, content: str) -> str:
    """The content as spelled in the contents list; empty stays empty."""
    if not content:
        return ""
    row = conn.execute("SELECT name FROM contents WHERE name = ?", (content,)).fetchone()
    if not row:
        raise ValueError(tr(
            "{0!r} is not in the contents list. Add it under Contents first.",
            content,
        ))
    return row[0]


def list_contents(path: Path | str | None = None) -> list[str]:
    return load_contents(path)["name"].tolist()


def load_contents(path: Path | str | None = None) -> pd.DataFrame:
    """Contents sorted by name: id, name, and whether an entry with it may have no name."""
    with connect(path) as conn:
        df = pd.read_sql_query(
            "SELECT id, name, name_optional FROM contents ORDER BY name COLLATE NOCASE", conn
        )
    df["name_optional"] = df["name_optional"].astype(bool)
    return df


def _add_content(conn: sqlite3.Connection, name, name_optional: bool = False) -> None:
    name = _unique_name(name, later("Content"))
    try:
        conn.execute(
            "INSERT INTO contents (name, name_optional) VALUES (?, ?)",
            (name, int(bool(name_optional))),
        )
    except sqlite3.IntegrityError:
        raise ValueError(tr("Content {0!r} already exists", name)) from None


def add_content(
    name: str, path: Path | str | None = None, name_optional: bool = False
) -> None:
    with connect(path) as conn:
        _add_content(conn, name, name_optional)


def save_contents(
    removed: list[int],
    renamed: dict[int, str],
    added: list,
    path: Path | str | None = None,
    name_optional: dict[int, bool] | None = None,
) -> None:
    """Apply a batch of content changes by content id. If any one is invalid, none are applied.

    A content still used by ledger entries cannot be removed. On a rename the
    entries using it follow the new name. Renaming a content to the name of another one
    merges the two: its entries move to the other and it is removed. `added` holds names, or (name, name_optional)
    pairs; `name_optional` changes that setting of existing contents by id. It cannot be
    switched off while entries with that content have no name.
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
                    tr(
                        "{0!r} is used by {1}, so cannot be removed. Delete or change those "
                        "entries first.",
                        name,
                        plural(count, "{0} ledger entry", "{0} ledger entries"),
                    )
                )
            conn.execute("DELETE FROM contents WHERE id = ?", (int(content_id),))
        for content_id, name in renamed.items():
            name = _unique_name(name, later("Content"))
            (old,) = conn.execute(
                "SELECT name FROM contents WHERE id = ?", (int(content_id),)
            ).fetchone()
            other = conn.execute(
                "SELECT id, name, name_optional FROM contents WHERE name = ? AND id != ?",
                (name, int(content_id)),
            ).fetchone()
            if other:
                # Renamed to the name of another content: the two are the same thing, so
                # this one's entries move over to the other and this one goes.
                _, name, optional = other
                (nameless,) = conn.execute(
                    "SELECT COUNT(*) FROM entries WHERE content = ? AND name = ''", (old,)
                ).fetchone()
                if nameless and not optional:
                    raise ValueError(
                        tr(
                            "{0!r} has {1} without a name, which {2!r} does not allow. Tick "
                            "\"Name can be empty\" for {3!r} first, or give those entries a "
                            "name.",
                            old,
                            plural(nameless, "{0} ledger entry", "{0} ledger entries"),
                            name,
                            name,
                        )
                    )
                conn.execute("DELETE FROM contents WHERE id = ?", (int(content_id),))
            else:
                conn.execute("UPDATE contents SET name = ? WHERE id = ?", (name, int(content_id)))
            conn.execute("UPDATE entries SET content = ? WHERE content = ?", (name, old))
        for content_id, optional in (name_optional or {}).items():
            (name,) = conn.execute(
                "SELECT name FROM contents WHERE id = ?", (int(content_id),)
            ).fetchone()
            (count,) = conn.execute(
                "SELECT COUNT(*) FROM entries WHERE content = ? AND name = ''", (name,)
            ).fetchone()
            if count and not optional:
                raise ValueError(
                    tr(
                        "{0!r} has {1} without a name, so it must keep allowing that. Give "
                        "those entries a name first.",
                        name,
                        plural(count, "{0} ledger entry", "{0} ledger entries"),
                    )
                )
            conn.execute(
                "UPDATE contents SET name_optional = ? WHERE id = ?",
                (int(bool(optional)), int(content_id)),
            )
        for item in added:
            name, optional = item if isinstance(item, (tuple, list)) else (item, False)
            _add_content(conn, name, optional)


# ---------------------------------------------------------------- teams


def list_teams(path: Path | str | None = None) -> list[str]:
    return load_teams(path)["name"].tolist()


def load_teams(path: Path | str | None = None) -> pd.DataFrame:
    """Teams sorted by name, with how many users each has and the cycle each was
    organized in (`organized`: MM/YYYY, or None if not set)."""
    with connect(path) as conn:
        df = pd.read_sql_query(
            "SELECT t.id, t.name, t.organized, COUNT(u.id) AS members FROM teams t"
            " LEFT JOIN users u ON u.team_id = t.id"
            " GROUP BY t.id ORDER BY t.name COLLATE NOCASE",
            conn,
        )
    # Empty ones come back as None or as NaN, depending on what else is in the column.
    df["organized"] = pd.Series(
        [c if isinstance(c, str) and c else None for c in df["organized"]], dtype="object"
    )
    return df


def set_team_organized(team_id: int, cycle: str | None, path: Path | str | None = None) -> None:
    """Set the cycle (MM/YYYY) a team was organized in; None clears it.

    The team's manager sees no finance records of cycles before that one.
    """
    cycle = (cycle or "").strip() or None
    if cycle and not valid_cycle(cycle):
        raise ValueError(tr("A cycle is written MM/YYYY, like 12/2026, not {0!r}", cycle))
    with connect(path) as conn:
        if not conn.execute("SELECT 1 FROM teams WHERE id = ?", (int(team_id),)).fetchone():
            raise ValueError(tr("This team no longer exists"))
        conn.execute("UPDATE teams SET organized = ? WHERE id = ?", (cycle, int(team_id)))


def _add_team(conn: sqlite3.Connection, name) -> None:
    name = _unique_name(name, later("Team"))
    try:
        conn.execute("INSERT INTO teams (name) VALUES (?)", (name,))
    except sqlite3.IntegrityError:
        raise ValueError(tr("Team {0!r} already exists", name)) from None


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
            name = _unique_name(name, later("Team"))
            try:
                conn.execute("UPDATE teams SET name = ? WHERE id = ?", (name, int(team_id)))
            except sqlite3.IntegrityError:
                raise ValueError(tr("Team {0!r} already exists", name)) from None
        for name in added:
            _add_team(conn, name)


def set_team_members(team_id: int, names: list[str], path: Path | str | None = None) -> None:
    """Make exactly these users the team's members.

    A user is in one team at most, so someone listed here leaves the team they were in.
    Members left out stay in the users list, without a team.
    """
    with connect(path) as conn:
        if not conn.execute("SELECT 1 FROM teams WHERE id = ?", (int(team_id),)).fetchone():
            raise ValueError(tr("This team no longer exists"))
        user_ids = []
        for name in names:
            row = conn.execute("SELECT id FROM users WHERE name = ?", (str(name).strip(),)).fetchone()
            if not row:
                raise ValueError(tr("{0!r} is not in the users list", name))
            user_ids.append(row[0])
        conn.execute("UPDATE users SET team_id = NULL WHERE team_id = ?", (int(team_id),))
        conn.executemany(
            "UPDATE users SET team_id = ? WHERE id = ?", [(int(team_id), uid) for uid in user_ids]
        )


# ---------------------------------------------------------------- users


def list_users(path: Path | str | None = None) -> list[str]:
    return load_users(path)["name"].tolist()


def load_users(path: Path | str | None = None) -> pd.DataFrame:
    """Users sorted by name: birthday (datetime64, NaT if unset), team name, role,
    whether they have a password (`login`), whether a device is registered to them
    (`device`), the network addresses they may log in from (`address`, None for any),
    whether they are listed in the finance tables and the reports (`shown`), and their
    entry count."""
    with connect(path) as conn:
        df = pd.read_sql_query(
            "SELECT u.id, u.name, u.birthday, t.name AS team, u.role,"
            " u.password IS NOT NULL AS login, u.device IS NOT NULL AS device, u.address,"
            " u.shown, COUNT(e.id) AS entries"
            " FROM users u LEFT JOIN teams t ON t.id = u.team_id"
            " LEFT JOIN entries e ON e.name = u.name"
            " GROUP BY u.id ORDER BY u.name COLLATE NOCASE",
            conn,
        )
    df["birthday"] = pd.to_datetime(df["birthday"])
    df["team"] = df["team"].astype("object")
    df["login"] = df["login"].astype(bool)
    df["device"] = df["device"].astype(bool)
    df["shown"] = df["shown"].astype(bool)
    df["address"] = pd.Series(
        [
            ", ".join(network.show(rule) for rule in value.split()) if isinstance(value, str) else None
            for value in df["address"].astype("object")
        ],
        index=df.index,
        dtype="object",  # keeps None for "any computer" instead of NaN
    )
    return df


def _role(user: dict, default: str = "user") -> str:
    role = user.get("role")
    if _blank(role):
        return default
    role = str(role).strip().lower()
    if role not in ROLES:
        raise ValueError(tr("Role must be one of {0}, got {1!r}", ', '.join(ROLES), role))
    return role


def _address(user: dict) -> str | None:
    """The addresses a user row asks for, as stored: tidy and space-separated, or None."""
    address = user.get("address")
    if _blank(address):
        return None
    try:
        return " ".join(network.parse(address)) or None
    except ValueError as err:
        raise ValueError(tr("Address of {0!r}: {1}", str(user.get('name')).strip(), err)) from None


def _user_fields(conn: sqlite3.Connection, user: dict) -> tuple[str, str | None, int | None]:
    """Validate one user row into (name, birthday ISO or None, team id or None)."""
    name = _unique_name(user.get("name"), later("User"))

    birthday = user.get("birthday")
    if _blank(birthday):
        birthday = None
    else:
        birthday = pd.Timestamp(birthday).date()
        if birthday > date.today():
            raise ValueError(tr("Birthday of {0!r} cannot be in the future", name))
        birthday = birthday.isoformat()

    team = user.get("team")
    if _blank(team):
        team_id = None
    else:
        row = conn.execute("SELECT id FROM teams WHERE name = ?", (str(team).strip(),)).fetchone()
        if not row:
            raise ValueError(tr("{0!r} is not a team. Add it on the Teams page first.", team))
        team_id = row[0]
    return name, birthday, team_id


def _shown(user: dict, default: int = 1) -> int:
    """Whether a user row asks to be listed; a row that says nothing keeps `default`."""
    value = user.get("shown")
    return int(default) if _blank(value) else int(bool(value))


def _add_user(conn: sqlite3.Connection, user: dict) -> None:
    name, birthday, team_id = _user_fields(conn, user)
    try:
        conn.execute(
            "INSERT INTO users (name, birthday, team_id, role, address, shown)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (name, birthday, team_id, _role(user), _address(user), _shown(user)),
        )
    except sqlite3.IntegrityError:
        raise ValueError(tr("User {0!r} already exists", name)) from None


def _update_user(conn: sqlite3.Connection, user_id: int, user: dict) -> None:
    """Change a user's details. On a rename their existing entries follow the new name.

    Renaming a user to the name of another one merges the two: this user's entries move
    to the other, who keeps their own details and login, and this user is removed.
    """
    name, birthday, team_id = _user_fields(conn, user)
    old, old_role, old_address, old_shown = conn.execute(
        "SELECT name, role, address, shown FROM users WHERE id = ?", (int(user_id),)
    ).fetchone()
    # A row that says nothing about the address leaves it as it is.
    address = _address(user) if "address" in user else old_address
    other = conn.execute(
        "SELECT name, id FROM users WHERE name = ? AND id != ?", (name, int(user_id))
    ).fetchone()
    if other:
        conn.execute("UPDATE entries SET name = ? WHERE name = ?", (other[0], old))
        # Their daily reports move too, except on days the kept user already has one.
        conn.execute(
            "UPDATE OR IGNORE reports SET user_id = ? WHERE user_id = ?", (other[1], int(user_id))
        )
        _delete_reports(conn, user_id)
        conn.execute("UPDATE jobs SET user_id = ? WHERE user_id = ?", (other[1], int(user_id)))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (int(user_id),))
        conn.execute("DELETE FROM users WHERE id = ?", (int(user_id),))
        return
    try:
        conn.execute(
            "UPDATE users SET name = ?, birthday = ?, team_id = ?, role = ?, address = ?,"
            " shown = ? WHERE id = ?",
            (
                name,
                birthday,
                team_id,
                _role(user, old_role),
                address,
                _shown(user, old_shown),
                int(user_id),
            ),
        )
    except sqlite3.IntegrityError:
        raise ValueError(tr("User {0!r} already exists", name)) from None
    conn.execute("UPDATE entries SET name = ? WHERE name = ?", (name, old))


def _delete_reports(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute(
        "DELETE FROM report_items WHERE report_id IN (SELECT id FROM reports WHERE user_id = ?)",
        (int(user_id),),
    )
    conn.execute("DELETE FROM reports WHERE user_id = ?", (int(user_id),))


def _delete_user(conn: sqlite3.Connection, user_id: int) -> None:
    """Remove a user. Refused while they still have entries."""
    (name,) = conn.execute("SELECT name FROM users WHERE id = ?", (int(user_id),)).fetchone()
    (count,) = conn.execute("SELECT COUNT(*) FROM entries WHERE name = ?", (name,)).fetchone()
    if count:
        raise ValueError(
            tr(
                "{0!r} has {1}, so cannot be removed. Delete or reassign those entries "
                "first.",
                name,
                plural(count, "{0} ledger entry", "{0} ledger entries"),
            )
        )
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (int(user_id),))
    _delete_reports(conn, user_id)
    conn.execute("DELETE FROM jobs WHERE user_id = ?", (int(user_id),))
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

    User rows are dicts with `name`, and optionally `birthday`, `team` (a team name),
    `role`, `address` (the network addresses they may log in from; empty for any) and
    `shown` (False leaves them out of the finance tables and the reports). The last admin who can log in cannot be removed or given another role.
    """
    with connect(path) as conn:
        had_admin = _admin_count(conn) > 0
        for user_id in removed:
            _delete_user(conn, user_id)
        for user_id, user in updated.items():
            _update_user(conn, user_id, user)
        for user in added:
            _add_user(conn, user)
        if had_admin and not _admin_count(conn):
            raise ValueError(tr("There must be at least one admin who can log in"))


# ---------------------------------------------------------------- logins


def _admin_count(conn: sqlite3.Connection) -> int:
    """Admins who can log in."""
    return conn.execute(
        "SELECT COUNT(*) FROM users WHERE role = 'admin' AND password IS NOT NULL"
    ).fetchone()[0]


def has_admin(path: Path | str | None = None) -> bool:
    """False until the first admin account is set up."""
    with connect(path) as conn:
        return _admin_count(conn) > 0


def _hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def _password_matches(password: str, stored: str | None) -> bool:
    try:
        _, salt, _ = stored.split("$")
        expected = _hash_password(password, bytes.fromhex(salt))
    except (AttributeError, ValueError):
        # No such user or no password: still spend the time, so timing tells nothing.
        _hash_password(password)
        return False
    return hmac.compare_digest(expected, stored)


def _check_password(password) -> str:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise ValueError(tr("The password must be at least {0} characters", MIN_PASSWORD))
    return password


def _account(row) -> dict | None:
    """id, name, role, team and team_since: the cycle the team was organized in, or None."""
    if row is None:
        return None
    return dict(zip(("id", "name", "role", "team", "team_since"), row))


_ACCOUNT_SQL = (
    "SELECT u.id, u.name, u.role, t.name, t.organized"
    " FROM users u LEFT JOIN teams t ON t.id = u.team_id"
)


def get_account(user_id: int, path: Path | str | None = None) -> dict | None:
    """id, name, role and team of someone who can log in; None if they cannot."""
    with connect(path) as conn:
        return _account(
            conn.execute(
                f"{_ACCOUNT_SQL} WHERE u.id = ? AND u.password IS NOT NULL", (int(user_id),)
            ).fetchone()
        )


def verify_login(name: str, password: str, path: Path | str | None = None) -> dict | None:
    """The account for this name and password, or None."""
    with connect(path) as conn:
        row = conn.execute(
            "SELECT id, password FROM users WHERE name = ?", (str(name).strip(),)
        ).fetchone()
    if not _password_matches(password or "", row[1] if row else None):
        return None
    return get_account(row[0], path)


def set_password(user_id: int, password: str, path: Path | str | None = None) -> None:
    """Give a user a password (so they can log in) or change it. Logs them out everywhere."""
    _check_password(password)
    with connect(path) as conn:
        if not conn.execute("SELECT 1 FROM users WHERE id = ?", (int(user_id),)).fetchone():
            raise ValueError(tr("This user no longer exists"))
        conn.execute(
            "UPDATE users SET password = ? WHERE id = ?", (_hash_password(password), int(user_id))
        )
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (int(user_id),))


def remove_password(user_id: int, path: Path | str | None = None) -> None:
    """Stop a user from logging in. Their records stay."""
    with connect(path) as conn:
        had_admin = _admin_count(conn) > 0
        conn.execute("UPDATE users SET password = NULL WHERE id = ?", (int(user_id),))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (int(user_id),))
        if had_admin and not _admin_count(conn):
            raise ValueError(tr("There must be at least one admin who can log in"))


def create_first_admin(name: str, password: str, path: Path | str | None = None) -> dict:
    """Set up the first admin: a new user, or an existing one by name. Only while none exists."""
    _check_password(password)
    with connect(path) as conn:
        if _admin_count(conn):
            raise ValueError(tr("An admin account already exists"))
        name = _unique_name(name, later("User"))
        row = conn.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()
        if row:
            user_id = row[0]
        else:
            user_id = conn.execute("INSERT INTO users (name) VALUES (?)", (name,)).lastrowid
        conn.execute(
            "UPDATE users SET role = 'admin', password = ? WHERE id = ?",
            (_hash_password(password), user_id),
        )
    return get_account(user_id, path)


# Wrong passwords are counted so that guessing is slow. They are counted for a name
# together with the network address they came from, so a stranger typing wrong passwords
# cannot lock someone out of their own computer, and for the address alone, so one
# computer cannot go on guessing under name after name. The counts are in the database:
# restarting the app does not clear them.
MAX_ATTEMPTS = 5  # for one name from one address
MAX_ADDRESS_ATTEMPTS = 20  # from one address, whatever the name
LOCK_SECONDS = 300


def _failure_keys(name: str, address: str | None) -> list[tuple[str, int]]:
    address = address or "local"  # the computer that runs the app
    return [
        (f"{str(name).strip().casefold()}|{address}", MAX_ATTEMPTS),
        (f"|{address}", MAX_ADDRESS_ATTEMPTS),
    ]


def login_wait(
    name: str, address: str | None, path: Path | str | None = None, now: float | None = None
) -> int:
    """Seconds until this name may be tried again from this address; 0 if it may now."""
    now = time.time() if now is None else now
    wait = 0.0
    with connect(path) as conn:
        for key, limit in _failure_keys(name, address):
            row = conn.execute(
                "SELECT count, last FROM login_failures WHERE key = ?", (key,)
            ).fetchone()
            if row and row[0] >= limit:
                wait = max(wait, row[1] + LOCK_SECONDS - now)
    return max(0, math.ceil(wait))


def record_login_failure(
    name: str, address: str | None, path: Path | str | None = None, now: float | None = None
) -> None:
    """Count one wrong password. A count starts again once LOCK_SECONDS pass without one."""
    now = time.time() if now is None else now
    with connect(path) as conn:
        conn.execute("DELETE FROM login_failures WHERE last < ?", (now - 24 * 3600,))
        for key, _ in _failure_keys(name, address):
            row = conn.execute(
                "SELECT count, last FROM login_failures WHERE key = ?", (key,)
            ).fetchone()
            count = row[0] if row and now - row[1] < LOCK_SECONDS else 0
            conn.execute(
                "INSERT INTO login_failures (key, count, last) VALUES (?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET count = excluded.count, last = excluded.last",
                (key, count + 1, now),
            )


def clear_login_failures(name: str, address: str | None, path: Path | str | None = None) -> None:
    """After a right password: forget the wrong ones for this name from this address."""
    with connect(path) as conn:
        conn.execute(
            "DELETE FROM login_failures WHERE key = ?", (_failure_keys(name, address)[0][0],)
        )


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id: int, path: Path | str | None = None) -> str:
    """A new login token for the browser to keep. Only its hash is stored."""
    token = secrets.token_urlsafe(32)
    expires = (datetime.now() + timedelta(days=SESSION_DAYS)).isoformat(timespec="seconds")
    with connect(path) as conn:
        conn.execute("DELETE FROM sessions WHERE expires < ?", (datetime.now().isoformat(),))
        conn.execute(
            "INSERT INTO sessions (token, user_id, expires) VALUES (?, ?, ?)",
            (_token_hash(token), int(user_id), expires),
        )
    return token


def session_account(token: str | None, path: Path | str | None = None) -> dict | None:
    """The account a browser token belongs to, or None if it is unknown or expired."""
    if not token:
        return None
    with connect(path) as conn:
        row = conn.execute(
            "SELECT user_id FROM sessions WHERE token = ? AND expires > ?",
            (_token_hash(token), datetime.now().isoformat()),
        ).fetchone()
    return get_account(row[0], path) if row else None


def claim_device(user_id: int, device: str | None, path: Path | str | None = None) -> bool:
    """Whether this user may log in from this device.

    The first device a user logs in from becomes theirs. After that only that device is
    accepted, until an admin resets it. `device` is the random id kept in that browser.
    """
    if not device:
        return False
    with connect(path) as conn:
        row = conn.execute("SELECT device FROM users WHERE id = ?", (int(user_id),)).fetchone()
        if row is None:
            return False
        if row[0] is None:
            conn.execute(
                "UPDATE users SET device = ? WHERE id = ?", (_token_hash(device), int(user_id))
            )
            return True
    return hmac.compare_digest(row[0], _token_hash(device))


def device_matches(user_id: int, device: str | None, path: Path | str | None = None) -> bool:
    """Whether this is the user's registered device. Registers nothing."""
    if not device:
        return False
    with connect(path) as conn:
        row = conn.execute("SELECT device FROM users WHERE id = ?", (int(user_id),)).fetchone()
    return bool(row and row[0]) and hmac.compare_digest(row[0], _token_hash(device))


def address_matches(user_id: int, ip: str | None, path: Path | str | None = None) -> bool:
    """Whether this user may use the app from the computer at `ip`.

    Anyone without an address of their own may use any computer. `ip` is None on the
    computer that runs the app, which is nobody's assigned address.
    """
    with connect(path) as conn:
        row = conn.execute("SELECT address FROM users WHERE id = ?", (int(user_id),)).fetchone()
    if row is None:
        return False
    return not row[0] or network.matches(ip, row[0].split())


def reset_device(user_id: int, path: Path | str | None = None) -> None:
    """Forget a user's device and log them out. Their next login registers a new one."""
    with connect(path) as conn:
        conn.execute("UPDATE users SET device = NULL WHERE id = ?", (int(user_id),))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (int(user_id),))


def end_session(token: str | None, path: Path | str | None = None) -> None:
    if token:
        with connect(path) as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (_token_hash(token),))


# ---------------------------------------------------------------- entries


def add_entry(entry: dict, path: Path | str | None = None) -> int:
    e = _clean(entry)
    with connect(path) as conn:
        e["name"] = _user_name(conn, e["name"])
        e["content"] = _content_name(conn, e["content"])
        _check_name(e, _name_optional(conn))
        cur = conn.execute(
            f"INSERT INTO entries ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
            [e[c] for c in COLUMNS],
        )
        return cur.lastrowid


def import_entries(entries: list[dict], path: Path | str | None = None) -> list[int]:
    """Add many entries at once, all or nothing.

    Unlike add_entry, names and contents that are not in the lists yet are added to them,
    and a row may have no name: its content is then set to allow that, so the row can
    still be edited afterwards.
    """
    cleaned = [_clean(entry) for entry in entries]
    with connect(path) as conn:
        ids = []
        for e in cleaned:
            if e["name"] and not conn.execute(
                "SELECT 1 FROM users WHERE name = ?", (e["name"],)
            ).fetchone():
                _add_user(conn, {"name": e["name"]})
            if e["content"] and not conn.execute(
                "SELECT 1 FROM contents WHERE name = ?", (e["content"],)
            ).fetchone():
                _add_content(conn, e["content"])
            e["name"] = _user_name(conn, e["name"])
            e["content"] = _content_name(conn, e["content"])
            if not e["name"]:
                conn.execute(
                    "UPDATE contents SET name_optional = 1 WHERE name = ?", (e["content"],)
                )
            cur = conn.execute(
                f"INSERT INTO entries ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                [e[c] for c in COLUMNS],
            )
            ids.append(cur.lastrowid)
        return ids


def update_entry(entry_id: int, entry: dict, path: Path | str | None = None) -> None:
    e = _clean(entry)
    with connect(path) as conn:
        e["name"] = _user_name(conn, e["name"])
        e["content"] = _content_name(conn, e["content"])
        _check_name(e, _name_optional(conn))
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


def _starting_balance(conn: sqlite3.Connection) -> float:
    row = conn.execute("SELECT value FROM settings WHERE key = 'starting_balance'").fetchone()
    return float(row[0]) if row else 0.0


def get_starting_balance(path: Path | str | None = None) -> float:
    """The balance before the first entry. Zero until it is set."""
    with connect(path) as conn:
        return _starting_balance(conn)


def set_starting_balance(value, path: Path | str | None = None) -> None:
    """May be negative: the ledger can start in debt."""
    if _blank(value):
        value = 0
    try:
        value = round(float(value), 2)
    except (TypeError, ValueError):
        raise ValueError(tr("Starting balance {0!r} is not a number", value)) from None
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(tr("Starting balance is not a number"))
    with connect(path) as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('starting_balance', ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (repr(value),),
        )


def load_entries(path: Path | str | None = None) -> pd.DataFrame:
    """All entries, oldest first, with `date` as datetime.date objects.

    `balance` is the starting balance plus the running total of income - outcome up to
    and including each entry.
    `screenshot` is the entry's screenshot file name, or empty.
    """
    with connect(path) as conn:
        df = pd.read_sql_query(
            f"SELECT id, {', '.join(COLUMNS)}, screenshot FROM entries ORDER BY date, id", conn
        )
        start = _starting_balance(conn)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    balance = (start + (df["income"] - df["outcome"]).cumsum()).round(2)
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
        raise ValueError(tr("That file is not a readable image")) from None
    if kind not in IMAGE_TYPES:
        raise ValueError(tr("Screenshot must be a PNG, JPEG, WEBP or GIF image"))

    entry_id = int(entry_id)
    with connect(path) as conn:
        row = conn.execute("SELECT screenshot FROM entries WHERE id = ?", (entry_id,)).fetchone()
        if row is None:
            raise ValueError(tr("That entry no longer exists"))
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
