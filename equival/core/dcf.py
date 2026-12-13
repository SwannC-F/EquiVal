"""Free cash flow to the firm, the way Damodaran builds it.

The model ties growth to what it costs. Revenue grows, the operating margin moves toward a
target, and every extra unit of revenue has to be paid for with reinvestment at a given
sales-to-capital ratio. Growth that the company cannot fund is not free: it lowers the cash flow
the model discounts. In the terminal year the return on new capital is set explicitly, so the
terminal value never assumes growth without reinvestment.

Timeline, with year 0 the last reported year (trailing twelve months):

* growth: year 1 at `growth_next_year`, years 2-5 at `growth_years_2_5`, then a straight line
  down to `terminal_growth` in year 10;
* operating margin: from the current margin to `target_margin`, reached in
  `margin_convergence_year` and held after it;
* tax rate: effective rate in years 1-5, then a straight line to the marginal rate in year 10,
  with net operating losses carried forward and used up before any tax is paid;
* cost of capital: `wacc_initial` in years 1-5, then a straight line to `wacc_terminal`;
* terminal value: year 11 after-tax operating income, less the reinvestment that
  `terminal_growth` needs at `terminal_roic`, capitalised at `wacc_terminal - terminal_growth`.

The engine works on NumPy arrays so the Monte Carlo can run thousands of scenarios in one pass;
`value()` wraps it for a single scenario.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields, replace
from typing import Any

import numpy as np
import numpy.typing as npt

YEARS = 10
Array = npt.NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class Drivers:
    """The operating story. Rates are decimals: 0.08 means 8 %."""

    revenue: float
    operating_income: float
    invested_capital: float
    growth_next_year: float
    growth_years_2_5: float
    target_margin: float
    sales_to_capital_1_5: float
    sales_to_capital_6_10: float
    effective_tax: float
    marginal_tax: float
    wacc_initial: float
    wacc_terminal: float
    terminal_growth: float
    terminal_roic: float
    margin_convergence_year: int = 5
    nol: float = 0.0
    probability_of_failure: float = 0.0
    distress_proceeds: float = 0.5
    distress_book_value: float = 0.0  # > 0: proceeds are a share of this book capital, not of the going-concern value
    mid_year: bool = False

    @property
    def current_margin(self) -> float:
        return self.operating_income / self.revenue if self.revenue else 0.0

    def with_(self, **changes: Any) -> Drivers:
        return replace(self, **changes)


@dataclass(frozen=True, slots=True)
class Bridge:
    """From the value of the operating business to the value of one share."""

    debt: float
    cash: float
    shares: float
    minority_interest: float = 0.0
    non_operating_assets: float = 0.0
    options_value: float = 0.0
    price: float | None = None


@dataclass(frozen=True, slots=True)
class Valuation:
    years: dict[str, list[float]]
    terminal: dict[str, float]
    pv_cash_flows: float
    pv_terminal_value: float
    operating_value: float
    operating_value_after_failure: float
    equity_value: float
    common_equity_value: float
    value_per_share: float
    price: float | None
    upside: float | None
    terminal_share: float
    checks: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ModelError(ValueError):
    """The inputs describe something the model cannot value."""


def _paths(d: dict[str, Array], n: int) -> dict[str, Array]:
    """Year-by-year paths of growth, margin, tax rate, sales-to-capital and cost of capital."""
    t = np.arange(1, YEARS + 1, dtype=np.float64)[:, None]  # shape (10, 1)
    fade = np.clip((t - 5) / 5, 0, 1)  # 0 through year 5, 1 in year 10

    growth = np.where(t == 1, d["growth_next_year"], d["growth_years_2_5"])
    growth = np.where(t > 5, d["growth_years_2_5"] + (d["terminal_growth"] - d["growth_years_2_5"]) * fade, growth)

    current_margin = np.divide(d["operating_income"], d["revenue"], out=np.zeros(n), where=d["revenue"] != 0)
    # As in Damodaran's spreadsheet: year 1 keeps today's margin, which then moves in a straight line to the
    # target, reached in the convergence year (year t is t / convergence of the way there).
    weight = np.where(t == 1, 0.0, np.clip(t / np.maximum(d["margin_convergence_year"], 1), 0, 1))
    margin = current_margin + (d["target_margin"] - current_margin) * weight

    tax = d["effective_tax"] + (d["marginal_tax"] - d["effective_tax"]) * fade
    sales_to_capital = np.where(t <= 5, d["sales_to_capital_1_5"], d["sales_to_capital_6_10"])
    wacc = d["wacc_initial"] + (d["wacc_terminal"] - d["wacc_initial"]) * fade
    shape = (YEARS, n)
    return {
        "growth": np.broadcast_to(growth, shape),
        "margin": np.broadcast_to(margin, shape),
        "tax": np.broadcast_to(tax, shape),
        "sales_to_capital": np.broadcast_to(sales_to_capital, shape),
        "wacc": np.broadcast_to(wacc, shape),
    }


def engine(d: dict[str, Array]) -> dict[str, Array]:
    """Value many scenarios at once. Every entry of `d` is an array of the same length n."""
    n = len(d["revenue"])
    p = _paths(d, n)
    revenue = np.empty((YEARS, n))
    ebit = np.empty((YEARS, n))
    taxes = np.empty((YEARS, n))
    nopat = np.empty((YEARS, n))
    reinvestment = np.empty((YEARS, n))
    fcff = np.empty((YEARS, n))
    capital = np.empty((YEARS, n))
    roic = np.empty((YEARS, n))
    discount = np.empty((YEARS, n))
    pv = np.empty((YEARS, n))
    nol_left = np.empty((YEARS, n))

    prev_revenue = d["revenue"].astype(np.float64)
    prev_capital = d["invested_capital"].astype(np.float64)
    nol = d["nol"].astype(np.float64).copy()
    factor = np.ones(n)
    mid = d["mid_year"].astype(bool)

    for i in range(YEARS):
        revenue[i] = prev_revenue * (1 + p["growth"][i])
        ebit[i] = revenue[i] * p["margin"][i]
        # Losses add to the carry-forward; profits use it up before tax is due.
        used = np.clip(ebit[i], 0, None)
        used = np.minimum(used, nol)
        taxable = np.clip(ebit[i] - used, 0, None)
        nol = nol - used + np.clip(-ebit[i], 0, None)
        nol_left[i] = nol
        taxes[i] = taxable * p["tax"][i]
        nopat[i] = ebit[i] - taxes[i]
        # Damodaran's Ginzu default: this year's reinvestment pays for next year's growth, so capital is
        # in place before the revenue it earns. Year 10 pays for the first year of stable growth.
        growth_next = p["growth"][i + 1] if i + 1 < YEARS else d["terminal_growth"]
        reinvestment[i] = revenue[i] * growth_next / p["sales_to_capital"][i]
        fcff[i] = nopat[i] - reinvestment[i]
        roic[i] = np.divide(nopat[i], prev_capital, out=np.full(n, np.nan), where=prev_capital > 0)
        capital[i] = prev_capital + reinvestment[i]
        factor = factor / (1 + p["wacc"][i])
        discount[i] = factor
        timing = np.where(mid, np.sqrt(1 + p["wacc"][i]), 1.0)
        pv[i] = fcff[i] * factor * timing
        prev_revenue, prev_capital = revenue[i], capital[i]

    g, r, roic_t = d["terminal_growth"], d["wacc_terminal"], d["terminal_roic"]
    t_revenue = revenue[-1] * (1 + g)
    t_ebit = t_revenue * d["target_margin"]
    t_nopat = t_ebit * (1 - d["marginal_tax"]) * (t_ebit > 0) + t_ebit * (t_ebit <= 0)
    t_reinvestment_rate = np.divide(g, roic_t, out=np.zeros(n), where=roic_t != 0)
    t_reinvestment = np.where(t_nopat > 0, t_nopat * t_reinvestment_rate, 0.0)
    t_fcff = t_nopat - t_reinvestment
    spread = r - g
    terminal_value = np.divide(t_fcff, spread, out=np.full(n, np.nan), where=spread > 0)
    pv_tv = terminal_value * discount[-1]

    pv_cf = pv.sum(axis=0)
    operating = pv_cf + pv_tv
    p_fail = d["probability_of_failure"]
    # Damodaran ties the proceeds to the book value for a distressed firm, to the going-concern value otherwise.
    proceeds_base = np.where(d["distress_book_value"] > 0, d["distress_book_value"], operating)
    after_failure = operating * (1 - p_fail) + proceeds_base * d["distress_proceeds"] * p_fail
    return {
        **{k: v for k, v in p.items()},
        "revenue": revenue,
        "ebit": ebit,
        "taxes": taxes,
        "nopat": nopat,
        "reinvestment": reinvestment,
        "fcff": fcff,
        "invested_capital": capital,
        "roic": roic,
        "nol": nol_left,
        "discount_factor": discount,
        "pv_fcff": pv,
        "t_revenue": t_revenue,
        "t_ebit": t_ebit,
        "t_nopat": t_nopat,
        "t_reinvestment": t_reinvestment,
        "t_fcff": t_fcff,
        "terminal_value": terminal_value,
        "pv_terminal_value": pv_tv,
        "pv_cash_flows": pv_cf,
        "operating_value": operating,
        "operating_value_after_failure": after_failure,
    }


def to_arrays(drivers: Drivers, n: int = 1) -> dict[str, Array]:
    return {f.name: np.full(n, float(getattr(drivers, f.name))) for f in fields(Drivers)}


def equity_per_share(operating_value: Array | float, bridge: Bridge) -> tuple[Any, Any, Any]:
    equity = (
        np.asarray(operating_value) - bridge.debt - bridge.minority_interest + bridge.cash + bridge.non_operating_assets
    )
    common = equity - bridge.options_value
    per_share = common / bridge.shares
    return equity, common, per_share


def validate(drivers: Drivers, bridge: Bridge) -> None:
    if drivers.revenue <= 0:
        raise ModelError("Revenue must be positive to project from it.")
    if drivers.wacc_terminal <= drivers.terminal_growth:
        raise ModelError(
            f"Terminal cost of capital ({drivers.wacc_terminal:.2%}) must exceed terminal growth "
            f"({drivers.terminal_growth:.2%}): otherwise the terminal value is infinite."
        )
    if min(drivers.sales_to_capital_1_5, drivers.sales_to_capital_6_10) <= 0:
        raise ModelError("Sales-to-capital ratios must be positive.")
    if drivers.terminal_roic <= 0 < drivers.terminal_growth:
        raise ModelError("A positive terminal growth needs a positive return on new capital.")
    if not 0 <= drivers.probability_of_failure <= 1:
        raise ModelError("Probability of failure must lie between 0 and 1.")
    if bridge.shares <= 0:
        raise ModelError("Share count must be positive.")


def checks(drivers: Drivers, result: dict[str, Array], risk_free: float | None) -> list[dict[str, str]]:
    """Plain-language warnings an analyst would raise in a review."""
    out: list[dict[str, str]] = []

    def warn(level: str, code: str, message: str) -> None:
        out.append({"level": level, "code": code, "message": message})

    if risk_free is not None and drivers.terminal_growth > risk_free + 1e-9:
        warn(
            "high",
            "growth_above_riskfree",
            f"Terminal growth {drivers.terminal_growth:.2%} is above the risk-free rate "
            f"{risk_free:.2%}: the company would end up larger than the economy.",
        )
    if drivers.terminal_roic < drivers.wacc_terminal - 1e-9:
        warn(
            "medium",
            "value_destroying_growth",
            f"Terminal ROIC {drivers.terminal_roic:.2%} is below the cost of capital "
            f"{drivers.wacc_terminal:.2%}: growth in stable state destroys value.",
        )
    tv_share = float(result["pv_terminal_value"][0] / result["operating_value"][0])
    if tv_share > 0.85:
        warn(
            "medium",
            "terminal_heavy",
            f"{tv_share:.0%} of the value sits in the terminal value: the result rests on the "
            "stable-growth assumptions more than on the next ten years.",
        )
    roic_10 = float(result["roic"][-1][0])
    if np.isfinite(roic_10) and roic_10 > 0.5:
        warn(
            "medium",
            "implausible_roic",
            f"Year-10 ROIC is {roic_10:.0%}. Few companies sustain that: check the "
            "sales-to-capital ratio against the target margin.",
        )
    if float(result["operating_value_after_failure"][0]) < 0:
        warn(
            "high",
            "negative_operating_value",
            "The operating business is worth less than zero on these assumptions: growth "
            "costs more to fund than it earns. Shareholders cannot lose more than their stake, "
            "so read a negative value per share as zero, and revisit margin and reinvestment.",
        )
    if float(result["fcff"][:, 0].sum()) < 0 and drivers.probability_of_failure == 0:
        warn(
            "low",
            "cash_burn_no_failure",
            "Cumulative free cash flow over ten years is negative but the probability of "
            "failure is zero: consider whether the company can fund itself until then.",
        )
    return out


def value(drivers: Drivers, bridge: Bridge, risk_free: float | None = None) -> Valuation:
    validate(drivers, bridge)
    r = engine(to_arrays(drivers))
    equity, common, per_share = equity_per_share(r["operating_value_after_failure"][0], bridge)
    per_share_f = float(per_share)
    years_keys = [
        "growth", "revenue", "margin", "ebit", "tax", "taxes", "nopat", "sales_to_capital",
        "reinvestment", "fcff", "invested_capital", "roic", "nol", "wacc",
        "discount_factor", "pv_fcff",
    ]  # fmt: skip
    years = {k: [float(x) for x in r[k][:, 0]] for k in years_keys}
    terminal = {
        k: float(r[k][0]) for k in ("t_revenue", "t_ebit", "t_nopat", "t_reinvestment", "t_fcff", "terminal_value")
    }
    operating = float(r["operating_value"][0])
    pv_tv = float(r["pv_terminal_value"][0])
    upside = per_share_f / bridge.price - 1 if bridge.price else None
    return Valuation(
        years=years,
        terminal=terminal,
        pv_cash_flows=float(r["pv_cash_flows"][0]),
        pv_terminal_value=pv_tv,
        operating_value=operating,
        operating_value_after_failure=float(r["operating_value_after_failure"][0]),
        equity_value=float(equity),
        common_equity_value=float(common),
        value_per_share=per_share_f,
        price=bridge.price,
        upside=upside,
        terminal_share=pv_tv / operating if operating else float("nan"),
        checks=checks(drivers, r, risk_free),
    )
