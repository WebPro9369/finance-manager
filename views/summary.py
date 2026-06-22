"""Summary page: income, outcome and net per person, grouped by calc cycle."""

from __future__ import annotations

from html import escape

import pandas as pd
import streamlit as st

import db
import summary
from ui import TABLE_STYLE, fmt, team_filter
from i18n import tr


def summary_html(table: pd.DataFrame) -> str:
    """The summary as an HTML table, each name spanning its three rows."""
    head = "".join(
        f'<th class="{'total' if c == summary.TOTAL else ''}">{escape(tr(str(c)))}</th>'
        for c in table.columns
    )
    body = []
    for (name, metric), row in table.iterrows():
        first = metric == summary.METRICS[0]
        total_row = " total" if name == summary.TOTAL else ""
        cells = f'<td class="metric{total_row}">{escape(tr(metric))}</td>'
        for column, value in row.items():
            total = " total" if total_row or column == summary.TOTAL else ""
            cells += f'<td class="amount{total}">{fmt(value)}</td>'
        if first:
            span = len(summary.METRICS)
            cells = f'<td class="name{total_row}" rowspan="{span}">{escape(tr(str(name)))}</td>' + cells
        body.append(f'<tr class="{'first' if first else ''}">{cells}</tr>')
    return (
        f'{TABLE_STYLE}<div class="summary-wrap"><table class="summary"><thead><tr>'
        f'<th class="label">{escape(tr("Name"))}</th><th class="label"></th>{head}</tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )


st.title(tr("Summary"))
st.caption(
    tr(
        "Income, outcome and net for each person, one column per calc cycle. The Total column "
        "adds up all cycles and the Total rows add up everyone shown. Net is income − outcome. "
        "Pick a team to see only its members.",
    )
)

all_entries = db.load_entries()
entries, users, team = team_filter(all_entries)

if not db.list_users():
    st.info(tr("There are no users yet. Add one on the Users page."))
    st.page_link("views/users.py", label=tr("Go to Users"), icon=":material/group:")
elif all_entries.empty:
    st.info(tr("There are no entries yet. Add some in the ledger on the Finances page."))
elif entries.empty:
    st.info(tr("Nobody in {0} has entries yet.", team))
else:
    st.html(summary_html(summary.by_person_and_cycle(entries, users)))
