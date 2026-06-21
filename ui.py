"""Table and number formatting shared by the pages."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import db

MONEY = dict(format="localized")
LEDGER_COLUMNS = db.COLUMNS[:-1] + ["balance", "extra"]
MONEY_COLUMNS = {
    "income": st.column_config.NumberColumn("Income", **MONEY),
    "outcome": st.column_config.NumberColumn("Outcome", **MONEY),
    "net": st.column_config.NumberColumn("Net", **MONEY),
    "balance": st.column_config.NumberColumn("Balance", **MONEY),
    "closing_balance": st.column_config.NumberColumn("Closing balance", **MONEY),
    "Total": st.column_config.NumberColumn("Total", **MONEY),
    "cycle": st.column_config.TextColumn("Cycle"),
    "name": st.column_config.TextColumn("Name"),
    "date": st.column_config.DateColumn("Date", format="DD/MM/YYYY"),
    "entries": st.column_config.NumberColumn("Entries"),
}


def show_table(df: pd.DataFrame, extra_config: dict | None = None) -> None:
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        column_config={**MONEY_COLUMNS, **(extra_config or {})},
    )


def fmt(value: float) -> str:
    return f"{value:,.2f}".removesuffix(".00")
