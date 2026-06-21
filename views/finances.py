"""Finances page: the ledger, where entries are added, edited and deleted."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import db
from ui import LEDGER_COLUMNS, MONEY, fmt, screenshot_preview

# ---------------------------------------------------------------- data + filters

entries = db.load_entries()
cycles = sorted(entries["cycle"].unique(), key=db.cycle_sort_key, reverse=True)
people = db.list_users()
contents = db.list_contents()

with st.sidebar:
    st.header("Filters")
    sel_cycles = st.multiselect("Calc cycle", cycles, placeholder="All cycles")
    sel_people = st.multiselect("Name", people, placeholder="Everyone")
    search = st.text_input("Search content / extra")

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
view["preview"] = view["screenshot"].map(screenshot_preview)
has_screenshots = view["preview"].notna().any()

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

# ---------------------------------------------------------------- ledger

if not people:
    st.info("There are no users yet. Add one on the Users page, then pick them in the Name column.")
    st.page_link("views/users.py", label="Go to Users", icon=":material/group:")

st.caption(
    "Type a new entry in the empty bottom row, double-click a cell to change it, or tick a "
    "row and press the bin icon to delete it. Then press Save. Name and Content are picked "
    "from the Users and Contents pages. Leave Cycle empty to use the month of the date. "
    "Balance is calculated: the running total of income − outcome. Screenshots are attached "
    "below the table; double-click a thumbnail to enlarge it."
)
edited = st.data_editor(
    view,
    key=f"ledger_{st.session_state.get('ledger_no', 0)}",
    hide_index=True,
    width="stretch",
    num_rows="dynamic",
    row_height=64 if has_screenshots else None,  # room for the thumbnails
    column_order=[*LEDGER_COLUMNS, "preview"],
    disabled=["balance", "preview"],
    column_config={
        "balance": st.column_config.NumberColumn("Balance", **MONEY),
        "cycle": st.column_config.TextColumn(
            "Cycle",
            validate=r"^(0[1-9]|1[0-2])/\d{4}$",
            help="MM/YYYY, e.g. 12/2026. Empty means the month of the date.",
        ),
        "date": st.column_config.DateColumn(
            "Date", format="DD/MM/YYYY", required=True, default=date.today()
        ),
        "name": st.column_config.SelectboxColumn("Name", options=people, required=True),
        "content": st.column_config.SelectboxColumn(
            "Content", options=contents, help="Contents are managed on the Contents page."
        ),
        "income": st.column_config.NumberColumn("Income", min_value=0.0, default=0.0, **MONEY),
        "outcome": st.column_config.NumberColumn("Outcome", min_value=0.0, default=0.0, **MONEY),
        "extra": st.column_config.TextColumn("Extra"),
        "preview": st.column_config.ImageColumn(
            "Screenshot", help="Proof of the income or outcome. Attach one below the table."
        ),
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

# ---------------------------------------------------------------- screenshots

st.subheader("Screenshots")
if view.empty:
    st.caption("Save an entry first, then attach the screenshot that proves it here.")
else:
    st.caption(
        "Attach the image that proves an entry's income or outcome. One per entry; attaching "
        "another replaces it."
    )
    rows = view.set_index("id")

    def entry_label(entry_id: int) -> str:
        row = rows.loc[entry_id]
        amount = f"+{fmt(row['income'])}" if row["income"] else f"−{fmt(row['outcome'])}"
        parts = [row["date"].strftime("%d/%m/%Y"), row["name"], row["content"], amount]
        return " · ".join(p for p in parts if p) + ("  📎" if row["screenshot"] else "")

    shots_no = st.session_state.get("shots_no", 0)  # fresh uploader after each change
    pick_col, file_col = st.columns(2)
    entry_id = pick_col.selectbox(
        "Entry", rows.index.tolist(), format_func=entry_label, key="shot_entry"
    )
    upload = file_col.file_uploader(
        "Image file", type=["png", "jpg", "jpeg", "webp", "gif"], key=f"shot_file_{shots_no}"
    )
    current = rows.loc[entry_id, "screenshot"]

    attach_col, remove_col, _ = st.columns([1, 1, 3])
    if attach_col.button(
        "Replace screenshot" if current else "Attach screenshot",
        type="primary",
        disabled=upload is None,
    ):
        try:
            db.set_screenshot(entry_id, upload.getvalue())
        except ValueError as err:
            st.error(str(err))
        else:
            st.session_state["shots_no"] = shots_no + 1
            st.toast("Screenshot attached")
            st.rerun()
    if remove_col.button("Remove screenshot", disabled=not current):
        db.remove_screenshot(entry_id)
        st.toast("Screenshot removed")
        st.rerun()

    if current and db.screenshot_path(current).exists():
        st.image(str(db.screenshot_path(current)), caption=entry_label(entry_id).removesuffix("  📎"))
