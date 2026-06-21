"""Contents page: manage the values that can be picked in an entry's Content field."""

from __future__ import annotations

import streamlit as st

import db

st.title("Contents")
st.caption(
    "What an entry can be for, e.g. Salary or Rent. These are the values you can pick in the "
    "Content column of the ledger. Double-click a name to rename it, type in the empty bottom "
    "row to add one, or tick a row and press the bin icon to remove it. Then press Save."
)

contents = db.load_contents()

edited = st.data_editor(
    contents,
    key=f"contents_{st.session_state.get('contents_no', 0)}",
    hide_index=True,
    width="stretch",
    num_rows="dynamic",
    column_order=["name"],
    column_config={"name": st.column_config.TextColumn("Content", required=True)},
)

if st.button("Save changes", type="primary"):
    before = contents.set_index("id")["name"]
    kept = edited.dropna(subset=["id"]).astype({"id": int}).set_index("id")["name"]
    removed = [cid for cid in before.index if cid not in kept.index]
    renamed = {cid: name for cid, name in kept.items() if name != before[cid]}
    added = edited[edited["id"].isna()]["name"].tolist()
    try:
        db.save_contents(removed, renamed, added)
    except ValueError as err:
        st.error(str(err))
    else:
        st.session_state["contents_no"] = st.session_state.get("contents_no", 0) + 1
        st.toast(f"Saved: {len(added)} added, {len(renamed)} renamed, {len(removed)} removed")
        st.rerun()
