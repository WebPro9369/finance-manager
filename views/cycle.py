"""Cycle breakdown page: one cycle in detail, income and outcome split by content."""

from __future__ import annotations

from html import escape

import pandas as pd
import streamlit as st

import db
import summary
from ui import TABLE_STYLE, fmt, team_filter
from i18n import tr


def breakdown_html(table: pd.DataFrame) -> str:
    """The breakdown as an HTML table: one block per person, columns side by side.

    Columns are Name, Income, Outcome, Total income, Total outcome, Net. Inside
    Income and Outcome a person's items (content and amount) are stacked one per
    row; the name and the three totals span all of that person's rows.
    """
    kinds = set(table.columns.get_level_values(0))
    body = []
    for name, row in table.iterrows():
        bold = " total" if name == summary.TOTAL else ""
        items = {
            kind: list(row[kind][row[kind] != 0].items()) if kind in kinds else []
            for kind in ("Income", "Outcome")
        }
        height = max(len(items["Income"]), len(items["Outcome"]), 1)
        for i in range(height):
            cells = ""
            if i == 0:
                cells += f'<td class="name{bold}" rowspan="{height}">{escape(tr(str(name)))}</td>'
            for kind in ("Income", "Outcome"):
                if i < len(items[kind]):
                    content, value = items[kind][i]
                    cells += (
                        f'<td class="metric{bold}">{escape(tr(str(content)))}</td>'
                        f'<td class="amount{bold}">{fmt(value)}</td>'
                    )
                elif i == len(items[kind]):  # one blank cell fills the rest of the column
                    cells += f'<td class="blank{bold}" colspan="2" rowspan="{height - i}"></td>'
            if i == 0:
                for key in summary.METRICS:
                    value = fmt(row[(summary.TOTAL, key)])
                    cells += f'<td class="amount total span" rowspan="{height}">{value}</td>'
            body.append(f'<tr class="{"first" if i == 0 else ""}">{cells}</tr>')
    return (
        f'{TABLE_STYLE}<div class="summary-wrap"><table class="summary"><thead><tr>'
        f'<th class="label">{escape(tr("Name"))}</th>'
        f'<th class="group" colspan="2">{escape(tr("Income"))}</th>'
        f'<th class="group" colspan="2">{escape(tr("Outcome"))}</th>'
        f'<th class="total">{escape(tr("Total income"))}</th>'
        f'<th class="total">{escape(tr("Total outcome"))}</th>'
        f'<th class="total">{escape(tr("Net"))}</th></tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )


st.title(tr("Cycle breakdown"))
st.caption(
    tr(
        "Pick a calc cycle to see each person's income and outcome items by content, next to "
        "their totals and net (income − outcome). The Total block at the bottom adds up everyone "
        "shown. Pick a team to see only its members.",
    )
)

entries = db.load_entries()

if entries.empty:
    st.info(tr("There are no entries yet. Add some in the ledger on the Finances page."))
else:
    cycles = sorted(entries["cycle"].unique(), key=db.cycle_sort_key, reverse=True)
    cycle_col, team_col = st.columns([1, 3])
    cycle = cycle_col.selectbox(tr("Calc cycle"), cycles, width=220)
    entries, users, team = team_filter(entries, team_col)
    st.html(breakdown_html(summary.cycle_breakdown(entries, users, cycle)))
