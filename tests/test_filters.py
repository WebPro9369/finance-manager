from datetime import date

import pandas as pd
import pytest

import filters

ENTRIES = pd.DataFrame(
    [
        (1, "11/2026", date(2026, 10, 20), "An", "Rent", 0.0, 53.0, ""),
        (2, "11/2026", date(2026, 10, 23), "", "sent to DS", 0.0, 5000.0, "batch 1"),
        (3, "12/2026", date(2026, 11, 2), "binh", "Salary", 1449.0, 0.0, ""),
        (4, "12/2026", date(2026, 11, 9), "An", "Salary", 5760.0, 0.0, "Bonus"),
        (5, "01/2027", date(2026, 12, 1), "Chi", "Rent", 0.0, 110.0, ""),
    ],
    columns=["id", "cycle", "date", "name", "content", "income", "outcome", "extra"],
)


def ids(**kw):
    return filters.apply(ENTRIES, **kw)["id"].tolist()


def test_no_filter_keeps_everything_oldest_first():
    assert ids() == [1, 2, 3, 4, 5]


def test_each_column_filters():
    assert ids(cycles=["12/2026"]) == [3, 4]
    assert ids(dates=(date(2026, 11, 2),)) == [3, 4, 5]  # one date: that day and later
    assert ids(dates=(date(2026, 11, 9), date(2026, 10, 23))) == [2, 3, 4]  # either order
    assert ids(names=["An"]) == [1, 4]
    assert ids(names=[filters.NO_NAME]) == [2]
    assert ids(contents=["Rent"]) == [1, 5]
    assert ids(extra="BATCH") == [2]
    assert ids(cycles=["12/2026"], names=["An"]) == [4]  # filters combine


def test_amount_filters():
    assert ids(outcome="53") == [1]
    assert ids(outcome=">100") == [2, 5]
    assert ids(outcome=">=110") == [2, 5]
    assert ids(outcome="<=53") == [1, 3, 4]
    assert ids(outcome="50-200") == [1, 5]
    assert ids(income="> 1,449") == [4]
    assert ids(income="=1449") == [3]
    assert filters.amount_test("  ") is None
    for bad in ("abc", ">", "1-2-3", "-5"):
        with pytest.raises(ValueError):
            filters.amount_test(bad)


def test_sorting():
    assert ids(sort="Date ↓ newest first") == [5, 4, 3, 2, 1]
    assert ids(sort="Cycle ↓") == [5, 3, 4, 1, 2]  # by year then month; ties stay oldest first
    assert ids(sort="Name A→Z") == [2, 1, 4, 3, 5]  # case does not matter
    assert ids(sort="Outcome ↓ largest first") == [2, 5, 1, 3, 4]
    assert ids(sort="Income ↑ smallest first") == [1, 2, 5, 3, 4]
    assert set(filters.SORTS) >= {filters.DEFAULT_SORT}
