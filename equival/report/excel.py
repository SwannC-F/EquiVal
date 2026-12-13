"""Export a valuation as a live Excel model.

Every number on the DCF, cost-of-capital and valuation sheets is an Excel formula that points
back to the Inputs sheet. Change the growth rate or the beta in Excel and the value per share
moves, the way a banker's model does. Inputs are in blue, formulas in black (the usual
modelling convention), and each input carries its source next to it.

The LBO sheet works the same way: the buyout runs on the DCF sheet's revenue and operating
income, every line of the debt schedule, the covenant tests, the returns and the entry-by-exit
IRR grid are formulas on the LBO inputs.

The workbook is checked in the test suite: it is recalculated with the `formulas` package and
must land on the same value per share, and the same buyout IRR, as the Python engine.
"""

from __future__ import annotations

import io
import re
from datetime import date
from typing import Any

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import CellIsRule, ColorScaleRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.worksheet import Worksheet

from equival.build import Case, lbo_case, lbo_stories
from equival.core.dcf import YEARS
from equival.core.lbo import LBOInputs
from equival.core.provenance import Sourced

# The banking house style: one font, no gridlines, blue inputs, black formulas, green links to
# another sheet, negatives in brackets, zeros as a dash, navy section bands, totals ruled.
FACE = "Arial"
INK = "000000"
BLUE = "0000FF"
GREEN = "008000"
MUTED = "595959"
RULE = "BFBFBF"
NAVY = "1F3864"
RED = "C00000"

PCT = "0.00%"
PCT1 = '0.0%;(0.0%);"–"'
NUM = '#,##0;(#,##0);"–"'
NUM2 = '#,##0.00;(#,##0.00);"–"'
MULT = '0.00"x"'

TITLE = Font(name=FACE, size=14, bold=True, color=INK)
H = Font(name=FACE, size=10, bold=True, color=INK)
HEAD = Font(name=FACE, size=10, bold=True, color="FFFFFF")
PANEL = Font(name=FACE, size=10, bold=True, color=NAVY)
INPUT = Font(name=FACE, size=10, color=BLUE)
CALC = Font(name=FACE, size=10, color=INK)
RATIO = Font(name=FACE, size=10, italic=True, color=MUTED)
NOTE = Font(name=FACE, size=8, italic=True, color=MUTED)
KEY = Font(name=FACE, size=10, bold=True, color=INK)
THIN = Border(bottom=Side(style="thin", color=NAVY))
TOP = Border(top=Side(style="thin", color=INK))
TOTAL = Border(top=Side(style="thin", color=INK), bottom=Side(style="double", color=INK))
PANEL_RULE = Border(bottom=Side(style="medium", color=NAVY))
HEAD_FILL = PatternFill("solid", fgColor=NAVY)

# name in the workbook → (assumption key, label, number format), in three panels side by side
INPUT_PANELS: list[tuple[str, list[tuple[str, str, str, str]]]] = [
    (
        "Operations",
        [
            ("Revenue_LTM", "revenue", "Revenue, last twelve months", NUM),
            ("EBIT_LTM", "operating_income", "Operating income, as reported", NUM),
            ("Leases", "leases", "Lease liability, in debt", NUM),
            ("Lease_Adjust", "lease_adjustment", "Add lease interest back (1 = yes)", "0"),
            ("RD_Adjust", "rd_adjustment", "R&D capitalised: added to operating income", NUM),
            ("Capital_LTM", "invested_capital", "Invested capital", NUM),
            ("Growth_Y1", "growth_next_year", "Revenue growth, year 1", PCT),
            ("Growth_Y2to5", "growth_years_2_5", "Revenue growth, years 2-5", PCT),
            ("Margin_Target", "target_margin", "Target operating margin", PCT),
            ("Margin_Year", "margin_convergence_year", "Year the target is reached", "0"),
            ("SalesCap_Y1to5", "sales_to_capital_1_5", "Sales-to-capital, years 1-5", NUM2),
            ("SalesCap_Y6to10", "sales_to_capital_6_10", "Sales-to-capital, years 6-10", NUM2),
            ("Tax_Effective", "effective_tax", "Effective tax rate", PCT),
            ("Tax_Marginal", "marginal_tax", "Marginal tax rate", PCT),
            ("NOL_Start", "nol", "Losses carried forward", NUM),
        ],
    ),
    (
        "Cost of capital and stable growth",
        [
            ("Riskfree", "risk_free", "Risk-free rate", PCT),
            ("ERP_Mature", "equity_risk_premium", "Mature equity risk premium", PCT),
            ("ERP_Country", "country_risk_premium", "Country risk premium", PCT),
            ("Beta_Unlevered", "unlevered_beta", "Unlevered beta (industry)", NUM2),
            ("Kd_PreTax", "pre_tax_cost_of_debt", "Pre-tax cost of debt", PCT),
            ("Wacc_Stable", "wacc_terminal", "Cost of capital after year 10", PCT),
            ("Growth_Stable", "terminal_growth", "Growth after year 10", PCT),
            ("ROIC_Stable", "terminal_roic", "Return on new capital after year 10", PCT),
            ("Fail_Prob", "probability_of_failure", "Probability of failure", PCT),
            ("Fail_Proceeds", "distress_proceeds", "Proceeds in failure, share of value", PCT),
            ("Fail_Book", "distress_book_value", "Book capital the proceeds are a share of (0 = value)", NUM),
            ("Mid_Year", "mid_year", "Mid-year discounting (1 = yes)", "0"),
        ],
    ),
    (
        "From operating value to the share",
        [
            ("Debt", "debt", "Debt, including leases", NUM),
            ("Cash", "cash", "Cash and short-term investments", NUM),
            ("NonOperating", "non_operating_assets", "Non-operating assets", NUM),
            ("Minority", "minority_interest", "Minority interests", NUM),
            ("Options", "options_value", "Employee options", NUM),
            ("Shares", "shares", "Shares outstanding", NUM),
            ("Price", "price", "Share price", NUM2),
        ],
    ),
]
INPUTS = [row for _, rows in INPUT_PANELS for row in rows]


def _note(cell: Any, text: str) -> None:
    """The source note of an input, shown when the cell is pointed at."""
    c = Comment(text, "EquiVal")
    c.width, c.height = 320, 90
    cell.comment = c


def _name(wb: Workbook, name: str, ref: str) -> None:
    wb.defined_names[name] = DefinedName(name, attr_text=ref)


def _widths(ws: Worksheet, widths: dict[str, float]) -> None:
    for col, w in widths.items():
        ws.column_dimensions[col].width = w


def _inputs(wb: Workbook, case: Case) -> None:
    ws = wb.active
    assert ws is not None
    ws.title = "Inputs"
    s = case.snapshot
    ws["A1"], ws["A1"].font = f"{s.name} ({s.ticker})", TITLE
    ws["A2"] = (
        f"Statements to {s.as_of}, industry {case.industry}. Blue = input, black = formula, green = link to "
        "another sheet. Point at a blue value for its source."
    )
    ws["A2"].font = NOTE
    for p, (title, rows) in enumerate(INPUT_PANELS):
        c0 = 1 + 4 * p
        for j in range(3):
            ws.cell(4, c0 + j).border = PANEL_RULE
        ws.cell(4, c0, title).font = PANEL
        for j, text in enumerate(("Input", "Value", "Source")):
            c = ws.cell(5, c0 + j, text)
            c.font, c.fill, c.border = HEAD, HEAD_FILL, THIN
        for i, (name, key, label, fmt) in enumerate(rows, start=6):
            sourced = case.assumptions[key]
            ws.cell(i, c0, label).font = CALC
            cell = ws.cell(i, c0 + 1, sourced.value)
            cell.font, cell.number_format = INPUT, fmt
            _note(cell, sourced.note)
            ws.cell(i, c0 + 2, str(sourced.source)).font = NOTE
            _name(wb, name, f"Inputs!${get_column_letter(c0 + 1)}${i}")
    _widths(ws, {"A": 36, "B": 16, "C": 11, "D": 3, "E": 36, "F": 14, "G": 11, "H": 3, "I": 36, "J": 16, "K": 11})
    ws.freeze_panes = "A6"


def _wacc(wb: Workbook, target_de: float | None = None) -> None:
    """`target_de`: a private company has no market value to weigh, so the industry's average
    debt / equity is typed in as an input instead of computed from the price."""
    ws = wb.create_sheet("Cost of capital")
    ws["A1"], ws["A1"].font = "Cost of capital", TITLE
    head: list[tuple[str, Any, str, str | None]] = (
        [
            ("Market value of equity", "=Price*Shares", NUM, "Equity_Market"),
            ("Debt", "=Debt", NUM, None),
            ("Debt / equity", "=Debt/Equity_Market", PCT, "Debt_to_Equity"),
        ]
        if target_de is None
        else [
            ("Market value of equity: none, a private company", "", NUM, None),
            ("Debt", "=Debt", NUM, None),
            ("Debt / equity, industry average (Damodaran)", target_de, PCT, "Debt_to_Equity"),
        ]
    )
    rows: list[tuple[str, Any, str, str | None]] = [
        *head,
        (
            "Levered beta  βU × (1 + (1 − t) × D/E)",
            "=Beta_Unlevered*(1+(1-Tax_Marginal)*Debt_to_Equity)",
            NUM2,
            "Beta_Levered",
        ),
        (
            "Cost of equity  Rf + β × ERP_Mature + ERP_Country",
            "=Riskfree+Beta_Levered*ERP_Mature+ERP_Country",
            PCT,
            "Cost_Equity",
        ),
        ("After-tax cost of debt", "=Kd_PreTax*(1-Tax_Marginal)", PCT, "Kd_AfterTax"),
        ("Equity weight", "=1/(1+Debt_to_Equity)", PCT, "Weight_Equity"),
        ("Debt weight", "=Debt_to_Equity/(1+Debt_to_Equity)", PCT, "Weight_Debt"),
        (
            "Cost of capital, years 1-5",
            "=Weight_Equity*Cost_Equity+Weight_Debt*Kd_AfterTax",
            PCT,
            "Wacc_Y1to5",
        ),
    ]
    for i, (label, formula, fmt, name) in enumerate(rows, start=3):
        ws.cell(i, 1, label).font = CALC
        c = ws.cell(i, 2, formula)
        c.number_format, c.font = fmt, KEY if name == "Wacc_Y1to5" else CALC
        if not isinstance(formula, str):
            c.font = INPUT  # typed in, not computed
        if name == "Wacc_Y1to5":
            ws.cell(i, 1).font, c.border = H, TOTAL
        if name:
            _name(wb, name, f"'Cost of capital'!$B${i}")
    _widths(ws, {"A": 44, "B": 18})


DCF_ROWS = [
    "Year", "Revenue", "Revenue growth", "Operating income", "Operating margin", "Tax rate",
    "Loss carried forward, start", "Loss used", "Taxes", "Loss carried forward, end",
    "After-tax operating income", "Sales-to-capital", "Reinvestment", "Free cash flow to firm",
    "Invested capital", "Return on invested capital", "Cost of capital", "Discount factor",
    "Present value of FCFF",
]  # fmt: skip
R = {label: i for i, label in enumerate(DCF_ROWS, start=4)}
# Ratios sit indented and in grey italics under the line they describe; detail rows fold away.
DCF_SHOWN = {
    "Year": "Year of the forecast",
    "Revenue growth": "% growth",
    "Operating margin": "% operating margin",
    "Tax rate": "% tax rate",
    "Return on invested capital": "% return on invested capital",
    "Cost of capital": "% cost of capital",
}
DCF_RATIOS = {"Year", "Revenue growth", "Operating margin", "Tax rate", "Return on invested capital", "Cost of capital"}
DCF_DETAIL = {"Tax rate", "Loss carried forward, start", "Loss used", "Loss carried forward, end", "Discount factor"}
DCF_BOLD = {"Revenue", "Operating income", "Free cash flow to firm", "Present value of FCFF"}


def first_forecast_year(case: Case) -> int:
    """The first forecast year: the year after the last reported twelve months."""
    try:
        return int(str(case.snapshot.as_of)[:4]) + 1
    except ValueError:
        return 1


def _fold(ws: Worksheet, rows: list[int]) -> None:
    """Detail rows Excel can fold away with the + on the left; open by default."""
    ws.sheet_properties.outlinePr.summaryBelow = False
    for r in rows:
        ws.row_dimensions[r].outlineLevel = 1


def _dcf(wb: Workbook, y1: int) -> None:
    ws = wb.create_sheet("DCF")
    ws["A1"], ws["A1"].font = "Free cash flow to the firm", TITLE
    ws["A2"] = "LTM = last twelve months reported; E = estimate. Terminal = the first year of stable growth."
    ws["A2"].font = NOTE
    head = ["", "LTM"] + [f"{y1 + t - 1}E" for t in range(1, YEARS + 1)] + ["Terminal"]
    for j, text in enumerate(head, start=1):
        c = ws.cell(3, j, text)
        c.font, c.fill, c.border = HEAD, HEAD_FILL, THIN
        c.alignment = Alignment(horizontal="right" if j > 1 else "left")
    for label, r in R.items():
        c = ws.cell(r, 1, DCF_SHOWN.get(label, label))
        c.font = RATIO if label in DCF_RATIOS else H if label in DCF_BOLD else CALC
        if label in DCF_RATIOS:
            c.alignment = Alignment(indent=1)

    def ref(label: str, col: int) -> str:
        return f"{get_column_letter(col)}{R[label]}"

    base = 2
    ws.cell(R["Year"], base, 0)
    ws.cell(R["Revenue"], base, "=Revenue_LTM")
    ws.cell(R["Operating income"], base, "=EBIT_LTM+Leases*Kd_PreTax*Lease_Adjust+RD_Adjust")
    ws.cell(R["Operating margin"], base, f"={ref('Operating income', base)}/Revenue_LTM")
    ws.cell(R["Loss carried forward, end"], base, "=NOL_Start")
    ws.cell(R["Invested capital"], base, "=Capital_LTM")
    ws.cell(R["Discount factor"], base, 1)
    margin0 = ref("Operating margin", base).replace("B", "$B")

    for t in range(1, YEARS + 1):
        c, p = base + t, base + t - 1
        col, prev, nxt = get_column_letter(c), get_column_letter(p), get_column_letter(c + 1)
        y = f"{col}{R['Year']}"
        f = {
            "Year": t,
            "Revenue growth": f"=IF({y}=1,Growth_Y1,IF({y}<=5,Growth_Y2to5,Growth_Y2to5+(Growth_Stable-Growth_Y2to5)*({y}-5)/5))",
            "Revenue": f"={prev}{R['Revenue']}*(1+{col}{R['Revenue growth']})",
            "Operating margin": f"=IF({y}=1,{margin0},{margin0}+(Margin_Target-{margin0})*MIN({y}/MAX(Margin_Year,1),1))",
            "Operating income": f"={col}{R['Revenue']}*{col}{R['Operating margin']}",
            "Tax rate": f"=IF({y}<=5,Tax_Effective,Tax_Effective+(Tax_Marginal-Tax_Effective)*({y}-5)/5)",
            "Loss carried forward, start": f"={prev}{R['Loss carried forward, end']}",
            "Loss used": f"=MIN(MAX({col}{R['Operating income']},0),{col}{R['Loss carried forward, start']})",
            "Taxes": f"=MAX({col}{R['Operating income']}-{col}{R['Loss used']},0)*{col}{R['Tax rate']}",
            "Loss carried forward, end": (
                f"={col}{R['Loss carried forward, start']}-{col}{R['Loss used']}+MAX(-{col}{R['Operating income']},0)"
            ),
            "After-tax operating income": f"={col}{R['Operating income']}-{col}{R['Taxes']}",
            "Sales-to-capital": f"=IF({y}<=5,SalesCap_Y1to5,SalesCap_Y6to10)",
            # Ginzu's lag: this year's reinvestment pays for next year's growth (year 10: the stable year's).
            "Reinvestment": f"=({nxt}{R['Revenue']}-{col}{R['Revenue']})/{col}{R['Sales-to-capital']}",
            "Free cash flow to firm": f"={col}{R['After-tax operating income']}-{col}{R['Reinvestment']}",
            "Invested capital": f"={prev}{R['Invested capital']}+{col}{R['Reinvestment']}",
            "Return on invested capital": (
                f"=IF({prev}{R['Invested capital']}>0,{col}{R['After-tax operating income']}"
                f'/{prev}{R["Invested capital"]},"")'
            ),
            "Cost of capital": f"=IF({y}<=5,Wacc_Y1to5,Wacc_Y1to5+(Wacc_Stable-Wacc_Y1to5)*({y}-5)/5)",
            "Discount factor": f"={prev}{R['Discount factor']}/(1+{col}{R['Cost of capital']})",
            "Present value of FCFF": (
                f"={col}{R['Free cash flow to firm']}*{col}{R['Discount factor']}"
                f"*IF(Mid_Year=1,SQRT(1+{col}{R['Cost of capital']}),1)"
            ),
        }
        for label, formula in f.items():
            ws.cell(R[label], c, formula)

    tcol = get_column_letter(base + YEARS + 1)
    last = get_column_letter(base + YEARS)
    ws[f"{tcol}{R['Revenue growth']}"] = "=Growth_Stable"
    ws[f"{tcol}{R['Revenue']}"] = f"={last}{R['Revenue']}*(1+Growth_Stable)"
    ws[f"{tcol}{R['Operating margin']}"] = "=Margin_Target"
    ws[f"{tcol}{R['Operating income']}"] = f"={tcol}{R['Revenue']}*Margin_Target"
    ws[f"{tcol}{R['Tax rate']}"] = "=Tax_Marginal"
    ws[f"{tcol}{R['After-tax operating income']}"] = (
        f"=IF({tcol}{R['Operating income']}>0,{tcol}{R['Operating income']}*(1-Tax_Marginal),{tcol}{R['Operating income']})"
    )
    ws[f"{tcol}{R['Reinvestment']}"] = (
        f"=IF({tcol}{R['After-tax operating income']}>0,{tcol}{R['After-tax operating income']}*Growth_Stable/ROIC_Stable,0)"
    )
    ws[f"{tcol}{R['Free cash flow to firm']}"] = f"={tcol}{R['After-tax operating income']}-{tcol}{R['Reinvestment']}"
    ws[f"{tcol}{R['Return on invested capital']}"] = "=ROIC_Stable"
    ws[f"{tcol}{R['Cost of capital']}"] = "=Wacc_Stable"

    pct_rows = {
        "Revenue growth",
        "Operating margin",
        "Tax rate",
        "Return on invested capital",
        "Cost of capital",
    }
    for label, r in R.items():
        for c in range(base, base + YEARS + 2):
            cell = ws.cell(r, c)
            cell.font = RATIO if label in DCF_RATIOS else H if label in DCF_BOLD else CALC
            cell.number_format = (
                PCT1 if label in pct_rows else "0.0000" if label == "Discount factor"
                else NUM2 if label == "Sales-to-capital" else "0" if label == "Year" else NUM
            )  # fmt: skip
    for c in range(1, base + YEARS + 2):
        ws.cell(R["Free cash flow to firm"], c).border = TOP
        ws.cell(R["Present value of FCFF"], c).border = TOTAL
    # A dashed rule between what was reported and what is forecast.
    for r in range(3, R["Present value of FCFF"] + 1):
        cell = ws.cell(r, base + 1)
        cell.border = Border(left=Side(style="dashed", color=MUTED), top=cell.border.top, bottom=cell.border.bottom)
    _fold(ws, [R[label] for label in DCF_DETAIL])

    _name(
        wb,
        "PV_FCFF_Years",
        f"DCF!$C${R['Present value of FCFF']}:${last}${R['Present value of FCFF']}",
    )
    _name(wb, "FCFF_Stable", f"DCF!${tcol}${R['Free cash flow to firm']}")
    _name(wb, "Discount_Y10", f"DCF!${last}${R['Discount factor']}")
    _widths(ws, {"A": 32, **{get_column_letter(c): 14 for c in range(2, base + YEARS + 2)}})
    ws.freeze_panes = "B4"


def _valuation(wb: Workbook, sensitivity: dict[str, Any] | None, price: float | None) -> None:
    ws = wb.create_sheet("Valuation")
    ws["A1"], ws["A1"].font = "From operating value to value per share", TITLE
    rows: list[tuple[str, str, str, str | None]] = [
        ("Present value of cash flows, years 1-10", "=SUM(PV_FCFF_Years)", NUM, "PV_CashFlows"),
        ("Terminal value", "=FCFF_Stable/(Wacc_Stable-Growth_Stable)", NUM, "Terminal_Value"),
        ("Present value of terminal value", "=Terminal_Value*Discount_Y10", NUM, "PV_Terminal"),
        ("Value of operating assets", "=PV_CashFlows+PV_Terminal", NUM, "Operating_Value"),
        (
            "Adjusted for the probability of failure",
            "=Operating_Value*(1-Fail_Prob)+IF(Fail_Book>0,Fail_Book,Operating_Value)*Fail_Proceeds*Fail_Prob",
            NUM,
            "Operating_Value_Adj",
        ),
        ("− Debt", "=-Debt", NUM, None),
        ("− Minority interests", "=-Minority", NUM, None),
        ("+ Cash", "=Cash", NUM, None),
        ("+ Non-operating assets", "=NonOperating", NUM, None),
        (
            "Value of equity",
            "=Operating_Value_Adj-Debt-Minority+Cash+NonOperating",
            NUM,
            "Equity_Value",
        ),
        ("− Employee options", "=-Options", NUM, None),
        ("Value of common equity", "=Equity_Value-Options", NUM, "Common_Equity"),
        ("Value per share", "=Common_Equity/Shares", NUM2, "ValuePerShare"),
        ("Price per share", "=Price", NUM2, None),
        ("Upside", '=IF(Price>0,ValuePerShare/Price-1,"")', PCT1, "Upside_Pct"),
        ("Share of value in the terminal value", "=PV_Terminal/Operating_Value", PCT1, None),
        (
            "Check: the equity bridge adds up",
            '=IF(ABS(Common_Equity-(Operating_Value_Adj-Debt-Minority+Cash+NonOperating-Options))<1,"OK","Error")',
            "General",
            "Check_Valuation",
        ),
    ]
    subtotals = {"Operating_Value", "Equity_Value", "Common_Equity"}
    for i, (label, formula, fmt, name) in enumerate(rows, start=3):
        a = ws.cell(i, 1, label)
        c = ws.cell(i, 2, formula)
        c.number_format = fmt
        c.font = KEY if name in ("ValuePerShare", "Upside_Pct") or name in subtotals else CALC
        a.font = H if name in subtotals or name == "ValuePerShare" else CALC
        if name in subtotals:
            c.border = TOP
        elif name == "ValuePerShare":
            c.border = TOTAL
        if label.startswith(("−", "+")):
            a.alignment = Alignment(indent=1)
        if name == "Check_Valuation":
            a.font = NOTE
            c.alignment = Alignment(horizontal="right")
        if name:
            _name(wb, name, f"Valuation!$B${i}")
    _widths(ws, {"A": 44, "B": 20, "C": 4})
    if not sensitivity:
        return
    # The two-way sensitivity, next to the value it moves. Green above today's price, red below.
    xs, ys = list(sensitivity["x_values"]), list(sensitivity["y_values"])
    xl, yl = _axis_label(sensitivity["x"]), _axis_label(sensitivity["y"])
    ws.cell(2, 4, f"Value per share by {yl.lower()} (rows) and {xl.lower()} (columns)").font = H
    ws.cell(3, 4, "Computed by EquiVal for the inputs as exported; this grid does not recalculate.").font = NOTE
    corner = ws.cell(5, 4, f"{yl} \\ {xl}")
    corner.font, corner.fill = HEAD, HEAD_FILL
    for j, x in enumerate(xs, start=5):
        c = ws.cell(5, j, x)
        c.font, c.fill, c.number_format = HEAD, HEAD_FILL, _axis_fmt(sensitivity["x"])
    for i, (y, row) in enumerate(zip(ys, sensitivity["values"], strict=True), start=6):
        c = ws.cell(i, 4, y)
        c.font, c.fill, c.number_format = HEAD, HEAD_FILL, _axis_fmt(sensitivity["y"])
        for j, v in enumerate(row, start=5):
            ws.cell(i, j, v).number_format = NUM2
    last = get_column_letter(4 + len(xs))
    area = f"E6:{last}{5 + len(ys)}"
    if price:
        ws.conditional_formatting.add(area, _diverging(price))
    _widths(ws, {"D": 26, **{get_column_letter(c): 11 for c in range(5, 5 + len(xs))}})


AXIS_LABELS = {
    "wacc": "Cost of capital",
    "terminal_growth": "Growth after year 10",
    "growth": "Revenue growth, years 2-5",
    "target_margin": "Target margin",
    "sales_to_capital_1_5": "Sales-to-capital",
}


def _axis_label(key: str) -> str:
    return AXIS_LABELS.get(key, key.replace("_", " ").capitalize())


def _axis_fmt(key: str) -> str:
    return NUM2 if "sales" in key or "beta" in key else PCT


def _flag(word: str) -> CellIsRule:
    """A failed check or a covenant breach: bold red on a pale red fill."""
    return CellIsRule(
        operator="equal",
        formula=[f'"{word}"'],
        font=Font(name=FACE, bold=True, color=RED),
        fill=PatternFill("solid", fgColor="FBE4E4", bgColor="FBE4E4"),
    )


def _diverging(mid: float) -> ColorScaleRule:
    """Red below `mid`, white at it, green above: the same reading as the web app's heat maps."""
    return ColorScaleRule(
        start_type="min", start_color="F4C7C3",
        mid_type="num", mid_value=mid, mid_color="FFFFFF",
        end_type="max", end_color="B7E1CD",
    )  # fmt: skip


STORY_ROWS = [
    ("growth_next_year", "Revenue growth, next year", PCT),
    ("growth_years_2_5", "Revenue growth, years 2-5", PCT),
    ("target_margin", "Target operating margin", PCT),
    ("sales_to_capital_1_5", "Sales to capital", NUM2),
]


def _stories(wb: Workbook, stories: dict[str, Any]) -> None:
    ws = wb.create_sheet("Scenarios")
    ws["A1"], ws["A1"].font = "Three stories", TITLE
    ws["A2"] = (
        "Bear and bull edges from the data (analyst ranges, worst and best reported years); the cost of capital "
        "is held. Values computed by EquiVal for the inputs as exported; this sheet does not recalculate."
    )
    ws["A2"].font = NOTE
    for letter, text in zip(
        "ABCDEF", ("Driver", "Bear", "Bear source", "Your case", "Bull", "Bull source"), strict=True
    ):
        c = ws[f"{letter}4"]
        c.value, c.font, c.fill, c.border = text, HEAD, HEAD_FILL, THIN
    row = 5
    for key, label, fmt in STORY_ROWS:
        d = stories["drivers"].get(key)
        if d is None:
            continue
        ws.cell(row, 1, label).font = CALC
        for col, value in ((2, d["bear"]["value"]), (4, d["base"]), (5, d["bull"]["value"])):
            c = ws.cell(row, col, value)
            c.number_format, c.font = fmt, CALC
        for col, edge in ((3, d["bear"]), (6, d["bull"])):
            c = ws.cell(row, col, f"{edge['source']}: {edge['note']}")
            c.font, c.data_type = NOTE, "s"
        row += 1
    ws.cell(row, 1, "Value per share").font = H
    for col, name in ((2, "bear"), (4, "base"), (5, "bull")):
        c = ws.cell(row, col, stories["values"][name].get("value_per_share"))
        c.number_format, c.font, c.border = NUM2, H, TOTAL
    _widths(ws, {"A": 30.0, "B": 12.0, "C": 60.0, "D": 12.0, "E": 12.0, "F": 60.0})


LBO_INPUTS: list[tuple[str, str, str, str]] = [
    ("LBO_Entry", "entry_multiple", "Entry EV / EBITDA", MULT),
    ("LBO_Exit", "exit_multiple", "Exit EV / EBITDA", MULT),
    ("LBO_SeniorX", "senior_multiple", "Senior debt / EBITDA", MULT),
    ("LBO_SeniorRate", "senior_rate", "Senior interest rate", PCT),
    ("LBO_SeniorAmort", "senior_amortisation", "Senior repaid a year, share of original", PCT),
    ("LBO_SubX", "sub_multiple", "Subordinated debt / EBITDA", MULT),
    ("LBO_SubRate", "sub_rate", "Subordinated interest rate", PCT),
    ("LBO_RevolverX", "revolver_multiple", "Revolver commitment / EBITDA", MULT),
    ("LBO_RevolverRate", "revolver_rate", "Revolver interest rate", PCT),
    ("LBO_Fees", "fees_pct", "Transaction fees, share of EV", PCT),
    ("LBO_Sweep", "cash_sweep", "Excess cash swept to senior debt", PCT),
    ("LBO_DA", "da_pct_revenue", "D&A, share of revenue", PCT),
    ("LBO_Capex", "capex_pct_revenue", "Capex, share of revenue", PCT),
    ("LBO_NWC", "nwc_pct_change_revenue", "Working capital per unit of new revenue", PCT),
    ("LBO_MaxLev", "max_leverage", "Covenant: net debt / EBITDA at most", MULT),
    ("LBO_MinDSCR", "min_dscr", "Covenant: debt service cover at least", MULT),
]
LBO_ROWS = [
    "Revenue", "Operating income", "Depreciation and amortisation", "EBITDA",
    "Senior interest", "Subordinated interest", "Revolver interest", "Taxes", "Capital expenditure",
    "Change in working capital", "Free cash flow after interest", "Mandatory repayment",
    "Cash before revolver and sweep", "Revolver drawn", "Revolver repaid", "Cash sweep",
    "Senior debt, end", "Subordinated debt, end", "Revolver, end", "Cash, end",
    "Net debt / annualised EBITDA", "Cash available for debt service", "Debt service",
    "Debt service coverage", "Covenant: leverage", "Covenant: debt service",
    "Check: no debt balance below zero",
]  # fmt: skip
LBO_DETAIL = {
    "Depreciation and amortisation",
    "Senior interest",
    "Subordinated interest",
    "Revolver interest",
    "Taxes",
    "Capital expenditure",
    "Change in working capital",
    "Revolver drawn",
    "Revolver repaid",
    "Cash available for debt service",
    "Debt service",
}
LBO_BOLD = {"EBITDA", "Free cash flow after interest", "Cash, end"}
LBO_RATIOS = {"Net debt / annualised EBITDA", "Debt service coverage"}


def _period_head(k: int, per_year: int, y1: int) -> str:
    """2027E, or Q3 2027E when the model runs every quarter."""
    year = f"{y1 + k // per_year}E"
    return f"Q{k % per_year + 1} {year}" if per_year > 1 else year


STORY_LINES = [
    ("Revenue growth, year 1", "growth_next_year", PCT),
    ("Revenue growth, years 2-5", "growth_years_2_5", PCT),
    ("Target operating margin", "target_margin", PCT),
    ("IRR", "irr", PCT),
    ("Multiple of money", "moic", MULT),
    ("Peak revolver drawn", "peak_revolver", NUM),
    ("Covenant breaches", "breaches", "0"),
    ("First breach", "first_breach", "@"),
]


def _panel_head(ws: Worksheet, row: int, col: int, title: str, width: int = 2) -> None:
    ws.cell(row, col, title).font = PANEL
    for j in range(width):
        ws.cell(row, col + j).border = PANEL_RULE


def _lbo(wb: Workbook, inp: LBOInputs, a: dict[str, Sourced], stories: dict[str, Any] | None, y1: int) -> None:
    """The buyout on one screen: inputs, sources and uses, returns and stories side by side on
    top, the debt schedule period by period underneath."""
    ws = wb.create_sheet("LBO")
    P = max(1, inp.periods_per_year)
    n = min(inp.years, YEARS)
    ws["A1"], ws["A1"].font = "Leveraged buyout", TITLE
    every = "quarter" if P == 4 else "year"
    ws["A2"] = (
        f"Same operating case as the DCF sheet, held {n} years, run every {every}. Interest on opening "
        "balances, so no circular reference. Blue = input; change one and everything follows."
    )
    ws["A2"].font = NOTE

    # Panel 1, columns A-C: inputs.
    _panel_head(ws, 4, 1, "Assumptions", 3)
    for j, text in enumerate(("Input", "Value", "Source")):
        c = ws.cell(5, 1 + j, text)
        c.font, c.fill, c.border = HEAD, HEAD_FILL, THIN
    rows_in = [(n_, a[k].value, str(a[k].source), a[k].note, label, fmt) for n_, k, label, fmt in LBO_INPUTS]
    rows_in.append(
        ("LBO_MinCash", inp.min_cash, "default", "no cash kept on the balance sheet at close", "Minimum cash", NUM)
    )
    r = 6
    for name, value, source, note, label, fmt in rows_in:
        ws.cell(r, 1, label).font = CALC
        cell = ws.cell(r, 2, value)
        cell.font, cell.number_format = INPUT, fmt
        _note(cell, note)
        ws.cell(r, 3, source).font = NOTE
        _name(wb, name, f"LBO!$B${r}")
        r += 1
    ws.cell(r, 1, "Periods a year (fixed at export)").font = CALC
    ws.cell(r, 2, P).font = CALC

    def panel(col: int, top: int, title: str, items: list[tuple[str, str, str, str | None]]) -> int:
        _panel_head(ws, top, col, title)
        for i, (label, formula, fmt, name) in enumerate(items, start=top + 1):
            a_ = ws.cell(i, col, label)
            a_.font = H if label.startswith(("Total", "Sponsor", "IRR", "Multiple")) else CALC
            c = ws.cell(i, col + 1, formula)
            c.number_format = fmt
            c.font = KEY if name in ("LBO_IRR", "LBO_MOIC") or label.startswith("Total") else CALC
            if name:
                _name(wb, name, f"LBO!${get_column_letter(col + 1)}${i}")
            if label.startswith("Total"):
                c.border = TOP
            if name in ("LBO_IRR", "LBO_MOIC"):
                c.border = TOTAL
            if label.startswith("Check"):
                a_.font = NOTE
                c.alignment = Alignment(horizontal="right")
        return top + len(items)

    # Panel 2, columns E-F: sources and uses.
    oi0 = f"DCF!$B${R['Operating income']}"
    panel(
        5, 4, "Sources and uses",
        [
            ("EBITDA, last twelve months", f"={oi0}+Revenue_LTM*LBO_DA", NUM, "LBO_EBITDA0"),
            ("Purchase price (enterprise value)", "=LBO_Entry*LBO_EBITDA0", NUM, "LBO_EV"),
            ("Transaction fees", "=LBO_Fees*LBO_EV", NUM, "LBO_FeeAmt"),
            ("Minimum cash", "=LBO_MinCash", NUM, None),
            ("Total uses", "=LBO_EV+LBO_FeeAmt+LBO_MinCash", NUM, "LBO_Uses"),
            ("Senior debt", "=LBO_SeniorX*LBO_EBITDA0", NUM, "LBO_Senior0"),
            ("Subordinated debt", "=LBO_SubX*LBO_EBITDA0", NUM, "LBO_Sub0"),
            ("Sponsor equity", "=LBO_EV+LBO_FeeAmt+LBO_MinCash-LBO_Senior0-LBO_Sub0", NUM, "LBO_Equity0"),
            ("Total sources", "=LBO_Senior0+LBO_Sub0+LBO_Equity0", NUM, "LBO_Sources"),
            ("Revolver commitment, undrawn", "=LBO_RevolverX*LBO_EBITDA0", NUM, "LBO_RevolverCap"),
            ("Opening net debt / EBITDA", "=(LBO_Senior0+LBO_Sub0-LBO_MinCash)/LBO_EBITDA0", MULT, None),
            ("Check: sources equal uses", '=IF(ABS(LBO_Sources-LBO_Uses)<1,"OK","Error")', "General", "Check_LBO"),
        ],
    )  # fmt: skip

    # The schedule has its own sheet, one column per period; the panels here point into it.
    sch = wb.create_sheet("Debt schedule")
    SCH = "'Debt schedule'!"
    top = 4
    L = {label: i for i, label in enumerate(LBO_ROWS, start=top + 1)}
    first, last = 3, 2 + n * P
    col_last = get_column_letter(last)
    exit_cols = f"{SCH}{get_column_letter(last - P + 1)}{L['EBITDA']}:{col_last}{L['EBITDA']}"

    # Panel 3, columns H-I: exit, returns and where the gain comes from.
    panel(
        8, 4, "Exit and returns",
        [
            ("EBITDA, exit year", f"=SUM({exit_cols})", NUM, "LBO_ExitEBITDA"),
            ("Exit enterprise value", "=LBO_ExitEBITDA*LBO_Exit", NUM, "LBO_ExitEV"),
            (
                "Net debt at exit",
                f"={SCH}{col_last}{L['Senior debt, end']}+{SCH}{col_last}{L['Subordinated debt, end']}"
                f"+{SCH}{col_last}{L['Revolver, end']}-{SCH}{col_last}{L['Cash, end']}",
                NUM, "LBO_ExitNetDebt",
            ),
            ("Equity at exit", "=LBO_ExitEV-LBO_ExitNetDebt", NUM, "LBO_ExitEquity"),
            ("Multiple of money", "=LBO_ExitEquity/LBO_Equity0", MULT, "LBO_MOIC"),
            ("IRR", f'=IF(AND(LBO_Equity0>0,LBO_ExitEquity>0),(LBO_ExitEquity/LBO_Equity0)^(1/{n})-1,"n/a")', PCT, "LBO_IRR"),
            ("Gain from EBITDA growth", "=(LBO_ExitEBITDA-LBO_EBITDA0)*LBO_Entry", NUM, "LBO_GainEBITDA"),
            ("Gain from the change in multiple", "=(LBO_Exit-LBO_Entry)*LBO_ExitEBITDA", NUM, "LBO_GainMultiple"),
            ("Gain from debt paid down", "=LBO_Senior0+LBO_Sub0-LBO_MinCash-LBO_ExitNetDebt", NUM, "LBO_GainDebt"),
            ("Fees and other", "=LBO_ExitEquity-LBO_Equity0-LBO_GainEBITDA-LBO_GainMultiple-LBO_GainDebt", NUM, None),
            ("Total equity gain", "=LBO_ExitEquity-LBO_Equity0", NUM, None),
            ("Peak revolver drawn", f"=MAX({SCH}{get_column_letter(first)}{L['Revolver, end']}:{col_last}{L['Revolver, end']})", NUM, None),
            (
                "Covenant breaches",
                f'=COUNTIF({SCH}{get_column_letter(first)}{L["Covenant: leverage"]}:{col_last}{L["Covenant: debt service"]},"Breach")',
                "0", None,
            ),
        ],
    )  # fmt: skip

    # Panel 4, columns K-N: the same buyout on the three operating stories.
    if stories:
        _panel_head(ws, 4, 11, "Three operating stories", 4)
        for j, text in enumerate(("", "Bear", "Base", "Bull"), start=11):
            c = ws.cell(5, j, text)
            c.font, c.fill, c.border = HEAD, HEAD_FILL, THIN
        for i, (label, key, fmt) in enumerate(STORY_LINES, start=6):
            ws.cell(i, 11, label).font = CALC
            for j, name in enumerate(("bear", "base", "bull"), start=12):
                st = stories[name]
                v = st["drivers"][key] if key in st["drivers"] else st[key]
                c = ws.cell(i, j, "–" if v is None else v)
                c.number_format, c.font = fmt, H if key in ("irr", "moic") else CALC
        note = ws.cell(6 + len(STORY_LINES), 11, "Same price and debt; only the operating case moves. Static values.")
        note.font = NOTE

    # Panel 5, columns K-P under the stories: IRR by entry and exit multiple, live and coloured.
    # Neither multiple changes the operating case or the debt, so each cell only reprices the
    # entry equity and the exit equity.
    g = 17
    _panel_head(ws, g, 11, "IRR by entry (rows) and exit (columns) multiple", 6)
    steps = (-2, -1, 0, 1, 2)
    corner = ws.cell(g + 1, 11, "Entry \\ exit")
    corner.font, corner.fill = HEAD, HEAD_FILL
    for j, d in enumerate(steps, start=12):
        c = ws.cell(g + 1, j, f"=LBO_Exit{d:+d}" if d else "=LBO_Exit")
        c.number_format, c.font, c.fill = MULT, HEAD, HEAD_FILL
    for i, d in enumerate(steps, start=g + 2):
        c = ws.cell(i, 11, f"=LBO_Entry{d:+d}" if d else "=LBO_Entry")
        c.number_format, c.font, c.fill = MULT, HEAD, HEAD_FILL
        for j in range(12, 12 + len(steps)):
            e, x = f"$K{i}", f"{get_column_letter(j)}${g + 1}"
            eq0 = f"({e}*LBO_EBITDA0*(1+LBO_Fees)+LBO_MinCash-LBO_Senior0-LBO_Sub0)"
            eq1 = f"({x}*LBO_ExitEBITDA-LBO_ExitNetDebt)"
            cell = ws.cell(i, j, f'=IF(AND({eq0}>0,{eq1}>0),({eq1}/{eq0})^(1/{n})-1,"n/a")')
            cell.number_format = PCT1
            cell.font = KEY if d == 0 and j == 14 else CALC
    ws.conditional_formatting.add(f"L{g + 2}:P{g + 6}", _diverging(0.20))
    ws.cell(g + 7, 11, "Shaded against a 20 % hurdle: green clears it, red falls short.").font = NOTE

    # The schedule, one column per period.
    head = ["", "Close"] + [_period_head(i, P, y1) for i in range(n * P)]
    for j, text in enumerate(head, start=1):
        c = sch.cell(top, j, text)
        c.font, c.fill, c.border = HEAD, HEAD_FILL, THIN
        c.alignment = Alignment(horizontal="right" if j > 1 else "left")
    sch["A1"], sch["A1"].font = f"Debt schedule, every {every}", TITLE
    sch["A2"] = (
        "Formulas on the LBO sheet's assumptions and the DCF sheet's operating case. Covenant breaches in red. "
        "Detail rows fold with the + on the left."
    )
    sch["A2"].font = NOTE
    for label, row in L.items():
        c = sch.cell(row, 1, label)
        c.font = RATIO if label in LBO_RATIOS else H if label in LBO_BOLD else CALC
        if label in LBO_DETAIL or label in LBO_RATIOS:
            c.alignment = Alignment(indent=1)
        if label.startswith("Check"):
            c.font = NOTE
    sch.cell(L["Revenue"], 2, f"=Revenue_LTM/{P}")
    sch.cell(L["Senior debt, end"], 2, "=LBO_Senior0")
    sch.cell(L["Subordinated debt, end"], 2, "=LBO_Sub0")
    sch.cell(L["Revolver, end"], 2, 0)
    sch.cell(L["Cash, end"], 2, "=LBO_MinCash")
    for k in range(n * P):
        col, prev = get_column_letter(first + k), get_column_letter(first + k - 1)
        dcf = get_column_letter(2 + k // P + 1)  # year t of the DCF sheet sits in column 2 + t

        def at(label: str, c: str = col) -> str:
            return f"{c}{L[label]}"

        before = at("Cash before revolver and sweep")
        f = {
            "Revenue": f"=DCF!{dcf}{R['Revenue']}/{P}",
            "Operating income": f"=DCF!{dcf}{R['Operating income']}/{P}",
            "Depreciation and amortisation": f"={at('Revenue')}*LBO_DA",
            "EBITDA": f"={at('Operating income')}+{at('Depreciation and amortisation')}",
            "Senior interest": f"={at('Senior debt, end', prev)}*LBO_SeniorRate/{P}",
            "Subordinated interest": f"={at('Subordinated debt, end', prev)}*LBO_SubRate/{P}",
            "Revolver interest": f"={at('Revolver, end', prev)}*LBO_RevolverRate/{P}",
            "Taxes": (
                f"=MAX({at('Operating income')}-{at('Senior interest')}-{at('Subordinated interest')}"
                f"-{at('Revolver interest')},0)*Tax_Marginal"
            ),
            "Capital expenditure": f"={at('Revenue')}*LBO_Capex",
            # The year's working capital build, spread evenly over its periods.
            "Change in working capital": (
                f"=(DCF!{dcf}{R['Revenue']}-DCF!{get_column_letter(1 + k // P + 1)}{R['Revenue']})*LBO_NWC/{P}"
            ),
            "Free cash flow after interest": (
                f"={at('EBITDA')}-{at('Senior interest')}-{at('Subordinated interest')}-{at('Revolver interest')}"
                f"-{at('Taxes')}-{at('Capital expenditure')}-{at('Change in working capital')}"
            ),
            "Mandatory repayment": f"=MIN(LBO_Senior0*LBO_SeniorAmort/{P},{at('Senior debt, end', prev)})",
            "Cash before revolver and sweep": (
                f"={at('Cash, end', prev)}+{at('Free cash flow after interest')}-{at('Mandatory repayment')}"
            ),
            "Revolver drawn": (
                f"=IF({before}<LBO_MinCash,MIN(LBO_MinCash-{before},LBO_RevolverCap-{at('Revolver, end', prev)}),0)"
            ),
            "Revolver repaid": f"=IF({before}>LBO_MinCash,MIN({before}-LBO_MinCash,{at('Revolver, end', prev)}),0)",
            "Cash sweep": (
                f"=MIN(MAX({before}+{at('Revolver drawn')}-{at('Revolver repaid')}-LBO_MinCash,0)*LBO_Sweep,"
                f"{at('Senior debt, end', prev)}-{at('Mandatory repayment')})"
            ),
            "Senior debt, end": f"={at('Senior debt, end', prev)}-{at('Mandatory repayment')}-{at('Cash sweep')}",
            "Subordinated debt, end": f"={at('Subordinated debt, end', prev)}",
            "Revolver, end": f"={at('Revolver, end', prev)}+{at('Revolver drawn')}-{at('Revolver repaid')}",
            "Cash, end": f"={before}+{at('Revolver drawn')}-{at('Revolver repaid')}-{at('Cash sweep')}",
            "Net debt / annualised EBITDA": (
                f"=IF({at('EBITDA')}>0,({at('Senior debt, end')}+{at('Subordinated debt, end')}"
                f'+{at("Revolver, end")}-{at("Cash, end")})/({at("EBITDA")}*{P}),"n/a")'
            ),
            "Cash available for debt service": (
                f"={at('EBITDA')}-{at('Taxes')}-{at('Capital expenditure')}-{at('Change in working capital')}"
            ),
            "Debt service": (
                f"={at('Senior interest')}+{at('Subordinated interest')}+{at('Revolver interest')}"
                f"+{at('Mandatory repayment')}"
            ),
            "Debt service coverage": (
                f'=IF({at("Debt service")}>0,{at("Cash available for debt service")}/{at("Debt service")},"n/a")'
            ),
            "Covenant: leverage": (
                f"=IF(AND(ISNUMBER({at('Net debt / annualised EBITDA')}),"
                f'{at("Net debt / annualised EBITDA")}<=LBO_MaxLev),"OK","Breach")'
            ),
            "Covenant: debt service": (
                f'=IF({at("Debt service")}>0,IF({at("Debt service coverage")}>=LBO_MinDSCR,"OK","Breach"),"OK")'
            ),
            "Check: no debt balance below zero": (
                f"=IF(AND({at('Senior debt, end')}>-0.5,{at('Subordinated debt, end')}>-0.5,"
                f'{at("Revolver, end")}>-0.5),"OK","Error")'
            ),
        }
        for label, formula in f.items():
            sch.cell(L[label], first + k, formula)
    check_row = L["Check: no debt balance below zero"]
    sch.cell(check_row, 2, f'=IF(COUNTIF(C{check_row}:{col_last}{check_row},"Error")=0,"OK","Error")')
    _name(wb, "Check_Schedule", f"{SCH}$B${check_row}")
    for label, row in L.items():
        for c in range(2, last + 1):
            cell = sch.cell(row, c)
            cell.font = RATIO if label in LBO_RATIOS else H if label in LBO_BOLD else CALC
            cell.number_format = MULT if label in LBO_RATIOS else NUM
            if label.startswith(("Covenant", "Check")):
                cell.alignment = Alignment(horizontal="right")
    for label in ("Free cash flow after interest", "Cash, end"):
        for c in range(2, last + 1):
            sch.cell(L[label], c).border = TOP
    for r in range(top, check_row + 1):  # reported close | forecast periods
        cell = sch.cell(r, first)
        cell.border = Border(left=Side(style="dashed", color=MUTED), top=cell.border.top, bottom=cell.border.bottom)
    for label in ("Covenant: leverage", "Covenant: debt service"):
        sch.conditional_formatting.add(f"C{L[label]}:{col_last}{L[label]}", _flag("Breach"))
    _fold(sch, [L[label] for label in LBO_DETAIL])

    _widths(sch, {"A": 34, **{get_column_letter(c): 12 for c in range(2, last + 1)}})
    sch.freeze_panes = f"C{top + 1}"
    _widths(
        ws,
        {
            "A": 40, "B": 13, "C": 10, "D": 3, "E": 34, "F": 14, "G": 3, "H": 34, "I": 14, "J": 3,
            "K": 28, "L": 11, "M": 11, "N": 11, "O": 11, "P": 11,
        },
    )  # fmt: skip


# Number formats for money, by display unit. Values stay in units, so every formula is exact; only
# what Excel shows changes (a trailing comma divides the display by 1,000).
SCALES = {
    "units": ("", NUM),
    "thousands": ("thousands", '#,##0,;(#,##0,);"–"'),
    "millions": ("millions", '#,##0.0,,;(#,##0.0,,);"–"'),
}


def pick_scale(case: Case, scale: str = "auto") -> str:
    if scale in SCALES:
        return scale
    revenue = abs(case.assumptions["revenue"].value)
    return "millions" if revenue >= 1e9 else "thousands" if revenue >= 1e6 else "units"


def unit_line(case: Case, scale: str) -> str:
    word, _ = SCALES[scale]
    cur = case.snapshot.financial_currency
    return f"{cur} in {word}, shares in {word}, except per-share data" if word else f"Amounts in {cur}"


def _rescale(wb: Workbook, case: Case, scale: str) -> None:
    _, fmt = SCALES[scale]
    s = case.snapshot
    head = f"{s.name} ({s.ticker}). {unit_line(case, scale)}."
    for ws in wb.worksheets:
        if ws.title == "Cover":
            continue
        for row in ws.iter_rows():
            for cell in row:
                if cell.number_format == NUM:
                    cell.number_format = fmt
        a2 = ws["A2"]
        a2.value = f"{head} {a2.value}" if a2.value else head
        a2.font = NOTE


CONTENTS = [
    ("Inputs", "Every assumption, its value and its source. Blue cells can be changed."),
    ("Cost of capital", "Levered beta, cost of equity and debt, the weights, the cost of capital."),
    ("DCF", "Ten years of free cash flow to the firm and the terminal year."),
    ("Valuation", "From operating value to value per share, with the sensitivity grid."),
    ("LBO", "The buyout on one screen: assumptions, sources and uses, returns, stories, IRR grid."),
    ("Debt schedule", "The debt, the revolver and the covenant tests, period by period."),
    ("Scenarios", "Bear, base and bull stories, their sources and their values."),
]
CHECKS = [
    ("The equity bridge adds up", "Check_Valuation"),
    ("Buyout sources equal uses", "Check_LBO"),
    ("No debt balance falls below zero", "Check_Schedule"),
]


def _cover(wb: Workbook, case: Case, scale: str) -> None:
    """The first sheet a banker expects: what the model is, what is in it, and whether it holds."""
    ws = wb.create_sheet("Cover", 0)
    s = case.snapshot
    ws["B2"], ws["B2"].font = s.name, Font(name=FACE, size=18, bold=True, color=NAVY)
    ws["B3"], ws["B3"].font = "Valuation and leveraged buyout model", Font(name=FACE, size=12, color=INK)
    ws["B4"], ws["B4"].font = unit_line(case, scale), NOTE
    facts = [
        ("Ticker", s.ticker),
        ("Industry", case.industry),
        ("Financial statements to", str(s.as_of)),
        ("Reporting currency", s.financial_currency),
        ("Generated", date.today().isoformat()),
        ("Built with", "EquiVal, https://equival.onrender.com"),
        ("Reference data", "Aswath Damodaran's public datasets (NYU Stern), January 2026"),
    ]
    _panel_head(ws, 6, 2, "About this model", 3)
    for i, (k, v) in enumerate(facts, start=7):
        ws.cell(i, 2, k).font = CALC
        ws.cell(i, 3, v).font = CALC

    r = 7 + len(facts) + 1
    _panel_head(ws, r, 2, "Key outputs", 3)
    outputs = [
        ("Value per share", "=ValuePerShare", NUM2),
        ("Share price", "=Price", NUM2),
        ("Upside", "=Upside_Pct", PCT1),
        ("Buyout IRR", "=LBO_IRR", PCT1),
        ("Buyout multiple of money", "=LBO_MOIC", MULT),
    ]
    for i, (k, f, fmt) in enumerate(outputs, start=r + 1):
        ws.cell(i, 2, k).font = CALC
        c = ws.cell(i, 3, f)
        c.number_format, c.font, c.alignment = (
            fmt,
            Font(name=FACE, size=10, bold=True, color=GREEN),
            Alignment(horizontal="left"),
        )

    r += len(outputs) + 2
    _panel_head(ws, r, 2, "Contents", 3)
    for i, (sheet, what) in enumerate((c for c in CONTENTS if c[0] in wb.sheetnames), start=r + 1):
        c = ws.cell(i, 2, sheet)
        c.hyperlink = f"#'{sheet}'!A1"
        c.font = Font(name=FACE, size=10, color=NAVY, underline="single")
        ws.cell(i, 3, what).font = CALC
        r_end = i

    r = r_end + 2
    _panel_head(ws, r, 2, "How to read the cells", 3)
    legend = [
        ("1,234", Font(name=FACE, size=10, color=BLUE), "Input: type over it and the model follows."),
        ("1,234", CALC, "Formula: computed, do not overwrite."),
        ("1,234", Font(name=FACE, size=10, color=GREEN), "Link: pulled from another sheet."),
        ("(1,234)", CALC, "Negative numbers in brackets; a dash is zero."),
        ("Breach", Font(name=FACE, size=10, bold=True, color=RED), "A covenant breach or a failed check."),
    ]
    for i, (sample, font, what) in enumerate(legend, start=r + 1):
        c = ws.cell(i, 2, sample)
        c.font, c.alignment = font, Alignment(horizontal="right")
        ws.cell(i, 3, what).font = CALC

    r += len(legend) + 2
    _panel_head(ws, r, 2, "Checks", 3)
    for i, (what, name) in enumerate(CHECKS, start=r + 1):
        ws.cell(i, 2, what).font = CALC
        c = ws.cell(i, 3, f"={name}")
        c.font = Font(name=FACE, size=10, color=GREEN)
    all_ok = " ,".join(f'{n}="OK"' for _, n in CHECKS).replace(" ,", ",")
    i = r + len(CHECKS) + 1
    ws.cell(i, 2, "All checks").font = H
    c = ws.cell(i, 3, f'=IF(AND({all_ok}),"OK","Error")')
    c.font, c.border = KEY, TOTAL
    ws.conditional_formatting.add(f"C{r + 1}:C{i}", _flag("Error"))
    _widths(ws, {"A": 3, "B": 30, "C": 70, "D": 3})


# A formula that only points at another sheet: a name defined elsewhere, or Sheet!A1.
_LINK = re.compile(r"^=-?(?:'[^']+'|[A-Za-z][\w ]*)?!?\$?[A-Za-z_][\w.]*\$?\d*$")


def _house_style(wb: Workbook, company: str) -> None:
    """The finishing pass every sheet gets: no gridlines, Arial throughout, links in green, the
    failed checks in red, and a page set-up a banker can print."""
    home = {}
    for name, dn in wb.defined_names.items():
        text = dn.attr_text or ""
        home[name] = text.split("!")[0].strip("'")
    for ws in wb.worksheets:
        ws.sheet_view.showGridLines = False
        ws.sheet_view.zoomScale = 90
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is None:
                    continue
                f = cell.font
                if f.name != FACE:
                    cell.font = Font(
                        name=FACE, size=10, bold=f.bold, italic=f.italic, color=f.color, underline=f.underline
                    )
                    f = cell.font
                v = cell.value
                if isinstance(v, str) and v.startswith("=") and _LINK.match(v):
                    target = v.lstrip("=-")
                    sheet = target.split("!")[0].strip("'") if "!" in target else home.get(target)
                    colour = (f.color.rgb if f.color is not None else "") or ""
                    if sheet and sheet != ws.title and str(colour).endswith(INK):
                        cell.font = Font(name=FACE, size=f.size, bold=f.bold, italic=f.italic, color=GREEN)
                if v == "Error" or (isinstance(v, str) and v.startswith("=") and '"Error"' in v):
                    ws.conditional_formatting.add(cell.coordinate, _flag("Error"))
        ps = ws.page_setup
        ps.orientation, ps.paperSize = "landscape", ws.PAPERSIZE_A4
        ps.fitToWidth, ps.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_margins.left = ws.page_margins.right = 0.4
        ws.page_margins.top = ws.page_margins.bottom = 0.6
        ws.oddHeader.center.text = "&A"
        ws.oddFooter.left.text = company
        ws.oddFooter.right.text = "Page &P of &N"
    for title, rows in (("DCF", "3:3"), ("Debt schedule", "4:4")):
        if title in wb.sheetnames:
            wb[title].print_title_rows = rows
            wb[title].print_title_cols = "A:A"


def workbook(
    case: Case,
    sensitivity: dict[str, Any] | None = None,
    stories: dict[str, Any] | None = None,
    lbo_overrides: dict[str, float] | None = None,
    story_overrides: dict[str, float] | None = None,
    scale: str = "auto",
) -> bytes:
    wb = Workbook()
    _inputs(wb, case)
    coc = case.cost_of_capital
    _wacc(wb, coc.debt_weight / coc.equity_weight if case.snapshot.private else None)
    y1 = first_forecast_year(case)
    _dcf(wb, y1)
    _valuation(wb, sensitivity, case.assumptions["price"].value or None)
    lbo_inputs, lbo_assumptions = lbo_case(case, lbo_overrides)
    try:
        lbo_story = lbo_stories(case, lbo_overrides, story_overrides)
    except Exception:  # a story the model cannot run leaves the panel out, not the export
        lbo_story = None
    _lbo(wb, lbo_inputs, lbo_assumptions, lbo_story, y1)
    if stories:
        _stories(wb, stories)
    # Cost of capital years 1-5 follows the inputs unless the user fixed it in EquiVal.
    if case.assumptions["wacc_initial"].source == "user":
        ws = wb["Cost of capital"]
        ws["B11"] = case.assumptions["wacc_initial"].value
        ws["B11"].font = INPUT
        ws["C11"], ws["C11"].font = "set by user in EquiVal", NOTE
    chosen = pick_scale(case, scale)
    _rescale(wb, case, chosen)
    _cover(wb, case, chosen)
    _house_style(wb, f"{case.snapshot.name} ({case.snapshot.ticker})")
    wb.active = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
