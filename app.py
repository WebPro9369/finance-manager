"""Finance Manager — run with: uv run streamlit run app.py"""

import streamlit as st

st.set_page_config(page_title="Finance Manager", page_icon="💰", layout="wide")

page = st.navigation(
    [
        st.Page("views/finances.py", title="Finances", icon=":material/account_balance_wallet:", default=True),
        st.Page("views/summary.py", title="Summary", icon=":material/table_chart:"),
        st.Page("views/cycle.py", title="Cycle breakdown", icon=":material/calendar_month:"),
        st.Page("views/users.py", title="Users", icon=":material/group:"),
        st.Page("views/teams.py", title="Teams", icon=":material/groups:"),
        st.Page("views/contents.py", title="Contents", icon=":material/label:"),
    ],
    position="top",
)
page.run()
