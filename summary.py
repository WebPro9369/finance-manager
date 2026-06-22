"""Per-person totals by calc cycle. Pure pandas, no UI or storage."""

from __future__ import annotations

import pandas as pd

from db import cycle_sort_key
from i18n import later

# These labels are the keys of the tables built here, always in English. The pages show
# them through tr(), so they follow the language in use.
METRICS = [later("Income"), later("Outcome"), later("Net")]
TOTAL = later("Total")
NO_NAME = later("(no name)")


def _names(users: list[str], used) -> list[str]:
    """Rows in order: the users list, other names found, then entries without a name."""
    used = set(used)
    extra = sorted(used - set(users) - {NO_NAME})
    return list(users) + extra + ([NO_NAME] if NO_NAME in used else [])


def by_person_and_cycle(entries: pd.DataFrame, users: list[str]) -> pd.DataFrame:
    """Three rows per user (Income, Outcome, Net); one column per cycle, then Total.

    Cycles run oldest to newest. Users without entries in a cycle get zeros.
    Entries without a name are gathered in a "(no name)" block after the users.
    Net is income - outcome. After the last user comes a Total block: the same
    three rows added up over everyone.
    """
    data = pd.DataFrame(
        {
            "name": entries["name"].replace("", NO_NAME),
            "cycle": entries["cycle"],
            "Income": entries["income"],
            "Outcome": entries["outcome"],
            "Net": entries["income"] - entries["outcome"],
        }
    )
    cycles = sorted(data["cycle"].unique(), key=cycle_sort_key)
    names = _names(users, data["name"])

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


ALL_TEAMS = later("All teams")
NO_TEAM = later("(no team)")


def team_choices(users: pd.DataFrame) -> list[str]:
    """What the team picker offers: everyone, each team that has members, the teamless."""
    teams = sorted(users["team"].dropna().unique(), key=str.casefold)
    return [ALL_TEAMS, *teams] + ([NO_TEAM] if teams and users["team"].isna().any() else [])


def for_team(entries: pd.DataFrame, users: pd.DataFrame, team: str) -> tuple[pd.DataFrame, list[str]]:
    """The entries and user names of one team. `users` is db.load_users().

    Entries without a name belong to no team, so they only count under ALL_TEAMS.
    """
    if team == ALL_TEAMS:
        return entries, users["name"].tolist()
    members = users[users["team"].isna() if team == NO_TEAM else users["team"] == team]
    names = members["name"].tolist()
    return entries[entries["name"].isin(names)], names


NO_CONTENT = later("(no content)")


def cycle_breakdown(entries: pd.DataFrame, users: list[str], cycle: str) -> pd.DataFrame:
    """One cycle in detail: a row per user, then a Total row.

    Columns are two-level: ("Income", <content>) for every content that brought
    income in the cycle, ("Outcome", <content>) likewise, then ("Total", "Income"),
    ("Total", "Outcome") and ("Total", "Net"). Contents are matched ignoring case
    and surrounding spaces, and shown as first written.
    """
    data = entries[entries["cycle"] == cycle]
    data = data.assign(name=data["name"].replace("", NO_NAME))
    names = _names(users, data["name"])

    key = data["content"].str.strip().str.casefold()
    label = data["content"].str.strip().groupby(key).transform("first").replace("", NO_CONTENT)

    blocks = {}
    for kind, column in (("Income", "income"), ("Outcome", "outcome")):
        used = data[data[column] > 0]
        block = used.pivot_table(
            index="name", columns=label[used.index], values=column, aggfunc="sum", fill_value=0.0
        )
        blocks[kind] = block.reindex(sorted(block.columns, key=str.casefold), axis=1)
    totals = data.groupby("name")[["income", "outcome"]].sum()
    totals.columns = METRICS[:2]
    totals["Net"] = totals["Income"] - totals["Outcome"]
    blocks[TOTAL] = totals

    out = pd.concat(blocks, axis=1).reindex(names).fillna(0.0)
    out.loc[TOTAL] = out.sum()
    out.index.name = "Name"
    out.columns.names = [None, None]
    return out
