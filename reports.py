"""Report tables derived from the ledger. Pure pandas, no UI or storage."""

from __future__ import annotations

import pandas as pd

from db import cycle_sort_key

# Entries are expected oldest-first (date, id), as db.load_entries returns them.


def _sort_by_cycle(df: pd.DataFrame, column: str = "cycle") -> pd.DataFrame:
    return df.sort_values(column, key=lambda s: s.map(cycle_sort_key)).reset_index(drop=True)


def _totals(grouped) -> pd.DataFrame:
    out = grouped.agg(
        entries=("income", "size"),
        income=("income", "sum"),
        outcome=("outcome", "sum"),
    )
    out["net"] = out["income"] - out["outcome"]
    return out


def by_cycle(df: pd.DataFrame) -> pd.DataFrame:
    """One row per calc cycle: totals, net, and the balance after the cycle's last entry."""
    if df.empty:
        return pd.DataFrame(columns=["cycle", "entries", "income", "outcome", "net", "closing_balance"])
    g = df.groupby("cycle", sort=False)
    out = _totals(g)
    out["closing_balance"] = g["balance"].last()
    return _sort_by_cycle(out.reset_index())


def by_person(df: pd.DataFrame) -> pd.DataFrame:
    """One row per person: totals and net, biggest spender first."""
    if df.empty:
        return pd.DataFrame(columns=["name", "entries", "income", "outcome", "net"])
    out = _totals(df.groupby("name")).reset_index()
    return out.sort_values("outcome", ascending=False).reset_index(drop=True)


def person_by_cycle(df: pd.DataFrame, metric: str = "outcome") -> pd.DataFrame:
    """Cycles as rows, people as columns, plus a Total column. metric: income/outcome/net."""
    if df.empty:
        return pd.DataFrame(columns=["cycle", "Total"])
    data = df.assign(net=df["income"] - df["outcome"])
    pivot = data.pivot_table(index="cycle", columns="name", values=metric, aggfunc="sum", fill_value=0.0)
    pivot["Total"] = pivot.sum(axis=1)
    pivot.columns.name = None
    return _sort_by_cycle(pivot.reset_index())


def by_date(df: pd.DataFrame) -> pd.DataFrame:
    """One row per day: totals, net, and the balance after the day's last entry."""
    if df.empty:
        return pd.DataFrame(columns=["date", "entries", "income", "outcome", "net", "closing_balance"])
    g = df.groupby("date")
    out = _totals(g)
    out["closing_balance"] = g["balance"].last()
    return out.reset_index()
