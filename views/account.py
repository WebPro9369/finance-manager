"""Account page: who is logged in, change password, log out."""

from __future__ import annotations

import streamlit as st

import access
import auth
import db
from i18n import tr

account = auth.account()

st.title(account["name"])
details = [access.role_label(account["role"])]
if account["team"]:
    details.append(tr("Team {0}", account["team"]))
st.caption(" · ".join(details))

if st.button(tr("Log out"), icon=":material/logout:"):
    auth.log_out()
    st.rerun()

st.subheader(tr("Change password"))
with st.form("change_password", clear_on_submit=True):
    current = st.text_input(tr("Current password"), type="password")
    new = st.text_input(
        tr("New password"), type="password", help=tr("At least {0} characters.", db.MIN_PASSWORD)
    )
    again = st.text_input(tr("New password again"), type="password")
    submitted = st.form_submit_button(tr("Change password"), type="primary")

if submitted:
    if db.verify_login(account["name"], current) is None:
        st.error(tr("The current password is wrong."))
    elif new != again:
        st.error(tr("The two new passwords are not the same."))
    else:
        try:
            db.set_password(account["id"], new)
        except ValueError as err:
            st.error(str(err))
        else:
            # Changing the password ends every login of this account; keep this one going.
            st.session_state["auth_token"] = db.create_session(account["id"])
            st.success(tr(
                "Password changed. Other devices logged in as you have been logged out.",
            ))
