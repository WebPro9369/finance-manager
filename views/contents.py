"""Contents page: manage the values that can be picked in an entry's Content field."""

from __future__ import annotations

import streamlit as st

import db
from ui import require_admin

require_admin()

st.title("Contents")
st.caption(
    "What an entry can be for, e.g. Salary or Rent. These are the values you can pick in the "
    "Content column of the ledger. Double-click a name to rename it, type in the empty bottom "
    "row to add one, or tick a row and press the bin icon to remove it. Tick \"Name can be "
    "empty\" for a content whose entries belong to nobody. To merge two contents that are "
    "really the same (a typo, say), rename one to the exact name of the other: its entries "
    "move over and it disappears. Then press Save."
)

contents = db.load_contents()

edited = st.data_editor(
    contents,
    key=f"contents_{st.session_state.get('contents_no', 0)}",
    hide_index=True,
    width="stretch",
    num_rows="dynamic",
    column_order=["name", "name_optional"],
    column_config={
        "name": st.column_config.TextColumn("Content", required=True),
        "name_optional": st.column_config.CheckboxColumn(
            "Name can be empty",
            default=False,
            help="Ticked: a ledger entry with this content may be saved without a name. "
            "Unticked: the entry needs a name.",
        ),
    },
)

if st.button("Save changes", type="primary"):
    before = contents.set_index("id")
    kept = edited.dropna(subset=["id"]).astype({"id": int}).set_index("id")
    kept["name_optional"] = kept["name_optional"].fillna(False).astype(bool)
    removed = [cid for cid in before.index if cid not in kept.index]
    renamed = {
        cid: row["name"] for cid, row in kept.iterrows() if row["name"] != before.at[cid, "name"]
    }
    optional = {
        cid: bool(row["name_optional"])
        for cid, row in kept.iterrows()
        if bool(row["name_optional"]) != bool(before.at[cid, "name_optional"])
    }
    new = edited[edited["id"].isna()]
    added = [(row["name"], bool(row["name_optional"] is True)) for _, row in new.iterrows()]
    try:
        db.save_contents(removed, renamed, added, name_optional=optional)
    except ValueError as err:
        st.error(str(err))
    else:
        st.session_state["contents_no"] = st.session_state.get("contents_no", 0) + 1
        st.toast(
            f"Saved: {len(added)} added, {len(renamed)} renamed, {len(optional)} changed, "
            f"{len(removed)} removed"
        )
        st.rerun()
