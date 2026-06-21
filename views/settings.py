"""Settings page: values the admin sets once and rarely changes."""

from __future__ import annotations

import streamlit as st

import db
from ui import fmt, require_admin

require_admin()

st.title("Settings")

st.subheader("Active cycle")
st.caption(
    "The cycle being worked on. New records go in it, and the Finances page shows it. "
    "Team managers can add, change and delete records only in this cycle; every other "
    "cycle is read-only for them. Saved as soon as you pick one."
)
active = db.get_active_cycle()
entries = db.load_entries()
ledger_cycles = set(entries["cycle"]) | {db.current_cycle()}
options = ledger_cycles | {active, db.next_cycle(active)}
options.add(db.next_cycle(max(ledger_cycles, key=db.cycle_sort_key)))
options = sorted(options, key=db.cycle_sort_key, reverse=True)


def save_active_cycle() -> None:
    db.set_active_cycle(st.session_state["active_cycle"])
    st.toast(f"Active cycle is now {st.session_state['active_cycle']}")


st.selectbox(
    "Active cycle",
    options,
    index=options.index(active),
    key="active_cycle",
    on_change=save_active_cycle,
    label_visibility="collapsed",
    width=260,
)

st.subheader("Starting balance")
st.caption(
    "The balance before the first entry. The Balance column on the Finances page builds on "
    "it: starting balance plus the running total of income − outcome. It may be negative."
)
with st.form("starting_balance_form", border=False):
    value = st.number_input(
        "Starting balance",
        value=db.get_starting_balance(),
        step=100.0,
        format="%.2f",
        label_visibility="collapsed",
        width=260,
    )
    if st.form_submit_button("Save", type="primary"):
        try:
            db.set_starting_balance(value)
        except ValueError as err:
            st.error(str(err))
        else:
            st.toast(f"Starting balance saved: {fmt(db.get_starting_balance())}")
