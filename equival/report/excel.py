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
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.worksheet import Worksheet

from equival.build import Case, lbo_case
from equival.core.dcf import YEARS
from equival.core.lbo import LBOInputs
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


LBO_INPUTS: list[tuple[str, str, str, str]] = [
    ("LBO_Entry", "entry_multiple", "Entry EV / EBITDA", MULT),
    ("LBO_Exit", "exit_multiple", "Exit EV / EBITDA", MULT),
    ("LBO_SeniorX", "senior_multiple", "Senior debt / EBITDA", MULT),
    ("LBO_SeniorRate", "senior_rate", "Senior interest rate", PCT),
    ("LBO_SeniorAmort", "senior_amortisation", "Senior debt repaid each year, share of the original", PCT),
    ("LBO_SubX", "sub_multiple", "Subordinated debt / EBITDA", MULT),
    ("LBO_SubRate", "sub_rate", "Subordinated interest rate", PCT),
    ("LBO_Fees", "fees_pct", "Transaction fees, share of enterprise value", PCT),
    ("LBO_Sweep", "cash_sweep", "Excess cash used to repay senior debt early", PCT),
    ("LBO_DA", "da_pct_revenue", "Depreciation and amortisation, share of revenue", PCT),
    ("LBO_Capex", "capex_pct_revenue", "Capital expenditure, share of revenue", PCT),
    ("LBO_NWC", "nwc_pct_change_revenue", "Working capital tied up per unit of new revenue", PCT),
    ("LBO_MaxLev", "max_leverage", "Covenant: net debt / EBITDA at most", MULT),
    ("LBO_MinDSCR", "min_dscr", "Covenant: debt service coverage at least", MULT),
]
LBO_ROWS = [
    "Year", "Revenue", "Operating income", "Depreciation and amortisation", "EBITDA",
    "Senior interest", "Subordinated interest", "Taxes", "Capital expenditure",
    "Change in working capital", "Free cash flow after interest", "Mandatory repayment",
    "Cash sweep", "Senior debt, end", "Subordinated debt, end", "Cash, end",
    "Net debt / EBITDA", "Cash available for debt service", "Debt service",
    "Debt service coverage", "Covenant: leverage", "Covenant: debt service",
]  # fmt: skip


def _lbo(wb: Workbook, inp: LBOInputs, a: dict[str, Sourced]) -> None:
    ws = wb.create_sheet("LBO")
    ws["A1"], ws["A1"].font = "Leveraged buyout", TITLE
    ws["A2"] = (
        f"Same operating case as the DCF sheet, held {inp.years} years. Interest on opening balances, so "
        "no circular reference. Blue = input, black = formula; change any input and everything below follows."
    )
    ws["A2"].font = NOTE
    for col, text in zip("ABCD", ("Input", "Value", "Source", "Note"), strict=True):
        c = ws[f"{col}4"]
        c.value, c.font, c.fill, c.border = text, H, HEAD_FILL, THIN
    row = 5
    rows_in = [(n, a[k].value, str(a[k].source), a[k].note, label, fmt) for n, k, label, fmt in LBO_INPUTS]
    rows_in.append(
        ("LBO_MinCash", inp.min_cash, "default", "no cash kept on the balance sheet at close", "Minimum cash", NUM)
    )
    for name, value, source, note, label, fmt in rows_in:
        ws.cell(row, 1, label).font = CALC
        cell = ws.cell(row, 2, value)
        cell.font, cell.number_format = INPUT, fmt
        ws.cell(row, 3, source).font = NOTE
        n = ws.cell(row, 4, note)
        n.font, n.data_type = NOTE, "s"
        _name(wb, name, f"LBO!$B${row}")
        row += 1

    def block(title: str, start: int, items: list[tuple[str, str, str, str | None]]) -> int:
        ws.cell(start, 1, title).font = H
        for i, (label, formula, fmt, name) in enumerate(items, start=start + 1):
            ws.cell(i, 1, label).font = CALC
            c = ws.cell(i, 2, formula)
            c.number_format = fmt
            c.font = KEY if name in ("LBO_IRR", "LBO_MOIC") else H if label.startswith("Total") else CALC
            if name:
                _name(wb, name, f"LBO!$B${i}")
        return start + len(items) + 2

    oi0 = f"DCF!$B${R['Operating income']}"
    row = block(
        "Sources and uses",
        row + 1,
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
        ],
    )

    n = min(inp.years, YEARS)
    top = row
    head = ["", "Close"] + [f"Year {t}" for t in range(1, n + 1)]
    for j, text in enumerate(head, start=1):
        c = ws.cell(top, j, text)
        c.font, c.fill, c.border = H, HEAD_FILL, THIN
        c.alignment = Alignment(horizontal="right" if j > 1 else "left")
    L = {label: i for i, label in enumerate(LBO_ROWS, start=top + 1)}
    for label, r in L.items():
        ws.cell(r, 1, label).font = CALC
    ws.cell(L["Year"], 2, 0)
    ws.cell(L["Revenue"], 2, "=Revenue_LTM")
    ws.cell(L["Senior debt, end"], 2, "=LBO_Senior0")
    ws.cell(L["Subordinated debt, end"], 2, "=LBO_Sub0")
    ws.cell(L["Cash, end"], 2, "=LBO_MinCash")
    for t in range(1, n + 1):
        col, prev = get_column_letter(2 + t), get_column_letter(1 + t)
        dcf = get_column_letter(2 + t)  # the DCF sheet has year t in the same column

        def at(label: str, c: str = col) -> str:
            return f"{c}{L[label]}"

        f = {
            "Year": t,
            "Revenue": f"=DCF!{dcf}{R['Revenue']}",
            "Operating income": f"=DCF!{dcf}{R['Operating income']}",
            "Depreciation and amortisation": f"={at('Revenue')}*LBO_DA",
            "EBITDA": f"={at('Operating income')}+{at('Depreciation and amortisation')}",
            "Senior interest": f"={at('Senior debt, end', prev)}*LBO_SeniorRate",
            "Subordinated interest": f"={at('Subordinated debt, end', prev)}*LBO_SubRate",
            "Taxes": f"=MAX({at('Operating income')}-{at('Senior interest')}-{at('Subordinated interest')},0)*Tax_Marginal",
            "Capital expenditure": f"={at('Revenue')}*LBO_Capex",
            "Change in working capital": f"=({at('Revenue')}-{at('Revenue', prev)})*LBO_NWC",
            "Free cash flow after interest": (
                f"={at('EBITDA')}-{at('Senior interest')}-{at('Subordinated interest')}-{at('Taxes')}"
                f"-{at('Capital expenditure')}-{at('Change in working capital')}"
            ),
            "Mandatory repayment": f"=MIN(LBO_Senior0*LBO_SeniorAmort,{at('Senior debt, end', prev)})",
            "Cash sweep": (
                f"=MIN(MAX({at('Cash, end', prev)}+{at('Free cash flow after interest')}-{at('Mandatory repayment')}"
                f"-LBO_MinCash,0)*LBO_Sweep,{at('Senior debt, end', prev)}-{at('Mandatory repayment')})"
            ),
            "Senior debt, end": f"={at('Senior debt, end', prev)}-{at('Mandatory repayment')}-{at('Cash sweep')}",
            "Subordinated debt, end": f"={at('Subordinated debt, end', prev)}",
            "Cash, end": (
                f"={at('Cash, end', prev)}+{at('Free cash flow after interest')}-{at('Mandatory repayment')}-{at('Cash sweep')}"
            ),
            "Net debt / EBITDA": (
                f"=IF({at('EBITDA')}>0,({at('Senior debt, end')}+{at('Subordinated debt, end')}-{at('Cash, end')})"
                f'/{at("EBITDA")},"n/a")'
            ),
            "Cash available for debt service": (
                f"={at('EBITDA')}-{at('Taxes')}-{at('Capital expenditure')}-{at('Change in working capital')}"
            ),
            "Debt service": f"={at('Senior interest')}+{at('Subordinated interest')}+{at('Mandatory repayment')}",
            "Debt service coverage": (
                f'=IF({at("Debt service")}>0,{at("Cash available for debt service")}/{at("Debt service")},"n/a")'
            ),
            "Covenant: leverage": (
                f'=IF(AND(ISNUMBER({at("Net debt / EBITDA")}),{at("Net debt / EBITDA")}<=LBO_MaxLev),"OK","Breach")'
            ),
            "Covenant: debt service": (
                f'=IF({at("Debt service")}>0,IF({at("Debt service coverage")}>=LBO_MinDSCR,"OK","Breach"),"OK")'
            ),
        }
        for label, formula in f.items():
            ws.cell(L[label], 2 + t, formula)
    mult_rows = {"Net debt / EBITDA", "Debt service coverage"}
    for label, r in L.items():
        for c in range(2, 3 + n):
            cell = ws.cell(r, c)
            if cell.font != KEY:
                cell.font = CALC
            cell.number_format = MULT if label in mult_rows else "0" if label == "Year" else NUM
            if label.startswith("Covenant"):
                cell.alignment = Alignment(horizontal="right")
    breach = CellIsRule(operator="equal", formula=['"Breach"'], font=Font(bold=True, color="B42318"))
    for label in ("Covenant: leverage", "Covenant: debt service"):
        ws.conditional_formatting.add(f"C{L[label]}:{get_column_letter(2 + n)}{L[label]}", breach)
    for c in range(1, 3 + n):
        ws.cell(L["Free cash flow after interest"], c).font = H
        ws.cell(L["Free cash flow after interest"], c).border = TOP

    last = get_column_letter(2 + n)
    row = block(
        "Exit and returns",
        L[LBO_ROWS[-1]] + 2,
        [
            ("EBITDA in the exit year", f"={last}{L['EBITDA']}", NUM, "LBO_ExitEBITDA"),
            ("Exit enterprise value", "=LBO_ExitEBITDA*LBO_Exit", NUM, "LBO_ExitEV"),
            (
                "Net debt at exit",
                f"={last}{L['Senior debt, end']}+{last}{L['Subordinated debt, end']}-{last}{L['Cash, end']}",
                NUM,
                "LBO_ExitNetDebt",
            ),
            ("Equity at exit", "=LBO_ExitEV-LBO_ExitNetDebt", NUM, "LBO_ExitEquity"),
            ("Multiple of money", "=LBO_ExitEquity/LBO_Equity0", MULT, "LBO_MOIC"),
            (
                "IRR",
                f'=IF(AND(LBO_Equity0>0,LBO_ExitEquity>0),(LBO_ExitEquity/LBO_Equity0)^(1/{n})-1,"n/a")',
                PCT,
                "LBO_IRR",
            ),
            ("Gain from EBITDA growth", "=(LBO_ExitEBITDA-LBO_EBITDA0)*LBO_Entry", NUM, "LBO_GainEBITDA"),
            ("Gain from the change in multiple", "=(LBO_Exit-LBO_Entry)*LBO_ExitEBITDA", NUM, "LBO_GainMultiple"),
            ("Gain from debt paid down", "=LBO_Senior0+LBO_Sub0-LBO_MinCash-LBO_ExitNetDebt", NUM, "LBO_GainDebt"),
            (
                "Fees and other",
                "=LBO_ExitEquity-LBO_Equity0-LBO_GainEBITDA-LBO_GainMultiple-LBO_GainDebt",
                NUM,
                None,
            ),
            ("Total equity gain", "=LBO_ExitEquity-LBO_Equity0", NUM, None),
        ],
    )

    # IRR by entry and exit multiple. The operating case and the debt do not depend on either
    # multiple, so each cell only reprices the entry equity and the exit equity: still a formula.
    ws.cell(row, 1, "IRR by entry multiple (rows) and exit multiple (columns)").font = H
    steps = (-2, -1, 0, 1, 2)
    hr = row + 1
    ws.cell(hr, 1, "Entry \\ exit").font = H
    for j, d in enumerate(steps, start=2):
        c = ws.cell(hr, j, f"=LBO_Exit{d:+d}" if d else "=LBO_Exit")
        c.number_format, c.font, c.fill = MULT, H, HEAD_FILL
    for i, d in enumerate(steps, start=hr + 1):
        c = ws.cell(i, 1, f"=LBO_Entry{d:+d}" if d else "=LBO_Entry")
        c.number_format, c.font, c.fill = MULT, H, HEAD_FILL
        for j in range(2, 2 + len(steps)):
            e, x = f"$A{i}", f"{get_column_letter(j)}${hr}"
            eq0 = f"({e}*LBO_EBITDA0*(1+LBO_Fees)+LBO_MinCash-LBO_Senior0-LBO_Sub0)"
            eq1 = f"({x}*LBO_ExitEBITDA-LBO_ExitNetDebt)"
            cell = ws.cell(i, j, f'=IF(AND({eq0}>0,{eq1}>0),({eq1}/{eq0})^(1/{n})-1,"n/a")')
            cell.number_format = PCT
            cell.font = KEY if d == 0 and j == 4 else CALC
    _widths(
        ws,
        {
            "A": 46,
            "B": 16,
            "C": 14,
            "D": 14,
            "E": 14,
            "F": 14,
            "G": 14,
            **{get_column_letter(c): 14 for c in range(8, 13)},
        },
    )
    ws.column_dimensions["D"].width = 14


def workbook(
    case: Case,
    sensitivity: dict[str, Any] | None = None,
    stories: dict[str, Any] | None = None,
    lbo_overrides: dict[str, float] | None = None,
) -> bytes:
    wb = Workbook()
    _inputs(wb, case)
    _wacc(wb)
    _dcf(wb)
    _valuation(wb)
    lbo_inputs, lbo_assumptions = lbo_case(case, lbo_overrides)
    _lbo(wb, lbo_inputs, lbo_assumptions)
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
