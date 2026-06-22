import sqlite3
from datetime import date, datetime, timedelta

import pytest

import backup
import db


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "data" / "finance.db"
    db.add_user("An", p)
    db.add_content("Misc", p)
    db.add_entry(dict(cycle="12/2026", date=date(2026, 12, 1), name="An", content="Misc", income=5), p)
    return p


def test_one_copy_a_day_that_can_be_read_back(path):
    made = backup.backup_if_due(path, today=date(2026, 12, 1))
    assert made.name == "finance-2026-12-01.db" and made.parent.name == "daily"
    assert backup.backup_if_due(path, today=date(2026, 12, 1)) is None  # once a day

    db.delete_entries(list(db.load_entries(path)["id"]), path)  # the mistake
    assert db.load_entries(path).empty
    assert db.load_entries(made)["income"].tolist() == [5]  # the copy still has it


def test_only_the_last_days_are_kept(path):
    start = date(2026, 1, 1)
    for day in range(backup.KEEP_DAYS + 3):
        backup.backup_if_due(path, today=start + timedelta(days=day))
    names = sorted(p.name for p in (backup.folder(path) / "daily").iterdir())
    assert len(names) == backup.KEEP_DAYS
    assert names[0] == f"finance-{start + timedelta(days=3)}.db"


def test_copies_made_by_hand_are_never_removed(path):
    by_hand = backup.backup_now(path, now=datetime(2026, 1, 1, 9, 30, 0))
    assert by_hand.name == "finance-2026-01-01_093000.db"
    for day in range(backup.KEEP_DAYS + 3):
        backup.backup_if_due(path, today=date(2026, 2, 1) + timedelta(days=day))
    assert by_hand.exists()
    listed = backup.list_backups(path)
    assert len(listed) == backup.KEEP_DAYS + 1
    assert [b.automatic for b in listed].count(False) == 1


def test_nothing_happens_without_a_database_and_no_partial_file_is_left(tmp_path, path):
    assert backup.backup_if_due(tmp_path / "none" / "finance.db") is None
    assert not (tmp_path / "none").exists()

    broken = tmp_path / "broken" / "finance.db"
    broken.parent.mkdir()
    broken.write_bytes(b"this is not a database at all" * 200)
    with pytest.raises(sqlite3.Error):
        backup.backup_if_due(broken)
    assert backup.list_backups(broken) == []


PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_screenshots_are_copied_and_kept(path):
    (entry,) = db.load_entries(path)["id"]
    name = db.set_screenshot(entry, PNG, path)
    backup.backup_now(path, now=datetime(2026, 1, 1, 9, 0, 0))
    kept = backup.folder(path) / "screenshots" / name
    assert kept.read_bytes() == PNG
    db.remove_screenshot(entry, path)
    backup.backup_now(path, now=datetime(2026, 1, 1, 9, 0, 1))
    assert kept.exists()  # an old copy of the database can still find it


def test_second_folder_gets_every_copy_and_catches_up(path, tmp_path):
    backup.backup_if_due(path, today=date(2026, 12, 1))  # made before a second folder was named
    second = tmp_path / "other disk"
    assert backup.set_second_folder(str(second), path) == second
    assert backup.get_second_folder(path) == second
    by_hand = backup.backup_now(path, now=datetime(2026, 12, 2, 8, 0, 0))
    assert sorted(p.name for p in (second / "daily").iterdir()) == ["finance-2026-12-01.db"]
    assert [p.name for p in (second / "manual").iterdir()] == [by_hand.name]
    assert db.load_entries(second / "manual" / by_hand.name)["income"].tolist() == [5]

    for day in range(backup.KEEP_DAYS + 2):
        backup.backup_if_due(path, today=date(2027, 1, 1) + timedelta(days=day))
    assert len(list((second / "daily").iterdir())) == backup.KEEP_DAYS

    assert backup.set_second_folder("", path) is None and backup.get_second_folder(path) is None
    with pytest.raises(ValueError):
        backup.set_second_folder("not/a/full/path", path)
    with pytest.raises(ValueError):
        backup.set_second_folder(str(backup.folder(path)), path)


def test_restore_goes_back_and_keeps_the_admin_who_did_it(path):
    admin = db.create_first_admin("Boss", "first-password", path)
    (entry,) = db.load_entries(path)["id"]
    shot = db.set_screenshot(entry, PNG, path)
    copy = backup.backup_now(path, now=datetime(2026, 1, 1, 9, 0, 0))

    # since the copy: the record and its screenshot are deleted, a user is added, the
    # admin changes password and limits who may connect
    db.delete_entries([entry], path)
    db.add_user("Later", path)
    db.set_password(admin["id"], "second-password", path)
    db.create_session(admin["id"], path)
    backup.network.set_allowed("10.0.0.0/8", path)
    assert not db.screenshot_path(shot, path).exists()

    done = backup.restore(copy, path, keep_login=admin["id"])
    assert db.load_entries(path)["income"].tolist() == [5]
    assert db.screenshot_path(shot, path).read_bytes() == PNG
    assert (done["screenshots"], done["missing"]) == (1, 0)
    assert "Later" not in db.list_users(path)
    # the admin still logs in with the password of now, and today's limits still hold
    assert db.verify_login("Boss", "second-password", path)["id"] == done["user_id"]
    assert db.verify_login("Boss", "first-password", path) is None
    assert backup.network.get_allowed(path) == ["10.0.0.0/8"]
    with db.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone() == (0,)
    # and the state before the restore can be gone back to
    assert "Later" in db.list_users(done["saved"])


def test_restore_refuses_a_file_that_is_not_a_database(path, tmp_path):
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"this is not a database at all" * 200)
    with pytest.raises(sqlite3.Error):
        backup.restore(bad, path)
    assert db.load_entries(path)["income"].tolist() == [5]
