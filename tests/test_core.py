from datetime import date

import pandas as pd
import pytest

import db


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "test.db"
    db.add_user("An", p)
    db.add_user("Binh", p)
    db.add_content("Misc", p)
    return p


def entry(**kw):
    base = dict(cycle="12/2026", date=date(2026, 12, 1), name="An", content="Misc", income=0, outcome=0)
    if not (kw.get("income") or kw.get("outcome")):
        base["outcome"] = 1  # an entry needs an income or an outcome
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
    db.add_content("Misc", path)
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


def test_name_required_unless_the_content_allows_none_and_amounts_non_negative(path):
    with pytest.raises(ValueError, match="Name is required"):
        db.add_entry(entry(name="  "), path)
    db.add_content("sent to DS", path, name_optional=True)
    db.add_content("Rent", path)
    with pytest.raises(ValueError, match="Name is required"):
        db.add_entry(entry(name=None, content="Rent", outcome=5), path)
    db.add_entry(entry(name="  ", content="Sent to ds", outcome=5), path)
    assert db.load_entries(path)[["name", "content"]].values.tolist() == [["", "sent to DS"]]
    assert db.list_users(path) == ["An", "Binh"]  # no empty user appears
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
    for empty in ("", "  ", None):
        with pytest.raises(ValueError, match="Content is required"):
            db.add_entry(entry(content=empty), path)
    assert db.load_entries(path)["content"].tolist() == ["Salary"]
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
        db.save_contents([], {}, ["rent"], path)
    assert db.list_contents(path) == ["Misc", "Rent", "Salary"]  # failed batches changed nothing

    db.save_contents(removed=[c["Rent"]], renamed={c["Salary"]: "Wages"}, added=["Food"], path=path)
    assert db.list_contents(path) == ["Food", "Misc", "Wages"]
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


def test_starting_balance_is_the_base_of_the_running_balance(path):
    assert db.get_starting_balance(path) == 0
    db.add_entry(entry(date=date(2026, 12, 1), income=1000), path)
    db.add_entry(entry(date=date(2026, 12, 2), outcome=300), path)
    db.set_starting_balance(250.5, path)
    assert db.get_starting_balance(path) == 250.5
    assert list(db.load_entries(path)["balance"]) == [1250.5, 950.5]
    db.set_starting_balance(-100, path)  # replaces the earlier value; may be negative
    assert list(db.load_entries(path)["balance"]) == [900, 600]
    db.set_starting_balance(None, path)
    assert db.get_starting_balance(path) == 0
    with pytest.raises(ValueError, match="not a number"):
        db.set_starting_balance("abc", path)


def test_set_team_members_moves_users_between_teams(path):
    db.add_team("Sales", path)
    db.add_team("Ops", path)
    db.add_user("Chi", path)
    t = db.load_teams(path).set_index("name")["id"].to_dict()
    db.set_team_members(t["Sales"], ["An", "binh"], path)
    assert db.load_users(path).set_index("name")["team"].fillna("").to_dict() == {"An": "Sales", "Binh": "Sales", "Chi": ""}
    db.set_team_members(t["Ops"], ["Binh", "Chi"], path)  # Binh leaves Sales
    db.set_team_members(t["Sales"], [], path)  # An is removed and keeps no team
    assert db.load_users(path).set_index("name")["team"].fillna("").to_dict() == {"An": "", "Binh": "Ops", "Chi": "Ops"}
    with pytest.raises(ValueError, match="not in the users list"):
        db.set_team_members(t["Ops"], ["Binh", "Nobody"], path)
    assert db.load_teams(path).set_index("name")["members"].to_dict() == {"Ops": 2, "Sales": 0}  # unchanged
    with pytest.raises(ValueError, match="no longer exists"):
        db.set_team_members(9999, ["An"], path)


def test_current_cycle_is_the_latest_in_the_ledger(path):
    assert db.current_cycle(path) == db.cycle_of(date.today())  # empty ledger: this month
    for cycle in ("12/2025", "02/2026", "11/2025"):
        db.add_entry({"cycle": cycle, "date": date(2026, 1, 5), "name": "An", "content": "Misc", "income": 1}, path)
    assert db.current_cycle(path) == "02/2026"
    assert db.new_entry_cycles(path) == ["02/2026", "03/2026"]
    assert db.next_cycle("12/2026") == "01/2027"



def test_admin_sets_the_active_cycle(path):
    db.add_entry({"cycle": "02/2026", "date": date(2026, 2, 5), "name": "An", "content": "Misc", "income": 1}, path)
    assert db.get_active_cycle(path) == "02/2026"  # until set: the latest in the ledger
    db.set_active_cycle("12/2026", path)
    assert db.get_active_cycle(path) == "12/2026"
    assert db.new_entry_cycles(path) == ["12/2026", "01/2027"]
    with pytest.raises(ValueError):
        db.set_active_cycle("2026-12", path)


def test_content_decides_whether_the_name_may_be_empty(path):
    db.add_content("Bank fee", path, name_optional=True)
    c = db.load_contents(path).set_index("name")
    assert c["name_optional"].to_dict() == {"Bank fee": True, "Misc": False}
    assert db.name_optional_contents(path) == {"bank fee"}
    db.add_entry(entry(name="", content="bank fee", outcome=3), path)
    with pytest.raises(ValueError, match="Name is required: content 'Misc'"):
        db.add_entry(entry(name="", outcome=3), path)
    # it cannot be switched off while an entry relies on it
    with pytest.raises(ValueError, match="1 ledger entry without a name"):
        db.save_contents([], {}, [], path, name_optional={int(c.at["Bank fee", "id"]): False})
    # switching it on for another content, and adding one that has it
    db.save_contents([], {}, [("Tax", True), "Rent"], path, name_optional={int(c.at["Misc", "id"]): True})
    assert db.name_optional_contents(path) == {"bank fee", "misc", "tax"}
    db.add_entry(entry(name=None, outcome=3), path)
    assert (db.load_entries(path)["name"] == "").sum() == 2
    with pytest.raises(ValueError, match="Name is required"):
        db.update_entry(db.add_entry(entry(content="Rent"), path), entry(name="", content="Rent"), path)


def test_sent_to_ds_keeps_allowing_no_name_after_the_upgrade(tmp_path):
    import sqlite3

    p = tmp_path / "old.db"
    conn = sqlite3.connect(p)
    conn.execute("CREATE TABLE contents (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE COLLATE NOCASE)")
    conn.executemany("INSERT INTO contents (name) VALUES (?)", [("sent to DS",), ("Rent",)])
    conn.commit()
    conn.close()
    assert db.name_optional_contents(p) == {"sent to ds"}


def test_renaming_a_content_to_another_one_merges_them(path):
    db.add_content("Claude", path)
    db.add_content("Cluade", path)
    db.add_entry(entry(content="Claude", outcome=1), path)
    db.add_entry(entry(content="Cluade", outcome=2), path)
    c = db.load_contents(path).set_index("name")["id"].to_dict()

    db.save_contents([], {c["Cluade"]: "claude"}, [], path)  # however it is capitalised
    assert db.list_contents(path) == ["Claude", "Misc"]
    assert db.load_entries(path)["content"].tolist() == ["Claude", "Claude"]


def test_merging_contents_keeps_the_rule_about_empty_names(path):
    db.add_content("Claude", path)
    db.add_content("sent to DS", path, name_optional=True)
    db.add_entry(entry(name="", content="sent to DS", outcome=2), path)
    c = db.load_contents(path).set_index("name")["id"].to_dict()

    with pytest.raises(ValueError, match="without a name"):
        db.save_contents([], {c["sent to DS"]: "Claude"}, [], path)
    assert db.list_contents(path) == ["Claude", "Misc", "sent to DS"]
    db.save_contents([], {c["Claude"]: "sent to DS"}, [], path)  # the other way is fine
    assert db.list_contents(path) == ["Misc", "sent to DS"]


def test_renaming_a_user_to_another_one_merges_them(path):
    db.add_entry(entry(name="An", income=5), path)
    db.add_entry(entry(name="Binh", income=7), path)
    u = ids(path)
    db.save_users([], {u["Binh"]: {"name": "an"}}, [], path)
    assert db.list_users(path) == ["An"]
    assert db.load_entries(path)["name"].tolist() == ["An", "An"]
    assert ids(path)["An"] == u["An"]  # the one that was kept is the one already called An


def test_an_entry_needs_an_income_or_an_outcome(path):
    for amounts in ({}, {"income": 0, "outcome": 0}, {"income": None, "outcome": float("nan")}):
        blank = {**entry(), "income": 0, "outcome": 0, **amounts}
        with pytest.raises(ValueError, match="income or an outcome"):
            db.add_entry(blank, path)
    entry_id = db.add_entry(entry(income=5), path)
    with pytest.raises(ValueError, match="income or an outcome"):
        db.update_entry(entry_id, entry(income=0, outcome=0) | {"outcome": 0}, path)
    assert db.load_entries(path)["income"].tolist() == [5]


def test_users_are_shown_until_the_admin_hides_them(tmp_path):
    p = tmp_path / "test.db"
    db.save_users([], {}, [{"name": "An"}, {"name": "Binh", "shown": False}], p)
    users = db.load_users(p).set_index("name")
    assert users["shown"].to_dict() == {"An": True, "Binh": False}
    ids = users["id"].to_dict()
    # a change that says nothing about it keeps it; one that does, sets it
    db.save_users([], {ids["Binh"]: {"name": "Binh B"}, ids["An"]: {"name": "An", "shown": False}}, [], p)
    assert db.load_users(p).set_index("name")["shown"].to_dict() == {"An": False, "Binh B": False}
    db.save_users([], {ids["An"]: {"name": "An", "shown": True}}, [], p)
    assert bool(db.load_users(p).set_index("name").at["An", "shown"])


def test_a_file_is_brought_up_to_date_once_and_again_after_it_is_replaced(tmp_path):
    p = tmp_path / "test.db"
    db.add_user("An", p)
    with db.connect(p) as conn:
        conn.execute("ALTER TABLE users DROP COLUMN shown")  # as an older version left it
    with db.connect(p) as conn:  # already seen in this run: not looked at again
        assert "shown" not in {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    db.forget_prepared(p)
    assert db.load_users(p)["shown"].tolist() == [True]
    p.unlink()  # a file that is gone is made anew
    assert db.load_users(p).empty
