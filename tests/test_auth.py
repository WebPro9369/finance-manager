from datetime import date

import pytest

import db

PASSWORD = "correct horse"  # test value only


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "test.db"
    db.add_team("Main", p)
    db.add_user("An", p, team="Main")
    db.add_user("Binh", p)
    return p


def ids(path):
    return db.load_users(path).set_index("name")["id"].to_dict()


def test_first_admin_can_only_be_created_once(path):
    assert not db.has_admin(path)
    with pytest.raises(ValueError, match="at least 8"):
        db.create_first_admin("Boss", "short", path)
    account = db.create_first_admin("Boss", PASSWORD, path)
    assert account["role"] == "admin" and account["name"] == "Boss" and db.has_admin(path)
    with pytest.raises(ValueError, match="already exists"):
        db.create_first_admin("Other", PASSWORD, path)


def test_first_admin_can_be_an_existing_user(path):
    account = db.create_first_admin("an", PASSWORD, path)
    assert account == {
        "id": ids(path)["An"], "name": "An", "role": "admin", "team": "Main", "team_since": None
    }


def test_account_carries_the_cycle_its_team_was_organized_in(path):
    team = db.load_teams(path).set_index("name")
    assert team.at["Main", "organized"] is None
    db.set_team_organized(int(team.at["Main", "id"]), "03/2026", path)
    assert db.load_teams(path).set_index("name").at["Main", "organized"] == "03/2026"
    db.add_team("Ops", path)  # a team without one, next to a team with one
    assert db.load_teams(path).set_index("name").at["Ops", "organized"] is None
    account = db.create_first_admin("an", PASSWORD, path)
    assert db.get_account(account["id"], path)["team_since"] == "03/2026"
    with pytest.raises(ValueError, match="MM/YYYY"):
        db.set_team_organized(int(team.at["Main", "id"]), "March", path)
    db.set_team_organized(int(team.at["Main", "id"]), None, path)
    assert db.get_account(account["id"], path)["team_since"] is None
    with pytest.raises(ValueError, match="no longer exists"):
        db.set_team_organized(9999, "03/2026", path)


def test_login_needs_the_right_password(path):
    db.create_first_admin("Boss", PASSWORD, path)
    assert db.verify_login(" boss ", PASSWORD, path)["name"] == "Boss"  # name ignores case
    assert db.verify_login("Boss", "wrong password", path) is None
    assert db.verify_login("Nobody", PASSWORD, path) is None
    assert db.verify_login("An", "", path) is None  # no password set: cannot log in
    assert db.verify_login("An", None, path) is None


def test_password_is_stored_hashed_and_salted(path):
    u = ids(path)
    db.set_password(u["An"], PASSWORD, path)
    db.set_password(u["Binh"], PASSWORD, path)
    with db.connect(path) as conn:
        stored = [row[0] for row in conn.execute("SELECT password FROM users WHERE password IS NOT NULL")]
    assert len(set(stored)) == 2 and all(PASSWORD not in s and s.startswith("scrypt$") for s in stored)
    assert db.load_users(path).set_index("name")["login"].to_dict() == {"An": True, "Binh": True}


def test_sessions_keep_a_browser_logged_in_until_ended(path):
    admin = db.create_first_admin("Boss", PASSWORD, path)
    token = db.create_session(admin["id"], path)
    assert db.session_account(token, path) == admin
    assert db.session_account("made up", path) is None and db.session_account(None, path) is None
    with db.connect(path) as conn:
        assert token not in [row[0] for row in conn.execute("SELECT token FROM sessions")]
    db.end_session(token, path)
    assert db.session_account(token, path) is None


def test_expired_session_is_refused(path):
    admin = db.create_first_admin("Boss", PASSWORD, path)
    token = db.create_session(admin["id"], path)
    with db.connect(path) as conn:
        conn.execute("UPDATE sessions SET expires = '2000-01-01T00:00:00'")
    assert db.session_account(token, path) is None


def test_changing_or_removing_a_password_logs_the_user_out(path):
    db.create_first_admin("Boss", PASSWORD, path)
    u = ids(path)
    db.set_password(u["An"], PASSWORD, path)
    token = db.create_session(u["An"], path)
    db.set_password(u["An"], "another password", path)
    assert db.session_account(token, path) is None
    assert db.verify_login("An", PASSWORD, path) is None
    assert db.verify_login("An", "another password", path)["team"] == "Main"
    token = db.create_session(u["An"], path)
    db.remove_password(u["An"], path)
    assert db.session_account(token, path) is None and db.verify_login("An", "another password", path) is None


def test_roles_are_saved_and_checked(path):
    u = ids(path)
    db.save_users([], {u["An"]: {"name": "An", "team": "Main", "role": "Manager"}}, [{"name": "Chi"}], path)
    assert db.load_users(path).set_index("name")["role"].to_dict() == {"An": "manager", "Binh": "user", "Chi": "user"}
    db.save_users([], {u["An"]: {"name": "An", "team": "Main"}}, [], path)  # role left out: kept
    assert db.load_users(path).set_index("name")["role"]["An"] == "manager"
    with pytest.raises(ValueError, match="Role must be"):
        db.save_users([], {u["An"]: {"name": "An", "role": "owner"}}, [], path)


def test_the_last_admin_cannot_be_lost(path):
    admin = db.create_first_admin("Boss", PASSWORD, path)
    with pytest.raises(ValueError, match="at least one admin"):
        db.save_users([], {admin["id"]: {"name": "Boss", "role": "user"}}, [], path)
    with pytest.raises(ValueError, match="at least one admin"):
        db.save_users([admin["id"]], {}, [], path)
    with pytest.raises(ValueError, match="at least one admin"):
        db.remove_password(admin["id"], path)
    assert db.verify_login("Boss", PASSWORD, path)["role"] == "admin"
    # With a second admin who can log in, the first may step down.
    u = ids(path)
    db.save_users([], {u["An"]: {"name": "An", "team": "Main", "role": "admin"}}, [], path)
    db.set_password(u["An"], PASSWORD, path)
    db.save_users([], {admin["id"]: {"name": "Boss", "role": "user"}}, [], path)
    assert db.get_account(admin["id"], path)["role"] == "user"


def test_old_users_table_gains_role_and_password(tmp_path):
    import sqlite3

    p = tmp_path / "old.db"
    conn = sqlite3.connect(p)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE COLLATE NOCASE)")
    conn.execute("INSERT INTO users (name) VALUES ('An')")
    conn.commit()
    conn.close()
    users = db.load_users(p)
    assert users[["name", "role", "login"]].values.tolist() == [["An", "user", False]]


def test_account_is_tied_to_the_first_device_it_logs_in_from(path):
    u = ids(path)
    assert db.load_users(path)["device"].tolist() == [False, False]
    assert not db.device_matches(u["An"], "phone", path)  # nothing registered yet
    assert db.claim_device(u["An"], "phone", path)  # first login registers it
    assert db.claim_device(u["An"], "phone", path) and db.device_matches(u["An"], "phone", path)
    assert not db.claim_device(u["An"], "laptop", path)  # any other device is refused
    assert not db.device_matches(u["An"], "laptop", path)
    assert not db.claim_device(u["An"], None, path) and not db.claim_device(u["An"], "", path)
    assert db.claim_device(u["Binh"], "laptop", path)  # devices are per user
    assert db.load_users(path).set_index("name")["device"].to_dict() == {"An": True, "Binh": True}
    with db.connect(path) as conn:
        assert "phone" not in [row[0] for row in conn.execute("SELECT device FROM users")]


def test_resetting_a_device_logs_out_and_frees_the_account(path):
    u = ids(path)
    db.set_password(u["An"], PASSWORD, path)
    db.claim_device(u["An"], "phone", path)
    token = db.create_session(u["An"], path)
    db.reset_device(u["An"], path)
    assert db.session_account(token, path) is None
    assert not db.device_matches(u["An"], "phone", path)
    assert db.claim_device(u["An"], "laptop", path) and not db.claim_device(u["An"], "phone", path)


def test_wrong_passwords_lock_a_name_only_from_the_address_they_came_from(path):
    for i in range(db.MAX_ATTEMPTS):
        assert db.login_wait("An", "9.9.9.9", path, now=1000 + i) == 0
        db.record_login_failure(" AN ", "9.9.9.9", path, now=1000 + i)
    assert db.login_wait("an", "9.9.9.9", path, now=1010) == db.LOCK_SECONDS - 6
    # the person themselves, at their own computer, is not locked out by that
    assert db.login_wait("An", "192.168.1.20", path, now=1010) == 0
    assert db.login_wait("An", None, path, now=1010) == 0
    # the counts are in the database, so restarting the app does not clear them
    db.forget_prepared(path)
    assert db.login_wait("An", "9.9.9.9", path, now=1010) > 0
    assert db.login_wait("An", "9.9.9.9", path, now=1004 + db.LOCK_SECONDS) == 0


def test_a_right_password_clears_the_count_and_old_failures_run_out(path):
    for i in range(db.MAX_ATTEMPTS - 1):
        db.record_login_failure("An", "9.9.9.9", path, now=1000 + i)
    db.clear_login_failures("An", "9.9.9.9", path)
    db.record_login_failure("An", "9.9.9.9", path, now=1010)
    assert db.login_wait("An", "9.9.9.9", path, now=1011) == 0
    # four more long after are a new count, not the fifth of the old one
    for i in range(db.MAX_ATTEMPTS - 1):
        db.record_login_failure("An", "9.9.9.9", path, now=5000 + i)
    assert db.login_wait("An", "9.9.9.9", path, now=5010) == 0


def test_one_address_cannot_go_on_guessing_under_name_after_name(path):
    for i in range(db.MAX_ADDRESS_ATTEMPTS):
        db.record_login_failure(f"name{i}", "9.9.9.9", path, now=1000 + i)
    assert db.login_wait("An", "9.9.9.9", path, now=1030) > 0
    assert db.login_wait("An", "8.8.8.8", path, now=1030) == 0
