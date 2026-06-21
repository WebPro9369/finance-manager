"""Users page: manage the people who can be picked in an entry's Name field."""

from __future__ import annotations

import streamlit as st

import db

st.title("Users")
st.caption(
    "The people you can pick in the Name field of an entry. Double-click a name to rename it, "
    "type in the empty bottom row to add someone, or tick a row and press the bin icon to "
    "remove them. Then press Save."
)

users = db.load_users()

edited = st.data_editor(
    users,
    key=f"users_{st.session_state.get('users_no', 0)}",
    hide_index=True,
    width="stretch",
    num_rows="dynamic",
    column_order=["name", "entries"],
    disabled=["entries"],
    column_config={
        "name": st.column_config.TextColumn("Name", required=True),
        "entries": st.column_config.NumberColumn(
            "Entries", help="Ledger entries under this name. Only users with none can be removed."
        ),
    },
)

if st.button("Save changes", type="primary"):
    before = users.set_index("id")["name"]
    kept = edited.dropna(subset=["id"]).astype({"id": int}).set_index("id")["name"]
    removed = [name for uid, name in before.items() if uid not in kept.index]
    renamed = {before[uid]: name for uid, name in kept.items() if name != before[uid]}
    added = edited[edited["id"].isna()]["name"].tolist()
    try:
        db.save_users(removed, renamed, added)
    except ValueError as err:
        st.error(str(err))
    else:
        st.session_state["users_no"] = st.session_state.get("users_no", 0) + 1
        st.toast(f"Saved: {len(added)} added, {len(renamed)} renamed, {len(removed)} removed")
        st.rerun()
