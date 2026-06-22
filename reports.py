"""Daily reports: each person hands in one report a day.

A report has three parts, each optional as long as one of them says something:

  jobs        the hours worked and a note on the work, for each of the person's jobs
  work done   hours and notes under topics, which the person picks from the admin's list
  admin note  a message that only the admin reads

A report belongs to one user and one day. It can be written and changed during that
day only; afterwards it stays as it was. Admins read reports and do not write them.
The admin approves reports; an approved report can no longer be changed by its writer,
unless the admin takes the approval back.

People keep their own list of jobs (title, salary, start date, tech stack, platform). Only they and the
admin see it; a team manager sees the job titles in a report, never the salaries.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path

import pandas as pd

import db
from i18n import tr

MAX_LENGTH = 5000
JOB, TOPIC = "job", "topic"


def writes_reports(role: str) -> bool:
    """Whether someone with this role is expected to hand in a daily report."""
    return role != "admin"


def _blank(value) -> bool:
    return value is None or (not isinstance(value, str) and pd.isna(value)) or not str(value).strip()


def _none_not_nan(values) -> pd.Series:
    return pd.Series([v if isinstance(v, str) else None for v in values], index=values.index, dtype="object")


# ---------------------------------------------------------------- jobs


def load_jobs(path: Path | str | None = None, user_id: int | None = None) -> pd.DataFrame:
    """Jobs by person then start date: id, user_id, name, team, title, salary, started,
    stack, platform."""
    sql = (
        "SELECT j.id, j.user_id, u.name, t.name AS team, j.title, j.salary, j.started,"
        " j.stack, j.platform"
        " FROM jobs j JOIN users u ON u.id = j.user_id LEFT JOIN teams t ON t.id = u.team_id"
        + (" WHERE j.user_id = ?" if user_id is not None else "")
        + " ORDER BY u.name COLLATE NOCASE, j.started IS NULL, j.started, j.id"
    )
    with db.connect(path) as conn:
        df = pd.read_sql_query(sql, conn, params=[int(user_id)] if user_id is not None else [])
    df["started"] = pd.to_datetime(df["started"])
    df["salary"] = df["salary"].astype(float)
    df["team"] = _none_not_nan(df["team"])
    return df


def _job_fields(job: dict) -> tuple[str, float | None, str | None, str, str]:
    if _blank(job.get("title")):
        raise ValueError(tr("Every job needs a title."))
    title = str(job["title"]).strip()
    salary = job.get("salary")
    if _blank(salary):
        salary = None
    else:
        try:
            salary = float(salary)
        except (TypeError, ValueError):
            raise ValueError(tr("Salary of {0!r} must be a number.", title)) from None
        if salary < 0:
            raise ValueError(tr("Salary of {0!r} cannot be negative.", title))
    started = job.get("started")
    started = None if _blank(started) else pd.Timestamp(started).date().isoformat()
    stack, platform = (
        "" if _blank(job.get(field)) else str(job[field]).strip() for field in ("stack", "platform")
    )
    return title, salary, started, stack, platform


def save_jobs(
    user_id: int,
    removed: list[int],
    updated: dict[int, dict],
    added: list[dict],
    path: Path | str | None = None,
) -> None:
    """Apply changes to one person's own jobs. If any is invalid, none are applied.

    Job rows are dicts with `title`, and optionally `salary`, `started`, `stack` (the
    technologies used) and `platform` (where the job is from). Ids that
    are not this person's jobs are refused.
    """
    user_id = int(user_id)
    with db.connect(path) as conn:
        own = {r[0] for r in conn.execute("SELECT id FROM jobs WHERE user_id = ?", (user_id,))}
        if not {int(i) for i in [*removed, *updated]} <= own:
            raise ValueError(tr("You can only change your own jobs."))
        for job_id in removed:
            conn.execute("DELETE FROM jobs WHERE id = ?", (int(job_id),))
        for job_id, job in updated.items():
            conn.execute(
                "UPDATE jobs SET title = ?, salary = ?, started = ?, stack = ?, platform = ?"
                " WHERE id = ?",
                (*_job_fields(job), int(job_id)),
            )
        for job in added:
            conn.execute(
                "INSERT INTO jobs (user_id, title, salary, started, stack, platform)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, *_job_fields(job)),
            )


# ---------------------------------------------------------------- topics


def load_topics(path: Path | str | None = None) -> pd.DataFrame:
    """The topics a report's work can be filed under, in the order they were added: id, name."""
    with db.connect(path) as conn:
        return pd.read_sql_query("SELECT id, name FROM report_topics ORDER BY id", conn)


def save_topics(
    removed: list[int],
    renamed: dict[int, str],
    added: list[str],
    path: Path | str | None = None,
) -> None:
    """Apply changes to the topic list. If any is invalid, none are applied.

    Reports already handed in keep the topic names they were written under.
    """

    def clean(name) -> str:
        if _blank(name):
            raise ValueError(tr("A topic needs a name."))
        return str(name).strip()

    with db.connect(path) as conn:
        try:
            for topic_id in removed:
                conn.execute("DELETE FROM report_topics WHERE id = ?", (int(topic_id),))
            for topic_id, name in renamed.items():
                conn.execute(
                    "UPDATE report_topics SET name = ? WHERE id = ?", (clean(name), int(topic_id))
                )
            for name in added:
                conn.execute("INSERT INTO report_topics (name) VALUES (?)", (clean(name),))
        except sqlite3.IntegrityError:
            raise ValueError(tr("Two topics cannot have the same name.")) from None


# ---------------------------------------------------------------- reports


def _part(text, what: str) -> str:
    text = "" if _blank(text) else str(text).strip()
    if len(text) > MAX_LENGTH:
        raise ValueError(
            tr(
                "{0} can be {1:,} characters at most; this one is {2:,}.",
                what,
                MAX_LENGTH,
                len(text),
            )
        )
    return text


def _hours(value) -> float | None:
    if _blank(value):
        return None
    try:
        hours = float(value)
    except (TypeError, ValueError):
        raise ValueError(tr("Hours must be a number.")) from None
    if not 0 <= hours <= 24:
        raise ValueError(tr("Hours on one line must be between 0 and 24."))
    return hours or None


def save_report(
    user_id: int,
    path: Path | str | None = None,
    *,
    jobs: dict[int, str] | None = None,
    hours: dict[int, float] | None = None,
    topics: dict[int, str] | None = None,
    topic_hours: dict[int, float] | None = None,
    admin_note: str = "",
    day: date | None = None,
    now: datetime | None = None,
) -> None:
    """Hand in or change a user's report for `day` (today unless given).

    `jobs` maps the person's job ids to the note on that job and `hours` to the hours
    worked on it; `topics` and `topic_hours` do the same by topic id. A job or topic
    with neither note nor hours is left out, as not worked on; one with only a note or
    only hours is refused, because a line has to be complete. The report must say
    something in at least one part.
    """
    user_id = int(user_id)
    day = day or date.today()
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    admin_note = _part(admin_note, tr("The note to the admin"))
    with db.connect(path) as conn:
        if not conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone():
            raise ValueError(tr("This user no longer exists."))
        own_jobs = dict(conn.execute("SELECT id, title FROM jobs WHERE user_id = ?", (user_id,)))
        known_topics = dict(conn.execute("SELECT id, name FROM report_topics"))
        items = []
        for kind, notes, worked, known, missing, too_many in (
            (
                JOB,
                jobs or {},
                hours or {},
                own_jobs,
                tr(
                    "One of these jobs is no longer in your job list. Reload the page and "
                    "try again."
                ),
                tr("The hours of all jobs together cannot be more than 24 in a day."),
            ),
            (
                TOPIC,
                topics or {},
                topic_hours or {},
                known_topics,
                tr("One of these topics is no longer available. Reload the page and try again."),
                tr(
                    "The hours of all lines under Work done together cannot be more than 24 "
                    "in a day."
                ),
            ),
        ):
            total = 0.0
            for ref_id in sorted({*notes, *worked}, key=int):
                text = _part(notes.get(ref_id), tr("A note"))
                spent = _hours(worked.get(ref_id))
                if not text and spent is None:
                    continue
                if int(ref_id) not in known:
                    raise ValueError(missing)
                name = known[int(ref_id)]
                if spent is None:
                    raise ValueError(tr("{0}: enter the hours worked, more than 0.", name))
                if not text:
                    raise ValueError(tr("{0}: write a work summary.", name))
                items.append((kind, int(ref_id), known[int(ref_id)], text, spent))
                total += spent or 0
            # Each part on its own: the same hours may be told once by job and once by topic.
            if total > 24:
                raise ValueError(too_many)
        old = conn.execute(
            "SELECT id, text, approved FROM reports WHERE user_id = ? AND date = ?",
            (user_id, day.isoformat()),
        ).fetchone()
        if old and old[2]:
            raise ValueError(tr(
                "The admin has approved this report, so it can no longer be changed.",
            ))
        # A report from before the parts existed still counts as saying something.
        if not items and not admin_note and not (old and old[1].strip()):
            raise ValueError(tr("Write something before handing in the report."))
        if old:
            report_id = old[0]
            conn.execute(
                "UPDATE reports SET updated = ?, admin_note = ? WHERE id = ?",
                (stamp, admin_note, report_id),
            )
            conn.execute("DELETE FROM report_items WHERE report_id = ?", (report_id,))
        else:
            report_id = conn.execute(
                "INSERT INTO reports (user_id, date, text, updated, admin_note)"
                " VALUES (?, ?, '', ?, ?)",
                (user_id, day.isoformat(), stamp, admin_note),
            ).lastrowid
        conn.executemany(
            "INSERT INTO report_items (report_id, kind, ref_id, title, text, hours)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [(report_id, *item) for item in items],
        )


def set_approved(
    report_id: int,
    approved: bool,
    path: Path | str | None = None,
    now: datetime | None = None,
) -> None:
    """Approve a report, which locks it for its writer, or take the approval back."""
    stamp = (now or datetime.now()).isoformat(timespec="seconds") if approved else None
    with db.connect(path) as conn:
        done = conn.execute(
            "UPDATE reports SET approved = ? WHERE id = ?", (stamp, int(report_id))
        ).rowcount
    if not done:
        raise ValueError(tr("This report no longer exists."))


def load_reports(
    path: Path | str | None = None,
    day: date | None = None,
    user_id: int | None = None,
    limit: int | None = None,
) -> pd.DataFrame:
    """Reports, newest day first then by name.

    Columns: id, user_id, name, team, date, text (only in reports from before the
    parts existed), admin_note, updated, approved (when the admin approved it; NaT if
    not yet). `day` keeps one day, `user_id` one person,
    `limit` the newest that many. The parts come from load_items().
    """
    where, values = [], []
    if day is not None:
        where.append("r.date = ?")
        values.append(day.isoformat())
    if user_id is not None:
        where.append("r.user_id = ?")
        values.append(int(user_id))
    sql = (
        "SELECT r.id, r.user_id, u.name, t.name AS team, r.date, r.text, r.admin_note, r.updated,"
        " r.approved"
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
    df["approved"] = pd.to_datetime(df["approved"])
    df["team"] = _none_not_nan(df["team"])
    return df


def load_items(report_ids, path: Path | str | None = None) -> pd.DataFrame:
    """The job and topic notes of these reports, in the order written: report_id, kind,
    ref_id, title, text, hours (NaN if not given)."""
    ids = [int(i) for i in report_ids]
    sql = (
        "SELECT report_id, kind, ref_id, title, text, hours FROM report_items"
        f" WHERE report_id IN ({','.join('?' * len(ids))}) ORDER BY id"
    )
    with db.connect(path) as conn:
        df = pd.read_sql_query(sql, conn, params=ids)
    df["hours"] = df["hours"].astype(float)
    return df


def get_report(user_id: int, day: date, path: Path | str | None = None) -> dict | None:
    """A user's report for one day, or None if there is none.

    {text, admin_note, updated, approved (date-time or None), jobs: {job id: note}, hours: {job id: hours},
     topics: {topic id: note}, topic_hours: {topic id: hours}}
    """
    found = load_reports(path, day=day, user_id=user_id)
    if found.empty:
        return None
    row = found.iloc[0]
    items = load_items([row["id"]], path)

    def notes(kind: str) -> dict[int, str]:
        part = items[(items["kind"] == kind) & items["ref_id"].notna()]
        return {int(ref): text for ref, text in zip(part["ref_id"], part["text"])}

    def worked(kind: str) -> dict[int, float]:
        part = items[(items["kind"] == kind) & items["ref_id"].notna() & items["hours"].notna()]
        return {int(ref): float(h) for ref, h in zip(part["ref_id"], part["hours"])}

    return {
        "text": row["text"],
        "admin_note": row["admin_note"],
        "updated": row["updated"].to_pydatetime(),
        "approved": None if pd.isna(row["approved"]) else row["approved"].to_pydatetime(),
        "jobs": notes(JOB),
        "hours": worked(JOB),
        "topics": notes(TOPIC),
        "topic_hours": worked(TOPIC),
    }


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
