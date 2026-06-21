from datetime import date

import pandas as pd
import pytest

import db


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "test.db"
    db.add_user("An", p)
    db.add_user("Binh", p)
    return p


def entry(**kw):
    base = dict(cycle="12/2026", date=date(2026, 12, 1), name="An", content="", income=0, outcome=0)
    return {**base, **kw}


def test_balance_is_running_total_in_date_order(path):
    db.add_entry(entry(date=date(2026, 12, 3), income=50), path)  # entered first, dated last
    db.add_entry(entry(date=date(2026, 12, 1), income=1000), path)
    db.add_entry(entry(date=date(2026, 12, 2), outcome=300), path)
    assert list(db.load_entries(path)["balance"]) == [1000, 700, 750]


def test_editing_an_entry_updates_later_balances(path):
    a = db.add_entry(entry(income=1000), path)
    db.add_entry(entry(date=date(2026, 12, 2), outcome=300), path)
    db.update_entry(a, entry(income=400), path)
    assert list(db.load_entries(path)["balance"]) == [400, 100]


def test_old_database_with_balance_column_is_migrated(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE entries (id INTEGER PRIMARY KEY AUTOINCREMENT, cycle TEXT NOT NULL,"
        " date TEXT NOT NULL, name TEXT NOT NULL, content TEXT NOT NULL DEFAULT '',"
        " income REAL NOT NULL DEFAULT 0, outcome REAL NOT NULL DEFAULT 0,"
        " balance REAL NOT NULL, extra TEXT NOT NULL DEFAULT '')"
    )
    conn.execute(
        "INSERT INTO entries (cycle, date, name, income, balance) VALUES ('12/2026', '2026-12-01', 'An', 70, 999)"
    )
    conn.commit()
    conn.close()
    db.add_entry(entry(date=date(2026, 12, 2), outcome=20), path)
    assert list(db.load_entries(path)["balance"]) == [70, 50]


@pytest.mark.parametrize("cycle", ["13/2026", "1/2026", "2026-12"])
def test_bad_cycle_rejected(path, cycle):
    with pytest.raises(ValueError, match="MM/YYYY"):
        db.add_entry(entry(cycle=cycle), path)


@pytest.mark.parametrize("cycle", ["", "  ", None, float("nan")])
def test_empty_cycle_uses_month_of_date(path, cycle):
    db.add_entry(entry(cycle=cycle, date=date(2027, 1, 9)), path)
    assert db.load_entries(path)["cycle"].tolist() == ["01/2027"]


def test_name_required_and_amounts_non_negative(path):
    with pytest.raises(ValueError, match="Name"):
        db.add_entry(entry(name="  "), path)
    with pytest.raises(ValueError, match="users list"):
        db.add_entry(entry(name="Stranger"), path)
    with pytest.raises(ValueError, match="negative"):
        db.add_entry(entry(outcome=-5), path)


def test_update_and_delete(path):
    a = db.add_entry(entry(income=100), path)
    b = db.add_entry(entry(outcome=40), path)
    db.update_entry(a, entry(income=500, name="Binh"), path)
    db.delete_entries([b], path)
    df = db.load_entries(path)
    assert len(df) == 1
    assert df.iloc[0][["name", "income", "balance"]].tolist() == ["Binh", 500, 500]


def test_users_are_listed_sorted_and_unique(path):
    db.add_user(" chi ", path)
    assert db.list_users(path) == ["An", "Binh", "chi"]
    with pytest.raises(ValueError, match="already exists"):
        db.add_user("AN", path)
    with pytest.raises(ValueError, match="required"):
        db.add_user("  ", path)


def test_entry_takes_spelling_from_users_list(path):
    db.add_entry(entry(name="binh"), path)
    assert db.load_entries(path)["name"].tolist() == ["Binh"]


def ids(path):
    return db.load_users(path).set_index("name")["id"].to_dict()


def test_names_from_existing_entries_become_users(tmp_path):
    import sqlite3

    p = tmp_path / "old.db"
    conn = sqlite3.connect(p)
    conn.executescript(
        "CREATE TABLE entries (id INTEGER PRIMARY KEY AUTOINCREMENT, cycle TEXT NOT NULL,"
        " date TEXT NOT NULL, name TEXT NOT NULL, content TEXT NOT NULL DEFAULT '',"
        " income REAL NOT NULL DEFAULT 0, outcome REAL NOT NULL DEFAULT 0,"
        " extra TEXT NOT NULL DEFAULT '');"
        "INSERT INTO entries (cycle, date, name) VALUES ('12/2026', '2026-12-01', 'Dung');"
    )
    conn.close()
    assert db.list_users(p) == ["Dung"]


def test_old_users_table_gains_birthday_and_team(tmp_path):
    import sqlite3

    p = tmp_path / "old.db"
    conn = sqlite3.connect(p)
    conn.executescript(
        "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " name TEXT NOT NULL UNIQUE COLLATE NOCASE);"
        "INSERT INTO users (name) VALUES ('Dung');"
    )
    conn.close()
    users = db.load_users(p)
    assert users["name"].tolist() == ["Dung"]
    assert users["birthday"].isna().all() and users["team"].isna().all()


def test_load_users_counts_entries(path):
    db.add_entry(entry(name="An"), path)
    db.add_entry(entry(name="An"), path)
    users = db.load_users(path)
    assert users[["name", "entries"]].values.tolist() == [["An", 2], ["Binh", 0]]


def test_save_users_applies_a_batch(path):
    db.add_entry(entry(name="An", income=5), path)
    u = ids(path)
    db.save_users(
        removed=[u["Binh"]], updated={u["An"]: {"name": "Anh"}}, added=[{"name": "Chi"}], path=path
    )
    assert db.list_users(path) == ["Anh", "Chi"]
    assert db.load_entries(path)["name"].tolist() == ["Anh"]  # entries follow the rename


def test_save_users_is_all_or_nothing(path):
    db.add_entry(entry(name="Binh"), path)
    u = ids(path)
    with pytest.raises(ValueError, match="cannot be removed"):
        db.save_users([u["Binh"]], {u["An"]: {"name": "Anh"}}, [{"name": "Chi"}], path)
    with pytest.raises(ValueError, match="already exists"):
        db.save_users([], {u["An"]: {"name": "Anh"}}, [{"name": "binh"}], path)
    assert db.list_users(path) == ["An", "Binh"]


def test_user_without_entries_can_be_removed(path):
    db.save_users([ids(path)["An"]], {}, [], path)
    assert db.list_users(path) == ["Binh"]


def test_birthday_is_stored_and_validated(path):
    u = ids(path)
    db.save_users([], {u["An"]: {"name": "An", "birthday": date(1990, 5, 17)}}, [], path)
    users = db.load_users(path).set_index("name")
    assert users.loc["An", "birthday"].date() == date(1990, 5, 17)
    assert pd.isna(users.loc["Binh", "birthday"])
    with pytest.raises(ValueError, match="future"):
        db.add_user("Chi", path, birthday=date(2999, 1, 1))
    db.save_users([], {u["An"]: {"name": "An", "birthday": None}}, [], path)  # can be cleared
    assert db.load_users(path)["birthday"].isna().all()


def test_users_belong_to_teams(path):
    db.add_team("Sales", path)
    db.add_team("Ops", path)
    u = ids(path)
    db.save_users(
        [],
        {u["An"]: {"name": "An", "team": "Sales"}, u["Binh"]: {"name": "Binh", "team": "sales"}},
        [{"name": "Chi", "team": "Ops"}],
        path,
    )
    assert db.load_users(path)["team"].tolist() == ["Sales", "Sales", "Ops"]
    assert db.load_teams(path)[["name", "members"]].values.tolist() == [["Ops", 1], ["Sales", 2]]
    with pytest.raises(ValueError, match="not a team"):
        db.add_user("Dung", path, team="Nope")


def test_save_teams_rename_add_remove(path):
    db.add_team("Sales", path)
    db.add_team("Ops", path)
    db.save_users([], {ids(path)["An"]: {"name": "An", "team": "Ops"}}, [], path)
    t = db.load_teams(path).set_index("name")["id"].to_dict()

    with pytest.raises(ValueError, match="already exists"):
        db.save_teams([], {t["Sales"]: "ops"}, [], path)
    with pytest.raises(ValueError, match="required"):
        db.save_teams([t["Ops"]], {}, ["  "], path)
    assert db.list_teams(path) == ["Ops", "Sales"]  # failed batches changed nothing

    db.save_teams(removed=[t["Ops"]], renamed={t["Sales"]: "Revenue"}, added=["Support"], path=path)
    assert db.list_teams(path) == ["Revenue", "Support"]
    users = db.load_users(path)
    assert users["name"].tolist() == ["An", "Binh"]  # removing a team keeps its members
    assert users["team"].isna().all()


def test_content_must_be_in_the_contents_list(path):
    db.add_content("Salary", path)
    db.add_entry(entry(content=" salary "), path)  # spelling comes from the list
    db.add_entry(entry(content=""), path)  # content is optional
    assert db.load_entries(path)["content"].tolist() == ["Salary", ""]
    with pytest.raises(ValueError, match="contents list"):
        db.add_entry(entry(content="Lottery"), path)


def test_save_contents_rename_add_remove(path):
    db.add_content("Salary", path)
    db.add_content("Rent", path)
    db.add_entry(entry(content="Salary"), path)
    c = db.load_contents(path).set_index("name")["id"].to_dict()

    with pytest.raises(ValueError, match="cannot be removed"):
        db.save_contents([c["Salary"]], {}, ["Food"], path)
    with pytest.raises(ValueError, match="already exists"):
        db.save_contents([], {c["Rent"]: "salary"}, [], path)
    assert db.list_contents(path) == ["Rent", "Salary"]  # failed batches changed nothing

    db.save_contents(removed=[c["Rent"]], renamed={c["Salary"]: "Wages"}, added=["Food"], path=path)
    assert db.list_contents(path) == ["Food", "Wages"]
    assert db.load_entries(path)["content"].tolist() == ["Wages"]  # entries follow the rename


def test_contents_from_existing_entries_are_kept(tmp_path):
    import sqlite3

    p = tmp_path / "old.db"
    conn = sqlite3.connect(p)
    conn.executescript(
        "CREATE TABLE entries (id INTEGER PRIMARY KEY AUTOINCREMENT, cycle TEXT NOT NULL,"
        " date TEXT NOT NULL, name TEXT NOT NULL, content TEXT NOT NULL DEFAULT '',"
        " income REAL NOT NULL DEFAULT 0, outcome REAL NOT NULL DEFAULT 0,"
        " extra TEXT NOT NULL DEFAULT '');"
        "INSERT INTO entries (cycle, date, name, content) VALUES"
        " ('12/2026', '2026-12-01', 'Dung', 'Rent'), ('12/2026', '2026-12-02', 'Dung', '');"
    )
    conn.close()
    assert db.list_contents(p) == ["Rent"]
