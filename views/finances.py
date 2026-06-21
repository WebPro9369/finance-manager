"""Finances page: add entries, edit the ledger and read the report tables."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import db
import reports
from ui import LEDGER_COLUMNS, MONEY, MONEY_COLUMNS, fmt, show_table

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

st.title("Finances")

m1, m2, m3, m4 = st.columns(4)
m1.metric("Income", fmt(view["income"].sum()))
m2.metric("Outcome", fmt(view["outcome"].sum()))
m3.metric("Net", fmt(view["income"].sum() - view["outcome"].sum()))
m4.metric(
    "Current balance",
    fmt(entries["balance"].iloc[-1]) if len(entries) else "—",
    help="Total income − total outcome across all entries (ignores filters).",
)

tab_ledger, tab_cycle, tab_person, tab_daily = st.tabs(
    ["Ledger", "By cycle", "By person", "Daily"]
)

# ---------------------------------------------------------------- ledger

with tab_ledger:
    if not people:
        st.info("There are no users yet. Add one on the Users page, then pick them in the Name column.")
        st.page_link("views/users.py", label="Go to Users", icon=":material/group:")

    st.caption(
        "Type a new entry in the empty bottom row, double-click a cell to change it, or tick a "
        "row and press the bin icon to delete it. Then press Save. Leave Cycle empty to use the "
        "month of the date. Balance is calculated: the running total of income − outcome."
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
                "Cycle",
                validate=r"^(0[1-9]|1[0-2])/\d{4}$",
                help="MM/YYYY, e.g. 12/2026. Empty means the month of the date.",
            ),
            "date": st.column_config.DateColumn(
                "Date", format="DD/MM/YYYY", required=True, default=date.today()
            ),
            "name": st.column_config.SelectboxColumn("Name", options=people, required=True),
            "content": st.column_config.TextColumn("Content"),
            "income": st.column_config.NumberColumn("Income", min_value=0.0, default=0.0, **MONEY),
            "outcome": st.column_config.NumberColumn("Outcome", min_value=0.0, default=0.0, **MONEY),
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
