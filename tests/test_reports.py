from datetime import date, datetime

import pandas as pd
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
    reports.save_topics([], {}, ["Meetings", "Support"], p)
    return p


def uid(path, name):
    users = db.load_users(path).set_index("name")
    return int(users.loc[name, "id"])


def topic(path, name):
    topics = reports.load_topics(path).set_index("name")
    return int(topics.loc[name, "id"])


def job(path, user_id, title, **more):
    reports.save_jobs(user_id, [], {}, [{"title": title, **more}], path)
    jobs = reports.load_jobs(path, user_id).set_index("title")
    return int(jobs.loc[title.strip(), "id"])


# ---------------------------------------------------------------- jobs


def test_a_person_keeps_their_own_jobs(path):
    an, chi = uid(path, "An"), uid(path, "Chi")
    assert reports.load_jobs(path, an).empty  # no job is fine
    clerk = job(
        path, an, " Clerk ", salary=1200, started=date(2026, 1, 5), stack=" Excel, SQL ", platform="Upwork"
    )
    driver = job(path, an, "Driver")
    jobs = reports.load_jobs(path, an).set_index("id")
    assert jobs.loc[clerk, ["title", "salary"]].tolist() == ["Clerk", 1200.0]
    assert jobs.loc[clerk, "started"].date() == date(2026, 1, 5)
    assert jobs.loc[clerk, ["stack", "platform"]].tolist() == ["Excel, SQL", "Upwork"]
    assert jobs.loc[driver, ["stack", "platform"]].tolist() == ["", ""]
    assert pd.isna(jobs.loc[driver, "salary"]) and pd.isna(jobs.loc[driver, "started"])

    reports.save_jobs(an, [driver], {clerk: {"title": "Senior clerk", "salary": 1500}}, [], path)
    assert reports.load_jobs(path, an)["title"].tolist() == ["Senior clerk"]

    with pytest.raises(ValueError, match="your own jobs"):
        reports.save_jobs(chi, [clerk], {}, [], path)
    with pytest.raises(ValueError, match="needs a title"):
        reports.save_jobs(an, [], {}, [{"title": " "}], path)
    with pytest.raises(ValueError, match="negative"):
        reports.save_jobs(an, [], {}, [{"title": "Cook", "salary": -1}], path)
    assert reports.load_jobs(path, an)["title"].tolist() == ["Senior clerk"]


def test_the_admin_list_has_everyones_jobs(path):
    job(path, uid(path, "Chi"), "Cook")
    job(path, uid(path, "An"), "Clerk")
    everyone = reports.load_jobs(path)
    assert everyone[["name", "team", "title"]].values.tolist() == [
        ["An", "Main", "Clerk"],
        ["Chi", None, "Cook"],
    ]


# ---------------------------------------------------------------- topics


def test_the_admin_keeps_the_topic_list(path):
    assert reports.load_topics(path)["name"].tolist() == ["Meetings", "Support"]
    reports.save_topics([topic(path, "Support")], {topic(path, "Meetings"): "Calls"}, ["Travel"], path)
    assert reports.load_topics(path)["name"].tolist() == ["Calls", "Travel"]
    with pytest.raises(ValueError, match="same name"):
        reports.save_topics([], {}, ["travel"], path)
    with pytest.raises(ValueError, match="needs a name"):
        reports.save_topics([], {}, ["  "], path)
    assert reports.load_topics(path)["name"].tolist() == ["Calls", "Travel"]


# ---------------------------------------------------------------- reports


def test_a_report_with_all_its_parts_can_be_changed_during_the_day(path):
    an = uid(path, "An")
    clerk, meetings = job(path, an, "Clerk"), topic(path, "Meetings")
    assert reports.get_report(an, DAY, path) is None
    reports.save_report(
        an, path, jobs={clerk: " did the books "}, hours={clerk: 2}, day=DAY,
        now=datetime(2026, 12, 21, 9, 0),
    )
    reports.save_report(
        an,
        path,
        jobs={clerk: "did the books"},
        hours={clerk: 6.5},
        topics={meetings: "weekly call", topic(path, "Support"): "  "},  # an empty line: left out
        topic_hours={meetings: 1},
        admin_note="need a new chair",
        day=DAY,
        now=datetime(2026, 12, 21, 17, 30),
    )
    assert reports.get_report(an, DAY, path) == {
        "text": "",
        "admin_note": "need a new chair",
        "updated": datetime(2026, 12, 21, 17, 30),
        "approved": None,
        "jobs": {clerk: "did the books"},
        "hours": {clerk: 6.5},
        "topics": {meetings: "weekly call"},
        "topic_hours": {meetings: 1.0},
    }
    assert len(reports.load_reports(path)) == 1
    items = reports.load_items(reports.load_reports(path)["id"], path)
    assert items[["kind", "title", "text"]].values.tolist() == [
        ["job", "Clerk", "did the books"],
        ["topic", "Meetings", "weekly call"],
    ]
    assert items["hours"].tolist() == [6.5, 1.0]


def test_a_line_needs_both_its_hours_and_its_summary(path):
    an = uid(path, "An")
    clerk, driver, cook = job(path, an, "Clerk"), job(path, an, "Driver"), job(path, an, "Cook")
    meetings, support = topic(path, "Meetings"), topic(path, "Support")
    # A job with neither was not worked on that day and is left out.
    reports.save_report(
        an, path, jobs={clerk: "books", driver: " "}, hours={clerk: 3, cook: None}, day=DAY
    )
    saved = reports.get_report(an, DAY, path)
    assert saved["hours"] == {clerk: 3.0} and saved["jobs"] == {clerk: "books"}

    for refused, match in (
        (dict(jobs={driver: "deliveries"}), "Driver: enter the hours"),
        (dict(jobs={driver: "deliveries"}, hours={driver: 0}), "Driver: enter the hours"),
        (dict(hours={driver: 2}), "Driver: write a work summary"),
        (dict(topics={meetings: "call"}), "Meetings: enter the hours"),
        (dict(topic_hours={meetings: 1}), "Meetings: write a work summary"),
        (dict(jobs={clerk: "x"}, hours={clerk: 25}), "between 0 and 24"),
        (dict(jobs={clerk: "x"}, hours={clerk: -1}), "between 0 and 24"),
        (dict(jobs={clerk: "x"}, hours={clerk: "lots"}), "must be a number"),
        (dict(jobs={clerk: "x", driver: "y"}, hours={clerk: 13, driver: 12}), "all jobs together"),
        (
            dict(topics={meetings: "x", support: "y"}, topic_hours={meetings: 13, support: 12}),
            "Work done together",
        ),
    ):
        with pytest.raises(ValueError, match=match):
            reports.save_report(an, path, day=DAY, **refused)
    assert reports.get_report(an, DAY, path)["hours"] == {clerk: 3.0}  # refused: unchanged

    # The same day told by job and by topic: each part has its own 24 hours.
    reports.save_report(
        an,
        path,
        jobs={clerk: "books"},
        hours={clerk: 20},
        topics={meetings: "call", support: "tickets"},
        topic_hours={meetings: 2, support: 18},
        day=DAY,
    )
    assert reports.get_report(an, DAY, path)["topic_hours"] == {meetings: 2.0, support: 18.0}


def test_reports_that_say_nothing_or_use_what_is_not_theirs_are_refused(path):
    an, chi = uid(path, "An"), uid(path, "Chi")
    chis_job = job(path, chi, "Cook")
    with pytest.raises(ValueError, match="Write something"):
        reports.save_report(an, path, topics={topic(path, "Meetings"): "   "}, day=DAY)
    with pytest.raises(ValueError, match="at most"):
        reports.save_report(an, path, admin_note="x" * (reports.MAX_LENGTH + 1), day=DAY)
    with pytest.raises(ValueError, match="job list"):
        reports.save_report(an, path, jobs={chis_job: "cooked"}, hours={chis_job: 1}, day=DAY)
    with pytest.raises(ValueError, match="topics is no longer"):
        reports.save_report(an, path, topics={999: "made up"}, topic_hours={999: 1}, day=DAY)
    with pytest.raises(ValueError, match="no longer exists"):
        reports.save_report(9999, path, admin_note="hello", day=DAY)
    assert reports.load_reports(path).empty


def test_a_report_keeps_the_names_it_was_written_under(path):
    an = uid(path, "An")
    clerk, meetings = job(path, an, "Clerk"), topic(path, "Meetings")
    reports.save_report(
        an, path, jobs={clerk: "books"}, hours={clerk: 1}, topics={meetings: "call"},
        topic_hours={meetings: 1}, day=DAY,
    )
    reports.save_jobs(an, [clerk], {}, [], path)
    reports.save_topics([meetings], {}, [], path)
    items = reports.load_items(reports.load_reports(path)["id"], path)
    assert items["title"].tolist() == ["Clerk", "Meetings"]


def test_an_approved_report_is_locked_until_the_approval_is_taken_back(path):
    an = uid(path, "An")
    reports.save_report(an, path, admin_note="first", day=DAY)
    report_id = int(reports.load_reports(path)["id"].iloc[0])
    assert pd.isna(reports.load_reports(path)["approved"].iloc[0])

    reports.set_approved(report_id, True, path, now=datetime(2026, 12, 21, 18, 0))
    assert reports.get_report(an, DAY, path)["approved"] == datetime(2026, 12, 21, 18, 0)
    with pytest.raises(ValueError, match="approved this report"):
        reports.save_report(an, path, admin_note="second thoughts", day=DAY)
    assert reports.get_report(an, DAY, path)["admin_note"] == "first"

    reports.set_approved(report_id, False, path)
    reports.save_report(an, path, admin_note="second thoughts", day=DAY)
    saved = reports.get_report(an, DAY, path)
    assert saved["approved"] is None and saved["admin_note"] == "second thoughts"

    with pytest.raises(ValueError, match="no longer exists"):
        reports.set_approved(9999, True, path)


def test_loading_by_day_and_person(path):
    an, chi = uid(path, "An"), uid(path, "Chi")
    reports.save_report(an, path, admin_note="monday", day=date(2026, 12, 20))
    reports.save_report(an, path, admin_note="tuesday", day=DAY)
    reports.save_report(chi, path, admin_note="chi tuesday", day=DAY)
    day = reports.load_reports(path, day=DAY)
    assert day["name"].tolist() == ["An", "Chi"] and day["team"].tolist() == ["Main", None]
    mine = reports.load_reports(path, user_id=an)
    assert mine["admin_note"].tolist() == ["tuesday", "monday"]  # newest first
    assert reports.load_reports(path, user_id=an, limit=1)["admin_note"].tolist() == ["tuesday"]


def test_who_is_missing_and_what_a_manager_sees(path):
    reports.save_report(uid(path, "An"), path, admin_note="done", day=DAY)
    reports.save_report(uid(path, "Chi"), path, admin_note="done too", day=DAY)
    users, day = db.load_users(path), reports.load_reports(path, day=DAY)

    handed_in, missing = reports.day_overview(users, day)  # the admin: everyone
    assert handed_in["name"].tolist() == ["An", "Chi"]
    assert missing == ["Binh"]  # not Boss (admin) and not Dung (cannot log in)

    team = users[users["team"] == "Main"]["name"].tolist()
    handed_in, missing = reports.day_overview(users, day, team)  # Binh, manager of Main
    assert handed_in["name"].tolist() == ["An"] and missing == ["Binh"]


def test_reports_and_jobs_follow_a_merged_user_and_go_with_a_removed_one(path):
    an, chi = uid(path, "An"), uid(path, "Chi")
    cook = job(path, chi, "Cook")
    reports.save_report(chi, path, jobs={cook: "soup"}, hours={cook: 4}, day=date(2026, 12, 20))
    reports.save_report(chi, path, jobs={cook: "stew"}, hours={cook: 4}, day=DAY)
    reports.save_report(an, path, admin_note="an tuesday", day=DAY)
    db.save_users([], {chi: {"name": "An"}}, [], path)  # Chi was really An
    merged = reports.load_reports(path, user_id=an)
    assert merged["date"].tolist() == [DAY, date(2026, 12, 20)]
    assert merged["admin_note"].tolist() == ["an tuesday", ""]  # An's own Tuesday is kept
    assert reports.load_items(merged["id"], path)["text"].tolist() == ["soup"]
    assert reports.load_jobs(path, an)["title"].tolist() == ["Cook"]

    db.save_users([an], {}, [], path)
    assert reports.load_reports(path).empty and reports.load_jobs(path).empty
    with db.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM report_items").fetchone()[0] == 0


def test_a_report_from_before_the_parts_existed_still_shows_and_can_be_added_to(path):
    an = uid(path, "An")
    with db.connect(path) as conn:
        conn.execute(
            "INSERT INTO reports (user_id, date, text, updated) VALUES (?, ?, 'old style', ?)",
            (an, DAY.isoformat(), "2026-12-21T08:00:00"),
        )
    assert reports.get_report(an, DAY, path)["text"] == "old style"
    reports.save_report(an, path, day=DAY)  # nothing new, but it already says something
    reports.save_report(an, path, admin_note="and this", day=DAY)
    saved = reports.get_report(an, DAY, path)
    assert saved["text"] == "old style" and saved["admin_note"] == "and this"
