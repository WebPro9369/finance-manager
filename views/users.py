"""Users page: manage the people who can be picked in an entry's Name field."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import db
from ui import show_table

def run_user_action(action, *args, done: str) -> None:
    try:
        action(*args)
    except ValueError as err:
        st.error(str(err))
    else:
        st.session_state["users_no"] = st.session_state.get("users_no", 0) + 1
        st.toast(done)
        st.rerun()


st.title("Users")
st.caption("The people you can pick in the Name field of an entry.")

entries = db.load_entries()
people = db.list_users()
users_no = st.session_state.get("users_no", 0)  # fresh inputs after each change
counts = entries["name"].value_counts()
show_table(pd.DataFrame({"name": people, "entries": [int(counts.get(p, 0)) for p in people]}))

col_add, col_rename, col_remove = st.columns(3)

with col_add.form(f"user_add_{users_no}"):
    st.subheader("Add")
    new_user = st.text_input("Name")
    if st.form_submit_button("Add user", type="primary"):
        run_user_action(db.add_user, new_user, done="User added")

with col_rename.form(f"user_rename_{users_no}"):
    st.subheader("Rename")
    target = st.selectbox("User", people, index=None, placeholder="Pick a user")
    renamed = st.text_input("New name", help="Their existing entries follow the new name.")
    if st.form_submit_button("Rename user", disabled=not people):
        if target is None:
            st.error("Pick a user to rename")
        else:
            run_user_action(db.rename_user, target, renamed, done="User renamed")

with col_remove.form(f"user_remove_{users_no}"):
    st.subheader("Remove")
    doomed = st.selectbox(
        "User",
        people,
        index=None,
        placeholder="Pick a user",
        help="Only users without ledger entries can be removed.",
    )
    if st.form_submit_button("Remove user", disabled=not people):
        if doomed is None:
            st.error("Pick a user to remove")
        else:
            run_user_action(db.delete_user, doomed, done="User removed")
