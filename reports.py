"""Daily reports: each person writes one report a day, in their own words.

A report belongs to one user and one day. It can be written and changed during that
day only; afterwards it stays as it was. Admins read reports and do not write them.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd

import db

MAX_LENGTH = 5000


def writes_reports(role: str) -> bool:
    """Whether someone with this role is expected to hand in a daily report."""
    return role != "admin"


def save_report(
    user_id: int,
    text: str,
    path: Path | str | None = None,
    day: date | None = None,
    now: datetime | None = None,
) -> None:
    """Hand in or change a user's report for `day` (today unless given)."""
    text = str(text or "").strip()
    if not text:
        raise ValueError("Write something before handing in the report.")
    if len(text) > MAX_LENGTH:
        raise ValueError(
            f"A report can be {MAX_LENGTH:,} characters at most; this one is {len(text):,}."
        )
    day = day or date.today()
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    with db.connect(path) as conn:
        if not conn.execute("SELECT 1 FROM users WHERE id = ?", (int(user_id),)).fetchone():
            raise ValueError("This user no longer exists.")
        conn.execute(
            "INSERT INTO reports (user_id, date, text, updated) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(user_id, date) DO UPDATE SET text = excluded.text,"
            " updated = excluded.updated",
            (int(user_id), day.isoformat(), text, stamp),
        )


def get_report(user_id: int, day: date, path: Path | str | None = None) -> dict | None:
    """A user's report for one day as {text, updated}, or None if there is none."""
    with db.connect(path) as conn:
        row = conn.execute(
            "SELECT text, updated FROM reports WHERE user_id = ? AND date = ?",
            (int(user_id), day.isoformat()),
        ).fetchone()
    return {"text": row[0], "updated": datetime.fromisoformat(row[1])} if row else None


def load_reports(
    path: Path | str | None = None,
    day: date | None = None,
    user_id: int | None = None,
    limit: int | None = None,
) -> pd.DataFrame:
    """Reports, newest day first then by name: user_id, name, team, date, text, updated.

    `day` keeps one day, `user_id` one person, `limit` the newest that many.
    """
    where, values = [], []
    if day is not None:
        where.append("r.date = ?")
        values.append(day.isoformat())
    if user_id is not None:
        where.append("r.user_id = ?")
        values.append(int(user_id))
    sql = (
        "SELECT r.user_id, u.name, t.name AS team, r.date, r.text, r.updated"
        " FROM reports r JOIN users u ON u.id = r.user_id"
        " LEFT JOIN teams t ON t.id = u.team_id"
        + (" WHERE " + " AND ".join(where) if where else "")
        + " ORDER BY r.date DESC, u.name COLLATE NOCASE"
        + (f" LIMIT {int(limit)}" if limit else "")
    )
    with db.connect(path) as conn:
        df = pd.read_sql_query(sql, conn, params=values)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df["updated"] = pd.to_datetime(df["updated"])
    # None, not NaN, for someone in no team.
    df["team"] = pd.Series(
        [t if isinstance(t, str) else None for t in df["team"]], index=df.index, dtype="object"
    )
    return df


def day_overview(
    users: pd.DataFrame, reports: pd.DataFrame, names: list[str] | None = None
) -> tuple[pd.DataFrame, list[str]]:
    """One day's reports as the reader may see them, and who has not handed one in.

    `users` is db.load_users(), `reports` is load_reports(day=...), and `names` the
    people the reader may see (None: everyone). Someone is expected to report when they
    can log in and are not an admin.
    """
    if names is not None:
        users = users[users["name"].isin(names)]
        reports = reports[reports["name"].isin(names)]
    expected = users[users["login"] & users["role"].map(writes_reports)]["name"].tolist()
    done = {name.casefold() for name in reports["name"]}
    missing = [name for name in expected if name.casefold() not in done]
    return reports.reset_index(drop=True), missing
