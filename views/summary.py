"""Summary page: income, outcome and net per person, grouped by calc cycle."""

from __future__ import annotations

from html import escape

import pandas as pd
import streamlit as st

import db
import summary
from ui import fmt

# st.dataframe cannot merge cells, so this table is drawn as plain HTML.
STYLE = """
<style>
.summary-wrap { overflow-x: auto; }
.summary { border-collapse: collapse; width: 100%; font-size: 0.9rem; }
.summary th, .summary td { border: 1px solid rgba(128, 128, 128, 0.35); padding: 0.45rem 0.75rem; }
.summary thead th { background: rgba(128, 128, 128, 0.14); text-align: right; font-weight: 600; }
.summary thead th.label { text-align: left; }
.summary td.name { font-weight: 600; vertical-align: middle; white-space: nowrap; }
.summary td.metric { white-space: nowrap; opacity: 0.8; }
.summary td.amount { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.summary td.total, .summary th.total { font-weight: 700; background: rgba(128, 128, 128, 0.08); }
.summary tr.first td { border-top-width: 2px; }
</style>
"""


def summary_html(table: pd.DataFrame) -> str:
    """The summary as an HTML table, each name spanning its three rows."""
    head = "".join(
        f'<th class="{'total' if c == summary.TOTAL else ''}">{escape(str(c))}</th>'
        for c in table.columns
    )
    body = []
    for (name, metric), row in table.iterrows():
        first = metric == summary.METRICS[0]
        total_row = " total" if name == summary.TOTAL else ""
        cells = f'<td class="metric{total_row}">{escape(metric)}</td>'
        for column, value in row.items():
            total = " total" if total_row or column == summary.TOTAL else ""
            cells += f'<td class="amount{total}">{fmt(value)}</td>'
        if first:
            span = len(summary.METRICS)
            cells = f'<td class="name{total_row}" rowspan="{span}">{escape(str(name))}</td>' + cells
        body.append(f'<tr class="{'first' if first else ''}">{cells}</tr>')
    return (
        f'{STYLE}<div class="summary-wrap"><table class="summary"><thead><tr>'
        f'<th class="label">Name</th><th class="label"></th>{head}</tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )


st.title("Summary")
st.caption(
    "Income, outcome and net for each person, one column per calc cycle. The Total column "
    "adds up all cycles and the Total rows add up everyone. Net is income − outcome."
)

entries = db.load_entries()
users = db.list_users()

if not users:
    st.info("There are no users yet. Add one on the Users page.")
    st.page_link("views/users.py", label="Go to Users", icon=":material/group:")
elif entries.empty:
    st.info("There are no entries yet. Add some in the ledger on the Finances page.")
else:
    st.html(summary_html(summary.by_person_and_cycle(entries, users)))
