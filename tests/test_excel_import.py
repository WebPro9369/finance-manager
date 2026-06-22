import io
from datetime import date, datetime

import openpyxl
import pandas as pd
import pytest

import db
import excel_import


def workbook(rows: list[dict], sheet: str = "Sheet1") -> bytes:
    buffer = io.BytesIO()
    pd.DataFrame(rows).to_excel(buffer, index=False, sheet_name=sheet)
    return buffer.getvalue()


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "test.db"
    db.add_user("An", p)
    db.add_content("Salary", p)
    return p


def checked(data: bytes, path):
    return excel_import.check(
        excel_import.read_sheet(data),
        db.list_users(path),
        db.list_contents(path),
        db.load_entries(path),
    )


def test_reads_rows_and_ignores_balance_and_unknown_columns(path):
    data = workbook(
        [
            {"Cycle": "12/2026", "Date": datetime(2026, 12, 1), "Name": "An", "Content": "Salary",
             "Income": 1000, "Outcome": 0, "Balance": 999, "Extra": "dec", "Other": "x"},
            {"Cycle": None, "Date": None, "Name": None, "Content": None,
             "Income": None, "Outcome": None, "Balance": None, "Extra": None, "Other": None},
            {"Cycle": None, "Date": "05/03/2026", "Name": "an", "Content": "salary",
             "Income": "1,250.50", "Outcome": None, "Balance": None, "Extra": None, "Other": None},
        ]
    )
    result = checked(data, path)
    assert result.errors == []
    assert result.rows == [
        dict(cycle="12/2026", date="2026-12-01", name="An", content="Salary", income=1000.0, outcome=0.0, extra="dec"),
        # empty cycle = month of the date; text dates are month first; names follow the lists' spelling
        dict(cycle="05/2026", date="2026-05-03", name="An", content="Salary", income=1250.5, outcome=0.0, extra=""),
    ]
    assert result.new_users == [] and result.new_contents == []


def test_cycle_typed_as_a_date_or_without_leading_zero(path):
    data = workbook(
        [
            {"calc cycle": datetime(2026, 12, 1), "date": "2026-12-05", "name": "An", "content": "Salary", "income": 1},
            {"calc cycle": "5/2026", "date": date(2026, 5, 9), "name": "An", "content": "Salary", "income": 1},
        ]
    )
    assert [r["cycle"] for r in checked(data, path).rows] == ["12/2026", "05/2026"]
    assert [r["date"] for r in checked(data, path).rows] == ["2026-12-05", "2026-05-09"]


def test_reports_new_names_and_contents_once(path):
    data = workbook(
        [
            {"Date": date(2026, 1, 1), "Name": "Binh", "Content": "Rent", "Outcome": 5},
            {"Date": date(2026, 1, 2), "Name": "binh", "Content": "rent", "Outcome": 5},
        ]
    )
    result = checked(data, path)
    assert result.new_users == ["Binh"] and result.new_contents == ["Rent"]
    assert [r["name"] for r in result.rows] == ["Binh", "Binh"]


def test_errors_name_the_excel_row(path):
    data = workbook(
        [
            {"Date": date(2026, 1, 1), "Name": "An", "Content": "Salary", "Income": 1},
            {"Date": None, "Name": "An", "Content": "Salary", "Income": 1},
            {"Date": "not a date", "Name": "An", "Content": "Salary", "Income": 1},
            {"Date": date(2026, 1, 1), "Name": "An", "Content": "Salary", "Income": -4},
            {"Date": date(2026, 1, 1), "Name": "An", "Content": "Salary", "Income": "abc"},
            {"Date": date(2026, 1, 1), "Name": None, "Content": "Salary", "Income": 1},
            {"Date": date(2026, 1, 1), "Name": None, "Content": "sent to DS", "Outcome": 9},
            {"Date": date(2026, 1, 1), "Name": "An", "Content": None, "Income": 1},
        ]
    )
    db.add_content("sent to DS", path, name_optional=True)
    result = checked(data, path)
    assert [r["name"] for r in result.rows] == ["An", "", ""]  # an import may leave the name out
    assert result.new_users == []
    assert [e.split(":")[0] for e in result.errors] == ["Row 3", "Row 4", "Row 5", "Row 6", "Row 9"]
    assert "Content is required" in result.errors[4]
    assert db.name_optional_contents(path) == {"sent to ds"}
    assert len(db.import_entries(result.rows, path)) == 3 and db.list_users(path) == ["An"]
    # the content of the row without a name now allows that, so the row can be edited later
    assert db.name_optional_contents(path) == {"sent to ds", "salary"}


def test_missing_required_column_and_bad_file():
    with pytest.raises(ValueError, match="Missing: Date"):
        excel_import.read_sheet(workbook([{"Name": "An", "Content": "Rent", "Income": 1}]))
    with pytest.raises(ValueError, match="Missing: Content"):
        excel_import.read_sheet(workbook([{"Name": "An", "Date": date(2026, 1, 1), "Income": 1}]))
    with pytest.raises(ValueError, match="could not be read"):
        excel_import.read_sheet(b"not a workbook")


def test_rows_already_in_the_ledger_are_flagged(path):
    db.add_entry(dict(cycle="01/2026", date=date(2026, 1, 1), name="An", content="Salary", income=10, outcome=0), path)
    data = workbook(
        [
            {"Date": date(2026, 1, 1), "Name": "An", "Content": "Salary", "Income": 10},
            {"Date": date(2026, 1, 1), "Name": "An", "Content": "Salary", "Income": 11},
        ]
    )
    assert checked(data, path).duplicates == [0]


def test_import_adds_entries_users_and_contents(path):
    rows = checked(
        workbook(
            [
                {"Date": date(2026, 1, 1), "Name": "Binh", "Content": "Rent", "Outcome": 5},
                {"Date": date(2026, 1, 2), "Name": "An", "Content": "Salary", "Income": 20},
            ]
        ),
        path,
    ).rows
    assert len(db.import_entries(rows, path)) == 2
    assert db.list_users(path) == ["An", "Binh"] and db.list_contents(path) == ["Rent", "Salary"]
    assert list(db.load_entries(path)["balance"]) == [-5, 15]


def test_import_is_all_or_nothing(path):
    good = dict(cycle="01/2026", date=date(2026, 1, 1), name="Binh", content="Rent", income=1, outcome=0)
    with pytest.raises(ValueError):
        db.import_entries([good, {**good, "income": -1}], path)
    assert db.load_entries(path).empty and db.list_users(path) == ["An"]


@pytest.mark.parametrize(
    "value, dayfirst, expected",
    [
        ("03/05/2026", True, date(2026, 5, 3)),
        ("03/05/2026", False, date(2026, 3, 5)),
        ("12/25/2026", True, date(2026, 12, 25)),  # cannot be day first
        ("25/12/2026", False, date(2026, 12, 25)),  # cannot be month first
        ("5/3/26", False, date(2026, 5, 3)),
        ("03.05.2026", True, date(2026, 5, 3)),
        ("03-05-2026", True, date(2026, 5, 3)),
        ("2026-05-03", True, date(2026, 5, 3)),
        ("2026/5/3", True, date(2026, 5, 3)),
        ("2026-05-03 14:30:00", True, date(2026, 5, 3)),
        ("05/03/2026 2:30 PM", False, date(2026, 5, 3)),
        ("20260503", True, date(2026, 5, 3)),
        ("3 May 2026", False, date(2026, 5, 3)),
        ("May 3, 2026", True, date(2026, 5, 3)),
        ("3-May-26", True, date(2026, 5, 3)),
        (46145, True, date(2026, 5, 3)),  # Excel's number for the date
        ("46145", True, date(2026, 5, 3)),
        (datetime(2026, 5, 3, 9, 0), True, datetime(2026, 5, 3, 9, 0)),
    ],
)
def test_date_formats(value, dayfirst, expected):
    assert excel_import._date(value, dayfirst) == expected


@pytest.mark.parametrize("value", ["soon", "32/13/2026", "2026-13-40", "12345678901"])
def test_not_a_date(value):
    with pytest.raises(ValueError, match="is not a date"):
        excel_import._date(value)


def test_date_order_is_worked_out_from_the_column():
    assert excel_import.date_order(["01/02/2026", "12/25/2026"]) == (False, False)
    assert excel_import.date_order(["01/02/2026", "25/12/2026"]) == (True, False)
    assert excel_import.date_order(["01/02/2026", "03/04/2026"]) == (False, True)
    assert excel_import.date_order([datetime(2026, 1, 2), "2026-01-02", "3 May 2026", None]) == (False, False)


def test_month_first_column_is_imported_month_first(path):
    data = workbook(
        [
            {"Date": "01/02/2026", "Name": "An", "Content": "Salary", "Income": 1},
            {"Date": "12/25/2026", "Name": "An", "Content": "Salary", "Income": 1},
        ]
    )
    assert [r["date"] for r in checked(data, path).rows] == ["2026-01-02", "2026-12-25"]


@pytest.mark.parametrize(
    "value, expected",
    [("12/2026", "12/2026"), ("5/2026", "05/2026"), ("2026-12", "12/2026"), ("2026/5", "05/2026"),
     ("12.2026", "12/2026"), ("12-2026", "12/2026"), ("12/26", "12/2026"), ("Dec 2026", "12/2026"),
     ("December 2026", "12/2026"), (datetime(2026, 12, 1), "12/2026"), (None, None)],
)
def test_cycle_formats(value, expected):
    assert excel_import._cycle(value) == expected


@pytest.mark.parametrize(
    "value, expected",
    [(1000, 1000), ("1,000", 1000), ("1,000.50", 1000.5), ("1.000,50", 1000.5), ("12,5", 12.5),
     ("1 000", 1000), ("$1,000.00", 1000), ("40 USD", 40), ("1.000.000", 1000000), ("12.5", 12.5),
     ("(40)", -40), ("-40", -40), (None, 0), ("", 0)],
)
def test_amount_formats(value, expected):
    assert excel_import._amount(value, "Income") == expected


def test_amount_that_is_not_a_number():
    with pytest.raises(ValueError, match="is not a number"):
        excel_import._amount("abc", "Income")


def sheet_bytes(rows: list[list], merges: list[str]) -> bytes:
    book = openpyxl.Workbook()
    ws = book.active
    for row in rows:
        ws.append(row)
    for cells in merges:
        ws.merge_cells(cells)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def test_cells_merged_down_rows_count_for_each_row(path):
    data = sheet_bytes(
        [
            ["Cycle", "Date", "Name", "Content", "Income", "Outcome"],
            ["12/2026", date(2026, 12, 1), "An", "Salary", 100, None],
            [None, None, None, "Rent", None, 30],
            [None, date(2026, 12, 9), None, "Food", None, 5],
        ],
        ["A2:A4", "B2:B3", "C2:C4"],
    )
    rows = checked(data, path).rows
    assert [(r["cycle"], r["date"], r["name"], r["content"]) for r in rows] == [
        ("12/2026", "2026-12-01", "An", "Salary"),
        ("12/2026", "2026-12-01", "An", "Rent"),
        ("12/2026", "2026-12-09", "An", "Food"),
    ]


def test_merged_amount_is_not_repeated_and_empty_rows_in_a_merge_are_skipped(path):
    data = sheet_bytes(
        [
            ["Date", "Name", "Income", "Extra", "Content", "Outcome"],
            [date(2026, 12, 1), "An", 100, "a", "Salary", None],
            [date(2026, 12, 2), None, None, "b", "Salary", 5],
            [None, None, None, None, None, None],
        ],
        ["B2:B4", "C2:C3"],
    )
    result = checked(data, path)
    assert result.errors == []
    assert [(r["date"], r["name"], r["income"]) for r in result.rows] == [
        ("2026-12-01", "An", 100.0),
        ("2026-12-02", "An", 0.0),
    ]


def test_header_row_below_a_merged_title(path):
    data = sheet_bytes(
        [
            ["Ledger 2026", None, None, None],
            [None, None, None, None],
            ["Name", "Income", "Date", "Content"],
            ["An", 7, date(2026, 12, 1), "Salary"],
            ["An", "x", date(2026, 12, 2), "Salary"],
        ],
        ["A1:C1"],
    )
    result = checked(data, path)
    assert [r["income"] for r in result.rows] == [7.0]
    assert result.errors[0].startswith("Row 5:")


def test_look_alike_values_are_reported_and_can_be_mapped(path):
    db.add_content("Claude", path)
    data = workbook(
        [
            {"Date": date(2026, 12, 1), "Name": "An", "Content": "Cluade", "Outcome": 1},
            {"Date": date(2026, 12, 2), "Name": "Ann", "Content": "claude", "Outcome": 2},
            {"Date": date(2026, 12, 3), "Name": "Zed", "Content": "Hosting", "Outcome": 3},
        ]
    )
    result = checked(data, path)
    assert result.similar_contents == {"Cluade": ["Claude"]}  # Hosting is just new
    assert result.similar_users == {"Ann": ["An"]}
    assert result.new_contents == ["Cluade", "Hosting"] and result.new_users == ["Ann", "Zed"]

    result = excel_import.check(
        excel_import.read_sheet(data),
        db.list_users(path),
        db.list_contents(path),
        db.load_entries(path),
        use_contents={"Cluade": "Claude"},
    )
    assert [r["content"] for r in result.rows] == ["Claude", "Claude", "Hosting"]
    assert result.new_contents == ["Hosting"] and result.similar_contents == {}
    assert result.new_users == ["Ann", "Zed"]  # not mapped, so still added as new
