"""Teams page: manage teams and who is in them."""

from __future__ import annotations

import streamlit as st

import db
from ui import require_admin
from i18n import tr

require_admin()

st.title(tr("Teams"))
st.caption(
    tr(
        "Each row is a team. Change its name in the Team box. Its members are the tags: press "
        "the × on a tag to take someone out, or click the Members box and pick a name to add "
        "them. Everything is saved as you go. A user is in one team at most, so picking someone "
        "who is in another team moves them.",
    )
)
ORGANIZED_HELP = tr(
    "The cycle the team was organized in. Its team manager sees no finance records of "
    "earlier cycles. Leave it empty to show them everything."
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
    changed(db.save_teams, [], {team_id: name}, [], done=tr("Renamed to {0}", name.strip()))


def set_members(team_id: int, team: str, key: str) -> None:
    changed(db.set_team_members, team_id, st.session_state[key], done=tr("{0} members saved", team))


def set_organized(team_id: int, team: str, key: str) -> None:
    cycle = st.session_state[key]
    done = (
        tr("{0} organized in {1}", team, cycle)
        if cycle
        else tr("{0} has no organized cycle now", team)
    )
    changed(db.set_team_organized, team_id, cycle, done=done)


def remove(team_id: int, team: str) -> None:
    changed(db.save_teams, [team_id], {}, [], done=tr("Removed {0}", team))


def add() -> None:
    name = st.session_state["new_team"]
    if name.strip():
        changed(db.save_teams, [], {}, [name], done=tr("Added {0}", name.strip()))


if error := st.session_state.pop("teams_error", None):
    st.error(error)

teams = db.load_teams()
users = db.load_users()
team_of = {u.name: u.team if isinstance(u.team, str) else None for u in users.itertuples()}
everyone = users["name"].tolist()

WIDTHS = [2, 6, 1.6, 0.6]
if len(teams):
    head = st.columns(WIDTHS)
    head[0].markdown(tr("**Team**"))
    head[1].markdown(tr("**Members**"))
    head[2].markdown(tr("**Organized in**"), help=ORGANIZED_HELP)

# The cycles to choose from: every cycle with records, the active one and the next.
known_cycles = set(db.load_entries()["cycle"]) | set(db.new_entry_cycles())

for team in teams.itertuples():
    name_col, members_col, organized_col, remove_col = st.columns(
        WIDTHS, vertical_alignment="center"
    )
    name_key = f"team_name_{team.id}_{version}"
    name_col.text_input(
        tr("Team name"),
        value=team.name,
        key=name_key,
        label_visibility="collapsed",
        on_change=rename,
        args=(team.id, name_key),
    )
    members_key = f"team_members_{team.id}_{version}"
    members_col.multiselect(
        tr("Members of {0}", team.name),
        everyone,
        default=[name for name in everyone if team_of[name] == team.name],
        key=members_key,
        label_visibility="collapsed",
        placeholder=tr("Add members"),
        # In the list of names to add, say where someone is now.
        format_func=lambda name, here=team.name: (
            name if team_of[name] in (None, here) else f"{name} (in {team_of[name]})"
        ),
        on_change=set_members,
        args=(team.id, team.name, members_key),
    )
    organized_key = f"team_organized_{team.id}_{version}"
    choices = sorted(
        known_cycles | ({team.organized} if team.organized else set()),
        key=db.cycle_sort_key,
        reverse=True,
    )
    organized_col.selectbox(
        tr("{0} organized in", team.name),
        choices,
        index=choices.index(team.organized) if team.organized else None,
        key=organized_key,
        placeholder=tr("Cycle"),
        label_visibility="collapsed",
        on_change=set_organized,
        args=(team.id, team.name, organized_key),
    )
    remove_col.button(
        "",
        icon=":material/delete:",
        key=f"team_remove_{team.id}_{version}",
        help=tr(
            "Remove the team {0}. Its members stay in the users list, without a team.",
            team.name,
        ),
        on_click=remove,
        args=(team.id, team.name),
    )

# A form, so the name is added once: by Enter or by the button, never by both. Without it,
# leaving the box added the team and the button press then tried to add it again.
with st.form("add_team", border=False, clear_on_submit=True):
    new_col, add_col = st.columns([2, 8], vertical_alignment="bottom")
    new_col.text_input(tr("New team"), key="new_team", placeholder=tr("Team name"))
    add_col.form_submit_button(tr("Add team"), on_click=add)

teamless = [name for name in everyone if team_of[name] is None]
if not everyone:
    st.info(tr(
        "There are no users yet. Add some on the Users page, then put them in teams here.",
    ))
elif teamless:
    st.caption(tr("Not in a team: ") + ", ".join(teamless))
