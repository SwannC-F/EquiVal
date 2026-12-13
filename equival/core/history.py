"""The company's track record, in the same terms as the story the DCF tells about its future.

Every forecast driver has a past counterpart: revenue growth, operating margin, tax rate,
sales-to-capital and return on capital. Putting them side by side is the quickest way to see
whether an assumption extends the record or breaks with it.
"""

from __future__ import annotations

from typing import Any


def _ratio(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b


def track_record(history: list[dict[str, Any]], lease_rate: float = 0.0) -> dict[str, Any]:
    """Year-by-year ratios (oldest first) and their averages over the period.

    `lease_rate` puts the past on the same footing as the forecast: when the model adds the
    interest part of rent back to operating income (US GAAP), each year gets the same treatment.
    """
    rows: list[dict[str, Any]] = []
    prev: dict[str, Any] | None = None
    for h in history:
        revenue = h.get("revenue")
        ebit = h.get("operating_income")
        if ebit is not None and lease_rate:
            ebit += (h.get("leases") or 0.0) * lease_rate
        pretax, tax = h.get("pretax_income"), h.get("tax_provision")
        tax_rate = _ratio(tax, pretax) if pretax and pretax > 0 else None
        equity, debt, cash = h.get("book_equity"), h.get("debt") or 0.0, h.get("cash") or 0.0
        capital = equity + debt - cash + (h.get("research_asset") or 0.0) if equity is not None else None
        # Growth is organic: it does not buy again the premiums paid for past acquisitions.
        operating = capital - (h.get("goodwill") or 0.0) if capital is not None else None
        nopat = ebit * (1 - min(max(tax_rate, 0.0), 1.0)) if ebit is not None and tax_rate is not None else None
        growth = None
        if prev and prev.get("revenue") and revenue is not None:
            growth = revenue / prev["revenue"] - 1
        rows.append(
            {
                "year": h["year"],
                "revenue": revenue,
                "growth": growth,
                "operating_income": ebit,
                "margin": _ratio(ebit, revenue),
                "tax_rate": tax_rate,
                "invested_capital": capital,
                "operating_capital": operating,
                "sales_to_capital": _ratio(revenue, operating) if operating and operating > 0 else None,
                "roic": _ratio(nopat, capital) if capital and capital > 0 else None,
                "source": h.get("source"),  # the annual report it comes from, when read from the filings
            }
        )
        prev = h

    def mean(key: str) -> float | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) / len(values) if values else None

    first = next((r for r in rows if r["revenue"]), None)
    last = next((r for r in reversed(rows) if r["revenue"]), None)
    cagr = None
    if first and last and first is not last and first["revenue"] > 0 and last["revenue"] > 0:
        years = rows.index(last) - rows.index(first)
        cagr = (last["revenue"] / first["revenue"]) ** (1 / years) - 1

    # The model's sales-to-capital is incremental: extra revenue per extra unit of capital.
    incremental = None
    if first and last and first is not last:
        d_capital = (last["operating_capital"] or 0) - (first["operating_capital"] or 0)
        if first["operating_capital"] is not None and last["operating_capital"] is not None and d_capital > 0:
            incremental = (last["revenue"] - first["revenue"]) / d_capital

    return {
        "rows": rows,
        "summary": {
            "years": len(rows),
            "revenue_cagr": cagr,
            "average_margin": mean("margin"),
            "average_tax_rate": mean("tax_rate"),
            "average_sales_to_capital": mean("sales_to_capital"),
            "incremental_sales_to_capital": incremental,
            "average_roic": mean("roic"),
        },
    }
