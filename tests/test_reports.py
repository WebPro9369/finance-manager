from datetime import date, datetime

import pytest

import db
import reports

DAY = date(2026, 12, 21)


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "finance.db"
    db.add_team("Main", p)
    db.save_users(
        [],
        {},
        [
            {"name": "An", "team": "Main"},
            {"name": "Binh", "team": "Main", "role": "manager"},
            {"name": "Chi"},
            {"name": "Boss", "role": "admin"},
            {"name": "Dung"},  # never given a password
        ],
        p,
    )
    for name in ("An", "Binh", "Chi", "Boss"):
        db.set_password(uid(p, name), "secret-password", p)
    return p


def uid(path, name):
    users = db.load_users(path).set_index("name")
    return int(users.loc[name, "id"])


def test_one_report_a_day_that_can_be_changed(path):
    an = uid(path, "An")
    assert reports.get_report(an, DAY, path) is None
    reports.save_report(an, "  did the books  ", path, day=DAY, now=datetime(2026, 12, 21, 9, 0))
    reports.save_report(an, "did the books\nand lunch", path, day=DAY, now=datetime(2026, 12, 21, 17, 30))
    saved = reports.get_report(an, DAY, path)
    assert saved == {"text": "did the books\nand lunch", "updated": datetime(2026, 12, 21, 17, 30)}
    assert len(reports.load_reports(path)) == 1


def test_empty_and_too_long_reports_are_refused(path):
    an = uid(path, "An")
    with pytest.raises(ValueError, match="Write something"):
        reports.save_report(an, "   ", path, day=DAY)
    with pytest.raises(ValueError, match="at most"):
        reports.save_report(an, "x" * (reports.MAX_LENGTH + 1), path, day=DAY)
    with pytest.raises(ValueError, match="no longer exists"):
        reports.save_report(9999, "hello", path, day=DAY)
    assert reports.load_reports(path).empty


def test_loading_by_day_and_person(path):
    an, chi = uid(path, "An"), uid(path, "Chi")
    reports.save_report(an, "monday", path, day=date(2026, 12, 20))
    reports.save_report(an, "tuesday", path, day=DAY)
    reports.save_report(chi, "chi tuesday", path, day=DAY)
    day = reports.load_reports(path, day=DAY)
    assert day["name"].tolist() == ["An", "Chi"] and day["team"].tolist() == ["Main", None]
    mine = reports.load_reports(path, user_id=an)
    assert mine["text"].tolist() == ["tuesday", "monday"]  # newest first
    assert reports.load_reports(path, user_id=an, limit=1)["text"].tolist() == ["tuesday"]


def test_who_is_missing_and_what_a_manager_sees(path):
    reports.save_report(uid(path, "An"), "done", path, day=DAY)
    reports.save_report(uid(path, "Chi"), "done too", path, day=DAY)
    users, day = db.load_users(path), reports.load_reports(path, day=DAY)

    handed_in, missing = reports.day_overview(users, day)  # the admin: everyone
    assert handed_in["name"].tolist() == ["An", "Chi"]
    assert missing == ["Binh"]  # not Boss (admin) and not Dung (cannot log in)

    team = users[users["team"] == "Main"]["name"].tolist()
    handed_in, missing = reports.day_overview(users, day, team)  # Binh, manager of Main
    assert handed_in["name"].tolist() == ["An"] and missing == ["Binh"]


def test_reports_follow_a_merged_user_and_go_with_a_removed_one(path):
    an, chi = uid(path, "An"), uid(path, "Chi")
    reports.save_report(chi, "chi monday", path, day=date(2026, 12, 20))
    reports.save_report(chi, "chi tuesday", path, day=DAY)
    reports.save_report(an, "an tuesday", path, day=DAY)
    db.save_users([], {chi: {"name": "An"}}, [], path)  # Chi was really An
    merged = reports.load_reports(path, user_id=an)
    assert merged["text"].tolist() == ["an tuesday", "chi monday"]
    assert len(reports.load_reports(path)) == 2

    db.save_users([an], {}, [], path)
    assert reports.load_reports(path).empty
