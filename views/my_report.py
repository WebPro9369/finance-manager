"""My report page: write today's report and read your earlier ones."""

from __future__ import annotations

from datetime import date

import streamlit as st

import auth
import reports
from ui import DATE_STRF

account = auth.account()
if not reports.writes_reports(account["role"]):
    st.error("Admins read reports on the Reports page and do not write one.")
    st.stop()

today = date.today()
saved = reports.get_report(account["id"], today)

st.title("My report")
st.subheader(f"Today, {today.strftime(DATE_STRF)}")
st.caption(
    "Write what you did today and hand it in. You can change it as often as you like "
    "until the day ends; after that it stays as it is. Your team manager and the admin "
    "can read it."
)

with st.form("report_form", border=False):
    text = st.text_area(
        "Today's report",
        value=saved["text"] if saved else "",
        height=260,
        max_chars=reports.MAX_LENGTH,
        placeholder="What did you do today?",
        label_visibility="collapsed",
    )
    submitted = st.form_submit_button(
        "Update report" if saved else "Hand in report", type="primary"
    )

if submitted:
    try:
        reports.save_report(account["id"], text, day=today)
    except ValueError as err:
        st.error(str(err))
    else:
        st.toast("Report updated" if saved else "Report handed in")
        st.rerun()

if saved:
    st.caption(f"Handed in at {saved['updated'].strftime('%H:%M')}.")
else:
    st.caption("Not handed in yet.")

SHOWN = 30
earlier = reports.load_reports(user_id=account["id"], limit=SHOWN + 1)
earlier = earlier[earlier["date"] != today].head(SHOWN)
st.subheader("Earlier reports")
if earlier.empty:
    st.info("You have no earlier reports.")
for row in earlier.itertuples():
    with st.expander(row.date.strftime(f"{DATE_STRF}  ·  %A")):
        st.text(row.text)
