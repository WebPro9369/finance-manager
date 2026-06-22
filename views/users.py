"""Users page: manage the people in the ledger, their roles and their logins."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import access
import auth
import db
from ui import DATE_FORMAT, require_admin

require_admin()

FIELDS = ["name", "birthday", "team", "role", "address"]

st.title("Users")
st.caption(
    "The people you can pick in the Name field of an entry. Double-click a cell to change it, "
    "type in the empty bottom row to add someone, or tick a row and press the bin icon to "
    "remove them. To merge two users who are really the same person (a typo, say), rename "
    "one to the exact name of the other: their records move over and the renamed one "
    "disappears. Then press Save. Role decides what someone sees once they log in: an "
    "admin sees and changes everything, a team manager sees their own team, a user sees nothing "
    "of the finances, only their own daily report. Address ties someone to a computer: with a network address there "
    "(like 192.168.1.20, or several separated by commas), they can log in and work only "
    "from it; left empty, any computer will do. Someone can log in once they have a "
    "password, set below."
)

users = db.load_users()
teams = db.list_teams()

edited = st.data_editor(
    users,
    key=f"users_{st.session_state.get('users_no', 0)}",
    hide_index=True,
    width="stretch",
    num_rows="dynamic",
    column_order=[*FIELDS, "login", "device"],
    disabled=["login", "device"],
    column_config={
        "name": st.column_config.TextColumn("Name", required=True),
        "birthday": st.column_config.DateColumn(
            "Birthday", format=DATE_FORMAT, min_value=date(1900, 1, 1), max_value=date.today()
        ),
        "team": st.column_config.SelectboxColumn(
            "Team", options=teams, help="Teams are managed on the Teams page."
        ),
        "role": st.column_config.SelectboxColumn(
            "Role",
            options=db.ROLES,
            default="user",
            required=True,
            format_func=access.ROLE_LABELS.get,
            help="Admin: everything. Team manager: their own team. User: only their own daily report.",
        ),
        "address": st.column_config.TextColumn(
            "Address",
            help="The network address this person may log in from: one like 192.168.1.20, "
            "a range like 192.168.1.0/24, or several separated by commas. Empty: any. "
            "An admin can always log in on the computer that runs the app.",
        ),
        "login": st.column_config.CheckboxColumn(
            "Can log in", help="Ticked once the person has a password. Set it below."
        ),
        "device": st.column_config.CheckboxColumn(
            "Device registered",
            help="Ticked once the person has logged in. From then on they can only log in "
            "from that device, until you reset it below.",
        ),
    },
)


def same(a, b) -> bool:
    return (pd.isna(a) and pd.isna(b)) or a == b


if st.button("Save changes", type="primary"):
    before = users.set_index("id")
    kept = edited.dropna(subset=["id"]).astype({"id": int}).set_index("id")
    removed = [uid for uid in before.index if uid not in kept.index]
    updated = {
        uid: row[FIELDS].to_dict()
        for uid, row in kept.iterrows()
        if not all(same(row[f], before.loc[uid, f]) for f in FIELDS)
    }
    added = edited[edited["id"].isna()][FIELDS].to_dict("records")
    try:
        db.save_users(removed, updated, added)
    except ValueError as err:
        st.error(str(err))
    else:
        st.session_state["users_no"] = st.session_state.get("users_no", 0) + 1
        st.toast(f"Saved: {len(added)} added, {len(updated)} changed, {len(removed)} removed")
        st.rerun()

# ---------------------------------------------------------------- logins

st.subheader("Logins")
st.caption(
    "Give someone a password so they can log in, or change it. They log in with their name "
    "and this password, and can change it themselves afterwards. Removing a login keeps "
    "the person and their records. The first device someone logs in from becomes their "
    "only device; press Reset device when they change phone or computer, and their next "
    "login registers the new one."
)

if users.empty:
    st.info("Add a user first.")
else:
    labels = {
        row.id: f"{row.name}  ·  {access.ROLE_LABELS[row.role]}" + ("" if row.login else "  ·  no login")
        for row in users.itertuples()
    }
    login_no = st.session_state.get("login_no", 0)
    who_col, _ = st.columns([1, 2])
    user_id = who_col.selectbox("User", list(labels), format_func=labels.get)
    chosen = users.set_index("id").loc[user_id]

    # A form, so both boxes are read at the moment the button is pressed. Outside one, a
    # box only counts once Enter is pressed or it loses focus, and the button could run
    # with an older value of it.
    with st.form(f"login_form_{login_no}", border=False):
        password_col, again_col, _ = st.columns(3)
        password = password_col.text_input(
            "New password", type="password", help=f"At least {db.MIN_PASSWORD} characters."
        )
        again = again_col.text_input("New password again", type="password")
        set_password = st.form_submit_button("Set password", type="primary")

    if set_password:
        if password != again:
            st.error("The two passwords are not the same.")
        else:
            try:
                db.set_password(user_id, password)
            except ValueError as err:
                st.error(str(err))
            else:
                if user_id == auth.account()["id"]:
                    # Setting a password ends that account's logins; keep this one going.
                    st.session_state["auth_token"] = db.create_session(user_id)
                st.session_state["login_no"] = login_no + 1  # empties the password boxes
                st.toast(f"Password set for {chosen['name']}")
                st.rerun()

    remove_col, device_col, _ = st.columns([1, 1, 4])
    if remove_col.button("Remove login", disabled=not chosen["login"]):
        try:
            db.remove_password(user_id)
        except ValueError as err:
            st.error(str(err))
        else:
            st.toast(f"{chosen['name']} can no longer log in")
            st.rerun()
    if device_col.button(
        "Reset device",
        disabled=not chosen["device"],
        help="Forget this person's device and log them out. Their next login registers "
        "the device they use then.",
    ):
        db.reset_device(user_id)
        st.toast(f"Device reset for {chosen['name']}")
        st.rerun()
