"""Cycle breakdown page: one cycle in detail, income and outcome split by content."""

from __future__ import annotations

from html import escape

import pandas as pd
import streamlit as st

import db
import summary
from ui import TABLE_STYLE, fmt


def breakdown_html(table: pd.DataFrame) -> str:
    """The breakdown as an HTML table, one block of rows per person.

    Each block lists the person's income items, then outcome items (only contents
    they actually have), then their total income, total outcome and net. The name
    cell spans the whole block.
    """
    body = []
    for name, row in table.iterrows():
        total_block = " total" if name == summary.TOTAL else ""
        lines = []  # each line is the cells after the name cell
        for kind in ("Income", "Outcome"):
            items = row[kind][row[kind] != 0] if kind in row.index.get_level_values(0) else []
            for i, (content, value) in enumerate(items.items() if len(items) else []):
                kind_cell = (
                    f'<td class="kind{total_block}" rowspan="{len(items)}">{kind}</td>' if i == 0 else ""
                )
                lines.append(
                    f'{kind_cell}<td class="metric{total_block}">{escape(str(content))}</td>'
                    f'<td class="amount{total_block}">{fmt(value)}</td>'
                )
        for label, key in (("Total income", "Income"), ("Total outcome", "Outcome"), ("Net", "Net")):
            lines.append(
                f'<td class="total" colspan="2">{label}</td>'
                f'<td class="amount total">{fmt(row[(summary.TOTAL, key)])}</td>'
            )
        name_cell = f'<td class="name{total_block}" rowspan="{len(lines)}">{escape(str(name))}</td>'
        body.append(f'<tr class="first">{name_cell}{lines[0]}</tr>')
        body.extend(f"<tr>{line}</tr>" for line in lines[1:])
    return (
        f'{TABLE_STYLE}<div class="summary-wrap"><table class="summary" style="max-width: 720px">'
        '<thead><tr><th class="label">Name</th><th class="label">Type</th>'
        '<th class="label">Content</th><th>Amount</th></tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )


st.title("Cycle breakdown")
st.caption(
    "Pick a calc cycle to see each person's income and outcome items by content, followed by "
    "their totals and net (income − outcome). The Total block at the bottom adds up everyone."
)

entries = db.load_entries()
users = db.list_users()

if entries.empty:
    st.info("There are no entries yet. Add some in the ledger on the Finances page.")
else:
    cycles = sorted(entries["cycle"].unique(), key=db.cycle_sort_key, reverse=True)
    cycle = st.selectbox("Calc cycle", cycles, width=220)
    st.html(breakdown_html(summary.cycle_breakdown(entries, users, cycle)))
