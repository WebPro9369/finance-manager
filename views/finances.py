"""Finances page: the ledger, where entries are added, edited and deleted."""

from __future__ import annotations

import base64
from html import escape
import zlib
from datetime import date

import pandas as pd
import streamlit as st

import access
import auth
import db
import excel_import
import filters
from ui import (
    DATE_FORMAT,
    DATE_STRF,
    LEDGER_COLUMNS,
    MERGED,
    MONEY,
    blank_zeros,
    merge_repeats,
    repeats,
    fmt,
    screenshot_preview,
)
from i18n import plural, tr

account = auth.account()
admin = access.is_admin(account)
if not access.can_edit_ledger(account):
    st.error(tr("Only an admin or a team manager can open this page."))
    st.stop()

SCREENSHOT_COLUMN = tr("Screenshot")

# Shown in the Screenshot cell of rows without an image.
ADD_IMAGE_HINT = "data:image/svg+xml;base64," + base64.b64encode(
    (
        '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="64">'
        '<text x="100" y="38" text-anchor="middle" font-family="sans-serif" font-size="15" '
        f'fill="#8a8a8a">{escape(tr("+ Add image"))}</text></svg>'
    ).encode()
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

# Reports the height of the browser window, again whenever it is resized.
VIEWPORT_JS = """
export default function (component) {
  const { setStateValue } = component;
  let last = 0, timer = null;
  const report = () => {
    const height = window.innerHeight;
    if (Math.abs(height - last) < 8) return;
    last = height;
    setStateValue("height", height);
  };
  const onResize = () => { clearTimeout(timer); timer = setTimeout(report, 200); };
  report();
  window.addEventListener("resize", onResize);
  return () => { clearTimeout(timer); window.removeEventListener("resize", onResize); };
}
"""
viewport_height = st.components.v2.component("ledger_viewport_height", js=VIEWPORT_JS)

# Scrolls the table to its last row, where the newest entry is, each time a different
# table is shown: on opening the page, after saving, after changing a filter.
SCROLL_JS = """
export default function (component) {
  const { key, keep } = component.data;
  let ticks = 0;
  const remember = (event) => { window.__ledgerScrollTop = event.target.scrollTop; };
  // The mark is kept on the table itself, not on the page: coming back from another
  // page builds a new table, which has no mark yet and so is scrolled again.
  const timer = setInterval(() => {
    const scroller = document.querySelector('[class*="st-key-ledger_"] .dvn-scroller');
    if (scroller && scroller.dataset.scrolledFor !== key) {
      if (scroller.scrollHeight > scroller.clientHeight) {
        // After an edit saved itself the table is rebuilt: put it back where it was.
        const wanted = keep && window.__ledgerScrollTop != null
          ? window.__ledgerScrollTop : scroller.scrollHeight;
        scroller.scrollTop = wanted;
      }
      // A few passes, because the table grows as its rows are drawn.
      const passes = Number(scroller.dataset.scrollPasses || 0) + 1;
      scroller.dataset.scrollPasses = passes;
      if (passes >= 4) {
        scroller.dataset.scrolledFor = key;
        delete scroller.dataset.scrollPasses;
        window.__ledgerScrollTop = scroller.scrollTop;
        scroller.addEventListener("scroll", remember, { passive: true });
      }
    }
    if (++ticks >= 30) clearInterval(timer);
  }, 150);
  return () => clearInterval(timer);
}
"""
scroll_to_bottom = st.components.v2.component("ledger_scroll_to_bottom", js=SCROLL_JS)
# The grid cannot span a cell over several rows, so merged cells are drawn on top of it:
# one box per run of rows, covering their Cycle, Date and Content cells. Where the
# columns are is read from the grid's own drawing (the vertical lines in its header),
# so the boxes follow resized columns; they follow scrolling too. Clicks go through to
# the cell underneath.
MERGE_JS = """
export default function (component) {
  const HEADER = 36;
  let box = null, edges = [], lastScan = 0, frame = 0, stopped = false;
  // Only the newest run of this script may draw. When the table is swapped for another
  // (a different cycle, say) an older run can still be alive with the old rows; without
  // this it kept painting those over the new table.
  const run = (window.__ledgerMergeRun || 0) + 1;
  window.__ledgerMergeRun = run;
  document.querySelectorAll(".ledger-merged").forEach((old) => old.remove());

  const scan = (canvas) => {
    // Vertical lines in the top of the header: pixels unlike those on both sides.
    const ratio = canvas.width / canvas.clientWidth;
    const context = canvas.getContext("2d");
    const y = Math.round(4 * ratio), gap = Math.max(2, Math.round(2 * ratio));
    let pixels;
    try { pixels = context.getImageData(0, y, canvas.width, 1).data; } catch (e) { return []; }
    const unlike = (a, b) =>
      Math.abs(pixels[a * 4] - pixels[b * 4]) + Math.abs(pixels[a * 4 + 1] - pixels[b * 4 + 1]) +
      Math.abs(pixels[a * 4 + 2] - pixels[b * 4 + 2]) > 8;
    const found = [];
    for (let x = gap; x < canvas.width - gap; x++) {
      if (unlike(x, x - gap) && unlike(x, x + gap)) {
        const at = x / ratio;
        if (!found.length || at - found[found.length - 1] > 3) found.push(at);
      }
    }
    return found;
  };

  const draw = () => {
    if (stopped) return;
    if (window.__ledgerMergeRun !== run) {
      stopped = true;
      if (box) box.remove();
      return;
    }
    frame = requestAnimationFrame(draw);
    const { groups, rowHeight, columns, markers } = component.data;
    const scroller = document.querySelector('[class*="st-key-ledger_"] .dvn-scroller');
    const holder = scroller && scroller.closest('[class*="st-key-ledger_"]');
    const canvas = holder && holder.querySelector('canvas[data-testid="data-grid-canvas"]');
    if (!scroller || !canvas) return;
    const parent = scroller.parentElement;
    if (!box || !box.isConnected || box.parentElement !== parent) {
      if (box) box.remove();
      box = document.createElement("div");
      box.className = "ledger-merged";
      parent.appendChild(box);
    }
    const now = performance.now();
    if (now - lastScan > 400) { edges = scan(canvas); lastScan = now; }
    const area = canvas.getBoundingClientRect(), base = parent.getBoundingClientRect();
    const height = scroller.clientHeight - HEADER;
    // The colours of the page are those of the grid's cells, in light and dark mode.
    const app = getComputedStyle(document.querySelector(".stApp"));
    box.style.setProperty("--merged-bg", app.backgroundColor);
    box.style.setProperty("--merged-text", app.color);
    Object.assign(box.style, {
      left: area.left - base.left + "px", top: area.top - base.top + HEADER + "px",
      width: scroller.clientWidth + "px", height: Math.max(0, height) + "px",
    });
    // Column n lies between line n-1 and line n; the first one is the row markers. A
    // read-only table has no row markers, so its first column starts at the left edge.
    const lines = markers ? edges : [0, ...edges];
    const usable = lines.length >= Math.max(...columns) + 1;
    const wanted = [];
    if (usable) {
      for (const group of groups) {
        const top = group.start * rowHeight - scroller.scrollTop;
        const bottom = top + group.rows * rowHeight;
        const from = Math.max(top, 0), to = Math.min(bottom, height);
        if (to - from < 4) continue;
        columns.forEach((column, i) => wanted.push({
          left: lines[column - 1] + 1, width: lines[column] - lines[column - 1] - 1,
          top: from + (top >= 0 ? 1 : 0), height: to - from - 1 - (top >= 0 ? 1 : 0),
          text: group.text[i],
        }));
      }
    }
    while (box.children.length > wanted.length) box.lastChild.remove();
    while (box.children.length < wanted.length) box.appendChild(document.createElement("div"));
    wanted.forEach((cell, i) => {
      const node = box.children[i];
      Object.assign(node.style, {
        left: cell.left + "px", top: cell.top + "px",
        width: cell.width + "px", height: cell.height + "px",
      });
      if (node.textContent !== cell.text) node.textContent = cell.text;
    });
  };
  draw();
  return () => { stopped = true; cancelAnimationFrame(frame); if (box) box.remove(); };
}
"""
merged_cells = st.components.v2.component("ledger_merged_cells", js=MERGE_JS)

# Like the status bar of a spreadsheet: when several cells are selected, the sum, the
# average and the count of the numbers among them show under the table's right corner.
# The grid is drawn on a canvas and keeps its selection to itself, so the script asks it
# for a copy into a private holder (never the real clipboard) and reads the cells there.
SELECTION_JS = r"""
export default function (component) {
  const run = (window.__ledgerSumRun || 0) + 1;
  window.__ledgerSumRun = run;
  document.querySelectorAll(".ledger-sum").forEach((old) => old.remove());
  const box = document.createElement("div");
  box.className = "ledger-sum";
  document.body.appendChild(box);
  let timer = 0;

  const selected = () => {
    const holder = document.querySelector('[class*="st-key-ledger_"] .stDataFrame');
    if (!holder || !holder.contains(document.activeElement)) return "";
    const data = new DataTransfer();
    window.dispatchEvent(
      new ClipboardEvent("copy", { clipboardData: data, bubbles: true, cancelable: true })
    );
    return data.getData("text/plain");
  };

  const show = () => {
    if (window.__ledgerSumRun !== run) return stop();
    const cells = selected().split(/[\t\n]/);
    const numbers = cells
      .map((cell) => cell.trim())
      .filter((cell) => /^-?\d[\d,]*(\.\d+)?$/.test(cell))
      .map((cell) => Number(cell.replace(/,/g, "")));
    if (cells.length < 2 || !numbers.length) { box.textContent = ""; return; }
    const { labels } = component.data;
    const sum = numbers.reduce((a, b) => a + b, 0);
    const text = (value) => value.toLocaleString("en-US", { maximumFractionDigits: 2 });
    box.textContent = [
      labels.sum + " " + text(sum),
      labels.average + " " + text(sum / numbers.length),
      labels.count + " " + numbers.length,
    ].join("   ·   ");
  };
  // The selection changes with the mouse or the keyboard; look once it has settled.
  const later = () => { clearTimeout(timer); timer = setTimeout(show, 60); };
  const events = ["pointerup", "keyup"];
  events.forEach((type) => document.addEventListener(type, later, true));
  const stop = () => {
    clearTimeout(timer);
    events.forEach((type) => document.removeEventListener(type, later, true));
    box.remove();
  };
  return stop;
}
"""
selection_totals = st.components.v2.component("ledger_selection_totals", js=SELECTION_JS)
TABLE_TOP = 208  # pixels taken by the navigation bar and the two rows above the table

# ---------------------------------------------------------------- data + filters

# An admin works on the whole ledger, a team manager on their team's part of it.
# Everything below uses this already-limited set.
users = db.load_users()
entries = access.visible_entries(account, db.load_entries(), users)
cycles = sorted(entries["cycle"].unique(), key=db.cycle_sort_key, reverse=True)
people = access.visible_names(account, users)
if people is None:
    people = users["name"].tolist()
contents = db.list_contents()
# The admin sets the active cycle. A manager works only in it: their new records go in
# it and every other cycle is read-only for them. The admin's new records go in it or
# the one after.
new_cycles = db.new_entry_cycles()
active_cycle = new_cycles[0]
cycle_choices = new_cycles if admin else [active_cycle]
# The running balance covers everyone's money, so only an admin sees it.
ledger_columns = LEDGER_COLUMNS if admin else [c for c in LEDGER_COLUMNS if c != "balance"]

# ---------------------------------------------------------------- header + filters

# The table is the page. Above it are one slim row with the title, the buttons and the
# totals, and one row with a filter for each column and the sort order; the table takes
# all the height that is left.
st.html(
    """<style>
    .stMainBlockContainer {padding: 3.75rem 1.5rem 0 1.5rem;}
    .st-key-viewport_height, .st-key-ledger_scroll, .st-key-ledger_merge,
    .st-key-ledger_sum {display: none;}
    .ledger-sum {
        position: fixed; right: 1.6rem; bottom: 0.5rem; z-index: 5; pointer-events: none;
        font-size: 0.85rem; font-variant-numeric: tabular-nums; opacity: 0.85;
    }
    .ledger-merged {position: absolute; overflow: hidden; pointer-events: none; z-index: 1;}
    .ledger-merged > div {
        position: absolute; display: flex; align-items: center; box-sizing: border-box;
        padding: 0 8px; overflow: hidden; white-space: nowrap; font-size: 0.875rem;
        background: var(--merged-bg); color: var(--merged-text);
    }
    .st-key-ledger_bar h3 {padding: 0;}
    /* The table's own hover toolbar sits inside its top-right corner, not over the filters. */
    .stMainBlockContainer [data-testid="stElementToolbar"] {top: 0.2rem; right: 1rem;}
    .st-key-ledger_bar p {margin: 0;}
    </style>"""
)

with st.container(key="ledger_bar"):
    title_col, save_col, import_col, export_col, totals_col = st.columns(
        [3, 1.6, 1.9, 1.7, 5], vertical_alignment="center"
    )

f_cycle, f_date, f_name, f_content, f_income, f_outcome, f_extra, f_sort = st.columns(
    [1.6, 2, 1.3, 1.4, 1, 1, 1.2, 1.6]
)
hidden = dict(label_visibility="collapsed")
# One cycle is shown at a time, starting on the active one; the arrows step to the cycle
# before or after it. The key holds the active cycle, so the page follows it when the
# admin moves on to the next one.
steps = sorted(set(cycles) | {active_cycle}, key=db.cycle_sort_key)
cycle_state = f"shown_cycle_{active_cycle}"
if st.session_state.get(cycle_state) not in steps:
    st.session_state[cycle_state] = active_cycle
shown_cycle = st.session_state[cycle_state]
at = steps.index(shown_cycle)


def step_cycle(by: int) -> None:
    st.session_state[cycle_state] = steps[at + by]


with f_cycle.container(
    horizontal=True, horizontal_alignment="distribute", vertical_alignment="center", gap=None,
    key="cycle_steps",
):
    st.button(
        "",
        icon=":material/chevron_left:",
        key="cycle_previous",
        help=tr("Previous cycle"),
        type="tertiary",
        disabled=at == 0,
        on_click=step_cycle,
        args=(-1,),
    )
    st.markdown(f"**{shown_cycle}**")
    st.button(
        "",
        icon=":material/chevron_right:",
        key="cycle_next",
        help=tr("Next cycle"),
        type="tertiary",
        disabled=at == len(steps) - 1,
        on_click=step_cycle,
        args=(1,),
    )
sel_cycles = [shown_cycle]
sel_dates = f_date.date_input(
    tr("Date"), value=(), format=DATE_FORMAT, help=tr("One day and later, or a first and last day."), **hidden
)
name_choices = people + ([filters.NO_NAME] if (entries["name"] == "").any() else [])
sel_people = f_name.multiselect(
    tr("Name"), name_choices, format_func=tr, placeholder=tr("Name: all"), **hidden
)
sel_contents = f_content.multiselect(
    tr("Content"), sorted(entries["content"].unique()), placeholder=tr("Content: all"), **hidden
)
sel_income = f_income.text_input(tr("Income"), placeholder=tr("Income"), help=tr(filters.AMOUNT_HELP), **hidden)
sel_outcome = f_outcome.text_input(
    tr("Outcome"), placeholder=tr("Outcome"), help=tr(filters.AMOUNT_HELP), **hidden
)
sel_extra = f_extra.text_input(tr("Extra"), placeholder=tr("Extra contains"), **hidden)
sel_sort = f_sort.selectbox(tr("Sort"), list(filters.SORTS), format_func=tr, **hidden)

chosen = dict(
    cycles=sel_cycles,
    dates=tuple(sel_dates) if isinstance(sel_dates, (tuple, list)) else (sel_dates,),
    names=sel_people,
    contents=sel_contents,
    income=sel_income,
    outcome=sel_outcome,
    extra=sel_extra,
    sort=sel_sort,
)
try:
    view = filters.apply(entries, **chosen)
except ValueError as err:
    st.warning(str(err))
    view = filters.apply(entries, **{**chosen, "income": "", "outcome": ""})
view["preview"] = view["screenshot"].map(screenshot_preview).fillna(ADD_IMAGE_HINT)
has_screenshots = (view["screenshot"] != "").any()
# A different selection is a different table: unsaved edits belong to the rows of the
# old one, so the grid starts afresh.
view_key = f"{st.session_state.get('ledger_no', 0)}_{zlib.crc32(repr(chosen).encode())}"

HELP = "\n\n".join(
    [
        tr(
            "Type a new entry in the empty bottom row, double-click a cell to change it, or "
            "tick a row and press the bin icon to delete it."
        ),
        tr(
            "Rows that follow each other with the same cycle, date and content show those "
            "three only once, like a merged cell. An empty cell there means the same as "
            "above; type in it to give that row its own value."
        ),
        tr(
            "Changes are saved by themselves. A new row is saved once it has a content and "
            "an income or outcome; if something is missing or wrong, a note at the top right "
            "says what. Deleting rows asks you to confirm with the Delete button."
        ),
        tr(
            "Name and Content are picked from the Users and Contents pages. A new entry goes "
            "in the active cycle, {0}, or the one after; set the active cycle on the Settings "
            "page. Balance is the starting balance (set on the Settings page) plus the "
            "running total of income − outcome.",
            active_cycle,
        )
        if admin
        else tr(
            "Name is one of your team's members; Content is picked from the list the admin "
            "keeps. You can add, change and delete records only in the active cycle, {0}, "
            "which the admin sets; other cycles are read-only.",
            active_cycle,
        ),
        tr(
            "Click a row's Screenshot cell to pick the image that proves it; the picture "
            "then shows in that cell."
        ),
        tr(
            "The row above the table filters each column and sets the order. One cycle is "
            "shown at a time, starting on the active one; the arrows step to the cycle before "
            "or after it."
        ),
    ]
)

totals = [
    tr("Income {0}", fmt(view["income"].sum())),
    tr("Outcome {0}", fmt(view["outcome"].sum())),
]
if admin:
    balance = entries["balance"].iloc[-1] if len(entries) else db.get_starting_balance()
    totals.append(tr("Balance {0}", fmt(balance)))
else:
    totals.append(tr("Net {0}", fmt(view["income"].sum() - view["outcome"].sum())))
totals = " · ".join(totals)

title_col.subheader(tr("Finances") if admin else tr("Team {0} records", account['team']), help=HELP)
# Holds the totals, or the note saying why the latest change is not saved yet.
status_box = totals_col.empty()

# The browser reports how tall its window is, so the table can fill what is left of it.
window_height = viewport_height(on_height_change=lambda: None, key="viewport_height").height
table_height = max(300, int(window_height or 800) - TABLE_TOP)

# ---------------------------------------------------------------- ledger

if admin and not people:
    st.info(tr(
        "There are no users yet. Add one on the Users page, then pick them in the Name column.",
    ))
    st.page_link("views/users.py", label=tr("Go to Users"), icon=":material/group:")

# A manager works only in the active cycle. Any other cycle is closed for them, so its
# table can be read but not typed in: no new rows, no changes, no deleting.
closed = not admin and shown_cycle != active_cycle
if closed:
    st.caption(
        tr(
            ":material/lock: Cycle {0} is closed, so its records can only be read. New "
            "records go in the active cycle, {1}.",
            shown_cycle,
            active_cycle,
        )
    )

edited = st.data_editor(
    # An amount of 0 is shown as an empty cell, and so are a cycle, date and content
    # that repeat the row above, which makes them read as one merged cell.
    merge_repeats(blank_zeros(view)),
    key=f"ledger_{view_key}",
    hide_index=True,
    width="stretch",
    height=table_height,
    num_rows="fixed" if closed else "dynamic",
    row_height=64 if has_screenshots else None,  # room for the thumbnails
    placeholder="",  # empty cells stay blank, as in a spreadsheet
    column_order=[*ledger_columns, "preview"],
    disabled=True
    if closed
    else (["balance", "preview"] if admin else ["balance", "preview", "cycle"]),
    column_config={
        "balance": st.column_config.NumberColumn(tr("Balance"), **MONEY),
        "cycle": st.column_config.SelectboxColumn(
            tr("Cycle"),
            # The grid shows a cell as empty unless its value is one of the options, so
            # the cycles of the older rows are listed too, after the ones a new entry
            # may use. Saving refuses any other cycle for a new entry.
            options=cycle_choices + [c for c in cycles if c not in cycle_choices],
            default=cycle_choices[0] if cycle_choices else None,
            help=tr("A new entry can only go in {0}.", ' or '.join(new_cycles))
            if admin
            else tr("Set by the admin. New entries go in {0}.", active_cycle),
        ),
        "date": st.column_config.DateColumn(
            tr("Date"), format=DATE_FORMAT, default=date.today()
        ),
        "name": st.column_config.SelectboxColumn(tr("Name"), options=people),
        "content": st.column_config.SelectboxColumn(
            tr("Content"), options=contents, help=tr(
                "Contents are managed by the admin on the Contents page.",
            )
        ),
        "income": st.column_config.NumberColumn(tr("Income"), min_value=0.0, **MONEY),
        "outcome": st.column_config.NumberColumn(tr("Outcome"), min_value=0.0, **MONEY),
        "extra": st.column_config.TextColumn(tr("Extra")),
        "preview": st.column_config.ImageColumn(
            SCREENSHOT_COLUMN,
            help=tr("Click a cell to pick, replace or remove the image that proves the entry."),
        ),
    },
)



scroll_to_bottom(
    data={
        "key": view_key,
        "keep": st.session_state.get("ledger_keep_scroll") == st.session_state.get("ledger_no", 0),
    },
    key="ledger_scroll",
)


def pending_changes(edited: pd.DataFrame) -> tuple[list[dict], dict[int, dict], list[int]]:
    """What the grid holds that is not saved yet: new rows, changed rows by id, deleted ids."""
    original = view.set_index("id")
    merged = dict(zip(view["id"].astype(int), repeats(view)))
    kept_ids = set(edited["id"].dropna().astype(int))
    deleted = [i for i in original.index if i not in kept_ids]
    added, updated = [], {}
    for row in edited.to_dict("records"):
        for amount in ("income", "outcome"):  # an empty amount cell means 0
            if pd.isna(row[amount]):
                row[amount] = 0.0
        if pd.isna(row["id"]):
            added.append(row)
            continue
        before = original.loc[int(row["id"])]
        if merged[int(row["id"])]:
            # These cells were shown empty because they repeat the row above. Still
            # empty means untouched, so the row keeps its own saved values.
            for column in MERGED:
                if pd.isna(row[column]):
                    row[column] = before[column]
        if any(
            not (pd.isna(row[c]) and pd.isna(before[c])) and row[c] != before[c]
            for c in db.COLUMNS
        ):
            updated[int(row["id"])] = row
    return added, updated, deleted


def merged_groups(edited: pd.DataFrame) -> list[dict]:
    """Runs of rows, as the grid holds them now, with the same cycle, date and content."""
    original = view.set_index("id")
    merged = dict(zip(view["id"].astype(int), repeats(view)))
    keys = []
    for row in edited.to_dict("records"):
        if not pd.isna(row["id"]) and merged[int(row["id"])]:
            # A cell shown empty because it repeats the row above holds the saved value.
            before = original.loc[int(row["id"])]
            row = {**row, **{c: before[c] for c in MERGED if pd.isna(row[c])}}
        values = [row[c] for c in MERGED]
        keys.append(
            None
            if any(pd.isna(v) or v == "" for v in values)
            else (row["cycle"], pd.Timestamp(row["date"]).strftime(DATE_STRF), row["content"])
        )
    groups, start = [], 0
    for i in range(1, len(keys) + 1):
        if i == len(keys) or keys[i] != keys[start] or keys[start] is None:
            if i - start > 1:
                groups.append({"start": start, "rows": i - start, "text": list(keys[start])})
            start = i
    return groups


selection_totals(
    data={"labels": {"sum": tr("Sum"), "average": tr("Average"), "count": tr("Count")}},
    key="ledger_sum",
)
merged_cells(
    data={
        "groups": merged_groups(edited),
        "rowHeight": 64 if has_screenshots else 35,
        # Where Cycle, Date and Content are among the grid's columns; 0 is the row markers.
        "columns": [1 + ledger_columns.index(c) for c in MERGED],
        "markers": not closed,
    },
    key="ledger_merge",
)


def reset_ledger() -> None:
    """Give the grid a fresh state: clears edits and the selected cell."""
    st.session_state["ledger_no"] = st.session_state.get("ledger_no", 0) + 1


@st.dialog(tr("Screenshot"), on_dismiss=reset_ledger)
def screenshot_dialog(entry_id: int) -> None:
    row = entries.set_index("id").loc[entry_id]
    if not admin and row["cycle"] != db.get_active_cycle():
        st.info(tr("Cycle {0} is closed, so this record cannot be changed.", row['cycle']))
        if row["screenshot"] and db.screenshot_path(row["screenshot"]).exists():
            st.image(str(db.screenshot_path(row["screenshot"])))
        return
    income = f"+{fmt(row['income'])}" if row["income"] else ""
    outcome = f"−{fmt(row['outcome'])}" if row["outcome"] else ""
    parts = [row["date"].strftime(DATE_STRF), row["name"], row["content"], income, outcome]
    st.caption(" · ".join(part for part in parts if part))

    current = row["screenshot"]
    upload = st.file_uploader(
        tr("Replace with another image") if current else tr("Pick the image that proves this entry"),
        type=["png", "jpg", "jpeg", "webp", "gif"],
    )
    st.caption(tr("Or paste an image from the clipboard: Ctrl+V (⌘V on a Mac)."))
    pasted = screenshot_paste(on_pasted_change=lambda: None, key="shot_paste").pasted
    image = None
    if upload is not None:
        image = upload.getvalue()
    elif pasted:
        try:
            image = base64.b64decode(pasted["image"].split(",", 1)[1])
        except (IndexError, ValueError):
            st.error(tr("The pasted clipboard content is not an image."))
    if image is not None:
        try:
            db.set_screenshot(entry_id, image)
        except ValueError as err:
            st.error(str(err))
        else:
            reset_ledger()
            st.toast(tr("Screenshot saved"))
            st.rerun()

    if current and db.screenshot_path(current).exists():
        st.image(str(db.screenshot_path(current)))
        if st.button(tr("Remove screenshot")):
            db.remove_screenshot(entry_id)
            reset_ledger()
            st.toast(tr("Screenshot removed"))
            st.rerun()


@st.dialog(tr("Import from Excel"), width="large")
def import_dialog(unsaved: bool) -> None:
    st.caption(
        tr(
            "Pick an .xlsx file with a row of column names: Cycle, Date, Name, Content, Income, "
            "Outcome, Extra. Date and Content are required; Name can be left empty, and that "
            "content is then set to allow entries without a name. Every row needs an income or an "
            "outcome above 0. A Balance column is ignored because balance is calculated. Leave "
            "Cycle empty to use the month of the date. Dates can be in any common format "
            "(03/05/2026, 05/03/2026, 2026-05-03, 3 May 2026…). A cell merged down several rows "
            "counts for each of those rows.",
        )
    )
    upload = st.file_uploader(tr("Excel file"), type=["xlsx", "xlsm"])
    if upload is None:
        return
    data = upload.getvalue()
    try:
        sheets = excel_import.sheet_names(data)
        sheet = st.selectbox(tr("Sheet"), sheets) if len(sheets) > 1 else sheets[0]
        table = excel_import.read_sheet(data, sheet)
    except ValueError as err:
        st.error(str(err))
        return
    # Text dates like 04/05/2026 can be read two ways; ask when the sheet does not settle it.
    dayfirst, either = excel_import.date_order(table["date"])
    if either:
        order = st.radio(
            tr("Some dates could be read two ways, like 04/05/2026. They are:"),
            [False, True],
            format_func=lambda day_first: tr("Day first (DD/MM/YYYY)")
            if day_first
            else tr("Month first (MM/DD/YYYY)"),
            index=0 if not dayfirst else 1,
            horizontal=True,
        )
        dayfirst = bool(order)
    known = (db.list_users(), db.list_contents(), entries, dayfirst)
    result = excel_import.check(table, *known)

    # Names and contents that are not in the lists but look like a typo of one that is:
    # ask what to do, then check again with the answers.
    ADD_NEW = "Add as new"
    use = {"user": {}, "content": {}}
    look_alike = [("user", result.similar_users), ("content", result.similar_contents)]
    if result.similar_users or result.similar_contents:
        st.warning(
            tr(
                "Some values are not in your lists but look like ones that are. Choose what each "
                "one should be.",
            )
        )
        for kind, similar in look_alike:
            for value, alike in similar.items():
                choice = st.selectbox(
                    tr("User \"{0}\" in the file", value)
                    if kind == "user"
                    else tr("Content \"{0}\" in the file", value),
                    [*alike, ADD_NEW],
                    format_func=lambda option, value=value, kind=kind: (
                        (
                            tr("Add \"{0}\" as a new user", value)
                            if kind == "user"
                            else tr("Add \"{0}\" as a new content", value)
                        )
                        if option == ADD_NEW
                        else tr("Use existing: {0}", option)
                    ),
                    key=f"import_{kind}_{value}",
                )
                if choice != ADD_NEW:
                    use[kind][value] = choice
        if use["user"] or use["content"]:
            result = excel_import.check(
                table, *known, use_users=use["user"], use_contents=use["content"]
            )
    if not result.rows and not result.errors:
        st.info(tr("This sheet has no rows to import."))
        return

    if result.errors:
        st.error(
            tr(
                "{0} row(s) cannot be imported. Fix them in the file and pick it again; nothing "
                "is imported until every row is valid.",
                len(result.errors),
            )
            + "\n\n"
            + "\n".join(f"- {error}" for error in result.errors[:20])
            + (
                "\n- " + tr("… and {0} more", len(result.errors) - 20)
                if len(result.errors) > 20
                else ""
            )
        )
    skip = bool(result.duplicates) and st.checkbox(
        tr("Skip {0} row(s) that are already in the ledger", len(result.duplicates)), value=True
    )
    rows = [r for i, r in enumerate(result.rows) if not (skip and i in set(result.duplicates))]
    used_names = {r["name"] for r in rows}
    used_contents = {r["content"] for r in rows}
    new_users = [u for u in result.new_users if u in used_names]
    new_contents = [c for c in result.new_contents if c in used_contents]
    if new_users:
        st.warning(tr("New users that will be added: ") + ", ".join(new_users))
    if new_contents:
        st.warning(tr("New contents that will be added: ") + ", ".join(new_contents))
    if unsaved:
        st.warning(tr("The table has unsaved changes. Importing will discard them."))

    if rows:
        preview = pd.DataFrame(rows)[db.COLUMNS]
        preview["date"] = pd.to_datetime(preview["date"])
        st.dataframe(
            blank_zeros(preview),
            hide_index=True,
            height=min(36 * (len(preview) + 1) + 4, 320),
            column_config={
                "cycle": tr("Cycle"),
                "date": st.column_config.DateColumn(tr("Date"), format=DATE_FORMAT),
                "name": tr("Name"),
                "content": tr("Content"),
                "income": st.column_config.NumberColumn(tr("Income"), **MONEY),
                "outcome": st.column_config.NumberColumn(tr("Outcome"), **MONEY),
                "extra": tr("Extra"),
            },
        )
    label = tr("Import {0} row(s)", len(rows)) if rows else tr("Nothing to import")
    if st.button(label, type="primary", disabled=bool(result.errors) or not rows):
        try:
            db.import_entries(rows)
        except ValueError as err:
            st.error(str(err))
        else:
            reset_ledger()
            st.toast(tr("Imported {0} row(s) from Excel", len(rows)))
            st.rerun()


def save_changes(added: list[dict], updated: dict[int, dict], deleted: list[int]) -> list[int]:
    """Write the grid's unsaved changes. Returns the ids given to the new rows, in order."""
    # Checked against the data as it is now, not as it was when the page was drawn.
    now_users = db.load_users()
    visible_now = access.visible_entries(account, db.load_entries(), now_users)
    saved_cycles = dict(zip(visible_now["id"].astype(int), visible_now["cycle"]))
    allowed_cycles = db.new_entry_cycles()
    # An empty Cycle cell means the active cycle for a new row, no change for an old one.
    # A manager's new rows get the active cycle whatever the grid held.
    added = [
        {**row, "cycle": allowed_cycles[0]}
        if not admin or pd.isna(row["cycle"]) or not row["cycle"]
        else row
        for row in added
    ]
    updated = {
        entry_id: (
            {**row, "cycle": saved_cycles.get(entry_id, "")}
            if pd.isna(row["cycle"]) or not row["cycle"]
            else row
        )
        for entry_id, row in updated.items()
    }
    access.check_ledger_changes(
        account,
        now_users,
        set(saved_cycles),
        added,
        updated,
        deleted,
        cycles=saved_cycles,
        active=allowed_cycles[0],
    )
    access.check_new_entry_cycles(added, allowed_cycles)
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
            st.error(tr(
                "This row could not be saved, so no screenshot can be added yet. {0}",
                err,
            ))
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

# ---------------------------------------------------------------- saving

def incomplete(row: dict) -> str:
    """What a new row still needs before it is worth saving; empty when it is ready."""
    missing = []
    if pd.isna(row["content"]) or not row["content"]:
        missing.append(tr("pick a content"))
    if not ((row["income"] or 0) > 0 or (row["outcome"] or 0) > 0):
        missing.append(tr("enter an income or outcome"))
    return f" {tr('and')} ".join(missing)


# Changes save themselves. Three things hold a save back, and each says so in the bar:
# a new row that is not filled in yet, a value that is refused, and deleted rows, which
# wait for the Delete button because a deletion cannot be undone.
note, problem = "", False
if deleted:
    rows = plural(len(deleted), "{0} row", "{0} rows")
    note = tr("{0} marked for deletion. Press Delete to confirm.", rows)
    if save_col.button(tr("Delete {0}", rows), type="primary", width="stretch"):
        try:
            save_changes(added, updated, deleted)
        except ValueError as err:
            note, problem = str(err), True
        else:
            reset_ledger()
            st.toast(tr("Deleted {0}", rows))
            st.rerun()
elif added or updated:
    waiting = next((need for row in added if (need := incomplete(row))), "")
    if waiting:
        note = tr("New row not saved yet: {0}.", waiting)
    else:
        try:
            save_changes(added, updated, [])
        except ValueError as err:
            note, problem = tr("Not saved: {0}", err), True
        else:
            if not added:
                # An edit in the middle of the table: stay there instead of jumping down.
                st.session_state["ledger_keep_scroll"] = st.session_state.get("ledger_no", 0) + 1
            reset_ledger()
            st.session_state.pop("ledger_alert", None)
            st.toast(tr("Saved"), icon=":material/check:")
            st.rerun()

if note:
    status_box.caption(f":{'red' if problem else 'orange'}[{note}]", text_alignment="right")
    if problem and st.session_state.get("ledger_alert") != note:
        st.session_state["ledger_alert"] = note  # one pop-up per problem, not per keystroke
        st.toast(note, icon=":material/error:")
else:
    status_box.caption(totals, text_alignment="right")

if admin and import_col.button(tr("Import from Excel"), width="stretch"):
    import_dialog(bool(added or updated or deleted))

export_col.download_button(
    tr("Download CSV"),
    view[ledger_columns]
    .assign(date=view["date"].map(lambda d: d.strftime(DATE_STRF)))
    .to_csv(index=False)
    .encode("utf-8-sig"),
    file_name="ledger.csv",
    mime="text/csv",
    width="stretch",
)
