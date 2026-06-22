"""My report page: write today's report, or pick an earlier day to read that day's."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import auth
import reports
from ui import DATE_FORMAT, DATE_STRF, show_report
from i18n import tr

account = auth.account()
if not reports.writes_reports(account["role"]):
    st.error(tr("Admins read reports on the Reports page and do not write one."))
    st.stop()

today = date.today()

st.title(tr("My report"))
day_col, _ = st.columns([1, 4])
day = day_col.date_input(
    tr("Day"),
    value=today,
    max_value=today,
    format=DATE_FORMAT,
    help=tr(
        "Today's report can be written and changed. Pick an earlier day to read the report you "
        "handed in then.",
    ),
)
saved = reports.get_report(account["id"], day)


def show_saved() -> None:
    """The report of the chosen day as it was handed in, with nothing to change."""
    found = reports.load_reports(day=day, user_id=account["id"])
    with st.container(border=True):
        show_report(found.iloc[0], reports.load_items(found["id"]), with_admin_note=True)
    st.caption(tr("Handed in {0}.", saved['updated'].strftime(f'{DATE_STRF} %H:%M')))


if day != today:
    # An earlier day: read-only.
    if saved is None:
        st.info(tr("You did not hand in a report for this day."))
    else:
        if saved["approved"]:
            st.success(tr("The admin approved this report."))
        else:
            st.caption(tr("Not approved yet. A report can only be changed on its own day."))
        show_saved()
    st.stop()

jobs = reports.load_jobs(user_id=account["id"])
topics = reports.load_topics()
topic_names = dict(zip(topics["id"], topics["name"]))

if saved and saved["approved"]:
    # Approved: the report is shown as it was handed in, with nothing to change.
    st.success(
        tr(
            "The admin approved this report at {0}. It can no longer be changed.",
            saved['approved'].strftime('%H:%M'),
        )
    )
    show_saved()
    st.stop()

st.caption(
    tr(
        "Fill in the parts that apply and hand the report in. You can change it as often as you "
        "like until the day ends or the admin approves it; after that it stays as it is.",
    )
)

# Bumped after each save, so the tables start again from what was saved.
table_key = f"{today}_{st.session_state.get('report_no', 0)}"

with st.form("report_form", border=False):
    st.markdown(tr("#### Jobs"))
    if jobs.empty:
        st.caption(tr("You have no jobs listed. If you hold one, add it on the My jobs page."))
    else:
        # One row per job: the job is fixed, the hours and the summary are typed in.
        job_table = jobs[["id", "title"]].assign(
            hours=[saved["hours"].get(int(job_id)) if saved else None for job_id in jobs["id"]],
            note=[saved["jobs"].get(int(job_id), "") if saved else "" for job_id in jobs["id"]],
        ).astype({"hours": float})
        job_table = st.data_editor(
            job_table,
            key=f"report_jobs_{table_key}",  # a new day starts from an empty table
            hide_index=True,
            width="stretch",
            num_rows="fixed",
            placeholder="",  # empty cells stay blank
            column_order=["title", "hours", "note"],
            disabled=["title"],
            column_config={
                "title": st.column_config.TextColumn(tr("Job"), width="medium"),
                "hours": st.column_config.NumberColumn(
                    tr("Hours worked"),
                    width="small",
                    min_value=0.0,
                    max_value=24.0,
                    step=0.25,
                    help=tr("How many hours you worked on this job today, e.g. 3.5."),
                ),
                "note": st.column_config.TextColumn(
                    tr("Work summary"),
                    width="large",
                    max_chars=reports.MAX_LENGTH,
                    help=tr(
                        "Double-click the cell and type what you got done on this job today. A "
                        "job needs both its hours and its summary; leave both empty for a job "
                        "you did not work on.",
                    ),
                ),
            },
        )
    job_notes = {} if jobs.empty else {int(row.id): row.note for row in job_table.itertuples()}
    job_hours = {} if jobs.empty else {int(row.id): row.hours for row in job_table.itertuples()}

    st.markdown(tr("#### Work done"))
    if not topic_names:
        st.caption(tr("The admin has not set up any topics yet."))
        topic_table = None
    else:
        # One row per thing done: pick its topic, then describe it. Rows are added as needed.
        kept = {t: note for t, note in (saved["topics"] if saved else {}).items() if t in topic_names}
        kept_hours = saved["topic_hours"] if saved else {}
        topic_table = st.data_editor(
            pd.DataFrame(
                {
                    "topic": pd.Series([topic_names[t] for t in kept], dtype="object"),
                    "hours": pd.Series([kept_hours.get(t) for t in kept], dtype="float"),
                    "note": pd.Series(list(kept.values()), dtype="object"),
                }
            ),
            key=f"report_topics_{table_key}",
            hide_index=True,
            width="stretch",
            num_rows="dynamic",
            placeholder="",  # empty cells stay blank
            column_config={
                "topic": st.column_config.SelectboxColumn(
                    tr("Topic"),
                    options=list(topic_names.values()),
                    width="medium",
                    help=tr(
                        "Pick what this work belongs to. The admin keeps the list of topics.",
                    ),
                ),
                "hours": st.column_config.NumberColumn(
                    tr("Hours worked"),
                    width="small",
                    min_value=0.0,
                    max_value=24.0,
                    step=0.25,
                    help=tr("How many hours this took today, e.g. 1.5."),
                ),
                "note": st.column_config.TextColumn(
                    tr("Work summary"),
                    width="large",
                    max_chars=reports.MAX_LENGTH,
                    help=tr(
                        "Double-click the cell and type what you got done. Every line needs a "
                        "topic, the hours worked and a summary. Use the empty bottom row to add "
                        "another line.",
                    ),
                ),
            },
        )

    st.markdown(tr("#### Note to the admin"))
    admin_note = st.text_area(
        tr("Note to the admin"),
        value=saved["admin_note"] if saved else "",
        height=110,
        max_chars=reports.MAX_LENGTH,
        placeholder=tr(
            "Anything the admin should know: a question, a problem, a request. Only the admin "
            "reads this.",
        ),
        label_visibility="collapsed",
    )
    submitted = st.form_submit_button(
        tr("Update report") if saved else tr("Hand in report"), type="primary"
    )

def topic_lines() -> tuple[dict[int, str], dict[int, float]]:
    """The Work done table as ({topic id: note}, {topic id: hours}).

    Lines with the same topic are joined: their notes one under the other, their hours
    added up.
    """
    if topic_table is None:
        return {}, {}
    ids = {name: topic_id for topic_id, name in topic_names.items()}
    notes: dict[int, str] = {}
    worked: dict[int, float] = {}
    for number, row in enumerate(topic_table.itertuples(), start=1):
        note = "" if pd.isna(row.note) else str(row.note).strip()
        spent = 0.0 if pd.isna(row.hours) else float(row.hours)
        named = not pd.isna(row.topic) and row.topic in ids
        if not (named or note or spent):
            continue  # an empty line
        absent = [
            what
            for what, there in (
                (tr("a topic"), named),
                (tr("the hours worked, more than 0"), spent),
                (tr("a work summary"), note),
            )
            if not there
        ]
        if absent:
            raise ValueError(tr("Work done, line {0}: add {1}.", number, f" {tr('and')} ".join(absent)))
        topic_id = int(ids[row.topic])
        notes[topic_id] = f"{notes[topic_id]}\n{note}" if topic_id in notes else note
        worked[topic_id] = worked.get(topic_id, 0.0) + spent
    return notes, worked


if submitted:
    try:
        topic_notes, topic_hours = topic_lines()
        reports.save_report(
            account["id"],
            jobs=job_notes,
            hours=job_hours,
            topics=topic_notes,
            topic_hours=topic_hours,
            admin_note=admin_note,
            day=today,
        )
    except ValueError as err:
        st.error(str(err))
    else:
        st.session_state["report_no"] = st.session_state.get("report_no", 0) + 1
        st.toast(tr("Report updated") if saved else tr("Report handed in"))
        st.rerun()

if saved:
    st.caption(tr(
        "Handed in at {0}. Waiting for the admin's approval.",
        saved['updated'].strftime('%H:%M'),
    ))
else:
    st.caption(tr("Not handed in yet."))
