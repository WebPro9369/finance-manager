"""Users page: manage the people who can be picked in an entry's Name field."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import db

FIELDS = ["name", "birthday", "team"]

st.title("Users")
st.caption(
    "The people you can pick in the Name field of an entry. Double-click a cell to change it, "
    "type in the empty bottom row to add someone, or tick a row and press the bin icon to "
    "remove them. Then press Save."
)

users = db.load_users()
teams = db.list_teams()

edited = st.data_editor(
    users,
    key=f"users_{st.session_state.get('users_no', 0)}",
    hide_index=True,
    width="stretch",
    num_rows="dynamic",
    column_order=[*FIELDS, "entries"],
    disabled=["entries"],
    column_config={
        "name": st.column_config.TextColumn("Name", required=True),
        "birthday": st.column_config.DateColumn(
            "Birthday", format="DD/MM/YYYY", min_value=date(1900, 1, 1), max_value=date.today()
        ),
        "team": st.column_config.SelectboxColumn(
            "Team", options=teams, help="Teams are managed on the Teams page."
        ),
        "entries": st.column_config.NumberColumn(
            "Entries", help="Ledger entries under this name. Only users with none can be removed."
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
