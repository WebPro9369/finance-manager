from datetime import date

import pytest

import db
import reports


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "test.db"
    db.add_user("An", p)
    db.add_user("Binh", p)
    return p


def entry(**kw):
    base = dict(cycle="12/2026", date=date(2026, 12, 1), name="An", content="x", income=0, outcome=0)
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


@pytest.mark.parametrize("cycle", ["13/2026", "1/2026", "2026-12", ""])
def test_bad_cycle_rejected(path, cycle):
    with pytest.raises(ValueError, match="MM/YYYY"):
        db.add_entry(entry(cycle=cycle), path)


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


@pytest.fixture
def ledger(path):
    rows = [
        entry(cycle="12/2026", date=date(2026, 12, 5), name="An", income=1000),
        entry(cycle="12/2026", date=date(2026, 12, 5), name="Binh", outcome=200),
        entry(cycle="01/2027", date=date(2027, 1, 3), name="An", outcome=300),
        entry(cycle="01/2027", date=date(2027, 1, 9), name="Binh", income=50, outcome=10),
    ]
    for r in rows:
        db.add_entry(r, path)
    return db.load_entries(path)


def test_by_cycle_is_chronological_with_closing_balance(ledger):
    out = reports.by_cycle(ledger)
    assert out["cycle"].tolist() == ["12/2026", "01/2027"]  # not alphabetical
    assert out["income"].tolist() == [1000, 50]
    assert out["outcome"].tolist() == [200, 310]
    assert out["net"].tolist() == [800, -260]
    assert out["closing_balance"].tolist() == [800, 540]


def test_by_person(ledger):
    out = reports.by_person(ledger).set_index("name")
    assert out.loc["An", ["entries", "income", "outcome", "net"]].tolist() == [2, 1000, 300, 700]
    assert out.loc["Binh", "net"] == -160


def test_person_by_cycle(ledger):
    out = reports.person_by_cycle(ledger, "outcome")
    assert out["cycle"].tolist() == ["12/2026", "01/2027"]
    assert out["An"].tolist() == [0, 300]
    assert out["Total"].tolist() == [200, 310]
    assert reports.person_by_cycle(ledger, "net")["Total"].tolist() == [800, -260]


def test_by_date(ledger):
    out = reports.by_date(ledger)
    assert len(out) == 3
    assert out.iloc[0][["entries", "income", "outcome", "closing_balance"]].tolist() == [2, 1000, 200, 800]


def test_reports_handle_empty_ledger(path):
    empty = db.load_entries(path)
    for fn in (reports.by_cycle, reports.by_person, reports.person_by_cycle, reports.by_date):
        assert fn(empty).empty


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


def test_rename_user_carries_entries(path):
    db.add_entry(entry(name="An", income=10), path)
    db.rename_user("An", "Anh", path)
    assert db.list_users(path) == ["Anh", "Binh"]
    assert db.load_entries(path)["name"].tolist() == ["Anh"]
    with pytest.raises(ValueError, match="already exists"):
        db.rename_user("Anh", "Binh", path)


def test_delete_user_refused_while_they_have_entries(path):
    eid = db.add_entry(entry(name="An"), path)
    with pytest.raises(ValueError, match="1 ledger entry"):
        db.delete_user("An", path)
    db.delete_entries([eid], path)
    db.delete_user("An", path)
    assert db.list_users(path) == ["Binh"]


def test_names_from_existing_entries_become_users(tmp_path):
    import sqlite3

    p = tmp_path / "old.db"
    conn = sqlite3.connect(p)
    conn.execute(
        "CREATE TABLE entries (id INTEGER PRIMARY KEY AUTOINCREMENT, cycle TEXT NOT NULL,"
        " date TEXT NOT NULL, name TEXT NOT NULL, content TEXT NOT NULL DEFAULT '',"
        " income REAL NOT NULL DEFAULT 0, outcome REAL NOT NULL DEFAULT 0,"
        " extra TEXT NOT NULL DEFAULT '')"
    )
    conn.execute("INSERT INTO entries (cycle, date, name) VALUES ('12/2026', '2026-12-01', 'Dung')")
    conn.commit()
    conn.close()
    assert db.list_users(p) == ["Dung"]


def test_load_users_counts_entries(path):
    db.add_entry(entry(name="An"), path)
    db.add_entry(entry(name="An"), path)
    users = db.load_users(path)
    assert users[["name", "entries"]].values.tolist() == [["An", 2], ["Binh", 0]]


def test_save_users_applies_a_batch(path):
    db.add_entry(entry(name="An", income=5), path)
    db.save_users(removed=["Binh"], renamed={"An": "Anh"}, added=["Chi"], path=path)
    assert db.list_users(path) == ["Anh", "Chi"]
    assert db.load_entries(path)["name"].tolist() == ["Anh"]


def test_save_users_is_all_or_nothing(path):
    db.add_entry(entry(name="Binh"), path)
    with pytest.raises(ValueError, match="cannot be removed"):
        db.save_users(removed=["Binh"], renamed={"An": "Anh"}, added=["Chi"], path=path)
    with pytest.raises(ValueError, match="already exists"):
        db.save_users(removed=[], renamed={"An": "Anh"}, added=["binh"], path=path)
    assert db.list_users(path) == ["An", "Binh"]
