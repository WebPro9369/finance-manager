from datetime import date

import pandas as pd

import access

USERS = pd.DataFrame(
    {"name": ["An", "Binh", "Chi", "Dung"], "team": ["Main", "Main", "Ops", None]}
)
ENTRIES = pd.DataFrame(
    {"name": ["An", "Binh", "Chi", "Dung", ""], "income": [1, 2, 3, 4, 5]}
)


def account(name, role, team=None):
    return {"id": 1, "name": name, "role": role, "team": team}


def seen(acct):
    return access.visible_entries(acct, ENTRIES, USERS)["name"].tolist()


def test_admin_sees_everything_including_entries_without_a_name():
    assert access.visible_names(account("Boss", "admin"), USERS) is None
    assert seen(account("Boss", "admin")) == ["An", "Binh", "Chi", "Dung", ""]


def test_manager_sees_only_their_own_team():
    manager = account("An", "manager", "Main")
    assert access.manages_team(manager)
    assert access.visible_names(manager, USERS) == ["An", "Binh"]
    assert seen(manager) == ["An", "Binh"]
    assert seen(account("Chi", "manager", "Ops")) == ["Chi"]


def test_manager_sees_no_cycle_from_before_the_team_was_organized():
    entries = pd.DataFrame(
        {
            "name": ["An", "Binh", "An", "Chi"],
            "cycle": ["12/2025", "02/2026", "01/2027", "01/2026"],
        }
    )
    manager = {**account("An", "manager", "Main"), "team_since": "02/2026"}
    seen_cycles = access.visible_entries(manager, entries, USERS)["cycle"].tolist()
    assert seen_cycles == ["02/2026", "01/2027"]  # that cycle itself is included
    # no cycle set: everything of the team; and the cycle never limits the admin
    assert len(access.visible_entries(account("An", "manager", "Main"), entries, USERS)) == 3
    admin = {**account("Boss", "admin", "Main"), "team_since": "02/2026"}
    assert len(access.visible_entries(admin, entries, USERS)) == 4


def test_manager_without_a_team_sees_only_themselves():
    manager = account("Dung", "manager")
    assert not access.manages_team(manager)
    assert seen(manager) == ["Dung"]


def test_user_sees_only_their_own_records_even_in_a_team():
    assert seen(account("Binh", "user", "Main")) == ["Binh"]
    assert seen(account("Dung", "user")) == ["Dung"]
    assert seen(account("Ghost", "user")) == []  # no records, and never the nameless ones


def row(name, **kw):
    return {"name": name, "income": 1, **kw}


def test_admin_may_change_anything():
    access.check_ledger_changes(account("Boss", "admin"), USERS, set(), [row("")], {9: row("Chi")}, [7])


def test_manager_may_change_only_their_team():
    import pytest

    manager = account("An", "manager", "Main")
    assert access.can_edit_ledger(manager)
    access.check_ledger_changes(
        manager, USERS, {1, 2}, [row("binh", cycle="11/2026")], {1: row("An", cycle="11/2026")}, [2],
        cycles={1: "11/2026", 2: "11/2026"}, active="11/2026",
    )
    for added, updated, deleted in [
        ([row("Chi")], {}, []),  # a record for another team's member
        ([row("")], {}, []),  # a record without a name
        ([row(None)], {}, []),
        ([], {1: row("Chi")}, []),  # moving a record out of the team
        ([], {3: row("An")}, []),  # taking over a record they cannot see
        ([], {}, [3]),  # deleting a record they cannot see
    ]:
        with pytest.raises(ValueError):
            access.check_ledger_changes(manager, USERS, {1, 2}, added, updated, deleted)


def test_users_and_teamless_managers_cannot_change_the_ledger():
    import pytest

    for acct in (account("Binh", "user", "Main"), account("Dung", "manager")):
        assert not access.can_edit_ledger(acct)
        with pytest.raises(ValueError, match="cannot change"):
            access.check_ledger_changes(acct, USERS, {1}, [row(acct["name"])], {}, [])


def test_new_records_go_in_the_current_or_next_cycle():
    import pytest

    allowed = ["11/2026", "12/2026"]
    access.check_new_entry_cycles([row("An", cycle="11/2026"), row("An", cycle="12/2026")], allowed)
    for cycle in ("10/2026", "01/2027", "", None):
        with pytest.raises(ValueError, match="11/2026 or 12/2026"):
            access.check_new_entry_cycles([row("An", cycle=cycle)], allowed)


def test_manager_works_only_in_the_active_cycle():
    import pytest

    manager = account("An", "manager", "Main")
    saved = {1: "10/2026", 2: "11/2026"}
    ok = dict(cycles=saved, active="11/2026")
    access.check_ledger_changes(manager, USERS, {1, 2}, [row("An", cycle="11/2026")], {2: row("Binh", cycle="11/2026")}, [2], **ok)
    for cycle in ("10/2026", "12/2026", "", None):  # a new record outside the active cycle
        with pytest.raises(ValueError, match="active cycle, 11/2026"):
            access.check_ledger_changes(manager, USERS, {1, 2}, [row("An", cycle=cycle)], {}, [], **ok)
    for updated, deleted in [
        ({1: row("An", cycle="10/2026")}, []),  # changing a record of a closed cycle
        ({1: row("An", cycle="11/2026")}, []),  # pulling one into the active cycle
        ({}, [1]),  # deleting one
    ]:
        with pytest.raises(ValueError, match="10/2026 is closed"):
            access.check_ledger_changes(manager, USERS, {1, 2}, [], updated, deleted, **ok)
    with pytest.raises(ValueError, match="Only the admin can change the cycle"):  # pushing one out
        access.check_ledger_changes(manager, USERS, {1, 2}, [], {2: row("An", cycle="12/2026")}, [], **ok)
    # the admin is not held by any of it
    access.check_ledger_changes(account("Boss", "admin"), USERS, set(), [row("An", cycle="10/2026")], {1: row("An", cycle="12/2026")}, [1], **ok)


def test_hidden_people_are_left_out_with_their_records():
    users = USERS.assign(shown=[True, False, True, True])
    entries = pd.DataFrame({"name": ["An", "Binh", "", "Chi"], "income": [1, 2, 3, 4]})
    assert access.only_shown(users)["name"].tolist() == ["An", "Chi", "Dung"]
    shown, kept = access.only_shown(users, entries)
    assert shown["name"].tolist() == ["An", "Chi", "Dung"]
    assert kept["name"].tolist() == ["An", "", "Chi"]  # records without a name stay
    # nobody hidden, or an older table without the column: nothing changes
    assert access.only_shown(USERS) is USERS
    assert len(access.only_shown(users.assign(shown=True), entries)[1]) == 4
