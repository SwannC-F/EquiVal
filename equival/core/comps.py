"""Trading comparables: what the market pays for similar companies, applied to this one."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

MULTIPLES = {
    "ev_revenue": ("enterprise_value", "revenue", "EV / Revenue"),
    "ev_ebitda": ("enterprise_value", "ebitda", "EV / EBITDA"),
    "ev_ebit": ("enterprise_value", "ebit", "EV / EBIT"),
    "pe": ("market_cap", "net_income", "P / E"),
}


@dataclass(frozen=True, slots=True)
class Peer:
    ticker: str
    name: str
    market_cap: float
    enterprise_value: float
    revenue: float | None
    ebitda: float | None
    ebit: float | None
    net_income: float | None
    revenue_growth: float | None = None
    operating_margin: float | None = None

    def multiple(self, key: str) -> float | None:
        top, bottom, _ = MULTIPLES[key]
        num, den = getattr(self, top), getattr(self, bottom)
        if num is None or den is None or den <= 0:
            return None  # a multiple of a loss means nothing
        return float(num / den)


def analyse(target: Peer, peers: list[Peer], net_debt: float, shares: float) -> dict[str, Any]:
    rows = [
        {
            "ticker": p.ticker,
            "name": p.name,
            "market_cap": p.market_cap,
            "revenue_growth": p.revenue_growth,
            "operating_margin": p.operating_margin,
            **{k: p.multiple(k) for k in MULTIPLES},
        }
        for p in peers
    ]
    stats: dict[str, dict[str, float | int | None]] = {}
    implied: dict[str, dict[str, float | None]] = {}
    for key, (top, bottom, label) in MULTIPLES.items():
        values = np.array([r[key] for r in rows if r[key] is not None], dtype=float)
        # Outliers (a P/E of 400 on depressed earnings) would wreck a mean: use quartiles.
        if len(values) == 0:
            stats[key] = {"label": label, "n": 0, "q1": None, "median": None, "q3": None}  # type: ignore[dict-item]
            continue
        q1, med, q3 = (float(x) for x in np.percentile(values, [25, 50, 75]))
        stats[key] = {"label": label, "n": len(values), "q1": q1, "median": med, "q3": q3}  # type: ignore[dict-item]
        metric = getattr(target, bottom)
        if metric is None or metric <= 0:
            implied[key] = {"low": None, "mid": None, "high": None}
            continue

        def per_share(m: float, top: str = top, metric: float = metric) -> float:
            value = m * metric
            equity = value - net_debt if top == "enterprise_value" else value
            return float(equity / shares)

        implied[key] = {"low": per_share(q1), "mid": per_share(med), "high": per_share(q3)}
    return {"peers": rows, "stats": stats, "implied_per_share": implied, "target": target.ticker}


def benchmark(target: Peer, multiples: dict[str, float | None], net_debt: float, shares: float) -> dict[str, Any]:
    """One industry multiple per line, applied like the peer medians."""
    rows: dict[str, dict[str, float | None]] = {}
    for key, (top, bottom, _) in MULTIPLES.items():
        m, metric = multiples.get(key), getattr(target, bottom)
        if m is None or metric is None or metric <= 0:
            rows[key] = {"multiple": m, "per_share": None}
            continue
        value = m * metric
        equity = value - net_debt if top == "enterprise_value" else value
        rows[key] = {"multiple": m, "per_share": equity / shares}
    return rows
