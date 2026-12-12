# ruff: noqa: E501  (the field table reads best one field a line)
"""The company sheet as an Excel template: download it, fill it in, import it back.

People in private equity keep their numbers in Excel, so the sheet comes to them as a workbook
rather than a form. Only this template is read back, never an arbitrary workbook: a profit and
loss account can be laid out in a hundred ways, and guessing which line is which would be fragile.
Each row carries its field name in a hidden column, so the labels can be reworded freely.
"""

from __future__ import annotations

import io
from datetime import date
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

FACE = "Arial"
BLUE = Font(name=FACE, size=10, color="0000FF")
PLAIN = Font(name=FACE, size=10)
BOLD = Font(name=FACE, size=10, bold=True)
HEAD = Font(name=FACE, size=10, bold=True, color="FFFFFF")
NOTE = Font(name=FACE, size=8, italic=True, color="595959")
TITLE = Font(name=FACE, size=14, bold=True)
BAND = PatternFill("solid", fgColor="1F3864")
INPUT_FILL = PatternFill("solid", fgColor="FFF7D6")
AMOUNT = '#,##0.##;(#,##0.##);"–"'

UNITS = {"units": 1.0, "thousands": 1e3, "millions": 1e6}

# (key, label, required, amount, note). Amounts are scaled by the unit; the rest are read as is.
SHEET_ROWS: list[tuple[str, list[tuple[str, str, bool, bool, str]]]] = [
    (
        "The company",
        [
            ("name", "Company name", True, False, ""),
            ("country", "Country of domicile", True, False, "In English, e.g. France: it sets the tax rate and the country premium."),
            ("industry", "Industry (Damodaran group)", True, False, "Pick from the list: it sets the beta, the debt mix and the benchmarks."),
            ("currency", "Currency of the accounts", True, False, "ISO code, e.g. EUR."),
            ("as_of", "Date of the last figures", True, False, "Year end of the last accounts, or the end of the last twelve months."),
            ("unit", "Amounts are in", True, False, "units, thousands or millions: every amount below and on the History sheet."),
        ],
    ),
    (
        "Last fiscal year, or the last twelve months",
        [
            ("revenue", "Revenue", True, True, ""),
            ("operating_income", "Operating income (EBIT)", True, True, "Before interest and tax; negative for a loss."),
            ("depreciation", "Depreciation and amortisation", False, True, "Gives EBITDA for the buyout."),
            ("capex", "Capital expenditure", False, True, "As a positive number."),
            ("interest_expense", "Interest expense", False, True, "Sets the synthetic credit rating."),
            ("pretax_income", "Pre-tax income", False, True, ""),
            ("tax_provision", "Income tax", False, True, "With pre-tax income, gives the effective tax rate."),
            ("non_recurring", "One-off items in operating income", False, True, "Charges to add back (restructuring, a non-market owner's pay), positive; one-off gains, negative."),
        ],
    ),
    (
        "Balance sheet at the same date",
        [
            ("debt", "Financial debt, leases included", True, True, "Bonds, bank loans and lease liabilities."),
            ("cash", "Cash and equivalents", True, True, ""),
            ("leases", "Of which lease liabilities", False, True, "The part of the debt above that is rent."),
            ("book_equity", "Shareholders' equity", False, True, "Book value; gives the invested capital."),
            ("minority_interest", "Minority interests", False, True, ""),
            ("non_operating_assets", "Non-operating assets", False, True, "Investments and stakes not in operating income."),
            ("other_debt_like", "Other debts", False, True, "Unfunded pensions, earn-outs due, shareholder loans, factoring: owed like debt."),
            ("receivables", "Trade receivables", False, True, "With inventory and payables, gives the working capital growth ties up."),
            ("inventory", "Inventory", False, True, ""),
            ("payables", "Trade payables", False, True, ""),
            ("tax_losses", "Tax losses carried forward", False, True, "Shield future profits from tax."),
        ],
    ),
    (
        "Price (optional)",
        [
            ("asking_enterprise_value", "Asking price, enterprise value", False, True, "What a seller asks for the business, debt included."),
        ],
    ),
]  # fmt: skip

HISTORY_COLUMNS: list[tuple[str, str]] = [
    ("year", "Fiscal year end"),
    ("revenue", "Revenue"),
    ("operating_income", "Operating income"),
    ("pretax_income", "Pre-tax income"),
    ("tax_provision", "Income tax"),
    ("debt", "Debt, leases included"),
    ("leases", "Of which leases"),
    ("cash", "Cash"),
    ("book_equity", "Shareholders' equity"),
]
HISTORY_YEARS = 5

PLAN_COLUMNS: list[tuple[str, str]] = [
    ("year", "Fiscal year end"),
    ("revenue", "Revenue"),
    ("operating_income", "Operating income"),
]
PLAN_YEARS = 5


class TemplateError(ValueError):
    """The workbook is not a filled-in EquiVal template."""


def write_template(industries: list[str], countries: list[str]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Company"
    ws.sheet_view.showGridLines = False
    ws["A1"], ws["A1"].font = "EquiVal company sheet", TITLE
    ws["A2"] = "Fill in the yellow cells, save, then import the file on equival.onrender.com. Bold labels are required."
    ws["A2"].font = NOTE

    lists = wb.create_sheet("Lists")
    lists.sheet_state = "hidden"
    for i, name in enumerate(sorted(industries), start=1):
        lists.cell(i, 1, name)
    for i, name in enumerate(sorted(countries), start=1):
        lists.cell(i, 2, name)
    for i, name in enumerate(UNITS, start=1):
        lists.cell(i, 3, name)

    def choose(formula: str, cell: str) -> None:
        dv = DataValidation(type="list", formula1=formula, allow_blank=True)
        dv.error, dv.errorTitle = "Pick a value from the list.", "EquiVal"
        ws.add_data_validation(dv)
        dv.add(cell)

    defaults = {"currency": "EUR", "unit": "millions", "as_of": date(date.today().year - 1, 12, 31).isoformat()}
    r = 4
    for section, rows in SHEET_ROWS:
        for col in (1, 2, 3):
            ws.cell(r, col).fill = BAND
        ws.cell(r, 1, section).font = HEAD
        r += 1
        for key, label, required, amount, note in rows:
            ws.cell(r, 1, label).font = BOLD if required else PLAIN
            cell = ws.cell(r, 2, defaults.get(key))
            cell.font, cell.fill = BLUE, INPUT_FILL
            if amount:
                cell.number_format = AMOUNT
            if note:
                ws.cell(r, 3, note).font = NOTE
                cell.comment = Comment(note, "EquiVal")
            ws.cell(r, 4, key)  # the field this row fills, read back on import
            if key == "industry":
                choose(f"Lists!$A$1:$A${len(industries)}", cell.coordinate)
            elif key == "country":
                choose(f"Lists!$B$1:$B${len(countries)}", cell.coordinate)
            elif key == "unit":
                choose(f"Lists!$C$1:$C${len(UNITS)}", cell.coordinate)
            r += 1
        r += 1
    ws.column_dimensions["A"].width = 40
    ws.column_dimensions["B"].width = 26
    ws.column_dimensions["C"].width = 80
    ws.column_dimensions["D"].hidden = True
    for row in ws.iter_rows(min_row=1, max_row=r, min_col=3, max_col=3):
        row[0].alignment = Alignment(wrap_text=False)

    _years_sheet(
        wb,
        "History",
        1,
        "Earlier fiscal years (optional)",
        "One row a year, oldest or newest first, in the same unit as the Company sheet. Revenue is enough; "
        "the rest sharpens the track record. Leave the last year out: it is on the Company sheet.",
        HISTORY_COLUMNS,
        HISTORY_YEARS,
    )
    _years_sheet(
        wb,
        "Business plan",
        2,
        "The management's business plan (optional)",
        "The years after the last accounts, as the management forecasts them, in the same unit. With it, growth "
        "and the target margin come from the plan instead of the record.",
        PLAN_COLUMNS,
        PLAN_YEARS,
    )

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _years_sheet(
    wb: Workbook, title: str, index: int, heading: str, help_text: str, columns: list[tuple[str, str]], n: int
) -> None:
    hs = wb.create_sheet(title, index)
    hs.sheet_view.showGridLines = False
    hs["A1"], hs["A1"].font = heading, TITLE
    hs["A2"], hs["A2"].font = help_text, NOTE
    for c, (key, label) in enumerate(columns, start=1):
        head = hs.cell(4, c, label)
        head.font, head.fill = HEAD, BAND
        hs.cell(3, c, key).font = NOTE  # the field each column fills, read back on import
        hs.column_dimensions[head.column_letter].width = 18
        for y in range(n):
            cell = hs.cell(5 + y, c)
            cell.font, cell.fill = BLUE, INPUT_FILL
            if key != "year":
                cell.number_format = AMOUNT
    hs.row_dimensions[3].hidden = True


def _number(value: Any, where: str) -> float:
    if isinstance(value, int | float):
        return float(value)
    try:
        return float(str(value).replace(",", "").replace(" ", "").replace(" ", ""))
    except ValueError as exc:
        raise TemplateError(f"{where}: '{value}' is not a number.") from exc


def _text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # a year typed as a number
    if hasattr(value, "isoformat"):
        return str(value.isoformat())[:10]
    return str(value).strip()


def read_template(data: bytes) -> dict[str, Any]:
    """The company sheet as a dict ready for PrivateCompany, amounts in units."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception as exc:  # openpyxl raises several types for a file that is not a workbook
        raise TemplateError("This file is not an Excel workbook (.xlsx).") from exc
    if "Company" not in wb.sheetnames:
        raise TemplateError("No 'Company' sheet: start from the EquiVal template.")
    ws = wb["Company"]
    raw: dict[str, Any] = {}
    labels: dict[str, str] = {}
    for row in ws.iter_rows(min_row=1, max_col=4):
        key = row[3].value
        if isinstance(key, str) and key:
            labels[key] = str(row[0].value or key)
            if row[1].value not in (None, ""):
                raw[key] = row[1].value
    if "revenue" not in labels:
        raise TemplateError("The 'Company' sheet has lost its field names: start from a fresh EquiVal template.")
    unit_name = _text(raw.pop("unit", "units")).lower()
    if unit_name not in UNITS:
        raise TemplateError(f"Amounts are in '{unit_name}': choose units, thousands or millions.")
    unit = UNITS[unit_name]
    amounts = {key for _, rows in SHEET_ROWS for key, _, _, amount, _ in rows if amount}

    sheet: dict[str, Any] = {}
    for key, value in raw.items():
        sheet[key] = _number(value, labels[key]) * unit if key in amounts else _text(value)

    sheet["history"] = _read_years(wb, "History", unit)
    sheet["plan"] = _read_years(wb, "Business plan", unit)
    return {"company": sheet, "unit": unit_name}


def _read_years(wb: Any, title: str, unit: float) -> list[dict[str, Any]]:
    if title not in wb.sheetnames:
        return []
    hs = wb[title]
    keys = [c.value for c in hs[3]]
    out: list[dict[str, Any]] = []
    for r, row in enumerate(hs.iter_rows(min_row=5, values_only=True), start=5):
        cells = {k: v for k, v in zip(keys, row, strict=False) if isinstance(k, str) and v not in (None, "")}
        if not cells:
            continue
        if "year" not in cells or "revenue" not in cells:
            raise TemplateError(f"{title}, row {r}: a year needs at least its date and its revenue.")
        out.append(
            {k: (_text(v) if k == "year" else _number(v, f"{title}, row {r}, {k}") * unit) for k, v in cells.items()}
        )
    return out
