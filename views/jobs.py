"""Jobs page: the admin sees every person's jobs."""

from __future__ import annotations

import streamlit as st

import access
import db
import reports
from ui import DATE_FORMAT, MONEY, require_admin
from i18n import plural, tr

require_admin()

st.title(tr("Jobs"))
st.caption(
    tr(
        "Every job people have listed for themselves on their My jobs page. They add, change and "
        "remove their own jobs; this list is read-only.",
    )
)

# People the admin has hidden are not listed here.
users = access.only_shown(db.load_users())
jobs = reports.load_jobs()
jobs = jobs[jobs["name"].isin(users["name"])]

ALL = tr("All teams")
team_col, _ = st.columns([1, 4])
team = team_col.selectbox(tr("Team"), [ALL, *db.list_teams()])
if team != ALL:
    users = users[users["team"] == team]
    jobs = jobs[jobs["team"] == team]

if jobs.empty:
    st.info(tr("Nobody has listed a job yet."))
else:
    st.dataframe(
        jobs,
        hide_index=True,
        width="stretch",
        placeholder="",  # empty cells stay blank
        column_order=["name", "team", "title", "platform", "stack", "salary", "started"],
        column_config={
            "name": tr("Name"),
            "team": tr("Team"),
            "title": tr("Job title"),
            "platform": tr("Platform"),
            "stack": tr("Tech stack"),
            "salary": st.column_config.NumberColumn(tr("Salary"), **MONEY),
            "started": st.column_config.DateColumn(tr("Start date"), format=DATE_FORMAT),
        },
    )

writers = users[users["role"].map(reports.writes_reports)]["name"]
without = [name for name in writers if name not in set(jobs["name"])]
st.caption(
    tr(
        "{0} held by {1}.",
        plural(len(jobs), "{0} job", "{0} jobs"),
        plural(jobs["name"].nunique(), "{0} person", "{0} people"),
    )
    + (" " + tr("No job listed: {0}.", ", ".join(without)) if without else "")
)
