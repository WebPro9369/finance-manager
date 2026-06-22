"""Team Hub (the finance-manager project) — run with: uv run streamlit run app.py"""

import streamlit as st

import access
import auth
import backup
import db
import i18n
import network
import ui
from i18n import tr

# Everything, the login screen included, is shown in the language the admin chose.
i18n.use()
st.set_page_config(page_title=tr(auth.APP_NAME), page_icon="🗂️", layout="wide")

st.html(ui.APP_STYLE)

# Before anything else, the login screen included: a computer that is not on the admin's
# list of allowed addresses gets nothing but this message.
if not network.is_allowed(st.context.ip_address, network.get_allowed()):
    st.error(
        tr(
            "This computer ({0}) is not allowed to open {1}. Ask the admin to add its address in "
            "Settings.",
            network.tidy(st.context.ip_address),
            tr(auth.APP_NAME),
        )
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
        st.warning(tr("Today's automatic backup could not be made: {0}", err))


def page(path: str, title: str, icon: str, default: bool = False) -> st.Page:
    return st.Page(path, title=title, icon=f":material/{icon}:", default=default)


# Each role gets only the pages it may open; the pages check the role again themselves.
if access.is_admin(account):
    pages = [
        page("views/finances.py", tr("Finances"), "account_balance_wallet", default=True),
        page("views/summary.py", tr("Summary"), "table_chart"),
        page("views/cycle.py", tr("Cycle breakdown"), "calendar_month"),
        page("views/reports.py", tr("Reports"), "description"),
        page("views/jobs.py", tr("Jobs"), "work"),
    ]
    # The pages the admin sets the app up with share one menu, to keep the bar short.
    setup = [
        page("views/users.py", tr("Users"), "group"),
        page("views/teams.py", tr("Teams"), "groups"),
        page("views/contents.py", tr("Contents"), "label"),
        page("views/wording.py", tr("Wording"), "translate"),
        page("views/settings.py", tr("Settings"), "settings"),
    ]
elif access.manages_team(account):
    pages = [
        page("views/finances.py", tr("Team records"), "account_balance_wallet", default=True),
        page("views/summary.py", tr("Summary"), "table_chart"),
        page("views/cycle.py", tr("Cycle breakdown"), "calendar_month"),
        page("views/my_team.py", tr("My team"), "groups"),
        page("views/my_report.py", tr("My report"), "edit_note"),
        page("views/my_jobs.py", tr("My jobs"), "work"),
        page("views/reports.py", tr("Team reports"), "description"),
    ]
else:
    # A normal user sees nothing of the finances: only their daily report.
    pages = [
        page("views/my_report.py", tr("My report"), "edit_note", default=True),
        page("views/my_jobs.py", tr("My jobs"), "work"),
    ]
pages.append(page("views/account.py", account["name"], "account_circle"))
menu = {"": pages, tr("Setup"): setup} if access.is_admin(account) else pages

# Before the page runs: a page may stop early, and the login cookie must still be kept.
auth.sync_cookie()
st.navigation(menu, position="top").run()
