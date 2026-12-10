"""What the valuation is sensitive to, and what the market price already assumes."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, fields
from typing import Any, Literal

import numpy as np

from equival.core.dcf import Array, Bridge, Drivers, ModelError, engine, equity_per_share, to_arrays

NUMERIC = [f.name for f in fields(Drivers) if f.name not in ("mid_year", "margin_convergence_year")]


def per_share_many(drivers: Drivers, bridge: Bridge, overrides: dict[str, Array]) -> Array:
    """Value per share for n scenarios that differ from `drivers` only in `overrides`."""
    n = len(next(iter(overrides.values())))
    arrays = to_arrays(drivers, n)
    arrays.update({k: np.asarray(v, dtype=np.float64) for k, v in overrides.items()})
    result = engine(arrays)
    _, _, per_share = equity_per_share(result["operating_value_after_failure"], bridge)
    valid = arrays["wacc_terminal"] > arrays["terminal_growth"]
    return np.where(valid, per_share, np.nan)


# --------------------------------------------------------------------------- reverse DCF


@dataclass(frozen=True, slots=True)
class ImpliedValue:
    driver: str
    implied: float | None
    current: float
    price: float
    message: str


def _solve(
    drivers: Drivers, bridge: Bridge, target: float, names: tuple[str, ...], lo: float, hi: float
) -> float | None:
    grid = np.linspace(lo, hi, 401)
    values = per_share_many(drivers, bridge, {name: grid for name in names}) - target
    sign = np.sign(values)
    crossings = np.where(np.isfinite(values[:-1]) & np.isfinite(values[1:]) & (sign[:-1] * sign[1:] <= 0))[0]
    if len(crossings) == 0:
        return None
    a, b = grid[crossings[0]], grid[crossings[0] + 1]
    for _ in range(60):
        m = (a + b) / 2
        fm = per_share_many(drivers, bridge, {name: np.array([m]) for name in names})[0] - target
        fa = per_share_many(drivers, bridge, {name: np.array([a]) for name in names})[0] - target
        if np.sign(fm) == np.sign(fa):
            a = m
        else:
            b = m
    return float((a + b) / 2)


def reverse_dcf(
    drivers: Drivers,
    bridge: Bridge,
    solve_for: Literal["growth", "target_margin", "sales_to_capital", "wacc"] = "growth",
) -> ImpliedValue:
    """Which value of one driver makes the DCF land exactly on the market price?"""
    if not bridge.price:
        raise ModelError("A market price is needed for a reverse DCF.")
    specs: dict[str, tuple[tuple[str, ...], float, float, float, str]] = {
        "growth": (
            ("growth_next_year", "growth_years_2_5"),
            -0.30, 1.00, drivers.growth_years_2_5,
            "revenue growth a year for the next five years",
        ),
        "target_margin": (
            ("target_margin",), -0.20, 0.80, drivers.target_margin, "target operating margin",
        ),
        "sales_to_capital": (
            ("sales_to_capital_1_5", "sales_to_capital_6_10"),
            0.05, 20.0, drivers.sales_to_capital_1_5, "sales-to-capital ratio",
        ),
        "wacc": (
            ("wacc_initial",), 0.02, 0.40, drivers.wacc_initial, "cost of capital (years 1-5)",
        ),
    }  # fmt: skip
    names, lo, hi, current, label = specs[solve_for]
    implied = _solve(drivers, bridge, bridge.price, names, lo, hi)
    if implied is None:
        message = f"No {label} between {lo:.0%} and {hi:.0%} justifies the price."
    else:
        message = f"The price of {bridge.price:,.2f} implies a {label} of {implied:.2%} (model uses {current:.2%})."
        if solve_for == "sales_to_capital":
            message = f"The price implies a sales-to-capital ratio of {implied:.2f} (model uses {current:.2f})."
    return ImpliedValue(solve_for, implied, current, bridge.price, message)


# --------------------------------------------------------------------------- sensitivity


def sensitivity(
    drivers: Drivers, bridge: Bridge, x: str, x_values: list[float], y: str, y_values: list[float]
) -> dict[str, Any]:
    """Value per share on a grid of two drivers. `wacc` moves both cost-of-capital phases."""

    def expand(name: str, values: Array) -> dict[str, Array]:
        if name == "wacc":
            shift = values - drivers.wacc_initial
            return {"wacc_initial": values, "wacc_terminal": drivers.wacc_terminal + shift}
        if name == "growth":
            return {"growth_next_year": values, "growth_years_2_5": values}
        if name not in NUMERIC:
            raise ModelError(f"Unknown driver {name!r}.")
        return {name: values}

    pairs = list(itertools.product(y_values, x_values))
    xs = np.array([p[1] for p in pairs])
    ys = np.array([p[0] for p in pairs])
    overrides = {**expand(x, xs), **expand(y, ys)}
    grid = per_share_many(drivers, bridge, overrides).reshape(len(y_values), len(x_values))
    return {
        "x": x,
        "y": y,
        "x_values": x_values,
        "y_values": y_values,
        "values": [[None if not np.isfinite(v) else float(v) for v in row] for row in grid],
    }


def tornado(
    drivers: Drivers, bridge: Bridge, swings: dict[str, tuple[float, float]] | None = None
) -> list[dict[str, Any]]:
    """Move one driver at a time between a low and a high case; rank by the spread it causes."""
    swings = swings or {
        "growth_years_2_5": (drivers.growth_years_2_5 - 0.05, drivers.growth_years_2_5 + 0.05),
        "target_margin": (drivers.target_margin - 0.05, drivers.target_margin + 0.05),
        "sales_to_capital_1_5": (drivers.sales_to_capital_1_5 * 0.75, drivers.sales_to_capital_1_5 * 1.25),
        "wacc_initial": (drivers.wacc_initial - 0.01, drivers.wacc_initial + 0.01),
        "wacc_terminal": (drivers.wacc_terminal - 0.01, drivers.wacc_terminal + 0.01),
        "terminal_growth": (drivers.terminal_growth - 0.01, drivers.terminal_growth + 0.01),
        "marginal_tax": (drivers.marginal_tax - 0.05, drivers.marginal_tax + 0.05),
    }  # fmt: skip
    base = float(per_share_many(drivers, bridge, {"revenue": np.array([drivers.revenue])})[0])
    rows = []
    for name, (low, high) in swings.items():
        v = per_share_many(drivers, bridge, {name: np.array([low, high])})
        rows.append(
            {
                "driver": name,
                "low_input": low,
                "high_input": high,
                "low_value": float(v[0]),
                "high_value": float(v[1]),
                "base": base,
                "range": float(abs(v[1] - v[0])),
            }
        )
    return sorted(rows, key=lambda r: -r["range"] if np.isfinite(r["range"]) else 0)


# --------------------------------------------------------------------------- Monte Carlo


@dataclass(frozen=True, slots=True)
class Distribution:
    kind: Literal["normal", "triangular", "uniform"]
    a: float  # normal: mean · triangular: low · uniform: low
    b: float  # normal: std  · triangular: mode · uniform: high
    c: float = 0.0  # triangular: high

    def sample(self, rng: np.random.Generator, n: int) -> Array:
        if self.kind == "normal":
            return rng.normal(self.a, self.b, n)
        if self.kind == "triangular":
            return rng.triangular(self.a, self.b, self.c, n)
        return rng.uniform(self.a, self.b, n)


def scenario_distributions(drivers: dict[str, dict[str, Any]]) -> dict[str, Distribution]:
    """Each operating driver drawn between its bear and bull edges, most often near your case.

    The edges come from the data (analyst ranges, the company's own record), so the spread of the
    simulation is the spread of the evidence, not a width picked by the model."""
    out: dict[str, Distribution] = {}
    for key, row in drivers.items():
        lo, mode, hi = row["bear"]["value"], row["base"], row["bull"]["value"]
        lo, hi = min(lo, hi), max(lo, hi)
        mode = min(max(mode, lo), hi)
        out[key] = Distribution("triangular", lo, mode, hi) if hi > lo else Distribution("uniform", mode, mode)
    return out


def monte_carlo(
    drivers: Drivers,
    bridge: Bridge,
    distributions: dict[str, Distribution] | None = None,
    n: int = 10_000,
    seed: int = 7,
    bins: int = 40,
) -> dict[str, Any]:
    if not distributions:
        raise ModelError("No distributions to draw from.")
    rng = np.random.default_rng(seed)
    overrides = {name: dist.sample(rng, n) for name, dist in distributions.items()}
    if "growth_years_2_5" in overrides and "growth_next_year" not in overrides:
        overrides["growth_next_year"] = drivers.growth_next_year + (
            overrides["growth_years_2_5"] - drivers.growth_years_2_5
        )
    if "sales_to_capital_1_5" in overrides and "sales_to_capital_6_10" not in overrides:
        ratio = overrides["sales_to_capital_1_5"] / drivers.sales_to_capital_1_5
        overrides["sales_to_capital_6_10"] = drivers.sales_to_capital_6_10 * ratio
    values = per_share_many(drivers, bridge, overrides)
    values = values[np.isfinite(values)]
    if len(values) == 0:
        raise ModelError("Every simulated scenario was invalid.")
    pct = {f"p{q}": float(np.percentile(values, q)) for q in (5, 10, 25, 50, 75, 90, 95)}
    lo, hi = np.percentile(values, [0.5, 99.5])
    counts, edges = np.histogram(np.clip(values, lo, hi), bins=bins, range=(lo, hi))
    return {
        "n": len(values),
        "mean": float(values.mean()),
        "std": float(values.std()),
        "percentiles": pct,
        "probability_above_price": float((values > bridge.price).mean()) if bridge.price else None,
        "histogram": {"edges": [float(e) for e in edges], "counts": [int(c) for c in counts]},
        "distributions": {k: {"kind": v.kind, "a": v.a, "b": v.b, "c": v.c} for k, v in distributions.items()},
    }
