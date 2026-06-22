"""Read ledger rows from an Excel workbook and check them before they are imported."""

from __future__ import annotations

import difflib
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import dateutil.parser
import openpyxl
import pandas as pd

import db
from i18n import tr

# Column headers accepted in the sheet (compared in lower case), per ledger field.
# "balance" is calculated by the app, so a Balance column is ignored like any other.
HEADERS = {
    "cycle": ("cycle", "calc cycle"),
    "date": ("date",),
    "name": ("name", "user", "person"),
    "content": ("content",),
    "income": ("income",),
    "outcome": ("outcome", "expense"),
    "extra": ("extra", "note", "notes"),
}
REQUIRED = ("date", "content")


@dataclass
class Checked:
    """The outcome of checking a sheet: rows ready to import, and what is in the way."""

    rows: list[dict] = field(default_factory=list)  # cleaned, in sheet order
    errors: list[str] = field(default_factory=list)  # "Row 5: ..." using Excel row numbers
    new_users: list[str] = field(default_factory=list)
    new_contents: list[str] = field(default_factory=list)
    duplicates: list[int] = field(default_factory=list)  # indexes into rows already in the ledger
    # New values that look like a typo of something in the lists: value -> look-alikes.
    similar_users: dict[str, list[str]] = field(default_factory=dict)
    similar_contents: dict[str, list[str]] = field(default_factory=dict)


HEADER_SEARCH_ROWS = 30  # a title or blank rows may sit above the column names
AMOUNTS = ("income", "outcome")


def _open(data: bytes):
    try:
        # data_only: read what a formula cell shows, not the formula.
        return openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception as err:  # openpyxl raises several unrelated types for a bad file
        raise ValueError(tr("This file could not be read as an Excel workbook (.xlsx).")) from err


def sheet_names(data: bytes) -> list[str]:
    return _open(data).sheetnames


def _columns(cells) -> dict[str, int]:
    """Ledger field -> position, for a row of cells that may be the header row."""
    found: dict[str, int] = {}
    for position, cell in enumerate(cells):
        key = "" if cell is None else " ".join(str(cell).split()).lower()
        for name, accepted in HEADERS.items():
            if key in accepted and name not in found:
                found[name] = position
    return found


def read_sheet(data: bytes, sheet: str | int = 0) -> pd.DataFrame:
    """The sheet's ledger columns, renamed to field names. Index = Excel row number.

    The header row is the first row that names the required columns. A cell merged down
    several rows (one name, date or cycle for a group of rows) counts for each of them.
    """
    book = _open(data)
    ws = book.worksheets[sheet] if isinstance(sheet, int) else book[sheet]
    grid = [list(row) for row in ws.iter_rows(values_only=True)]

    header_at, found = None, {}
    for at, cells in enumerate(grid[:HEADER_SEARCH_ROWS]):
        columns = _columns(cells)
        if all(name in columns for name in REQUIRED):
            header_at, found = at, columns
            break
        if len(columns) > len(found):
            found = columns  # the closest thing to a header, for the error message
    if header_at is None:
        missing = [name for name in REQUIRED if name not in found]
        raise ValueError(
            tr(
                "The sheet needs a row with the column names. Missing: {0}. Accepted "
                "columns: Cycle, Date, Name, Content, Income, Outcome, Extra.",
                ", ".join(tr(name.capitalize()) for name in missing),
            )
        )

    # Rows that hold nothing of their own are skipped, even inside a merged block.
    empty = [all(db._blank(v) for v in cells) for cells in grid]
    amount_columns = {found[name] for name in AMOUNTS if name in found}
    for merged in ws.merged_cells.ranges:
        column = merged.min_col - 1
        # An amount merged over several rows is one amount, not one per row.
        if merged.min_row - 1 <= header_at or column in amount_columns:
            continue
        value = grid[merged.min_row - 1][column]
        for row in range(merged.min_row, merged.max_row):  # the rows below the first
            grid[row][column] = value

    rows = {
        at + 1: {name: cells[position] for name, position in found.items()}
        for at, cells in enumerate(grid)
        if at > header_at and not empty[at]
    }
    table = pd.DataFrame.from_dict(rows, orient="index", columns=list(found), dtype=object)
    for name in HEADERS:
        if name not in table:
            table[name] = None
    table = table[list(HEADERS)]
    # A row can still be empty in the ledger's columns when only other columns are filled.
    return table[~table.apply(lambda row: all(db._blank(v) for v in row), axis=1)]


_NUMERIC_DATE = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})(\D.*)?$")
_EXCEL_EPOCH = datetime(1899, 12, 30)  # day 0 of Excel's date numbers


def _is_date(value) -> bool:
    return isinstance(value, (datetime, date, pd.Timestamp))


def date_order(values) -> tuple[bool, bool]:
    """How to read text dates like 04/05/2026: (day first?, could it be either?).

    A value such as 25/12/2026 or 12/25/2026 settles it for the whole column. When every
    date fits both ways the answer is month first, as the app shows dates, and flagged.
    """
    day_first = month_first = seen = False
    for value in values:
        match = None if _is_date(value) or db._blank(value) else _NUMERIC_DATE.match(str(value).strip())
        if not match:
            continue
        seen = True
        day_first |= int(match[1]) > 12
        month_first |= int(match[2]) > 12
    if day_first:
        return True, False
    return False, seen and not month_first


def _cycle(value):
    """A cycle in any common spelling, as MM/YYYY.

    Excel turns a typed 12/2026 into a date; people also write 5/2026, 2026-12, 12.2026,
    12/26 or Dec 2026.
    """
    if _is_date(value):
        return f"{value.month:02d}/{value.year}"
    if db._blank(value):
        return None
    text = str(value).strip()
    if m := re.fullmatch(r"(\d{1,2})\s*[/.\- ]\s*(\d{4})", text):
        month, year = int(m[1]), int(m[2])
    elif m := re.fullmatch(r"(\d{4})\s*[/.\- ]\s*(\d{1,2})", text):
        month, year = int(m[2]), int(m[1])
    elif m := re.fullmatch(r"(\d{1,2})\s*[/.\-]\s*(\d{2})", text):
        month, year = int(m[1]), 2000 + int(m[2])
    elif re.search(r"[A-Za-z]", text):
        try:
            parsed = dateutil.parser.parse(text, default=datetime(2000, 1, 1))
        except (ValueError, OverflowError):
            return text
        month, year = parsed.month, parsed.year
    else:
        return text  # reported as an invalid cycle
    return f"{month:02d}/{year}"


def _date(value, dayfirst: bool = False):
    """A date in any common form: Excel dates and date numbers, 2026-05-03, 03/05/2026,
    05/03/2026, 3.5.26, 20260503, 3 May 2026, May 3, 2026 - with or without a time."""
    if _is_date(value) or db._blank(value):
        return value
    text = str(value).strip()
    try:
        if re.fullmatch(r"\d+(\.\d+)?", text):
            number = float(text)
            if re.fullmatch(r"(19|20)\d{6}", text):
                return datetime.strptime(text, "%Y%m%d").date()
            if 18264 <= number < 73051:  # Excel's date numbers for 1950 to 2099
                return (_EXCEL_EPOCH + timedelta(days=int(number))).date()
            raise ValueError
        if re.match(r"\d{4}\D", text):  # the year comes first: 2026-05-03, 2026/5/3
            return dateutil.parser.parse(text, yearfirst=True, dayfirst=False).date()
        # dayfirst is a preference: 25/12/2026 and 12/25/2026 are both understood either way.
        return dateutil.parser.parse(text, dayfirst=dayfirst).date()
    except (ValueError, OverflowError):
        raise ValueError(tr("Date {0!r} is not a date", text)) from None


def _amount(value, label: str):
    """A number, however it is written: 1000, 1,000.50, 1.000,50, 1 000, $1,000, 40 USD."""
    if db._blank(value):
        return 0
    if not isinstance(value, str):
        try:
            return float(value)
        except (ValueError, TypeError):
            raise ValueError(tr("{0} {1!r} is not a number", label, value)) from None
    text = re.sub(r"[^\d,.\-()]", "", value)
    negative = text.startswith("-") or (text.startswith("(") and text.endswith(")"))
    text = re.sub(r"[\-()]", "", text)
    if "," in text and "." in text:
        # The separator that comes last is the decimal one.
        decimal = "," if text.rfind(",") > text.rfind(".") else "."
        text = text.replace("." if decimal == "," else ",", "").replace(decimal, ".")
    elif "," in text:
        # 1,000 and 1,000,000 are thousands; 12,5 and 12,50 are decimals.
        text = text.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3})+", text) else text.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3}){2,}", text):
        text = text.replace(".", "")  # 1.000.000
    try:
        number = float(text)
    except ValueError:
        raise ValueError(tr("{0} {1!r} is not a number", label, value)) from None
    return -number if negative else number


SIMILARITY = 0.75  # how alike two spellings must be to be shown as a possible typo


def look_alikes(value: str, known: list[str]) -> list[str]:
    """The entries of `known` that `value` may be a misspelling of, most alike first."""
    by_key = {name.casefold(): name for name in known}
    close = difflib.get_close_matches(value.casefold(), list(by_key), n=3, cutoff=SIMILARITY)
    return [by_key[key] for key in close]


def check(
    table: pd.DataFrame,
    users: list[str],
    contents: list[str],
    existing: pd.DataFrame,
    dayfirst: bool | None = None,
    name_optional: set[str] | frozenset[str] = frozenset(),
    use_users: dict[str, str] | None = None,
    use_contents: dict[str, str] | None = None,
) -> Checked:
    """Validate every row. Names and contents not yet in the lists are reported as new.

    name_optional is db.name_optional_contents(): the contents whose rows may have no name.

    A new name or content that looks like a typo of a known one is listed in
    similar_users / similar_contents. use_users / use_contents say what to do about
    those: they map a spelling in the sheet to the known value to use in its place.

    dayfirst says how to read text dates like 04/05/2026; None works it out from the sheet.
    """
    result = Checked()
    if dayfirst is None:
        dayfirst, _ = date_order(table["date"])
    known_users = {u.casefold(): u for u in users}
    known_contents = {c.casefold(): c for c in contents}
    new_users: dict[str, str] = {}
    new_contents: dict[str, str] = {}

    use_users = {k.casefold(): v for k, v in (use_users or {}).items()}
    use_contents = {k.casefold(): v for k, v in (use_contents or {}).items()}

    def spelled(value: str, known: dict[str, str], new: dict[str, str], use: dict[str, str]) -> str:
        key = value.casefold()
        return known.get(key) or use.get(key) or new.setdefault(key, value)

    for number, row in table.iterrows():
        try:
            entry = db.clean_entry(
                {
                    "cycle": _cycle(row["cycle"]),
                    "date": _date(row["date"], dayfirst),
                    "name": row["name"],
                    "content": row["content"],
                    "income": _amount(row["income"], tr("Income")),
                    "outcome": _amount(row["outcome"], tr("Outcome")),
                    "extra": row["extra"],
                },
                set(name_optional),
            )
        except (ValueError, TypeError) as err:
            result.errors.append(tr("Row {0}: {1}", number, err))
            continue
        if entry["name"]:
            entry["name"] = spelled(entry["name"], known_users, new_users, use_users)
        if entry["content"]:
            entry["content"] = spelled(entry["content"], known_contents, new_contents, use_contents)
        result.rows.append(entry)

    result.new_users = list(new_users.values())
    result.new_contents = list(new_contents.values())
    result.similar_users = {
        new: alike for new in result.new_users if (alike := look_alikes(new, users))
    }
    result.similar_contents = {
        new: alike for new in result.new_contents if (alike := look_alikes(new, contents))
    }

    def key(e) -> tuple:
        return (e["cycle"], str(pd.Timestamp(e["date"]).date()), e["name"].casefold(),
                e["content"].casefold(), float(e["income"]), float(e["outcome"]), e["extra"])

    in_ledger = {key(e) for e in existing.to_dict("records")}
    result.duplicates = [i for i, e in enumerate(result.rows) if key(e) in in_ledger]
    return result
