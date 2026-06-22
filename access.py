"""Who may see what. Pure rules, no UI or storage.

admin    everything, and the only role that can change users, teams, contents and settings
manager  the members of their own team, and that team's records, which they can also edit
user     nothing of the finances: only their own daily report

A manager who is in no team has no team to see, so they are treated as a user.
"""

from __future__ import annotations

import pandas as pd

ROLE_LABELS = {"admin": "Admin", "manager": "Team manager", "user": "User"}


def is_admin(account: dict) -> bool:
    return account["role"] == "admin"


def manages_team(account: dict) -> bool:
    return account["role"] == "manager" and bool(account.get("team"))


def visible_names(account: dict, users: pd.DataFrame) -> list[str] | None:
    """The people whose records this account may see; None means everyone and everything.

    `users` is db.load_users(). Entries without a name belong to nobody, so only an
    admin sees them.
    """
    if is_admin(account):
        return None
    if manages_team(account):
        return users[users["team"] == account["team"]]["name"].tolist()
    return [account["name"]]


def visible_entries(account: dict, entries: pd.DataFrame, users: pd.DataFrame) -> pd.DataFrame:
    names = visible_names(account, users)
    return entries if names is None else entries[entries["name"].isin(names)]


def can_edit_ledger(account: dict) -> bool:
    return is_admin(account) or manages_team(account)


def check_ledger_changes(
    account: dict,
    users: pd.DataFrame,
    visible_ids: set[int],
    added: list[dict],
    updated: dict[int, dict],
    deleted: list[int],
    cycles: dict[int, str] | None = None,
    active: str | None = None,
) -> None:
    """Refuse ledger changes this account may not make. Raises ValueError.

    A manager may only touch records they can see, and every record they add or change
    must be for a member of their team - so a record cannot be moved out of the team,
    and none can be left without a name.

    Only the admin decides cycles. A manager works in `active`, the cycle the admin has
    set, and nowhere else: their new records go in it, and they can change or delete
    only records that are in it, without moving them to another cycle. `cycles` is the
    saved cycle of each existing record by id.
    """
    if is_admin(account):
        return
    if not manages_team(account):
        raise ValueError("You cannot change the ledger.")
    members = visible_names(account, users)
    allowed = {name.casefold() for name in members}
    for row in [*added, *updated.values()]:
        name = row.get("name")
        name = "" if name is None or (not isinstance(name, str) and pd.isna(name)) else str(name).strip()
        if name.casefold() not in allowed:
            raise ValueError(
                f"You can only keep records for members of team {account['team']}: "
                + ", ".join(members)
            )
    if any(int(entry_id) not in visible_ids for entry_id in [*updated, *deleted]):
        raise ValueError("You can only change records of your own team.")
    if any(str(row.get("cycle") or "").strip() != (active or "") for row in added):
        raise ValueError(f"New records go in the active cycle, {active}. Only the admin can change that.")
    closed = {(cycles or {}).get(int(entry_id), "") for entry_id in [*updated, *deleted]}
    if closed - {active}:
        raise ValueError(
            f"Only records of the active cycle, {active}, can be changed or deleted. "
            f"Cycle {', '.join(sorted(closed - {active}))} is closed."
        )
    if any(
        str(row.get("cycle") or "").strip() != (cycles or {}).get(int(entry_id), "")
        for entry_id, row in updated.items()
    ):
        raise ValueError("Only the admin can change the cycle of a record.")


def check_new_entry_cycles(added: list[dict], allowed: list[str]) -> None:
    """New records go in the current cycle or the next one, whoever adds them."""
    for row in added:
        cycle = str(row.get("cycle") or "").strip()
        if cycle not in allowed:
            raise ValueError(
                f"A new record can only be in cycle {' or '.join(allowed)}, not {cycle!r}."
            )
