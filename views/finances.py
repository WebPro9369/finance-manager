"""Finances page: the ledger, where entries are added, edited and deleted."""

from __future__ import annotations

import base64
from datetime import date

import pandas as pd
import streamlit as st

import db
from ui import LEDGER_COLUMNS, MONEY, fmt, screenshot_preview

SCREENSHOT_COLUMN = "Screenshot"

# Shown in the Screenshot cell of rows without an image.
ADD_IMAGE_HINT = "data:image/svg+xml;base64," + base64.b64encode(
    b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="64">'
    b'<text x="100" y="38" text-anchor="middle" font-family="sans-serif" font-size="15" '
    b'fill="#8a8a8a">+ Add image</text></svg>'
).decode()

# The grid does not tell Python which cell was clicked, and image cells are not
# editable. This script-only component watches clicks on the grid and reports the
# row when the selected cell is in the Screenshot column. It reads the grid's
# accessibility table: cells have ids like "glide-cell-<column>-<row>".
CLICK_JS = """
export default function (component) {
  const { data, setTriggerValue } = component;
  const SELECTED = 'td[role="gridcell"][aria-selected="true"]';
  const gridOf = (el) => el.closest && el.closest('[data-testid="stDataFrame"]');
  const selectedId = (grid) => (grid.querySelector(SELECTED) || {}).id || "";

  for (const [type, handler] of window.__ledgerShotHandlers || []) {
    document.removeEventListener(type, handler, true);
  }

  // The accessibility table catches up with a click a moment later, so note the
  // selection when the press starts and wait for it to move.
  let before = "";
  const onDown = (event) => {
    const grid = gridOf(event.target);
    if (grid) before = selectedId(grid);
  };
  const report = (grid) => {
    const cell = grid.querySelector(SELECTED);
    if (!cell) return;
    const header = grid.querySelector(
      '[role="columnheader"][aria-colindex="' + cell.getAttribute("aria-colindex") + '"]'
    );
    if (!header || header.textContent.trim() !== data.column) return;
    const row = Number(cell.id.split("-").pop());
    if (Number.isInteger(row)) setTriggerValue("clicked", { row: row, at: Date.now() });
  };
  const onClick = (event) => {
    const grid = gridOf(event.target);
    // Clicks on cells land on the grid's scroll layer, not on its toolbar or search box.
    if (!grid || !event.target.closest(".dvn-scroller")) return;
    const was = before;
    let tries = 0;
    const timer = setInterval(() => {
      tries += 1;
      if (selectedId(grid) !== was || tries >= 12) {
        clearInterval(timer);
        report(grid);
      }
    }, 50);
  };
  window.__ledgerShotHandlers = [["pointerdown", onDown], ["click", onClick]];
  document.addEventListener("pointerdown", onDown, true);
  document.addEventListener("click", onClick, true);
}
"""
screenshot_cell_click = st.components.v2.component("ledger_screenshot_click", js=CLICK_JS)

# While the screenshot dialog is open, this script-only component catches Ctrl/Cmd+V
# anywhere on the page and hands a pasted image to Python as a data URI.
PASTE_JS = """
export default function (component) {
  const { setTriggerValue } = component;
  const onPaste = (event) => {
    const items = (event.clipboardData && event.clipboardData.items) || [];
    const item = Array.from(items).find((i) => i.kind === "file" && i.type.startsWith("image/"));
    if (!item) return;
    event.preventDefault();
    event.stopPropagation();
    const reader = new FileReader();
    reader.onload = () => setTriggerValue("pasted", { image: reader.result, at: Date.now() });
    reader.readAsDataURL(item.getAsFile());
  };
  if (window.__ledgerShotPaste) document.removeEventListener("paste", window.__ledgerShotPaste, true);
  window.__ledgerShotPaste = onPaste;
  document.addEventListener("paste", onPaste, true);
  return () => {
    document.removeEventListener("paste", onPaste, true);
    if (window.__ledgerShotPaste === onPaste) window.__ledgerShotPaste = null;
  };
}
"""
screenshot_paste = st.components.v2.component("ledger_screenshot_paste", js=PASTE_JS)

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
view["preview"] = view["screenshot"].map(screenshot_preview).fillna(ADD_IMAGE_HINT)
has_screenshots = (view["screenshot"] != "").any()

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
    "Balance is calculated: the running total of income − outcome. Click a row's Screenshot "
    "cell to pick the image that proves it; the picture then shows in that cell."
)
edited = st.data_editor(
    view,
    key=f"ledger_{st.session_state.get('ledger_no', 0)}",
    hide_index=True,
    width="stretch",
    num_rows="dynamic",
    row_height=64 if has_screenshots else None,  # room for the thumbnails
    placeholder="",  # empty cells stay blank, as in a spreadsheet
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
            SCREENSHOT_COLUMN,
            help="Click a cell to pick, replace or remove the image that proves the entry.",
        ),
    },
)



def pending_changes(edited: pd.DataFrame) -> tuple[list[dict], dict[int, dict], list[int]]:
    """What the grid holds that is not saved yet: new rows, changed rows by id, deleted ids."""
    original = view.set_index("id")
    kept_ids = set(edited["id"].dropna().astype(int))
    deleted = [i for i in original.index if i not in kept_ids]
    added, updated = [], {}
    for row in edited.to_dict("records"):
        if pd.isna(row["id"]):
            added.append(row)
            continue
        before = original.loc[int(row["id"])]
        if any(
            not (pd.isna(row[c]) and pd.isna(before[c])) and row[c] != before[c]
            for c in db.COLUMNS
        ):
            updated[int(row["id"])] = row
    return added, updated, deleted


def reset_ledger() -> None:
    """Give the grid a fresh state: clears edits and the selected cell."""
    st.session_state["ledger_no"] = st.session_state.get("ledger_no", 0) + 1


@st.dialog("Screenshot", on_dismiss=reset_ledger)
def screenshot_dialog(entry_id: int) -> None:
    row = entries.set_index("id").loc[entry_id]
    income = f"+{fmt(row['income'])}" if row["income"] else ""
    outcome = f"−{fmt(row['outcome'])}" if row["outcome"] else ""
    parts = [row["date"].strftime("%d/%m/%Y"), row["name"], row["content"], income, outcome]
    st.caption(" · ".join(part for part in parts if part))

    current = row["screenshot"]
    upload = st.file_uploader(
        "Replace with another image" if current else "Pick the image that proves this entry",
        type=["png", "jpg", "jpeg", "webp", "gif"],
    )
    st.caption("Or paste an image from the clipboard: Ctrl+V (⌘V on a Mac).")
    pasted = screenshot_paste(on_pasted_change=lambda: None, key="shot_paste").pasted
    image = None
    if upload is not None:
        image = upload.getvalue()
    elif pasted:
        try:
            image = base64.b64decode(pasted["image"].split(",", 1)[1])
        except (IndexError, ValueError):
            st.error("The pasted clipboard content is not an image.")
    if image is not None:
        try:
            db.set_screenshot(entry_id, image)
        except ValueError as err:
            st.error(str(err))
        else:
            reset_ledger()
            st.toast("Screenshot saved")
            st.rerun()

    if current and db.screenshot_path(current).exists():
        st.image(str(db.screenshot_path(current)))
        if st.button("Remove screenshot"):
            db.remove_screenshot(entry_id)
            reset_ledger()
            st.toast("Screenshot removed")
            st.rerun()


def save_changes(added: list[dict], updated: dict[int, dict], deleted: list[int]) -> list[int]:
    """Write the grid's unsaved changes. Returns the ids given to the new rows, in order."""
    new_ids = [db.add_entry(row) for row in added]
    for entry_id, row in updated.items():
        db.update_entry(entry_id, row)
    db.delete_entries(deleted)
    return new_ids


added, updated, deleted = pending_changes(edited)

# A click on a Screenshot cell opens the dialog for that row. Anything unsaved is
# saved first, because a new row needs an id before it can hold a screenshot.
click = screenshot_cell_click(
    data={"column": SCREENSHOT_COLUMN}, on_clicked_change=lambda: None, key="shot_click"
).clicked
if click and 0 <= click["row"] < len(edited):
    target = edited.iloc[click["row"]]
    if added or updated or deleted:
        try:
            new_ids = save_changes(added, updated, deleted)
        except ValueError as err:
            st.error(f"This row could not be saved, so no screenshot can be added yet. {err}")
        else:
            if pd.isna(target["id"]):
                new_rows = edited[edited["id"].isna()].index.tolist()
                target_id = new_ids[new_rows.index(edited.index[click["row"]])]
            else:
                target_id = int(target["id"])
            st.session_state["shot_open"] = target_id
            reset_ledger()
            st.rerun()
    else:
        screenshot_dialog(int(target["id"]))
elif (open_id := st.session_state.pop("shot_open", None)) in set(entries["id"]):
    screenshot_dialog(open_id)

save_col, export_col = st.columns([1, 3])
if save_col.button("Save changes", type="primary"):
    try:
        save_changes(added, updated, deleted)
    except ValueError as err:
        st.error(str(err))
    else:
        reset_ledger()
        st.toast(f"Saved: {len(added)} added, {len(updated)} updated, {len(deleted)} deleted")
        st.rerun()

export_col.download_button(
    "Download CSV",
    view[LEDGER_COLUMNS].to_csv(index=False).encode("utf-8-sig"),
    file_name="ledger.csv",
    mime="text/csv",
)
