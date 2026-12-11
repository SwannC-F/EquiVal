"""A leveraged buyout, year by year.

The sponsor buys the company at an entry multiple of EBITDA, funds it with senior and
subordinated debt plus equity, uses the free cash flow to pay interest and repay debt (a
mandatory amortisation on the senior tranche, then a cash sweep), and sells at an exit multiple.

The operating case comes from the DCF projection (revenue and operating margin), so the LBO and
the DCF argue from the same story. Interest is computed on the opening balance of each year, so
the model has no circular reference and the Excel export can reproduce it with plain formulas.

The model runs annually or quarterly. Each year's revenue and operating income are spread evenly
over its quarters; interest, amortisation and the cash sweep then run quarter by quarter. A
revolving credit facility, undrawn at close, covers any quarter where cash would fall below the
minimum, and is repaid first from later excess cash.

Two maintenance covenants are tested every period: net debt over annualised EBITDA must stay at or
under a ceiling, and the debt service coverage ratio (cash available for debt service over
interest plus scheduled repayment) at or over a floor.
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
    revolver_multiple: float = 0.0  # revolving credit facility, a multiple of entry EBITDA, undrawn at close
    revolver_rate: float = 0.0
    periods_per_year: int = 1  # 1 = annual, 4 = quarterly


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
    periods: dict[str, Any] = field(default_factory=dict)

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


FLOWS = (
    "revenue", "ebitda", "da", "ebit", "senior_interest", "sub_interest", "revolver_interest",
    "taxes", "capex", "nwc_change", "fcf", "mandatory", "revolver_draw", "revolver_repay", "sweep",
    "cfads", "debt_service",
)  # fmt: skip
BALANCES = ("senior_end", "sub_end", "revolver_end", "cash_end")


def period_label(i: int, per_year: int) -> str:
    """'Year 2' for an annual model, 'Year 2 Q3' for a quarterly one (i counts from 0)."""
    year = i // per_year + 1
    return f"Year {year}" if per_year == 1 else f"Year {year} Q{i % per_year + 1}"


def run(inp: LBOInputs) -> LBOResult:
    p = max(1, int(inp.periods_per_year))
    n = min(inp.years, len(inp.revenue))
    ev = inp.entry_multiple * inp.ltm_ebitda
    senior0 = inp.senior_multiple * inp.ltm_ebitda
    sub0 = inp.sub_multiple * inp.ltm_ebitda
    cap = max(inp.revolver_multiple, 0.0) * inp.ltm_ebitda
    fees = inp.fees_pct * ev
    equity0 = ev + fees + inp.min_cash - senior0 - sub0
    checks: list[str] = []
    if equity0 <= 0:
        checks.append("Debt covers the whole price: sponsor equity is zero or negative.")

    keys = [*FLOWS, *BALANCES, "leverage", "dscr"]
    q: dict[str, list[float]] = {k: [] for k in keys}
    senior, sub, revolver, cash = senior0, sub0, 0.0, inp.min_cash
    short_years: set[int] = set()

    for i in range(n * p):
        year = i // p
        rev, ebit = inp.revenue[year] / p, inp.ebit[year] / p
        da = rev * inp.da_pct_revenue
        ebitda = ebit + da
        si, ji, ri = senior * inp.senior_rate / p, sub * inp.sub_rate / p, revolver * inp.revolver_rate / p
        taxes = max(ebit - si - ji - ri, 0.0) * inp.tax_rate
        capex = rev * inp.capex_pct_revenue
        # The year's working capital build, spread evenly over its periods.
        prior = inp.revenue[year - 1] if year else inp.ltm_revenue
        dnwc = (inp.revenue[year] - prior) * inp.nwc_pct_change_revenue / p
        fcf = ebitda - si - ji - ri - taxes - capex - dnwc
        mandatory = min(senior0 * inp.senior_amortisation / p, senior)
        before = cash + fcf - mandatory
        draw = min(inp.min_cash - before, cap - revolver) if before < inp.min_cash else 0.0
        repay = min(before - inp.min_cash, revolver) if before > inp.min_cash else 0.0
        sweep = min(max(before + draw - repay - inp.min_cash, 0.0) * inp.cash_sweep, senior - mandatory)
        senior -= mandatory + sweep
        revolver += draw - repay
        cash = before + draw - repay - sweep
        if cash < inp.min_cash - 1e-6 * max(abs(ev), 1.0):
            short_years.add(year + 1)
        cfads = ebitda - taxes - capex - dnwc
        service = si + ji + ri + mandatory
        net_debt = senior + sub + revolver - cash
        for k, v in (
            ("revenue", rev), ("ebitda", ebitda), ("da", da), ("ebit", ebit), ("senior_interest", si),
            ("sub_interest", ji), ("revolver_interest", ri), ("taxes", taxes), ("capex", capex),
            ("nwc_change", dnwc), ("fcf", fcf), ("mandatory", mandatory), ("revolver_draw", draw),
            ("revolver_repay", repay), ("sweep", sweep), ("cfads", cfads), ("debt_service", service),
            ("senior_end", senior), ("sub_end", sub), ("revolver_end", revolver), ("cash_end", cash),
            ("leverage", net_debt / (ebitda * p) if ebitda > 0 else float("nan")),
            ("dscr", cfads / service if service > 0 else float("inf")),
        ):  # fmt: skip
            q[k].append(float(v))
    for year in sorted(short_years):
        checks.append(
            f"Year {year}: cash falls below the minimum even with the revolver fully drawn: "
            "free cash flow does not cover debt service."
        )

    # The annual view: flows summed, balances at year end, ratios on the year.
    y: dict[str, list[float]] = {k: [] for k in [*FLOWS, *BALANCES, "leverage", "interest_cover", "dscr"]}
    for year in range(n):
        span = slice(year * p, (year + 1) * p)
        for k in FLOWS:
            y[k].append(sum(q[k][span]))
        for k in BALANCES:
            y[k].append(q[k][span][-1])
        e = y["ebitda"][-1]
        net = y["senior_end"][-1] + y["sub_end"][-1] + y["revolver_end"][-1] - y["cash_end"][-1]
        interest = y["senior_interest"][-1] + y["sub_interest"][-1] + y["revolver_interest"][-1]
        y["leverage"].append(net / e if e > 0 else float("nan"))
        y["interest_cover"].append(e / interest if interest > 0 else float("inf"))
        ds = y["debt_service"][-1]
        y["dscr"].append(y["cfads"][-1] / ds if ds > 0 else float("inf"))

    breaches = [
        {"period": period_label(i, p), "year": i // p + 1, "covenant": name, "value": q[key][i], "limit": limit}
        for i in range(n * p)
        for name, key, limit, broken in (
            ("leverage", "leverage", inp.max_leverage, not q["leverage"][i] <= inp.max_leverage),
            ("dscr", "dscr", inp.min_dscr, not q["dscr"][i] >= inp.min_dscr),
        )
        if broken
    ]
    # One line per run of consecutive breaching periods, not one per quarter.
    for name, what in (("leverage", "net debt / EBITDA above"), ("dscr", "debt service coverage below")):
        idx = [
            i
            for i in range(n * p)
            if any(b["covenant"] == name and b["period"] == period_label(i, p) for b in breaches)
        ]
        runs: list[list[int]] = []
        for i in idx:
            if runs and runs[-1][-1] == i - 1:
                runs[-1].append(i)
            else:
                runs.append([i])
        limit = inp.max_leverage if name == "leverage" else inp.min_dscr
        for r in runs:
            vals = [q[name][i] for i in r]
            worst = max(vals) if name == "leverage" else min(vals)
            when = period_label(r[0], p) if len(r) == 1 else f"{period_label(r[0], p)} to {period_label(r[-1], p)}"
            checks.append(f"{when}: covenant breached, {what} {limit:.2f}x (worst {worst:.2f}x).")

    exit_ebitda = y["ebitda"][-1] if n else 0.0
    exit_ev = exit_ebitda * inp.exit_multiple
    net_debt_exit = senior + sub + revolver - cash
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
        covenants={
            "max_leverage": inp.max_leverage,
            "min_dscr": inp.min_dscr,
            "tested": "quarterly" if p == 4 else "annually" if p == 1 else f"{p} times a year",
            "breaches": breaches,
        },
        periods={**q, "label": [period_label(i, p) for i in range(n * p)]},
    )


def grid(inp: LBOInputs, entry: list[float], exit_: list[float]) -> dict[str, Any]:
    """IRR across entry and exit multiples."""
    rows = [[run(replace(inp, entry_multiple=e, exit_multiple=x)).irr for x in exit_] for e in entry]
    return {
        "entry": entry,
        "exit": exit_,
        "irr": [[None if v is None or not np.isfinite(v) else v for v in r] for r in rows],
    }
