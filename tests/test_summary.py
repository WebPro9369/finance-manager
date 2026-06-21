from datetime import date

import pandas as pd
import pytest

import db
import summary


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "test.db"
    for name in ["An", "Binh", "Chi"]:
        db.add_user(name, p)
    rows = [
        ("12/2026", date(2026, 12, 5), "An", 1000, 0),
        ("12/2026", date(2026, 12, 6), "An", 0, 150),
        ("12/2026", date(2026, 12, 5), "Binh", 0, 200),
        ("01/2027", date(2027, 1, 3), "An", 0, 300),
        ("01/2027", date(2027, 1, 9), "Binh", 50, 10),
    ]
    for cycle, d, name, income, outcome in rows:
        db.add_entry(dict(cycle=cycle, date=d, name=name, income=income, outcome=outcome), p)
    return p


def table(path):
    return summary.by_person_and_cycle(db.load_entries(path), db.list_users(path))


def test_cycles_run_oldest_first_then_total(path):
    out = table(path)
    assert list(out.columns.get_level_values(0).unique()) == ["12/2026", "01/2027", "Total"]
    assert list(out["12/2026"].columns) == ["Income", "Outcome", "Net"]


def test_values_per_person_and_cycle(path):
    out = table(path)
    assert out.loc["An", "12/2026"].tolist() == [1000, 150, 850]
    assert out.loc["An", "01/2027"].tolist() == [0, 300, -300]
    assert out.loc["Binh", "01/2027"].tolist() == [50, 10, 40]
    assert out.loc["An", "Total"].tolist() == [1000, 450, 550]


def test_every_user_is_listed_even_without_entries(path):
    out = table(path)
    assert out.index.tolist() == ["An", "Binh", "Chi"]
    assert (out.loc["Chi"] == 0).all()


def test_no_entries_gives_zero_totals(tmp_path):
    p = tmp_path / "empty.db"
    db.add_user("An", p)
    out = summary.by_person_and_cycle(db.load_entries(p), db.list_users(p))
    assert out.index.tolist() == ["An"]
    assert list(out.columns) == [("Total", "Income"), ("Total", "Outcome"), ("Total", "Net")]
    assert (out.loc["An"] == 0).all()
