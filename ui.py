"""Number formatting shared by the pages."""

from __future__ import annotations

import db

MONEY = dict(format="localized")
LEDGER_COLUMNS = db.COLUMNS[:-1] + ["balance", "extra"]


# st.dataframe cannot merge cells, so the summary tables are drawn as plain HTML with this style.
TABLE_STYLE = """
<style>
.summary-wrap { overflow-x: auto; }
.summary { border-collapse: collapse; width: 100%; font-size: 0.9rem; }
.summary th, .summary td { border: 1px solid rgba(128, 128, 128, 0.35); padding: 0.45rem 0.75rem; }
.summary thead th { background: rgba(128, 128, 128, 0.14); text-align: right; font-weight: 600; }
.summary thead th.label { text-align: left; }
.summary thead th.group { text-align: center; }
.summary td.name { font-weight: 600; vertical-align: middle; white-space: nowrap; }
.summary td.metric { white-space: nowrap; opacity: 0.8; }
.summary td.kind { vertical-align: middle; white-space: nowrap; }
.summary td.amount { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.summary td.total, .summary th.total { font-weight: 700; background: rgba(128, 128, 128, 0.08); }
.summary tr.first td { border-top-width: 2px; }
</style>
"""


def fmt(value: float) -> str:
    return f"{value:,.2f}".removesuffix(".00")
