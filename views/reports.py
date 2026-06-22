"""Reports page: one table of everyone's day, and the chosen person's report beside it.

The admin reads and approves everyone's daily reports; a team manager reads their team's.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import access
import auth
import db
import reports
from ui import DATE_FORMAT, DATE_STRF, show_report

account = auth.account()
if not (access.is_admin(account) or access.manages_team(account)):
    st.error("This page is for admins and team managers.")
    st.stop()

admin = access.is_admin(account)
users = db.load_users()
# None for the admin: everyone. A manager is held to the members of their own team.
names = access.visible_names(account, users)

APPROVED, WAITING, MISSING = "🟢 Approved", "🟡 Waiting", "⚪ Missing"
PREVIEW = 90  # characters of a report shown in the table


def approve(report_ids: list[int], approved: bool) -> None:
    for report_id in report_ids:
        try:
            reports.set_approved(report_id, approved)
        except ValueError as err:
            st.toast(str(err))


def preview(row, items: pd.DataFrame) -> str:
    """The start of a report on one line, for the table."""
    lines = [f"{note.title}: {note.text}" for note in items.itertuples()]
    if row.text.strip():
        lines.append(row.text.strip())
    text = " · ".join(" ".join(line.split()) for line in lines)
    return text if len(text) <= PREVIEW else text[: PREVIEW - 1].rstrip() + "…"


# ---------------------------------------------------------------- the top line

title_col, day_col, team_col = st.columns([3, 1, 1], vertical_alignment="bottom")
title_col.title("Reports" if admin else f"Team {account['team']} reports")
day = day_col.date_input("Day", value=date.today(), max_value=date.today(), format=DATE_FORMAT)
if admin:
    ALL = "All teams"
    team = team_col.selectbox("Team", [ALL, *db.list_teams()])
    if team != ALL:
        names = users[users["team"] == team]["name"].tolist()

handed_in, missing = reports.day_overview(users, reports.load_reports(day=day), names)
items = reports.load_items(handed_in["id"])
waiting = handed_in[handed_in["approved"].isna()]

# ---------------------------------------------------------------- one row per person

rows = []
for row in handed_in.itertuples():
    own = items[items["report_id"] == row.id]
    rows.append(
        {
            "status": WAITING if pd.isna(row.approved) else APPROVED,
            "name": row.name,
            "team": row.team,
            "jobs": own[own["kind"] == reports.JOB]["hours"].sum() or None,
            "work": own[own["kind"] == reports.TOPIC]["hours"].sum() or None,
            "summary": preview(row, own),
            "note": "💬" if admin and row.admin_note.strip() else "",
            "time": row.updated.strftime("%H:%M"),
        }
    )
teams = users.set_index("name")["team"]
rows += [{"status": MISSING, "name": name, "team": teams.get(name)} for name in missing]
table = pd.DataFrame(
    rows, columns=["status", "name", "team", "jobs", "work", "summary", "note", "time"]
).astype({"jobs": float, "work": float})

counts_col, action_col = st.columns([4, 1], vertical_alignment="center")
counts_col.markdown(
    f":green-badge[{len(handed_in) - len(waiting)} approved] "
    f":orange-badge[{len(waiting)} waiting] "
    f":gray-badge[{len(missing)} missing]"
)
if admin and len(waiting) > 1:
    action_col.button(
        f"Approve all {len(waiting)}",
        on_click=approve,
        args=(waiting["id"].tolist(), True),
        width="stretch",
        help="Approves every report of this day that is still waiting.",
    )

if table.empty:
    st.info("Nobody is expected to hand in a report here.")
    st.stop()

list_col, detail_col = st.columns([3, 2], gap="medium")

with list_col:
    busiest = max(8.0, table["jobs"].max(skipna=True) or 0)
    columns = ["status", "name", *(["team"] if admin else []), "jobs", "work", "time"]
    columns += (["note"] if admin else []) + ["summary"]
    picked = st.dataframe(
        table,
        key=f"reports_table_{day}",
        hide_index=True,
        width="stretch",
        height=min(36 + 35 * len(table) + 10, 560),  # every row, and room for the scroll bar
        placeholder="",
        column_order=columns,
        on_select="rerun",
        selection_mode="single-row",
        selection_default={"selection": {"rows": [0], "columns": []}},
        column_config={
            "status": st.column_config.TextColumn("Status", width=104),
            "name": st.column_config.TextColumn("Name", width="small"),
            "team": st.column_config.TextColumn("Team", width=70),
            "jobs": st.column_config.ProgressColumn(
                "Jobs", width=90, format="%.4g h", min_value=0.0, max_value=busiest,
                help="Hours reported on their jobs.",
            ),
            "work": st.column_config.NumberColumn(
                "Other", width=62, format="%.4g h", help="Hours reported under Work done."
            ),
            "summary": st.column_config.TextColumn("Summary", width="large"),
            "note": st.column_config.TextColumn(
                "💬", width=40, help="Marked when the report has a note to you."
            ),
            "time": st.column_config.TextColumn("At", width=54, help="When it was handed in."),
        },
    )
    st.caption("Click a row's box on the left to read that report.")

# ---------------------------------------------------------------- the chosen report

chosen = picked.selection.rows[0] if picked.selection.rows else 0
person = table.iloc[chosen]

with detail_col, st.container(border=True):
    head, action = st.columns([3, 2], vertical_alignment="center")
    head.markdown(
        f"#### {person['name']}"
        + (f" :gray[· {person['team']}]" if admin and isinstance(person["team"], str) else "")
    )
    if person["status"] == MISSING:
        st.markdown(":gray-badge[Not handed in]")
        st.caption(f"No report for {day.strftime(DATE_STRF)}.")
    else:
        row = handed_in.iloc[chosen]
        approved = not pd.isna(row.approved)
        # Only the admin approves. Approving locks the report for the person who wrote it.
        if admin and approved:
            action.button(
                "Take back",
                key=f"unapprove_{row.id}",
                on_click=approve,
                args=([row.id], False),
                width="stretch",
                help="Takes the approval back, so the person can change this report again "
                "if it is still the same day.",
            )
        elif admin:
            action.button(
                "Approve",
                key=f"approve_{row.id}",
                type="primary",
                on_click=approve,
                args=([row.id], True),
                width="stretch",
                help="Once approved, the person can no longer change this report.",
            )
        st.markdown(
            (
                f":green-badge[Approved {row.approved.strftime('%H:%M')}]"
                if approved
                else ":orange-badge[Waiting for approval]"
            )
            + f" :gray-badge[Handed in {row.updated.strftime('%H:%M')}]"
        )
        # The note to the admin is for the admin alone, not for a team manager.
        show_report(row, items[items["report_id"] == row.id], with_admin_note=admin)
