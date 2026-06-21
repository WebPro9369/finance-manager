"""Teams page: manage teams and who is in them."""

from __future__ import annotations

import streamlit as st

import db
from ui import require_admin

require_admin()

st.title("Teams")
st.caption(
    "Each row is a team. Change its name in the Team box. Its members are the tags: press the "
    "× on a tag to take someone out, or click the Members box and pick a name to add them. "
    "Everything is saved as you go. A user is in one team at most, so picking someone who is "
    "in another team moves them."
)

# Widgets are rebuilt from the saved data after every change, so a member who moved to
# another team also disappears from the team they left.
version = st.session_state.get("teams_no", 0)


def changed(action, *args, done: str) -> None:
    """Run a storage change from a widget callback and report how it went."""
    try:
        action(*args)
    except ValueError as err:
        st.session_state["teams_error"] = str(err)
    else:
        st.toast(done)
    st.session_state["teams_no"] = st.session_state.get("teams_no", 0) + 1


def rename(team_id: int, key: str) -> None:
    name = st.session_state[key]
    changed(db.save_teams, [], {team_id: name}, [], done=f"Renamed to {name.strip()}")


def set_members(team_id: int, team: str, key: str) -> None:
    changed(db.set_team_members, team_id, st.session_state[key], done=f"{team} members saved")


def remove(team_id: int, team: str) -> None:
    changed(db.save_teams, [team_id], {}, [], done=f"Removed {team}")


def add() -> None:
    name = st.session_state["new_team"]
    if name.strip():
        changed(db.save_teams, [], {}, [name], done=f"Added {name.strip()}")
    st.session_state["new_team"] = ""


if error := st.session_state.pop("teams_error", None):
    st.error(error)

teams = db.load_teams()
users = db.load_users()
team_of = {u.name: u.team if isinstance(u.team, str) else None for u in users.itertuples()}
everyone = users["name"].tolist()

WIDTHS = [2, 7, 1]
if len(teams):
    head = st.columns(WIDTHS)
    head[0].markdown("**Team**")
    head[1].markdown("**Members**")

for team in teams.itertuples():
    name_col, members_col, remove_col = st.columns(WIDTHS, vertical_alignment="center")
    name_key = f"team_name_{team.id}_{version}"
    name_col.text_input(
        "Team name",
        value=team.name,
        key=name_key,
        label_visibility="collapsed",
        on_change=rename,
        args=(team.id, name_key),
    )
    members_key = f"team_members_{team.id}_{version}"
    members_col.multiselect(
        f"Members of {team.name}",
        everyone,
        default=[name for name in everyone if team_of[name] == team.name],
        key=members_key,
        label_visibility="collapsed",
        placeholder="Add members",
        # In the list of names to add, say where someone is now.
        format_func=lambda name, here=team.name: (
            name if team_of[name] in (None, here) else f"{name} (in {team_of[name]})"
        ),
        on_change=set_members,
        args=(team.id, team.name, members_key),
    )
    remove_col.button(
        "",
        icon=":material/delete:",
        key=f"team_remove_{team.id}_{version}",
        help=f"Remove the team {team.name}. Its members stay in the users list, without a team.",
        on_click=remove,
        args=(team.id, team.name),
    )

new_col, add_col = st.columns([2, 8], vertical_alignment="bottom")
new_col.text_input("New team", key="new_team", placeholder="Team name", on_change=add)
add_col.button("Add team", on_click=add)

teamless = [name for name in everyone if team_of[name] is None]
if not everyone:
    st.info("There are no users yet. Add some on the Users page, then put them in teams here.")
elif teamless:
    st.caption("Not in a team: " + ", ".join(teamless))
