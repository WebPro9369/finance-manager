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
    db.add_content("Misc", p)
    rows = [
        ("12/2026", date(2026, 12, 5), "An", 1000, 0),
        ("12/2026", date(2026, 12, 6), "An", 0, 150),
        ("12/2026", date(2026, 12, 5), "Binh", 0, 200),
        ("01/2027", date(2027, 1, 3), "An", 0, 300),
        ("01/2027", date(2027, 1, 9), "Binh", 50, 10),
    ]
    for cycle, d, name, income, outcome in rows:
        db.add_entry(dict(cycle=cycle, date=d, name=name, content="Misc", income=income, outcome=outcome), p)
    return p


def table(path):
    return summary.by_person_and_cycle(db.load_entries(path), db.list_users(path))


def test_columns_are_cycles_oldest_first_then_total(path):
    assert table(path).columns.tolist() == ["12/2026", "01/2027", "Total"]


def test_each_person_has_income_outcome_net_rows(path):
    out = table(path)
    assert out.index.tolist()[:3] == [("An", "Income"), ("An", "Outcome"), ("An", "Net")]
    assert len(out) == 12  # three people and the Total block


def test_values_per_person_and_cycle(path):
    out = table(path)
    assert out.loc["An", "12/2026"].tolist() == [1000, 150, 850]
    assert out.loc["An", "01/2027"].tolist() == [0, 300, -300]
    assert out.loc["Binh", "01/2027"].tolist() == [50, 10, 40]
    assert out.loc["An", "Total"].tolist() == [1000, 450, 550]


def test_every_user_is_listed_even_without_entries(path):
    out = table(path)
    assert out.index.get_level_values("Name").unique().tolist() == ["An", "Binh", "Chi", "Total"]
    assert (out.loc["Chi"] == 0).all().all()


def test_no_entries_gives_zero_totals(tmp_path):
    p = tmp_path / "empty.db"
    db.add_user("An", p)
    out = summary.by_person_and_cycle(db.load_entries(p), db.list_users(p))
    assert out.columns.tolist() == ["Total"]
    assert out["Total"].tolist() == [0, 0, 0, 0, 0, 0]


def test_total_block_adds_up_everyone(path):
    out = table(path)
    assert out.index.tolist()[-3:] == [("Total", "Income"), ("Total", "Outcome"), ("Total", "Net")]
    assert out.loc["Total", "12/2026"].tolist() == [1000, 350, 650]
    assert out.loc["Total", "01/2027"].tolist() == [50, 310, -260]
    assert out.loc["Total", "Total"].tolist() == [1050, 660, 390]  # grand total


def test_entries_without_a_name_get_their_own_block_before_total(path):
    db.add_content("sent to DS", path, name_optional=True)
    db.add_entry(
        dict(cycle="12/2026", date=date(2026, 12, 7), name="", content="sent to DS", income=0, outcome=70),
        path,
    )
    out = table(path)
    assert out.index.get_level_values("Name").unique().tolist() == [
        "An", "Binh", "Chi", summary.NO_NAME, summary.TOTAL,
    ]
    assert out.loc[(summary.NO_NAME, "Outcome"), "12/2026"] == 70
    assert out.loc[(summary.TOTAL, "Outcome"), "12/2026"] == 420
    detail = summary.cycle_breakdown(db.load_entries(path), db.list_users(path), "12/2026")
    assert detail.index.tolist()[-2:] == [summary.NO_NAME, summary.TOTAL]
    assert detail.loc[summary.NO_NAME, (summary.TOTAL, "Outcome")] == 70


def test_team_filter_keeps_only_that_teams_people(path):
    db.add_team("Main", path)
    ids = db.load_users(path).set_index("name")["id"].to_dict()
    db.save_users([], {ids["An"]: {"name": "An", "team": "Main"}, ids["Chi"]: {"name": "Chi", "team": "Main"}}, [], path)
    db.add_content("sent to DS", path, name_optional=True)
    db.add_entry(dict(cycle="12/2026", date=date(2026, 12, 7), name="", content="sent to DS", outcome=70), path)
    entries, users = db.load_entries(path), db.load_users(path)
    assert summary.team_choices(users) == [summary.ALL_TEAMS, "Main", summary.NO_TEAM]

    some, names = summary.for_team(entries, users, "Main")
    assert names == ["An", "Chi"] and set(some["name"]) == {"An"}
    out = summary.by_person_and_cycle(some, names)
    assert out.index.get_level_values("Name").unique().tolist() == ["An", "Chi", summary.TOTAL]
    assert out.loc[(summary.TOTAL, "Outcome"), summary.TOTAL] == 450  # An only: 150 + 300

    rest, names = summary.for_team(entries, users, summary.NO_TEAM)
    assert names == ["Binh"] and set(rest["name"]) == {"Binh"}  # nameless entries are left out
    everything, names = summary.for_team(entries, users, summary.ALL_TEAMS)
    assert len(everything) == len(entries) and names == ["An", "Binh", "Chi"]

    # A cycle in which the team has nothing still gives a table of zeros.
    detail = summary.cycle_breakdown(*summary.for_team(entries, users, summary.NO_TEAM), "02/2030")
    assert detail.index.tolist() == ["Binh", summary.TOTAL]
    assert detail.loc[summary.TOTAL, (summary.TOTAL, "Net")] == 0


def test_team_choices_without_teams():
    users = pd.DataFrame({"name": ["An"], "team": [None]})
    assert summary.team_choices(users) == [summary.ALL_TEAMS]
