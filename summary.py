"""Per-person totals by calc cycle. Pure pandas, no UI or storage."""

from __future__ import annotations

import pandas as pd

from db import cycle_sort_key

METRICS = ["Income", "Outcome", "Net"]
TOTAL = "Total"


def by_person_and_cycle(entries: pd.DataFrame, users: list[str]) -> pd.DataFrame:
    """Three rows per user (Income, Outcome, Net); one column per cycle, then Total.

    Cycles run oldest to newest. Users without entries in a cycle get zeros.
    Net is income - outcome. After the last user comes a Total block: the same
    three rows added up over everyone.
    """
    data = pd.DataFrame(
        {
            "name": entries["name"],
            "cycle": entries["cycle"],
            "Income": entries["income"],
            "Outcome": entries["outcome"],
            "Net": entries["income"] - entries["outcome"],
        }
    )
    cycles = sorted(data["cycle"].unique(), key=cycle_sort_key)
    names = list(users) + sorted(set(data["name"]) - set(users))

    long = data.melt(id_vars=["name", "cycle"], value_vars=METRICS, var_name="metric")
    out = long.pivot_table(
        index=["name", "metric"], columns="cycle", values="value", aggfunc="sum", fill_value=0.0
    )
    rows = pd.MultiIndex.from_product([names, METRICS], names=["Name", "Value"])
    out = out.reindex(index=rows, columns=cycles).fillna(0.0)
    everyone = out.groupby(level="Value").sum().reindex(METRICS)
    everyone.index = pd.MultiIndex.from_product([[TOTAL], METRICS], names=rows.names)
    out = pd.concat([out, everyone])
    out[TOTAL] = out.sum(axis=1)
    out.columns.name = None
    return out
