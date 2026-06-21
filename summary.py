"""Per-person totals by calc cycle. Pure pandas, no UI or storage."""

from __future__ import annotations

import pandas as pd

from db import cycle_sort_key

METRICS = ["Income", "Outcome", "Net"]
TOTAL = "Total"


def by_person_and_cycle(entries: pd.DataFrame, users: list[str]) -> pd.DataFrame:
    """One row per user; columns grouped by cycle, each with Income, Outcome and Net.

    Cycles run oldest to newest and are followed by a Total group. Users without
    entries in a cycle get zeros. Net is income - outcome.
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

    per_cycle = data.groupby(["name", "cycle"])[METRICS].sum().unstack("cycle").swaplevel(axis=1)
    per_cycle = per_cycle.reindex(columns=pd.MultiIndex.from_product([cycles, METRICS]))
    total = data.groupby("name")[METRICS].sum()
    total.columns = pd.MultiIndex.from_product([[TOTAL], METRICS])

    out = pd.concat([per_cycle, total], axis=1).reindex(names).fillna(0.0)
    out.index.name = "Name"
    out.columns.names = ["Cycle", None]
    return out
