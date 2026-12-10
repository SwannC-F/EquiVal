"""Export a valuation as a live Excel model.

Every number on the DCF, cost-of-capital and valuation sheets is an Excel formula that points
back to the Inputs sheet. Change the growth rate or the beta in Excel and the value per share
moves, the way a banker's model does. Inputs are in blue, formulas in black (the usual
modelling convention), and each input carries its source next to it.

The workbook is checked in the test suite: it is recalculated with the `formulas` package and
must land on the same value per share as the Python engine.
"""

from __future__ import annotations

import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.worksheet import Worksheet

from equival.build import Case
from equival.core.dcf import YEARS

INK = "1F2A37"
BLUE = "1D4ED8"
MUTED = "6B7280"
RULE = "D1D5DB"
BAND = "F3F4F6"
ACCENT = "0F766E"

PCT = "0.00%"
NUM = '#,##0;(#,##0);"–"'
NUM2 = "#,##0.00"
MULT = '0.00"x"'

TITLE = Font(name="Calibri", size=16, bold=True, color=INK)
H = Font(name="Calibri", size=11, bold=True, color=INK)
INPUT = Font(name="Calibri", size=11, color=BLUE)
CALC = Font(name="Calibri", size=11, color=INK)
NOTE = Font(name="Calibri", size=9, italic=True, color=MUTED)
KEY = Font(name="Calibri", size=12, bold=True, color=ACCENT)
THIN = Border(bottom=Side(style="thin", color=RULE))
TOP = Border(top=Side(style="thin", color=INK))
HEAD_FILL = PatternFill("solid", fgColor=BAND)

# name in the workbook → (assumption key, label, number format)
INPUTS: list[tuple[str, str, str, str]] = [
    ("Revenue_LTM", "revenue", "Revenue, last twelve months", NUM),
    ("EBIT_LTM", "operating_income", "Operating income, last twelve months, as reported", NUM),
    ("Leases", "leases", "Lease liability, included in debt", NUM),
    ("Lease_Adjust", "lease_adjustment", "Add lease interest back to operating income (1 = yes, US GAAP)", "0"),
    ("Capital_LTM", "invested_capital", "Invested capital", NUM),
    ("Growth_Y1", "growth_next_year", "Revenue growth, year 1", PCT),
    ("Growth_Y2to5", "growth_years_2_5", "Revenue growth, years 2-5", PCT),
    ("Margin_Target", "target_margin", "Target operating margin", PCT),
    ("Margin_Year", "margin_convergence_year", "Year the target margin is reached", "0"),
    ("SalesCap_Y1to5", "sales_to_capital_1_5", "Sales-to-capital, years 1-5", NUM2),
    ("SalesCap_Y6to10", "sales_to_capital_6_10", "Sales-to-capital, years 6-10", NUM2),
    ("Tax_Effective", "effective_tax", "Effective tax rate", PCT),
    ("Tax_Marginal", "marginal_tax", "Marginal tax rate", PCT),
    ("NOL_Start", "nol", "Net operating loss carried forward", NUM),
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
    ("Mid_Year", "mid_year", "Mid-year discounting (1 = yes)", "0"),
    ("Debt", "debt", "Debt, including leases", NUM),
    ("Cash", "cash", "Cash and short-term investments", NUM),
    ("NonOperating", "non_operating_assets", "Non-operating assets", NUM),
    ("Minority", "minority_interest", "Minority interests", NUM),
    ("Options", "options_value", "Employee options", NUM),
    ("Shares", "shares", "Shares outstanding", NUM),
    ("Price", "price", "Share price", NUM2),
]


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
        f"Figures in {s.financial_currency} · statements to {s.as_of} · {case.industry} · blue = input, black = formula"
    )
    ws["A2"].font = NOTE
    for col, text in zip("ABCD", ("Input", "Value", "Source", "Note"), strict=True):
        c = ws[f"{col}4"]
        c.value, c.font, c.fill, c.border = text, H, HEAD_FILL, THIN
    row = 5
    for name, key, label, fmt in INPUTS:
        sourced = case.assumptions[key]
        ws.cell(row, 1, label).font = CALC
        cell = ws.cell(row, 2, sourced.value)
        cell.font, cell.number_format = INPUT, fmt
        ws.cell(row, 3, str(sourced.source)).font = NOTE
        note = ws.cell(row, 4, sourced.note)
        note.font = NOTE
        note.data_type = "s"  # a note such as "= risk-free rate" is text, not a formula
        _name(wb, name, f"Inputs!$B${row}")
        row += 1
    _widths(ws, {"A": 40, "B": 18, "C": 12, "D": 110})
    ws.freeze_panes = "A5"


def _wacc(wb: Workbook) -> None:
    ws = wb.create_sheet("Cost of capital")
    ws["A1"], ws["A1"].font = "Cost of capital", TITLE
    rows: list[tuple[str, str, str, str | None]] = [
        ("Market value of equity", "=Price*Shares", NUM, "Equity_Market"),
        ("Debt", "=Debt", NUM, None),
        ("Debt / equity", "=Debt/Equity_Market", PCT, "Debt_to_Equity"),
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
        ("Equity_Value weight", "=Equity_Market/(Equity_Market+Debt)", PCT, "Weight_Equity"),
        ("Debt weight", "=Debt/(Equity_Market+Debt)", PCT, "Weight_Debt"),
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
        if name:
            _name(wb, name, f"'Cost of capital'!$B${i}")
    _widths(ws, {"A": 44, "B": 18})


DCF_ROWS = [
    "Year", "Revenue growth", "Revenue", "Operating margin", "Operating income", "Tax rate",
    "Loss carried forward, start", "Loss used", "Taxes", "Loss carried forward, end",
    "After-tax operating income", "Sales-to-capital", "Reinvestment", "Free cash flow to firm",
    "Invested capital", "Return on invested capital", "Cost of capital", "Discount factor",
    "Present value of FCFF",
]  # fmt: skip
R = {label: i for i, label in enumerate(DCF_ROWS, start=4)}


def _dcf(wb: Workbook) -> None:
    ws = wb.create_sheet("DCF")
    ws["A1"], ws["A1"].font = "Free cash flow to the firm", TITLE
    ws["A2"] = "Year 0 is the last twelve months. Terminal column = year 11, the first year of stable growth."
    ws["A2"].font = NOTE
    head = ["", "Base"] + [f"Year {t}" for t in range(1, YEARS + 1)] + ["Terminal"]
    for j, text in enumerate(head, start=1):
        c = ws.cell(3, j, text)
        c.font, c.fill, c.border = H, HEAD_FILL, THIN
        c.alignment = Alignment(horizontal="right" if j > 1 else "left")
    for label, r in R.items():
        ws.cell(r, 1, label).font = CALC

    def ref(label: str, col: int) -> str:
        return f"{get_column_letter(col)}{R[label]}"

    base = 2
    ws.cell(R["Year"], base, 0)
    ws.cell(R["Revenue"], base, "=Revenue_LTM")
    ws.cell(R["Operating income"], base, "=EBIT_LTM+Leases*Kd_PreTax*Lease_Adjust")
    ws.cell(R["Operating margin"], base, f"={ref('Operating income', base)}/Revenue_LTM")
    ws.cell(R["Loss carried forward, end"], base, "=NOL_Start")
    ws.cell(R["Invested capital"], base, "=Capital_LTM")
    ws.cell(R["Discount factor"], base, 1)
    margin0 = ref("Operating margin", base).replace("B", "$B")

    for t in range(1, YEARS + 1):
        c, p = base + t, base + t - 1
        col, prev = get_column_letter(c), get_column_letter(p)
        y = f"{col}{R['Year']}"
        f = {
            "Year": t,
            "Revenue growth": f"=IF({y}=1,Growth_Y1,IF({y}<=5,Growth_Y2to5,Growth_Y2to5+(Growth_Stable-Growth_Y2to5)*({y}-5)/5))",
            "Revenue": f"={prev}{R['Revenue']}*(1+{col}{R['Revenue growth']})",
            "Operating margin": f"={margin0}+(Margin_Target-{margin0})*MIN({y}/MAX(Margin_Year,1),1)",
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
            "Reinvestment": f"=({col}{R['Revenue']}-{prev}{R['Revenue']})/{col}{R['Sales-to-capital']}",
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
            cell.font = CALC
            cell.number_format = (
                PCT if label in pct_rows else "0.0000" if label == "Discount factor"
                else NUM2 if label == "Sales-to-capital" else "0" if label == "Year" else NUM
            )  # fmt: skip
    for c in range(1, base + YEARS + 2):
        ws.cell(R["Free cash flow to firm"], c).font = H
        ws.cell(R["Free cash flow to firm"], c).border = TOP

    _name(
        wb,
        "PV_FCFF_Years",
        f"DCF!$C${R['Present value of FCFF']}:${last}${R['Present value of FCFF']}",
    )
    _name(wb, "FCFF_Stable", f"DCF!${tcol}${R['Free cash flow to firm']}")
    _name(wb, "Discount_Y10", f"DCF!${last}${R['Discount factor']}")
    _widths(ws, {"A": 32, **{get_column_letter(c): 14 for c in range(2, base + YEARS + 2)}})
    ws.freeze_panes = "B4"


def _valuation(wb: Workbook) -> None:
    ws = wb.create_sheet("Valuation")
    ws["A1"], ws["A1"].font = "From operating value to value per share", TITLE
    rows: list[tuple[str, str, str, str | None]] = [
        ("Present value of cash flows, years 1-10", "=SUM(PV_FCFF_Years)", NUM, "PV_CashFlows"),
        ("Terminal value", "=FCFF_Stable/(Wacc_Stable-Growth_Stable)", NUM, "Terminal_Value"),
        ("Present value of terminal value", "=Terminal_Value*Discount_Y10", NUM, "PV_Terminal"),
        ("Value of operating assets", "=PV_CashFlows+PV_Terminal", NUM, "Operating_Value"),
        (
            "Adjusted for the probability of failure",
            "=Operating_Value*(1-Fail_Prob)+Operating_Value*Fail_Proceeds*Fail_Prob",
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
        ("Upside", "=ValuePerShare/Price-1", PCT, "Upside_Pct"),
        ("Share of value in the terminal value", "=PV_Terminal/Operating_Value", PCT, None),
    ]
    for i, (label, formula, fmt, name) in enumerate(rows, start=3):
        ws.cell(i, 1, label).font = CALC
        c = ws.cell(i, 2, formula)
        c.number_format = fmt
        c.font = KEY if name in ("ValuePerShare", "Upside_Pct") else CALC
        if name:
            _name(wb, name, f"Valuation!$B${i}")
    _widths(ws, {"A": 44, "B": 20})


def _static(wb: Workbook, title: str, note: str, table: list[list[Any]], fmt: str) -> None:
    ws = wb.create_sheet(title)
    ws["A1"], ws["A1"].font = title, TITLE
    ws["A2"], ws["A2"].font = note, NOTE
    for i, row in enumerate(table, start=4):
        for j, v in enumerate(row, start=1):
            c = ws.cell(i, j, v)
            if i == 4 or j == 1:
                c.font, c.fill = H, HEAD_FILL
            else:
                c.number_format = fmt
    widths: dict[str, float] = {get_column_letter(j): 14.0 for j in range(2, 12)}
    _widths(ws, {**widths, "A": 22.0})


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
        c.value, c.font, c.fill, c.border = text, H, HEAD_FILL, THIN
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
        c.number_format, c.font, c.border = NUM2, H, TOP
    _widths(ws, {"A": 30.0, "B": 12.0, "C": 60.0, "D": 12.0, "E": 12.0, "F": 60.0})


def workbook(case: Case, sensitivity: dict[str, Any] | None = None, stories: dict[str, Any] | None = None) -> bytes:
    wb = Workbook()
    _inputs(wb, case)
    _wacc(wb)
    _dcf(wb)
    _valuation(wb)
    if sensitivity:
        header = [f"{sensitivity['y']} \\ {sensitivity['x']}", *list(sensitivity["x_values"])]
        body = [[y, *row] for y, row in zip(sensitivity["y_values"], sensitivity["values"], strict=True)]
        _static(
            wb,
            "Sensitivity",
            "Value per share computed by EquiVal for the inputs as exported; this grid does not recalculate.",
            [header, *body],
            NUM2,
        )
    if stories:
        _stories(wb, stories)
    # Cost of capital years 1-5 follows the inputs unless the user fixed it in EquiVal.
    if case.assumptions["wacc_initial"].source == "user":
        ws = wb["Cost of capital"]
        ws["B11"] = case.assumptions["wacc_initial"].value
        ws["B11"].font = INPUT
        ws["C11"], ws["C11"].font = "set by user in EquiVal", NOTE
    wb.active = wb.sheetnames.index("Valuation")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
