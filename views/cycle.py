"""Cycle breakdown page: one cycle in detail, income and outcome split by content."""

from __future__ import annotations

from html import escape

import pandas as pd
import streamlit as st

import db
import summary
from ui import TABLE_STYLE, fmt


def breakdown_html(table: pd.DataFrame) -> str:
    """The breakdown as an HTML table with Income / Outcome headings over their contents."""
    groups = table.columns.get_level_values(0)
    top, sub = "", ""
    for kind in ("Income", "Outcome"):
        contents = [c for g, c in table.columns if g == kind]
        if contents:
            top += f'<th class="group" colspan="{len(contents)}">{kind} by content</th>'
            sub += "".join(f"<th>{escape(str(c))}</th>" for c in contents)
    for label in ("Total income", "Total outcome", "Net"):
        top += f'<th class="total" rowspan="2">{label}</th>'

    body = []
    for name, row in table.iterrows():
        total_row = " total" if name == summary.TOTAL else ""
        cells = f'<td class="name{total_row}">{escape(str(name))}</td>'
        for group, value in zip(groups, row):
            total = " total" if total_row or group == summary.TOTAL else ""
            cells += f'<td class="amount{total}">{fmt(value)}</td>'
        body.append(f'<tr class="{"first" if total_row else ""}">{cells}</tr>')
    return (
        f'{TABLE_STYLE}<div class="summary-wrap"><table class="summary"><thead>'
        f'<tr><th class="label" rowspan="2">Name</th>{top}</tr><tr>{sub}</tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )


st.title("Cycle breakdown")
st.caption(
    "Pick a calc cycle to see each person's income and outcome split by content, with their "
    "totals and net (income − outcome). The Total row adds up everyone."
)

entries = db.load_entries()
users = db.list_users()

if entries.empty:
    st.info("There are no entries yet. Add some in the ledger on the Finances page.")
else:
    cycles = sorted(entries["cycle"].unique(), key=db.cycle_sort_key, reverse=True)
    cycle = st.selectbox("Calc cycle", cycles, width=220)
    st.html(breakdown_html(summary.cycle_breakdown(entries, users, cycle)))
