"""Number formatting shared by the pages."""

from __future__ import annotations

import db

MONEY = dict(format="localized")
LEDGER_COLUMNS = db.COLUMNS[:-1] + ["balance", "extra"]


def fmt(value: float) -> str:
    return f"{value:,.2f}".removesuffix(".00")
