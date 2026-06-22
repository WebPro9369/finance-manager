"""Settings page: values the admin sets once and rarely changes."""

from __future__ import annotations

import streamlit as st

import backup
import db
import network
import reports
from ui import DATE_STRF, fmt, require_admin

require_admin()

st.title("Settings")

st.subheader("Active cycle")
st.caption(
    "The cycle being worked on. New records go in it, and the Finances page shows it. "
    "Team managers can add, change and delete records only in this cycle; every other "
    "cycle is read-only for them. Saved as soon as you pick one."
)
active = db.get_active_cycle()
entries = db.load_entries()
ledger_cycles = set(entries["cycle"]) | {db.current_cycle()}
options = ledger_cycles | {active, db.next_cycle(active)}
options.add(db.next_cycle(max(ledger_cycles, key=db.cycle_sort_key)))
options = sorted(options, key=db.cycle_sort_key, reverse=True)


def save_active_cycle() -> None:
    db.set_active_cycle(st.session_state["active_cycle"])
    st.toast(f"Active cycle is now {st.session_state['active_cycle']}")


st.selectbox(
    "Active cycle",
    options,
    index=options.index(active),
    key="active_cycle",
    on_change=save_active_cycle,
    label_visibility="collapsed",
    width=260,
)

st.subheader("Starting balance")
st.caption(
    "The balance before the first entry. The Balance column on the Finances page builds on "
    "it: starting balance plus the running total of income − outcome. It may be negative."
)
with st.form("starting_balance_form", border=False):
    value = st.number_input(
        "Starting balance",
        value=db.get_starting_balance(),
        step=100.0,
        format="%.2f",
        label_visibility="collapsed",
        width=260,
    )
    if st.form_submit_button("Save", type="primary"):
        try:
            db.set_starting_balance(value)
        except ValueError as err:
            st.error(str(err))
        else:
            st.toast(f"Starting balance saved: {fmt(db.get_starting_balance())}")

st.subheader("Report topics")
st.caption(
    "The topics people can file their work under in the Work done part of a daily report. "
    "They pick the ones that apply; they cannot invent their own. Type in the empty bottom "
    "row to add a topic, double-click a name to rename it, or tick a row and press the bin "
    "icon to remove it. Then press Save. Reports already handed in keep the topic names "
    "they were written under."
)
topics = reports.load_topics()
edited_topics = st.data_editor(
    topics,
    key=f"topics_{st.session_state.get('topics_no', 0)}",
    hide_index=True,
    width=420,
    num_rows="dynamic",
    column_order=["name"],
    column_config={"name": st.column_config.TextColumn("Topic", required=True)},
)
if st.button("Save topics", type="primary"):
    before = topics.set_index("id")
    kept = edited_topics.dropna(subset=["id"]).astype({"id": int}).set_index("id")
    removed = [tid for tid in before.index if tid not in kept.index]
    renamed = {
        tid: row["name"] for tid, row in kept.iterrows() if row["name"] != before.at[tid, "name"]
    }
    added = edited_topics[edited_topics["id"].isna()]["name"].tolist()
    try:
        reports.save_topics(removed, renamed, added)
    except ValueError as err:
        st.error(str(err))
    else:
        st.session_state["topics_no"] = st.session_state.get("topics_no", 0) + 1
        st.toast(f"Saved: {len(added)} added, {len(renamed)} renamed, {len(removed)} removed")
        st.rerun()

st.subheader("Allowed computers")
own_ip = network.tidy(st.context.ip_address)
st.caption(
    "The network addresses that may open the app, one per line: a single address like "
    "192.168.1.20, or a range like 192.168.1.0/24. Every other computer sees only a "
    "refusal, before the login screen. Leave it empty to let any computer in. The computer "
    "that runs the app is always let in. "
    + (f"You are on {own_ip}." if own_ip else "You are on the computer that runs the app.")
)
with st.form("allowed_form", border=False):
    allowed_text = st.text_area(
        "Allowed computers",
        value="\n".join(network.show(rule) for rule in network.get_allowed()),
        height=140,
        placeholder="Empty: any computer may connect",
        label_visibility="collapsed",
        width=260,
    )
    if st.form_submit_button("Save", type="primary"):
        try:
            saved = network.set_allowed(allowed_text, own_ip=own_ip)
        except ValueError as err:
            st.error(str(err))
        else:
            st.toast(
                f"Only {len(saved)} address{'es' if len(saved) != 1 else ''} may connect now"
                if saved
                else "Any computer may connect now"
            )

st.subheader("Backups")
st.caption(
    f"A copy of the database is made by itself the first time the app is used each day, "
    f"and the last {backup.KEEP_DAYS} daily copies are kept. Copies you make here with the "
    "button are kept until you delete the file. Screenshots are not part of a copy. To go "
    "back to a copy: stop the app, replace data/finance.db with the copy, and start the "
    "app again."
)
if st.button("Back up now"):
    try:
        made = backup.backup_now()
    except Exception as err:  # noqa: BLE001
        st.error(f"The backup could not be made: {err}")
    else:
        st.toast(f"Backup made: {made.name}")

backups = backup.list_backups()
if not backups:
    st.info("There are no backups yet.")
else:
    st.dataframe(
        [
            {
                "Made": b.made.strftime(f"{DATE_STRF} %H:%M"),
                "Kind": "Automatic" if b.automatic else "By hand",
                "Size": f"{b.size / 1024:,.0f} KB",
                "File": str(b.path.relative_to(backup.folder().parent)),
            }
            for b in backups
        ],
        hide_index=True,
        width=760,
    )
    chosen = st.selectbox(
        "Download a copy",
        backups,
        format_func=lambda b: b.made.strftime(f"{DATE_STRF} %H:%M")
        + ("" if b.automatic else "  ·  by hand"),
        width=260,
    )
    st.download_button(
        "Download", chosen.path.read_bytes(), file_name=chosen.path.name, mime="application/x-sqlite3"
    )
