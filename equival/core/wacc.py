"""Cost of capital, built bottom-up.

* Cost of equity: risk-free rate + levered beta × mature equity risk premium + country risk
  premium. The beta is the industry's unlevered beta relevered at the company's own
  debt-to-equity ratio (a "bottom-up" beta), because a regression beta on one stock carries a
  standard error far larger than the beta itself.
* Cost of debt: risk-free rate + the default spread of a synthetic rating read from the
  interest coverage ratio, as in Damodaran's ratings table.
* Weights: market value of equity and gross debt. Cash is not netted against debt here; it is
  added back in the equity bridge instead, so it is counted once.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from functools import cache
from importlib import resources
from typing import Any, Literal

FirmType = Literal["large", "small", "financial"]


@cache
def reference() -> dict[str, Any]:
    text = resources.files("equival.data").joinpath("damodaran.json").read_text()
    data: dict[str, Any] = json.loads(text)
    return data


def synthetic_rating(interest_coverage: float, firm_type: FirmType = "large") -> tuple[str, float]:
    """Rating and default spread for an interest coverage ratio (EBIT / interest expense)."""
    table = reference()["ratings"][firm_type]
    rating, spread = table[0]["rating"], table[0]["spread"]
    for row in table:
        if interest_coverage >= row["min_coverage"]:
            rating, spread = row["rating"], row["spread"]
    return str(rating), float(spread)


def relever(unlevered_beta: float, debt_to_equity: float, tax_rate: float) -> float:
    """Hamada: βL = βU × (1 + (1 − t) × D/E)."""
    return unlevered_beta * (1 + (1 - tax_rate) * max(debt_to_equity, 0.0))


@dataclass(frozen=True, slots=True)
class CostOfCapital:
    risk_free: float
    equity_risk_premium: float
    country_risk_premium: float
    unlevered_beta: float
    levered_beta: float
    cost_of_equity: float
    interest_coverage: float | None
    rating: str
    default_spread: float
    pre_tax_cost_of_debt: float
    after_tax_cost_of_debt: float
    equity_weight: float
    debt_weight: float
    wacc: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def cost_of_capital(
    *,
    risk_free: float,
    equity_risk_premium: float,
    unlevered_beta: float,
    market_cap: float,
    debt: float,
    marginal_tax: float,
    ebit: float,
    interest_expense: float,
    country_risk_premium: float = 0.0,
    firm_type: FirmType = "large",
    target_de: float | None = None,
) -> CostOfCapital:
    """`target_de` replaces the market debt-to-equity ratio when there is no market value to weigh,
    a private company: Damodaran's practice is to use the industry average as the target mix."""
    debt = max(debt, 0.0)
    if target_de is not None:
        de = max(target_de, 0.0)
    else:
        if market_cap <= 0:
            raise ValueError("Market capitalisation must be positive.")
        de = debt / market_cap
    beta = relever(unlevered_beta, de, marginal_tax)
    cost_of_equity = risk_free + beta * equity_risk_premium + country_risk_premium

    if interest_expense > 0 and ebit <= 0:
        # Damodaran's Ginzu: an operating loss gives a D rating, which is no cost of debt for a going
        # concern; "give your company a low, but going concern rating like BB" instead.
        coverage: float | None = ebit / interest_expense
        spread = next(float(r["spread"]) for r in reference()["ratings"][firm_type] if r["rating"] == "BB")
        rating = "BB (going concern rating for an operating loss, as Damodaran advises)"
    elif interest_expense > 0:
        coverage = ebit / interest_expense
        rating, spread = synthetic_rating(coverage, firm_type)
    elif debt > 0:
        # Debt but no interest expense reported: assume an investment-grade A- rather than
        # guess a coverage ratio. The label says so wherever the rating is shown.
        coverage, rating = None, "A- (assumed, no interest expense reported)"
        spread = synthetic_rating(3.5, firm_type)[1]
    else:
        coverage, rating, spread = None, "no debt", 0.0
    pre_tax = risk_free + spread + (country_risk_premium if debt > 0 else 0.0)
    after_tax = pre_tax * (1 - marginal_tax)

    we, wd = 1 / (1 + de), de / (1 + de)
    return CostOfCapital(
        risk_free=risk_free,
        equity_risk_premium=equity_risk_premium,
        country_risk_premium=country_risk_premium,
        unlevered_beta=unlevered_beta,
        levered_beta=beta,
        cost_of_equity=cost_of_equity,
        interest_coverage=coverage,
        rating=rating,
        default_spread=spread,
        pre_tax_cost_of_debt=pre_tax,
        after_tax_cost_of_debt=after_tax,
        equity_weight=we,
        debt_weight=wd,
        wacc=we * cost_of_equity + wd * after_tax,
    )
