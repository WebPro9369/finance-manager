"""Formatting and table helpers shared by the pages."""

from __future__ import annotations

import base64
import io

import pandas as pd
import streamlit as st
from PIL import Image

import access
import auth
import db
import summary
from i18n import tr

MONEY = dict(format="localized")
# Dates are shown month first everywhere: in grids, captions and the CSV export.
DATE_FORMAT = "MM/DD/YYYY"  # for st.column_config.DateColumn
DATE_STRF = "%m/%d/%Y"  # the same, for strftime
LEDGER_COLUMNS = db.COLUMNS[:-1] + ["balance", "extra"]


# st.dataframe cannot merge cells, so the summary tables are drawn as plain HTML with this style.
# Styles shared by every page; app.py puts them on the page once.
APP_STYLE = """
<style>
/* The dropdown that opens in a table cell (Name, Content, Cycle, Role, Team). */
#portal .click-outside-ignore[class*="-menu"] {
  border: 1px solid rgba(128, 128, 128, 0.35);
  border-radius: 0.6rem;
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
  padding: 0.3rem;
  margin-top: 0.3rem;
  min-width: 11rem;
  overflow: hidden;
}
#portal [role="listbox"] { padding: 0; max-height: 19rem; }
#portal [role="option"] {
  border-radius: 0.4rem;
  padding: 0.42rem 0.7rem;
  font-size: 0.875rem;
  line-height: 1.25rem;
  cursor: pointer;
}
/* The first, empty choice clears the cell. */
#portal [role="option"]:empty::before { content: "— none —"; opacity: 0.55; }
/* The cell being edited. */
#portal .glide-select [class*="-control"] { border-radius: 0.4rem; }

/* Dropdowns of the ordinary pick boxes and filters. */
[data-baseweb="popover"] [role="listbox"] { padding: 0.3rem; }
[data-baseweb="popover"] [role="option"] { border-radius: 0.4rem; margin: 1px 0; }
[data-baseweb="popover"] > div { border-radius: 0.6rem; box-shadow: 0 10px 28px rgba(0, 0, 0, 0.35); }

/* Chosen values in a multi-pick box: a soft chip, not a solid block. */
[data-baseweb="tag"] { border-radius: 0.4rem; font-weight: 500; }
[data-baseweb="tag"] > span:first-child { max-width: none; }
</style>
"""

TABLE_STYLE = """
<style>
.summary-wrap { overflow-x: auto; }
.summary { border-collapse: collapse; width: 100%; font-size: 0.9rem; }
.summary th, .summary td { border: 1px solid rgba(128, 128, 128, 0.35); padding: 0.45rem 0.75rem; }
.summary thead th { background: rgba(128, 128, 128, 0.14); text-align: right; font-weight: 600; }
.summary thead th.label { text-align: left; }
.summary thead th.group { text-align: center; }
.summary td.name { font-weight: 600; vertical-align: middle; white-space: nowrap; }
.summary td.metric { white-space: nowrap; opacity: 0.8; }
.summary td.span { vertical-align: middle; }
.summary td.amount { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.summary td.total, .summary th.total { font-weight: 700; background: rgba(128, 128, 128, 0.08); }
.summary tr.first td { border-top-width: 2px; }
</style>
"""


def require_admin() -> None:
    """Stop the page unless an admin is logged in. The first line of every admin-only page."""
    if not access.is_admin(auth.account()):
        st.error(tr("Only an admin can open this page."))
        st.stop()


def team_filter(entries: pd.DataFrame, container=st) -> tuple[pd.DataFrame, list[str], str]:
    """Draw the team picker; returns the chosen team's entries, user names, and the choice.

    Only an admin gets to pick. A team manager is held to their own team.
    """
    # People the admin has hidden are left out of these tables, and so is their money.
    users, entries = access.only_shown(db.load_users(), entries)
    account = auth.account()
    if not access.is_admin(account):
        if not access.manages_team(account):
            st.error(tr("This page is for admins and team managers."))
            st.stop()
        names = access.visible_names(account, users)
        container.markdown(tr("**Team {0}**", account['team']))
        return access.visible_entries(account, entries, users), names, account["team"]
    choices = summary.team_choices(users)
    team = container.selectbox(
        tr("Team"),
        choices,
        format_func=tr,
        width=220,
        disabled=len(choices) == 1,
        help=tr("Limit the table to one team's members. Teams are set on the Users page.")
        if len(choices) > 1
        else tr("No user is in a team yet. Put users in teams on the Users page."),
    )
    return (*summary.for_team(entries, users, team), team)


def blank_zeros(table: pd.DataFrame, columns=("income", "outcome")) -> pd.DataFrame:
    """A copy of the table for showing, in which an amount of 0 is an empty cell."""
    return table.assign(**{c: table[c].where(table[c] != 0) for c in columns})


MERGED = ["cycle", "date", "content"]


def repeats(table: pd.DataFrame) -> pd.Series:
    """Marks the rows whose cycle, date and content all repeat those of the row above."""
    if table.empty:
        return pd.Series(False, index=table.index)
    same = table[MERGED].eq(table[MERGED].shift()).all(axis=1)
    same.iloc[0] = False
    return same


def merge_repeats(table: pd.DataFrame) -> pd.DataFrame:
    """A copy for showing in which those cells are left empty, so a run of rows with the
    same cycle, date and content reads as one merged cell, as in a spreadsheet."""
    table = table.copy()
    table.loc[repeats(table), MERGED] = None
    return table


def fmt(value: float) -> str:
    return f"{value:,.2f}".removesuffix(".00")


@st.cache_data(show_spinner=False, max_entries=500)
def _thumbnail(path: str, modified: float) -> str:
    with Image.open(path) as image:
        image = image.convert("RGB")
        image.thumbnail((900, 900))
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def screenshot_preview(name: str) -> str | None:
    """A screenshot as a data URI small enough to embed in a table cell, or None."""
    if not name:
        return None
    path = db.screenshot_path(name)
    if not path.exists():
        return None
    return _thumbnail(str(path), path.stat().st_mtime)  # modified time refreshes the cache


# One daily report, drawn as small tables: a row per job and per topic line.
REPORT_STYLE = """
<style>
.report { font-size: 0.88rem; line-height: 1.4; }
.report table { border-collapse: collapse; width: 100%; margin: 0 0 0.9rem; table-layout: fixed; }
.report caption {
  caption-side: top; text-align: left; padding: 0 0 0.3rem;
  font-size: 0.72rem; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase;
  opacity: 0.6;
}
.report caption b { float: right; font-weight: 600; letter-spacing: 0; text-transform: none; }
.report td { padding: 0.4rem 0.6rem; vertical-align: top; border-top: 1px solid rgba(128, 128, 128, 0.25); }
.report tr:last-child td { border-bottom: 1px solid rgba(128, 128, 128, 0.25); }
.report td.what { width: 30%; font-weight: 600; overflow-wrap: anywhere; }
.report td.hours {
  width: 4.2rem; text-align: right; white-space: nowrap;
  font-variant-numeric: tabular-nums; color: #3D7DD8; font-weight: 600;
}
.report td.text { white-space: pre-wrap; overflow-wrap: anywhere; }
.report .plain { white-space: pre-wrap; overflow-wrap: anywhere; margin: 0 0 0.9rem; }
.report .note {
  white-space: pre-wrap; overflow-wrap: anywhere; margin: 0 0 0.4rem;
  padding: 0.5rem 0.7rem; border-left: 3px solid #3D7DD8; border-radius: 0 0.4rem 0.4rem 0;
  background: rgba(61, 125, 216, 0.12);
}
.report .note b {
  display: block; font-size: 0.72rem; letter-spacing: 0.06em; text-transform: uppercase;
  opacity: 0.7; margin-bottom: 0.15rem;
}
</style>
"""


def hours_text(value) -> str:
    """Hours as people say them: 3.5 h, 2 h; empty when there are none."""
    return "" if pd.isna(value) or not value else f"{value:g} h"


def report_html(report, items: pd.DataFrame, with_admin_note: bool) -> str:
    """One daily report as HTML: `report` is a row of reports.load_reports(), `items` the
    rows of reports.load_items() that belong to it. The note to the admin is included
    only for the admin and the person who wrote it."""
    import reports
    from html import escape

    def part(heading: str, kind: str) -> str:
        notes = items[items["kind"] == kind]
        if notes.empty:
            return ""
        rows = "".join(
            f'<tr><td class="what">{escape(note.title)}</td>'
            f'<td class="hours">{hours_text(note.hours)}</td>'
            f'<td class="text">{escape(note.text)}</td></tr>'
            for note in notes.itertuples()
        )
        total = hours_text(notes["hours"].sum())
        return f"<table><caption>{escape(heading)}<b>{total}</b></caption>{rows}</table>"

    html = part(tr("Jobs"), reports.JOB) + part(tr("Work done"), reports.TOPIC)
    if report.text.strip():  # a report from before the parts existed
        html += f'<div class="plain">{escape(report.text)}</div>'
    if with_admin_note and report.admin_note.strip():
        html += f'<div class="note"><b>{escape(tr('Note to the admin'))}</b>{escape(report.admin_note)}</div>'
    return f'{REPORT_STYLE}<div class="report">{html}</div>'


def show_report(report, items: pd.DataFrame, with_admin_note: bool) -> None:
    st.html(report_html(report, items, with_admin_note))
