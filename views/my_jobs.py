"""My jobs page: the jobs a person holds. Their daily report has a note for each."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import auth
import reports
from ui import DATE_FORMAT, MONEY
from i18n import tr

account = auth.account()
if not reports.writes_reports(account["role"]):
    st.error(tr("Admins see everyone's jobs on the Jobs page and keep no list of their own."))
    st.stop()

FIELDS = ["title", "platform", "stack", "salary", "started"]

st.title(tr("My jobs"))
st.caption(
    tr(
        "The jobs you hold: none, one or several. Type in the empty bottom row to add a job, "
        "double-click a cell to change it, or tick a row and press the bin icon to remove a job "
        "you no longer have. Then press Save. Your daily report asks what you did on each of "
        "these. Only you and the admin see this list; your team manager sees the job titles in "
        "your reports, not the salaries.",
    )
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
        "title": st.column_config.TextColumn(tr("Job title"), required=True),
        "platform": st.column_config.TextColumn(
            tr("Platform"), help=tr(
                "Where the job is from: the site or company you got it through.",
            )
        ),
        "stack": st.column_config.TextColumn(
            tr("Tech stack"),
            help=tr(
                "The technologies you use on this job, separated by commas: Python, React, "
                "PostgreSQL.",
            ),
        ),
        "salary": st.column_config.NumberColumn(tr("Salary"), min_value=0.0, **MONEY),
        "started": st.column_config.DateColumn(tr("Start date"), format=DATE_FORMAT),
    },
)


def same(a, b) -> bool:
    return (pd.isna(a) and pd.isna(b)) or a == b


if st.button(tr("Save changes"), type="primary"):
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
        st.toast(tr(
            "Saved: {0} added, {1} changed, {2} removed",
            len(added),
            len(updated),
            len(removed),
        ))
        st.rerun()
