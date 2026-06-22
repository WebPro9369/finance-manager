"""Logging in and out. The pages read the logged-in account with auth.account()."""

from __future__ import annotations

import secrets
import time

import streamlit as st

import db
import network
from i18n import later, tr

# The name on the login screen and the browser tab. Normal users see nothing of the
# finances, so it does not mention them. Change it here to rename the app.
APP_NAME = later("Team Hub")  # shown with tr(), so the admin can reword it

# Browsers share cookies between ports of one host, so the port is part of the name:
# two copies of the app on one machine then keep separate logins.
COOKIE = f"fm_session_{st.get_option('server.port')}"
# A random id that marks this browser as one device. An account is tied to the first
# device it logs in from; see db.claim_device.
DEVICE_COOKIE = f"fm_device_{st.get_option('server.port')}"
DEVICE_COOKIE_DAYS = 3650

# Keeps the browser's login cookie in step with the session: set while logged in,
# removed otherwise. The cookie holds a random token; the database keeps only its hash.
COOKIE_JS = """
export default function (component) {
  const { name, token, maxAge, deviceName, device, deviceMaxAge } = component.data;
  const rest = "; path=/; SameSite=Lax; max-age=";
  document.cookie = name + "=" + (token || "") + rest + (token ? maxAge : 0);
  document.cookie = deviceName + "=" + device + rest + deviceMaxAge;
}
"""
_cookie = st.components.v2.component("auth_cookie", js=COOKIE_JS)

# Wrong passwords per name, to slow down guessing: name -> (count, locked until).
MAX_ATTEMPTS = 5
LOCK_SECONDS = 300
_failures: dict[str, tuple[int, float]] = {}


def account() -> dict:
    """The logged-in account: id, name, role, team. Only valid after app.py let the page run."""
    return st.session_state["account"]


def device_id() -> str:
    """This browser's device id: from its cookie, or a new one that sync_cookie() stores."""
    state = st.session_state
    if "auth_device" not in state:
        state["auth_device"] = st.context.cookies.get(DEVICE_COOKIE) or secrets.token_urlsafe(24)
    return state["auth_device"]


def _on_server_computer() -> bool:
    return st.context.ip_address is None


def _admin_at_home(found: dict) -> bool:
    """An admin on the computer that runs the app is let in from any browser there.

    Otherwise an admin whose device is lost or reset could never get back in to fix it.
    """
    return found["role"] == "admin" and _on_server_computer()


def _right_computer(found: dict) -> bool:
    """Whether the account's own network address, if it has one, is this computer's."""
    return _admin_at_home(found) or db.address_matches(found["id"], st.context.ip_address)


def current_account() -> dict | None:
    """Who this browser session is, from the session or else its login cookie."""
    state = st.session_state
    found = None
    if state.get("auth_user_id") is not None:
        found = db.get_account(state["auth_user_id"])
    if found is None and not state.get("auth_logged_out"):
        token = state.get("auth_token") or st.context.cookies.get(COOKIE)
        found = db.session_account(token)
        if found:
            state["auth_token"] = token
    # Checked on every run, so an admin's device reset or change of someone's address takes
    # effect at once, and a login cookie copied to another device is worth nothing there.
    if found and not (
        _right_computer(found)
        and (_admin_at_home(found) or db.device_matches(found["id"], device_id()))
    ):
        db.end_session(state.get("auth_token"))
        found = None
    if found is None:
        state.pop("auth_user_id", None)
        state.pop("auth_token", None)
        state.pop("account", None)
        return None
    state["auth_user_id"] = found["id"]
    state["account"] = found
    return found


def sync_cookie() -> None:
    """Call once per run, on every screen."""
    # The helper draws nothing; keep it from taking a row of the page.
    st.html("<style>.st-key-auth_cookie { display: none; }</style>")
    _cookie(
        data={
            "name": COOKIE,
            "token": st.session_state.get("auth_token", ""),
            "maxAge": db.SESSION_DAYS * 24 * 3600,
            "deviceName": DEVICE_COOKIE,
            "device": device_id(),
            "deviceMaxAge": DEVICE_COOKIE_DAYS * 24 * 3600,
        },
        key="auth_cookie",
    )


def _log_in(found: dict) -> None:
    state = st.session_state
    state["auth_user_id"] = found["id"]
    state["auth_token"] = db.create_session(found["id"])
    state.pop("auth_logged_out", None)
    st.rerun()


def log_out() -> None:
    state = st.session_state
    db.end_session(state.get("auth_token"))
    device = device_id()
    for key in list(state.keys()):
        del state[key]  # nothing of this login may leak into the next one
    state["auth_logged_out"] = True
    state["auth_device"] = device  # the browser is still the same device


def _locked_for(name: str) -> int:
    count, until = _failures.get(name, (0, 0.0))
    return max(0, int(until - time.time())) if count >= MAX_ATTEMPTS else 0


def _record_failure(name: str) -> None:
    count, until = _failures.get(name, (0, 0.0))
    if count >= MAX_ATTEMPTS and until <= time.time():
        count = 0  # the lock has run out: start counting again
    count += 1
    _failures[name] = (count, time.time() + LOCK_SECONDS if count >= MAX_ATTEMPTS else 0.0)


def login_screen() -> None:
    _, middle, _ = st.columns([1, 1.2, 1])
    with middle:
        st.title(tr(APP_NAME))
        with st.form("login"):
            name = st.text_input(tr("Name"))
            password = st.text_input(tr("Password"), type="password")
            submitted = st.form_submit_button(tr("Log in"), type="primary")
        if not submitted:
            return
        key = name.strip().casefold()
        if wait := _locked_for(key):
            st.error(tr("Too many wrong attempts. Try again in {0} minute(s).", wait // 60 + 1))
            return
        found = db.verify_login(name, password)
        if found is None:
            _record_failure(key)
            st.error(tr("Wrong name or password."))
            return
        _failures.pop(key, None)
        if not _right_computer(found):
            here = network.tidy(st.context.ip_address) or tr("the computer that runs the app")
            st.error(
                tr(
                    "This account can only be used from the network address the admin gave it, "
                    "and this computer is {0}. Ask an admin if that should change.",
                    here,
                )
            )
            return
        if not (_admin_at_home(found) or db.claim_device(found["id"], device_id())):
            st.error(
                tr(
                    "This account is registered to another device, so you cannot log in from "
                    "this one. Ask an admin to reset your device if you have changed it.",
                )
            )
            return
        _log_in(found)


def setup_screen() -> None:
    """First run: nobody can log in yet, so the admin account is created here."""
    _, middle, _ = st.columns([1, 1.4, 1])
    with middle:
        st.title(tr(APP_NAME))
        st.subheader(tr("Create the admin account"))
        # Until an admin exists anyone reaching this page could claim the app, so the
        # first account can only be made on the computer that runs it.
        if st.context.ip_address is not None:
            st.warning(
                tr(
                    "The app has no admin account yet. It has to be created on the computer that "
                    "runs the app: open http://localhost:8501 there.",
                )
            )
            return
        st.caption(
            tr(
                "The admin has full control: the ledger, users, teams and everyone's logins. Use "
                "the name of an existing user to make that person the admin, or a new name.",
            )
        )
        with st.form("setup"):
            name = st.text_input(tr("Name"))
            password = st.text_input(
                tr("Password"), type="password", help=tr(
                    "At least {0} characters.",
                    db.MIN_PASSWORD,
                )
            )
            again = st.text_input(tr("Password again"), type="password")
            submitted = st.form_submit_button(tr("Create admin account"), type="primary")
        if not submitted:
            return
        if password != again:
            st.error(tr("The two passwords are not the same."))
            return
        try:
            found = db.create_first_admin(name, password)
        except ValueError as err:
            st.error(str(err))
            return
        _log_in(found)
