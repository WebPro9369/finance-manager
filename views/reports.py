"""Reports page: the admin reads everyone's daily reports, a team manager their team's."""

from __future__ import annotations

from datetime import date

import streamlit as st

import access
import auth
import db
import reports
from ui import DATE_FORMAT, DATE_STRF

account = auth.account()
if not (access.is_admin(account) or access.manages_team(account)):
    st.error("This page is for admins and team managers.")
    st.stop()

admin = access.is_admin(account)
users = db.load_users()
# None for the admin: everyone. A manager is held to the members of their own team.
names = access.visible_names(account, users)

st.title("Reports" if admin else f"Team {account['team']} reports")

day_col, team_col, _ = st.columns([1, 1, 3])
day = day_col.date_input("Day", value=date.today(), max_value=date.today(), format=DATE_FORMAT)
if admin:
    ALL = "All teams"
    team = team_col.selectbox("Team", [ALL, *db.list_teams()])
    if team != ALL:
        names = users[users["team"] == team]["name"].tolist()

handed_in, missing = reports.day_overview(users, reports.load_reports(day=day), names)

st.caption(
    f"{len(handed_in)} handed in, {len(missing)} missing for {day.strftime(DATE_STRF)}. "
    "Everyone who can log in, except admins, is expected to hand in a report each day."
)
if missing:
    st.warning("Not handed in: " + ", ".join(missing))

if handed_in.empty:
    st.info("Nobody has handed in a report for this day.")
for row in handed_in.itertuples():
    with st.container(border=True):
        team_label = f"  ·  {row.team}" if admin and row.team else ""
        st.markdown(f"**{row.name}**{team_label}")
        st.text(row.text)
        st.caption(f"Handed in {row.updated.strftime(f'{DATE_STRF} %H:%M')}")
