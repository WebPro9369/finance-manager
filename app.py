"""Finance Manager — run with: uv run streamlit run app.py"""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import db
import reports

st.set_page_config(page_title="Finance Manager", page_icon="💰", layout="wide")

MONEY = dict(format="localized")
LEDGER_COLUMNS = db.COLUMNS[:-1] + ["balance", "extra"]
MONEY_COLUMNS = {
    "income": st.column_config.NumberColumn("Income", **MONEY),
    "outcome": st.column_config.NumberColumn("Outcome", **MONEY),
    "net": st.column_config.NumberColumn("Net", **MONEY),
    "balance": st.column_config.NumberColumn("Balance", **MONEY),
    "closing_balance": st.column_config.NumberColumn("Closing balance", **MONEY),
    "Total": st.column_config.NumberColumn("Total", **MONEY),
    "cycle": st.column_config.TextColumn("Cycle"),
    "name": st.column_config.TextColumn("Name"),
    "date": st.column_config.DateColumn("Date", format="DD/MM/YYYY"),
    "entries": st.column_config.NumberColumn("Entries"),
}


def show_table(df: pd.DataFrame, extra_config: dict | None = None) -> None:
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        column_config={**MONEY_COLUMNS, **(extra_config or {})},
    )


def fmt(value: float) -> str:
    return f"{value:,.2f}".removesuffix(".00")


# ---------------------------------------------------------------- data + filters

entries = db.load_entries()
cycles = sorted(entries["cycle"].unique(), key=db.cycle_sort_key, reverse=True)
people = db.list_users()

with st.sidebar:
    st.header("Filters")
    sel_cycles = st.multiselect("Calc cycle", cycles, placeholder="All cycles")
    sel_people = st.multiselect("Name", people, placeholder="Everyone")
    search = st.text_input("Search content / extra")
    st.caption("Filters apply to every table.")

view = entries
if sel_cycles:
    view = view[view["cycle"].isin(sel_cycles)]
if sel_people:
    view = view[view["name"].isin(sel_people)]
if search:
    hit = view["content"].str.contains(search, case=False, regex=False) | view[
        "extra"
    ].str.contains(search, case=False, regex=False)
    view = view[hit]
view = view.reset_index(drop=True)

# ---------------------------------------------------------------- header

st.title("Finance Manager")

m1, m2, m3, m4 = st.columns(4)
m1.metric("Income", fmt(view["income"].sum()))
m2.metric("Outcome", fmt(view["outcome"].sum()))
m3.metric("Net", fmt(view["income"].sum() - view["outcome"].sum()))
m4.metric(
    "Current balance",
    fmt(entries["balance"].iloc[-1]) if len(entries) else "—",
    help="Total income − total outcome across all entries (ignores filters).",
)

tab_add, tab_ledger, tab_cycle, tab_person, tab_daily, tab_users = st.tabs(
    ["➕ Add entry", "Ledger", "By cycle", "By person", "Daily", "Users"]
)

# ---------------------------------------------------------------- add entry

with tab_add:
    # Bumping this counter gives the form fresh widgets after a successful save,
    # while a failed save keeps what was typed.
    form_no = st.session_state.setdefault("form_no", 0)
    today = date.today()

    if not people:
        st.info("There are no users yet. Add one in the **Users** tab, then pick them here.")

    with st.form(f"add_{form_no}"):
        c1, c2, c3 = st.columns(3)
        entry_date = c1.date_input("Date", today, format="DD/MM/YYYY")
        cycle = c2.text_input(
            "Calc cycle (MM/YYYY)",
            placeholder=db.cycle_of(today),
            help="Leave empty to use the month of the date.",
        )
        name = c3.selectbox(
            "Name",
            people,
            index=None,
            placeholder="Pick a user" if people else "No users yet",
            disabled=not people,
        )
        content = st.text_input("Content")
        c4, c5 = st.columns(2)
        income = c4.number_input("Income", min_value=0.0, value=0.0, step=1.0)
        outcome = c5.number_input("Outcome", min_value=0.0, value=0.0, step=1.0)
        extra = st.text_input("Extra")

        if st.form_submit_button("Add entry", type="primary"):
            try:
                db.add_entry(
                    {
                        "cycle": cycle.strip() or db.cycle_of(entry_date),
                        "date": entry_date,
                        "name": name,
                        "content": content,
                        "income": income,
                        "outcome": outcome,
                        "extra": extra,
                    }
                )
            except ValueError as err:
                st.error(str(err))
            else:
                st.session_state["form_no"] = form_no + 1
                st.toast("Entry added")
                st.rerun()

# ---------------------------------------------------------------- ledger

with tab_ledger:
    st.caption(
        "Every entry, oldest first. Edit cells, add rows or delete rows here, then press Save. "
        "Balance is calculated: the running total of income − outcome."
    )
    edited = st.data_editor(
        view,
        key=f"ledger_{st.session_state.get('ledger_no', 0)}",
        hide_index=True,
        width="stretch",
        num_rows="dynamic",
        column_order=LEDGER_COLUMNS,
        disabled=["balance"],
        column_config={
            **MONEY_COLUMNS,
            "cycle": st.column_config.TextColumn(
                "Cycle", required=True, validate=r"^(0[1-9]|1[0-2])/\d{4}$"
            ),
            "date": st.column_config.DateColumn("Date", format="DD/MM/YYYY", required=True),
            "name": st.column_config.SelectboxColumn("Name", options=people, required=True),
            "content": st.column_config.TextColumn("Content"),
            "income": st.column_config.NumberColumn("Income", min_value=0.0, **MONEY),
            "outcome": st.column_config.NumberColumn("Outcome", min_value=0.0, **MONEY),
            "extra": st.column_config.TextColumn("Extra"),
        },
    )

    save_col, export_col = st.columns([1, 3])
    if save_col.button("Save changes", type="primary"):
        original = view.set_index("id")
        kept_ids = set(edited["id"].dropna().astype(int))
        deleted = [i for i in original.index if i not in kept_ids]
        added = updated = 0
        try:
            for row in edited.to_dict("records"):
                if pd.isna(row["id"]):
                    db.add_entry(row)
                    added += 1
                    continue
                before = original.loc[int(row["id"])]
                changed = any(
                    not (pd.isna(row[c]) and pd.isna(before[c])) and row[c] != before[c]
                    for c in db.COLUMNS
                )
                if changed:
                    db.update_entry(int(row["id"]), row)
                    updated += 1
            db.delete_entries(deleted)
        except ValueError as err:
            st.error(str(err))
        else:
            st.session_state["ledger_no"] = st.session_state.get("ledger_no", 0) + 1
            st.toast(f"Saved: {added} added, {updated} updated, {len(deleted)} deleted")
            st.rerun()

    export_col.download_button(
        "Download CSV",
        view[LEDGER_COLUMNS].to_csv(index=False).encode("utf-8-sig"),
        file_name="ledger.csv",
        mime="text/csv",
    )

# ---------------------------------------------------------------- reports

with tab_cycle:
    st.caption("Totals per calc cycle. Closing balance is the balance after the cycle's last entry.")
    show_table(reports.by_cycle(view))

with tab_person:
    st.caption("Totals per person.")
    show_table(reports.by_person(view))

    metric = st.segmented_control(
        "Person × cycle", ["outcome", "income", "net"], default="outcome", format_func=str.capitalize
    )
    pivot = reports.person_by_cycle(view, metric or "outcome")
    show_table(
        pivot,
        {c: st.column_config.NumberColumn(c, **MONEY) for c in pivot.columns if c != "cycle"},
    )

with tab_daily:
    st.caption("Totals per day. Closing balance is the balance after the day's last entry.")
    show_table(reports.by_date(view))

# ---------------------------------------------------------------- users


def run_user_action(action, *args, done: str) -> None:
    try:
        action(*args)
    except ValueError as err:
        st.error(str(err))
    else:
        st.session_state["users_no"] = st.session_state.get("users_no", 0) + 1
        st.toast(done)
        st.rerun()


with tab_users:
    st.caption("The people you can pick in the Name field.")
    users_no = st.session_state.get("users_no", 0)  # fresh inputs after each change
    counts = entries["name"].value_counts()
    show_table(pd.DataFrame({"name": people, "entries": [int(counts.get(p, 0)) for p in people]}))

    col_add, col_rename, col_remove = st.columns(3)

    with col_add.form(f"user_add_{users_no}"):
        st.subheader("Add")
        new_user = st.text_input("Name")
        if st.form_submit_button("Add user", type="primary"):
            run_user_action(db.add_user, new_user, done="User added")

    with col_rename.form(f"user_rename_{users_no}"):
        st.subheader("Rename")
        target = st.selectbox("User", people, index=None, placeholder="Pick a user")
        renamed = st.text_input("New name", help="Their existing entries follow the new name.")
        if st.form_submit_button("Rename user", disabled=not people):
            if target is None:
                st.error("Pick a user to rename")
            else:
                run_user_action(db.rename_user, target, renamed, done="User renamed")

    with col_remove.form(f"user_remove_{users_no}"):
        st.subheader("Remove")
        doomed = st.selectbox(
            "User",
            people,
            index=None,
            placeholder="Pick a user",
            help="Only users without ledger entries can be removed.",
        )
        if st.form_submit_button("Remove user", disabled=not people):
            if doomed is None:
                st.error("Pick a user to remove")
            else:
                run_user_action(db.delete_user, doomed, done="User removed")
