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
# The bar has up to three menus (the finances, the reports, the admin's setup) and, last,
# one under the person's own name. Pages outside a menu would be put before the menus.
me = page("views/account.py", tr("Account"), "account_circle")
if access.is_admin(account):
    menu = {
        tr("Finances"): [
            page("views/finances.py", tr("Ledger"), "account_balance_wallet", default=True),
            page("views/summary.py", tr("Summary"), "table_chart"),
            page("views/cycle.py", tr("Cycle breakdown"), "calendar_month"),
        ],
        tr("Reports"): [
            page("views/reports.py", tr("Daily reports"), "description"),
            page("views/jobs.py", tr("Jobs"), "work"),
        ],
        tr("Setup"): [
            page("views/users.py", tr("Users"), "group"),
            page("views/teams.py", tr("Teams"), "groups"),
            page("views/contents.py", tr("Contents"), "label"),
            page("views/wording.py", tr("Wording"), "translate"),
            page("views/settings.py", tr("Settings"), "settings"),
        ],
        account["name"]: [me],
    }
elif access.manages_team(account):
    menu = {
        tr("Finances"): [
            page("views/finances.py", tr("Team records"), "account_balance_wallet", default=True),
            page("views/summary.py", tr("Summary"), "table_chart"),
            page("views/cycle.py", tr("Cycle breakdown"), "calendar_month"),
        ],
        tr("Reports"): [
            page("views/my_report.py", tr("My report"), "edit_note"),
            page("views/my_jobs.py", tr("My jobs"), "work"),
            page("views/reports.py", tr("Team reports"), "description"),
        ],
        account["name"]: [page("views/my_team.py", tr("My team"), "groups"), me],
    }
else:
    # A normal user sees nothing of the finances: only their daily report.
    menu = [
        page("views/my_report.py", tr("My report"), "edit_note", default=True),
        page("views/my_jobs.py", tr("My jobs"), "work"),
        page("views/account.py", account["name"], "account_circle"),
    ]

# Before the page runs: a page may stop early, and the login cookie must still be kept.
auth.sync_cookie()
st.navigation(menu, position="top").run()
