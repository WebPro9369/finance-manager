"""Summary page: income, outcome and net per person, grouped by calc cycle."""

from __future__ import annotations

import streamlit as st

import db
import summary
from ui import fmt

st.title("Summary")
st.caption(
    "Totals for each person, per calc cycle, with all cycles added up at the end. "
    "Net is income − outcome."
)

entries = db.load_entries()
users = db.list_users()

if not users:
    st.info("There are no users yet. Add one on the Users page.")
    st.page_link("views/users.py", label="Go to Users", icon=":material/group:")
elif entries.empty:
    st.info("There are no entries yet. Add some in the ledger on the Finances page.")
else:
    table = summary.by_person_and_cycle(entries, users)
    st.dataframe(table.style.format(fmt), width="stretch")
