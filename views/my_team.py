"""My team page: a team manager sees who is in their team."""

from __future__ import annotations

import streamlit as st

import access
import auth
import db
from ui import DATE_FORMAT

account = auth.account()
if not access.manages_team(account):
    st.error("This page is for team managers.")
    st.stop()

st.title(f"Team {account['team']}")
st.caption("The members of your team. Only an admin can change teams.")

users = db.load_users()
members = users[users["team"] == account["team"]].copy()
members["role"] = members["role"].map(access.ROLE_LABELS)
st.dataframe(
    members[["name", "birthday", "role"]],
    hide_index=True,
    width="stretch",
    column_config={
        "name": "Name",
        "birthday": st.column_config.DateColumn("Birthday", format=DATE_FORMAT),
        "role": "Role",
    },
)
