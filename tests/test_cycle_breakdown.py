from datetime import date

import pytest

import db
import summary


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "test.db"
    for name in ["An", "Binh", "Chi"]:
        db.add_user(name, p)
    for content in ["Salary", "Rent", "Food", "Refund", "Bonus"]:
        db.add_content(content, p)
    rows = [
        ("12/2026", "An", "Salary", 1000, 0),
        ("12/2026", "An", "salary ", 200, 0),  # same content, different spelling
        ("12/2026", "An", "Rent", 0, 400),
        ("12/2026", "An", "Food", 0, 50),
        ("12/2026", "Binh", "Food", 0, 70),
        ("12/2026", "Binh", "Refund", 30, 0),
        ("01/2027", "An", "Bonus", 999, 0),  # other cycle: must not appear
    ]
    for cycle, name, content, income, outcome in rows:
        db.add_entry(
            dict(cycle=cycle, date=date(2026, 12, 5), name=name, content=content,
                 income=income, outcome=outcome),
            p,
        )
    # Content is required now, but entries from before that may have none.
    with db.connect(p) as conn:
        conn.execute(
            "INSERT INTO entries (cycle, date, name, content, income, outcome, extra)"
            " VALUES ('12/2026', '2026-12-05', 'Binh', '', 0, 5, '')"
        )
    return p


def table(path, cycle="12/2026"):
    return summary.cycle_breakdown(db.load_entries(path), db.list_users(path), cycle)


def test_columns_are_income_contents_outcome_contents_then_totals(path):
    assert table(path).columns.tolist() == [
        ("Income", "Refund"),
        ("Income", "Salary"),
        ("Outcome", "(no content)"),
        ("Outcome", "Food"),
        ("Outcome", "Rent"),
        ("Total", "Income"),
        ("Total", "Outcome"),
        ("Total", "Net"),
    ]


def test_values_per_person(path):
    out = table(path)
    assert out.loc["An", ("Income", "Salary")] == 1200  # both spellings together
    assert out.loc["An", "Outcome"].tolist() == [0, 50, 400]
    assert out.loc["An", "Total"].tolist() == [1200, 450, 750]
    assert out.loc["Binh", "Total"].tolist() == [30, 75, -45]


def test_all_users_listed_then_total_row(path):
    out = table(path)
    assert out.index.tolist() == ["An", "Binh", "Chi", "Total"]
    assert (out.loc["Chi"] == 0).all()
    assert out.loc["Total", ("Outcome", "Food")] == 120
    assert out.loc["Total", "Total"].tolist() == [1230, 525, 705]


def test_only_the_picked_cycle_is_counted(path):
    out = table(path, "01/2027")
    assert out.columns.tolist() == [
        ("Income", "Bonus"), ("Total", "Income"), ("Total", "Outcome"), ("Total", "Net"),
    ]
    assert out.loc["An"].tolist() == [999, 999, 0, 999]


def test_cycle_without_entries(path):
    out = table(path, "03/2030")
    assert out.columns.tolist() == [("Total", "Income"), ("Total", "Outcome"), ("Total", "Net")]
    assert (out == 0).all().all()
