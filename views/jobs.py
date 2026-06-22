"""Jobs page: the admin sees every person's jobs."""

from __future__ import annotations

import streamlit as st

import db
import reports
from ui import DATE_FORMAT, MONEY, require_admin

require_admin()

st.title("Jobs")
st.caption(
    "Every job people have listed for themselves on their My jobs page. They add, change "
    "and remove their own jobs; this list is read-only."
)

users = db.load_users()
jobs = reports.load_jobs()

ALL = "All teams"
team_col, _ = st.columns([1, 4])
team = team_col.selectbox("Team", [ALL, *db.list_teams()])
if team != ALL:
    users = users[users["team"] == team]
    jobs = jobs[jobs["team"] == team]

if jobs.empty:
    st.info("Nobody has listed a job yet.")
else:
    st.dataframe(
        jobs,
        hide_index=True,
        width="stretch",
        placeholder="",  # empty cells stay blank
        column_order=["name", "team", "title", "platform", "stack", "salary", "started"],
        column_config={
            "name": "Name",
            "team": "Team",
            "title": "Job title",
            "platform": "Platform",
            "stack": "Tech stack",
            "salary": st.column_config.NumberColumn("Salary", **MONEY),
            "started": st.column_config.DateColumn("Start date", format=DATE_FORMAT),
        },
    )

writers = users[users["role"].map(reports.writes_reports)]["name"]
without = [name for name in writers if name not in set(jobs["name"])]
st.caption(
    f"{len(jobs)} job{'' if len(jobs) == 1 else 's'} held by {jobs['name'].nunique()} "
    f"{'person' if jobs['name'].nunique() == 1 else 'people'}."
    + (f" No job listed: {', '.join(without)}." if without else "")
)
