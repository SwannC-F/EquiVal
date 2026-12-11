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
from equival.core.lbo import LBOInputs, period_label
from equival.core.provenance import Sourced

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

# name in the workbook → (assumption key, label, number format), in three panels side by side
INPUT_PANELS: list[tuple[str, list[tuple[str, str, str, str]]]] = [
    (
        "Operations",
        [
            ("Revenue_LTM", "revenue", "Revenue, last twelve months", NUM),
            ("EBIT_LTM", "operating_income", "Operating income, as reported", NUM),
            ("Leases", "leases", "Lease liability, in debt", NUM),
            ("Lease_Adjust", "lease_adjustment", "Add lease interest back (1 = yes)", "0"),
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
        f"Statements to {s.as_of} · {case.industry} · blue = input, black = formula · point at a value for its source"
    )
    ws["A2"].font = NOTE
    for p, (title, rows) in enumerate(INPUT_PANELS):
        c0 = 1 + 4 * p
        head = ws.cell(4, c0, title)
        head.font = H
        for j, text in enumerate(("Input", "Value", "Source")):
            c = ws.cell(5, c0 + j, text)
            c.font, c.fill, c.border = H, HEAD_FILL, THIN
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
    _widths(ws, {"A": 44, "B": 20, "C": 4})
    if not sensitivity:
        return
    # The two-way sensitivity, next to the value it moves. Green above today's price, red below.
    xs, ys = list(sensitivity["x_values"]), list(sensitivity["y_values"])
    xl, yl = _axis_label(sensitivity["x"]), _axis_label(sensitivity["y"])
    ws.cell(2, 4, f"Value per share by {yl.lower()} (rows) and {xl.lower()} (columns)").font = H
    ws.cell(3, 4, "Computed by EquiVal for the inputs as exported; this grid does not recalculate.").font = NOTE
    corner = ws.cell(5, 4, f"{yl} \\ {xl}")
    corner.font, corner.fill = H, HEAD_FILL
    for j, x in enumerate(xs, start=5):
        c = ws.cell(5, j, x)
        c.font, c.fill, c.number_format = H, HEAD_FILL, _axis_fmt(sensitivity["x"])
    for i, (y, row) in enumerate(zip(ys, sensitivity["values"], strict=True), start=6):
        c = ws.cell(i, 4, y)
        c.font, c.fill, c.number_format = H, HEAD_FILL, _axis_fmt(sensitivity["y"])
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
]  # fmt: skip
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


def _panel_head(ws: Worksheet, row: int, col: int, title: str) -> None:
    ws.cell(row, col, title).font = H


def _lbo(wb: Workbook, inp: LBOInputs, a: dict[str, Sourced], stories: dict[str, Any] | None) -> None:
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
    _panel_head(ws, 4, 1, "Assumptions")
    for j, text in enumerate(("Input", "Value", "Source")):
        c = ws.cell(5, 1 + j, text)
        c.font, c.fill, c.border = H, HEAD_FILL, THIN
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
            ws.cell(i, col, label).font = H if label.startswith(("Total", "Sponsor")) else CALC
            c = ws.cell(i, col + 1, formula)
            c.number_format = fmt
            c.font = KEY if name in ("LBO_IRR", "LBO_MOIC") else CALC
            if name:
                _name(wb, name, f"LBO!${get_column_letter(col + 1)}${i}")
            if label.startswith("Total"):
                ws.cell(i, col).border = TOP
                c.border = TOP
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
            ("Total uses", "=LBO_EV+LBO_FeeAmt+LBO_MinCash", NUM, None),
            ("Senior debt", "=LBO_SeniorX*LBO_EBITDA0", NUM, "LBO_Senior0"),
            ("Subordinated debt", "=LBO_SubX*LBO_EBITDA0", NUM, "LBO_Sub0"),
            ("Sponsor equity", "=LBO_EV+LBO_FeeAmt+LBO_MinCash-LBO_Senior0-LBO_Sub0", NUM, "LBO_Equity0"),
            ("Total sources", "=LBO_Senior0+LBO_Sub0+LBO_Equity0", NUM, None),
            ("Revolver commitment, undrawn", "=LBO_RevolverX*LBO_EBITDA0", NUM, "LBO_RevolverCap"),
            ("Opening net debt / EBITDA", "=(LBO_Senior0+LBO_Sub0-LBO_MinCash)/LBO_EBITDA0", MULT, None),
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
        _panel_head(ws, 4, 11, "Three operating stories")
        for j, text in enumerate(("", "Bear", "Base", "Bull"), start=11):
            c = ws.cell(5, j, text)
            c.font, c.fill, c.border = H, HEAD_FILL, THIN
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
    _panel_head(ws, g, 11, "IRR by entry (rows) and exit (columns) multiple")
    steps = (-2, -1, 0, 1, 2)
    corner = ws.cell(g + 1, 11, "Entry \\ exit")
    corner.font, corner.fill = H, HEAD_FILL
    for j, d in enumerate(steps, start=12):
        c = ws.cell(g + 1, j, f"=LBO_Exit{d:+d}" if d else "=LBO_Exit")
        c.number_format, c.font, c.fill = MULT, H, HEAD_FILL
    for i, d in enumerate(steps, start=g + 2):
        c = ws.cell(i, 11, f"=LBO_Entry{d:+d}" if d else "=LBO_Entry")
        c.number_format, c.font, c.fill = MULT, H, HEAD_FILL
        for j in range(12, 12 + len(steps)):
            e, x = f"$K{i}", f"{get_column_letter(j)}${g + 1}"
            eq0 = f"({e}*LBO_EBITDA0*(1+LBO_Fees)+LBO_MinCash-LBO_Senior0-LBO_Sub0)"
            eq1 = f"({x}*LBO_ExitEBITDA-LBO_ExitNetDebt)"
            cell = ws.cell(i, j, f'=IF(AND({eq0}>0,{eq1}>0),({eq1}/{eq0})^(1/{n})-1,"n/a")')
            cell.number_format = PCT
            cell.font = KEY if d == 0 and j == 14 else CALC
    ws.conditional_formatting.add(f"L{g + 2}:P{g + 6}", _diverging(0.20))
    ws.cell(g + 7, 11, "Shaded against a 20 % hurdle: green clears it, red falls short.").font = NOTE

    # The schedule, one column per period.
    head = ["", "Close"] + [period_label(i, P) for i in range(n * P)]
    for j, text in enumerate(head, start=1):
        c = sch.cell(top, j, text)
        c.font, c.fill, c.border = H, HEAD_FILL, THIN
        c.alignment = Alignment(horizontal="right" if j > 1 else "left")
    sch["A1"], sch["A1"].font = f"Debt schedule, every {every}", TITLE
    sch["A2"] = "Formulas on the LBO sheet's assumptions and the DCF sheet's operating case. Covenant breaches in red."
    sch["A2"].font = NOTE
    for label, row in L.items():
        sch.cell(row, 1, label).font = CALC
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
        }
        for label, formula in f.items():
            sch.cell(L[label], first + k, formula)
    mult_rows = {"Net debt / annualised EBITDA", "Debt service coverage"}
    for label, row in L.items():
        for c in range(2, last + 1):
            cell = sch.cell(row, c)
            cell.font = CALC
            cell.number_format = MULT if label in mult_rows else NUM
            if label.startswith("Covenant"):
                cell.alignment = Alignment(horizontal="right")
    for label in ("Free cash flow after interest", "Cash, end"):
        for c in range(1, last + 1):
            sch.cell(L[label], c).font = H
            sch.cell(L[label], c).border = TOP
    breach = CellIsRule(operator="equal", formula=['"Breach"'], font=Font(bold=True, color="B42318"))
    for label in ("Covenant: leverage", "Covenant: debt service"):
        sch.conditional_formatting.add(f"C{L[label]}:{col_last}{L[label]}", breach)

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


def _rescale(wb: Workbook, case: Case, scale: str) -> None:
    word, fmt = SCALES[scale]
    cur = case.snapshot.financial_currency
    unit = f"Amounts in {cur} {word}, shares in {word}" if word else f"Amounts in {cur}"
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.number_format == NUM:
                    cell.number_format = fmt
        a2 = ws["A2"]
        a2.value = f"{unit}. {a2.value}" if a2.value else unit
        a2.font = NOTE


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
    _wacc(wb)
    _dcf(wb)
    _valuation(wb, sensitivity, case.assumptions["price"].value or None)
    lbo_inputs, lbo_assumptions = lbo_case(case, lbo_overrides)
    try:
        lbo_story = lbo_stories(case, lbo_overrides, story_overrides)
    except Exception:  # a story the model cannot run leaves the panel out, not the export
        lbo_story = None
    _lbo(wb, lbo_inputs, lbo_assumptions, lbo_story)
    if stories:
        _stories(wb, stories)
    # Cost of capital years 1-5 follows the inputs unless the user fixed it in EquiVal.
    if case.assumptions["wacc_initial"].source == "user":
        ws = wb["Cost of capital"]
        ws["B11"] = case.assumptions["wacc_initial"].value
        ws["B11"].font = INPUT
        ws["C11"], ws["C11"].font = "set by user in EquiVal", NOTE
    _rescale(wb, case, pick_scale(case, scale))
    wb.active = wb.sheetnames.index("Valuation")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
