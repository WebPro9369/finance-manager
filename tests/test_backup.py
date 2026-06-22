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
