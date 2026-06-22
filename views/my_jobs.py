"""My jobs page: the jobs a person holds. Their daily report has a note for each."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import auth
import reports
from ui import DATE_FORMAT, MONEY

account = auth.account()
if not reports.writes_reports(account["role"]):
    st.error("Admins see everyone's jobs on the Jobs page and keep no list of their own.")
    st.stop()

FIELDS = ["title", "platform", "stack", "salary", "started"]

st.title("My jobs")
st.caption(
    "The jobs you hold: none, one or several. Type in the empty bottom row to add a job, "
    "double-click a cell to change it, or tick a row and press the bin icon to remove a job "
    "you no longer have. Then press Save. Your daily report asks what you did on each of "
    "these. Only you and the admin see this list; your team manager sees the job titles in "
    "your reports, not the salaries."
)

jobs = reports.load_jobs(user_id=account["id"])

edited = st.data_editor(
    jobs,
    key=f"my_jobs_{st.session_state.get('my_jobs_no', 0)}",
    hide_index=True,
    width="stretch",
    num_rows="dynamic",
    placeholder="",  # empty cells stay blank
    column_order=FIELDS,
    column_config={
        "title": st.column_config.TextColumn("Job title", required=True),
        "platform": st.column_config.TextColumn(
            "Platform", help="Where the job is from: the site or company you got it through."
        ),
        "stack": st.column_config.TextColumn(
            "Tech stack",
            help="The technologies you use on this job, separated by commas: "
            "Python, React, PostgreSQL.",
        ),
        "salary": st.column_config.NumberColumn("Salary", min_value=0.0, **MONEY),
        "started": st.column_config.DateColumn("Start date", format=DATE_FORMAT),
    },
)


def same(a, b) -> bool:
    return (pd.isna(a) and pd.isna(b)) or a == b


if st.button("Save changes", type="primary"):
    before = jobs.set_index("id")
    kept = edited.dropna(subset=["id"]).astype({"id": int}).set_index("id")
    removed = [jid for jid in before.index if jid not in kept.index]
    updated = {
        jid: row[FIELDS].to_dict()
        for jid, row in kept.iterrows()
        if not all(same(row[f], before.loc[jid, f]) for f in FIELDS)
    }
    added = edited[edited["id"].isna()][FIELDS].to_dict("records")
    try:
        reports.save_jobs(account["id"], removed, updated, added)
    except ValueError as err:
        st.error(str(err))
    else:
        st.session_state["my_jobs_no"] = st.session_state.get("my_jobs_no", 0) + 1
        st.toast(f"Saved: {len(added)} added, {len(updated)} changed, {len(removed)} removed")
        st.rerun()
