"""A leveraged buyout, year by year.

The sponsor buys the company at an entry multiple of EBITDA, funds it with senior and
subordinated debt plus equity, uses the free cash flow to pay interest and repay debt (a
mandatory amortisation on the senior tranche, then a cash sweep), and sells at an exit multiple.

The operating case comes from the DCF projection (revenue and operating margin), so the LBO and
the DCF argue from the same story. Interest is computed on the opening balance of each year, so
the model has no circular reference and the Excel export can reproduce it with plain formulas.

Two maintenance covenants are tested every year: net debt / EBITDA must stay at or under a
ceiling, and the debt service coverage ratio (cash available for debt service over interest plus
scheduled repayment) at or over a floor.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Any

import numpy as np


@dataclass(frozen=True, slots=True)
class LBOInputs:
    ltm_revenue: float  # last reported revenue, the base for year 1 working capital
    revenue: list[float]  # projected revenue, year 1 onward
    ebit: list[float]  # projected operating income
    ltm_ebitda: float  # entry EBITDA
    da_pct_revenue: float  # depreciation and amortisation as a share of revenue
    capex_pct_revenue: float
    nwc_pct_change_revenue: float  # working capital tied up per unit of new revenue
    tax_rate: float
    entry_multiple: float
    exit_multiple: float
    senior_multiple: float  # senior debt as a multiple of entry EBITDA
    senior_rate: float
    senior_amortisation: float  # share of the original senior debt repaid each year
    sub_multiple: float
    sub_rate: float
    fees_pct: float = 0.02  # transaction fees, a share of enterprise value
    cash_sweep: float = 1.0  # share of excess cash used to repay senior debt early
    min_cash: float = 0.0
    years: int = 5
    max_leverage: float = float("inf")  # covenant: net debt / EBITDA at most this
    min_dscr: float = 0.0  # covenant: cash available for debt service / debt service at least this


@dataclass(frozen=True, slots=True)
class LBOResult:
    sources: dict[str, float]
    uses: dict[str, float]
    years: dict[str, list[float]]
    exit: dict[str, float]
    irr: float | None
    moic: float
    checks: list[str] = field(default_factory=list)
    covenants: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def irr(cash_flows: list[float]) -> float | None:
    """Internal rate of return by bisection on the NPV; None when it is not defined."""

    def npv(rate: float) -> float:
        return sum(cf / (1 + rate) ** t for t, cf in enumerate(cash_flows))

    lo, hi = -0.99, 10.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def run(inp: LBOInputs) -> LBOResult:
    n = min(inp.years, len(inp.revenue))
    ev = inp.entry_multiple * inp.ltm_ebitda
    senior0 = inp.senior_multiple * inp.ltm_ebitda
    sub0 = inp.sub_multiple * inp.ltm_ebitda
    fees = inp.fees_pct * ev
    equity0 = ev + fees + inp.min_cash - senior0 - sub0
    checks: list[str] = []
    if equity0 <= 0:
        checks.append("Debt covers the whole price: sponsor equity is zero or negative.")

    keys = [
        "revenue", "ebitda", "da", "ebit", "senior_interest", "sub_interest", "taxes", "capex",
        "nwc_change", "fcf", "mandatory", "sweep", "senior_end", "sub_end", "cash_end",
        "leverage", "interest_cover", "cfads", "debt_service", "dscr",
    ]  # fmt: skip
    y: dict[str, list[float]] = {k: [] for k in keys}
    senior, sub, cash = senior0, sub0, inp.min_cash
    prev_revenue = inp.ltm_revenue

    for i in range(n):
        rev, ebit = inp.revenue[i], inp.ebit[i]
        da = rev * inp.da_pct_revenue
        ebitda = ebit + da
        si, ji = senior * inp.senior_rate, sub * inp.sub_rate
        taxes = max(ebit - si - ji, 0.0) * inp.tax_rate
        capex = rev * inp.capex_pct_revenue
        dnwc = (rev - prev_revenue) * inp.nwc_pct_change_revenue
        fcf = ebitda - si - ji - taxes - capex - dnwc
        mandatory = min(senior0 * inp.senior_amortisation, senior)
        available = cash + fcf - mandatory - inp.min_cash
        sweep = min(max(available, 0.0) * inp.cash_sweep, senior - mandatory)
        senior = senior - mandatory - sweep
        cash = cash + fcf - mandatory - sweep
        if cash < 0:
            checks.append(f"Year {i + 1}: cash is negative, free cash flow has not covered debt service so far.")
        cfads = ebitda - taxes - capex - dnwc
        service = si + ji + mandatory
        for k, v in (
            ("revenue", rev), ("ebitda", ebitda), ("da", da), ("ebit", ebit),
            ("senior_interest", si), ("sub_interest", ji), ("taxes", taxes), ("capex", capex),
            ("nwc_change", dnwc), ("fcf", fcf), ("mandatory", mandatory), ("sweep", sweep),
            ("senior_end", senior), ("sub_end", sub), ("cash_end", cash),
            ("leverage", (senior + sub - cash) / ebitda if ebitda > 0 else float("nan")),
            ("interest_cover", ebitda / (si + ji) if si + ji > 0 else float("inf")),
            ("cfads", cfads), ("debt_service", service),
            ("dscr", cfads / service if service > 0 else float("inf")),
        ):  # fmt: skip
            y[k].append(float(v))
        prev_revenue = rev

    breaches = [
        {"year": i + 1, "covenant": name, "value": y[key][i], "limit": limit}
        for i in range(n)
        for name, key, limit, broken in (
            ("leverage", "leverage", inp.max_leverage, not y["leverage"][i] <= inp.max_leverage),
            ("dscr", "dscr", inp.min_dscr, not y["dscr"][i] >= inp.min_dscr),
        )
        if broken
    ]
    for b in breaches:
        what = "net debt / EBITDA above" if b["covenant"] == "leverage" else "debt service coverage below"
        checks.append(f"Year {b['year']}: covenant breached, {what} {b['limit']:.2f}x ({b['value']:.2f}x).")

    exit_ebitda = y["ebitda"][-1] if n else 0.0
    exit_ev = exit_ebitda * inp.exit_multiple
    net_debt_exit = senior + sub - cash
    exit_equity = exit_ev - net_debt_exit
    moic = exit_equity / equity0 if equity0 > 0 else float("nan")
    rate = irr([-equity0] + [0.0] * (n - 1) + [exit_equity]) if equity0 > 0 and n else None

    # Value creation: how much of the equity gain came from EBITDA growth, multiple change and debt paydown.
    gain = exit_equity - equity0
    ebitda_growth = (exit_ebitda - inp.ltm_ebitda) * inp.entry_multiple
    multiple = (inp.exit_multiple - inp.entry_multiple) * exit_ebitda
    deleveraging = (senior0 + sub0 - inp.min_cash) - net_debt_exit
    leakage = gain - ebitda_growth - multiple - deleveraging  # fees, mostly

    return LBOResult(
        sources={"senior_debt": senior0, "subordinated_debt": sub0, "sponsor_equity": equity0},
        uses={"enterprise_value": ev, "fees": fees, "minimum_cash": inp.min_cash},
        years=y,
        exit={
            "ebitda": exit_ebitda,
            "enterprise_value": exit_ev,
            "net_debt": net_debt_exit,
            "equity": exit_equity,
            "bridge_ebitda_growth": ebitda_growth,
            "bridge_multiple": multiple,
            "bridge_deleveraging": deleveraging,
            "bridge_fees_and_other": leakage,
        },
        irr=rate,
        moic=float(moic),
        checks=checks,
        covenants={"max_leverage": inp.max_leverage, "min_dscr": inp.min_dscr, "breaches": breaches},
    )


def grid(inp: LBOInputs, entry: list[float], exit_: list[float]) -> dict[str, Any]:
    """IRR across entry and exit multiples."""
    rows = [[run(replace(inp, entry_multiple=e, exit_multiple=x)).irr for x in exit_] for e in entry]
    return {
        "entry": entry,
        "exit": exit_,
        "irr": [[None if v is None or not np.isfinite(v) else v for v in r] for r in rows],
    }
