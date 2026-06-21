"""Records page for people who are not admins: their own or their team's entries, read-only."""

from __future__ import annotations

import streamlit as st

import access
import auth
import db
from ui import DATE_FORMAT, DATE_STRF, MONEY, blank_zeros, fmt, merge_repeats, screenshot_preview

account = auth.account()
users = db.load_users()
# Everything below works on this already-limited set, never on the whole ledger.
entries = access.visible_entries(account, db.load_entries(), users)
team_view = access.manages_team(account)
people = access.visible_names(account, users) or []

cycles = sorted(entries["cycle"].unique(), key=db.cycle_sort_key, reverse=True)
with st.sidebar:
    st.header("Filters")
    sel_cycles = st.multiselect("Calc cycle", cycles, placeholder="All cycles")
    sel_people = st.multiselect("Name", people, placeholder="Everyone") if team_view else []
    search = st.text_input("Search content / extra")

view = entries
if sel_cycles:
    view = view[view["cycle"].isin(sel_cycles)]
if sel_people:
    view = view[view["name"].isin(sel_people)]
if search:
    hit = view["content"].str.contains(search, case=False, regex=False) | view[
        "extra"
    ].str.contains(search, case=False, regex=False)
    view = view[hit]
view = view.reset_index(drop=True)
view["preview"] = view["screenshot"].map(screenshot_preview)

st.title(f"Team {account['team']} records" if team_view else "My records")

m1, m2, m3 = st.columns(3)
m1.metric("Income", fmt(view["income"].sum()))
m2.metric("Outcome", fmt(view["outcome"].sum()))
m3.metric("Net", fmt(view["income"].sum() - view["outcome"].sum()))

if entries.empty:
    st.info("There are no records for your team yet." if team_view else "You have no records yet.")
    st.stop()

# The ledger's running balance covers everyone's money, so it is not shown here.
COLUMNS = ["cycle", "date", "name", "content", "income", "outcome", "extra"]
has_screenshots = view["preview"].notna().any()
st.dataframe(
    merge_repeats(blank_zeros(view)),
    hide_index=True,
    width="stretch",
    row_height=64 if has_screenshots else None,
    column_order=[*COLUMNS, "preview"] if has_screenshots else COLUMNS,
    column_config={
        "cycle": "Cycle",
        "date": st.column_config.DateColumn("Date", format=DATE_FORMAT),
        "name": "Name",
        "content": "Content",
        "income": st.column_config.NumberColumn("Income", **MONEY),
        "outcome": st.column_config.NumberColumn("Outcome", **MONEY),
        "extra": "Extra",
        "preview": st.column_config.ImageColumn("Screenshot", help="Double-click to enlarge."),
    },
)

st.download_button(
    "Download CSV",
    view[COLUMNS]
    .assign(date=view["date"].map(lambda d: d.strftime(DATE_STRF)))
    .to_csv(index=False)
    .encode("utf-8-sig"),
    file_name="records.csv",
    mime="text/csv",
)
