"""My team page: a team manager sees who is in their team."""

from __future__ import annotations

import streamlit as st

import access
import auth
import db
from ui import DATE_FORMAT
from i18n import tr

account = auth.account()
if not access.manages_team(account):
    st.error(tr("This page is for team managers."))
    st.stop()

st.title(tr("Team {0}", account['team']))
st.caption(tr("The members of your team. Only an admin can change teams."))

users = db.load_users()
members = users[users["team"] == account["team"]].copy()
members["role"] = members["role"].map(access.role_label)
st.dataframe(
    members[["name", "birthday", "role"]],
    hide_index=True,
    width="stretch",
    column_config={
        "name": tr("Name"),
        "birthday": st.column_config.DateColumn(tr("Birthday"), format=DATE_FORMAT),
        "role": tr("Role"),
    },
)
