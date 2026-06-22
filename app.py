"""Finance Manager — run with: uv run streamlit run app.py"""

import streamlit as st

import access
import auth
import backup
import db
import network
import ui

st.set_page_config(page_title="Finance Manager", page_icon="💰", layout="wide")

st.html(ui.APP_STYLE)

# Before anything else, the login screen included: a computer that is not on the admin's
# list of allowed addresses gets nothing but this message.
if not network.is_allowed(st.context.ip_address, network.get_allowed()):
    st.error(
        f"This computer ({network.tidy(st.context.ip_address)}) is not allowed to open Finance Manager. "
        "Ask the admin to add its address in Settings."
    )
    st.stop()

account = auth.current_account()

if account is None:
    # Nobody is logged in: show only the login (or first-time setup) screen.
    auth.sync_cookie()
    if db.has_admin():
        auth.login_screen()
    else:
        auth.setup_screen()
    st.stop()


# The first use of the app each day makes a copy of the database. A failure must not
# stop anyone working, but the admin needs to know the copies have stopped.
try:
    backup.backup_if_due()
except Exception as err:  # noqa: BLE001
    if access.is_admin(account):
        st.warning(f"Today's automatic backup could not be made: {err}")


def page(path: str, title: str, icon: str, default: bool = False) -> st.Page:
    return st.Page(path, title=title, icon=f":material/{icon}:", default=default)


# Each role gets only the pages it may open; the pages check the role again themselves.
if access.is_admin(account):
    pages = [
        page("views/finances.py", "Finances", "account_balance_wallet", default=True),
        page("views/summary.py", "Summary", "table_chart"),
        page("views/cycle.py", "Cycle breakdown", "calendar_month"),
        page("views/users.py", "Users", "group"),
        page("views/teams.py", "Teams", "groups"),
        page("views/contents.py", "Contents", "label"),
        page("views/settings.py", "Settings", "settings"),
    ]
elif access.manages_team(account):
    pages = [
        page("views/finances.py", "Team records", "account_balance_wallet", default=True),
        page("views/summary.py", "Summary", "table_chart"),
        page("views/cycle.py", "Cycle breakdown", "calendar_month"),
        page("views/my_team.py", "My team", "groups"),
    ]
else:
    pages = [page("views/records.py", "My records", "account_balance_wallet", default=True)]
pages.append(page("views/account.py", account["name"], "account_circle"))

# Before the page runs: a page may stop early, and the login cookie must still be kept.
auth.sync_cookie()
st.navigation(pages, position="top").run()
