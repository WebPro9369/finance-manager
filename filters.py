"""Filtering and sorting of the ledger table. Pure functions, no UI or storage."""

from __future__ import annotations

import re
from datetime import date
from typing import Callable

import pandas as pd

import db
from i18n import later, tr

NO_NAME = later("(no name)")

# What the Sort box offers: label -> (column, ascending). The labels, like the other
# constants here, are English keys; the pages show them through tr().
SORTS = {
    later("Date ↑ oldest first"): ("date", True),
    later("Date ↓ newest first"): ("date", False),
    later("Cycle ↑"): ("cycle", True),
    later("Cycle ↓"): ("cycle", False),
    later("Name A→Z"): ("name", True),
    later("Name Z→A"): ("name", False),
    later("Content A→Z"): ("content", True),
    later("Content Z→A"): ("content", False),
    later("Income ↑ smallest first"): ("income", True),
    later("Income ↓ largest first"): ("income", False),
    later("Outcome ↑ smallest first"): ("outcome", True),
    later("Outcome ↓ largest first"): ("outcome", False),
}
DEFAULT_SORT = next(iter(SORTS))

_NUMBER = r"\d+(?:\.\d+)?"
_COMPARE = re.compile(rf"^(>=|<=|>|<|=)?({_NUMBER})$")
_RANGE = re.compile(rf"^({_NUMBER})-({_NUMBER})$")
AMOUNT_HELP = later("A number (53), a comparison (>100, <=50) or a range (100-500).")


def amount_test(text: str | None) -> Callable[[pd.Series], pd.Series] | None:
    """Turn what was typed in an amount filter into a test. None when it is empty.

    Raises ValueError when it is not understood.
    """
    text = (text or "").replace(",", "").replace(" ", "")
    if not text:
        return None
    if match := _RANGE.match(text):
        low, high = sorted(float(part) for part in match.groups())
        return lambda amounts: amounts.between(low, high)
    if match := _COMPARE.match(text):
        operator, number = match.group(1) or "=", float(match.group(2))
        return {
            ">": lambda amounts: amounts > number,
            ">=": lambda amounts: amounts >= number,
            "<": lambda amounts: amounts < number,
            "<=": lambda amounts: amounts <= number,
            "=": lambda amounts: (amounts - number).abs() < 0.005,
        }[operator]
    raise ValueError(tr("{0!r} is not an amount filter. {1}", text, tr(AMOUNT_HELP)))


def apply(
    entries: pd.DataFrame,
    cycles: list[str] = (),
    dates: tuple[date, ...] = (),
    names: list[str] = (),
    contents: list[str] = (),
    income: str = "",
    outcome: str = "",
    extra: str = "",
    sort: str = DEFAULT_SORT,
) -> pd.DataFrame:
    """The entries that pass every filter that is set, in the chosen order.

    `entries` is db.load_entries(), oldest first; rows that tie keep that order.
    `dates` is nothing, one date (that day and later) or a first and last date.
    """
    view = entries
    if cycles:
        view = view[view["cycle"].isin(cycles)]
    if len(dates) == 1:
        view = view[view["date"] >= dates[0]]
    elif len(dates) >= 2:
        view = view[view["date"].between(min(dates), max(dates))]
    if names:
        view = view[view["name"].replace("", NO_NAME).isin(names)]
    if contents:
        view = view[view["content"].isin(contents)]
    for column, text in (("income", income), ("outcome", outcome)):
        if test := amount_test(text):
            view = view[test(view[column])]
    if extra.strip():
        view = view[view["extra"].str.contains(extra.strip(), case=False, regex=False)]
    column, ascending = SORTS[sort]
    if (column, ascending) != ("date", True):
        key = None
        if column == "cycle":
            key = lambda values: values.map(db.cycle_sort_key)  # noqa: E731
        elif column in ("name", "content"):
            key = lambda values: values.str.casefold()  # noqa: E731
        view = view.sort_values(column, ascending=ascending, kind="stable", key=key)
    return view.reset_index(drop=True)
