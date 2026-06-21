"""Teams page: manage teams. Users are put into a team on the Users page."""

from __future__ import annotations

import streamlit as st

import db

st.title("Teams")
st.caption(
    "Groups of users. Double-click a name to rename it, type in the empty bottom row to add a "
    "team, or tick a row and press the bin icon to remove it. Then press Save. "
    "Assign people to a team in the Team column on the Users page."
)

teams = db.load_teams()

edited = st.data_editor(
    teams,
    key=f"teams_{st.session_state.get('teams_no', 0)}",
    hide_index=True,
    width="stretch",
    num_rows="dynamic",
    column_order=["name", "members"],
    disabled=["members"],
    column_config={
        "name": st.column_config.TextColumn("Team", required=True),
        "members": st.column_config.NumberColumn(
            "Members",
            help="Users in this team. Removing a team keeps its users, without a team.",
        ),
    },
)

if st.button("Save changes", type="primary"):
    before = teams.set_index("id")["name"]
    kept = edited.dropna(subset=["id"]).astype({"id": int}).set_index("id")["name"]
    removed = [tid for tid in before.index if tid not in kept.index]
    renamed = {tid: name for tid, name in kept.items() if name != before[tid]}
    added = edited[edited["id"].isna()]["name"].tolist()
    try:
        db.save_teams(removed, renamed, added)
    except ValueError as err:
        st.error(str(err))
    else:
        st.session_state["teams_no"] = st.session_state.get("teams_no", 0) + 1
        st.toast(f"Saved: {len(added)} added, {len(renamed)} renamed, {len(removed)} removed")
        st.rerun()

members = db.load_users().dropna(subset=["team"])
if len(members):
    st.subheader("Members")
    st.dataframe(
        members.groupby("team")["name"].agg(", ".join).reset_index(),
        hide_index=True,
        width="stretch",
        column_config={"team": "Team", "name": "Users"},
    )
