"""API Dojo answers in Yahoo's own JSON: check it becomes the same snapshot yfinance would give."""

from typing import Any

import pytest

from equival.data import rapidapi, yahoo


def _v(x: float) -> dict[str, Any]:
    return {"raw": x, "fmt": str(x)}


def _trend(period: str, growth: float, avg: float) -> dict[str, Any]:
    return {"period": period, "revenueEstimate": {"growth": _v(growth), "avg": _v(avg), "numberOfAnalysts": _v(3)}}


SUMMARY = {
    "quoteSummary": {
        "result": [
            {
                "price": {
                    "quoteType": "EQUITY",
                    "longName": "Infotel SA",
                    "currency": "EUR",
                    "regularMarketPrice": _v(42.05),
                    "regularMarketTime": 1_796_896_000,
                    "marketCap": _v(287_235_000),
                },
                "assetProfile": {
                    "country": "France",
                    "sector": "Technology",
                    "industry": "Information Technology Services",
                    "longBusinessSummary": "IT services.",
                },
                "summaryDetail": {"beta": _v(0.36)},
                "defaultKeyStatistics": {"sharesOutstanding": _v(6_830_000), "enterpriseValue": _v(250_000_000)},
                "financialData": {
                    "financialCurrency": "EUR",
                    "currentPrice": _v(42.05),
                    "totalRevenue": _v(307_860_000),
                },
                "earningsTrend": {
                    "trend": [
                        _trend("0y", 0.04, 320e6),
                        _trend("+1y", 0.05, 336e6),
                        {"period": "0q", "revenueEstimate": {"growth": {}}},
                    ]
                },
            }
        ],
        "error": None,
    }
}


def _series(name: str, points: dict[str, float]) -> dict[str, Any]:
    return {
        "meta": {"symbol": ["INF.PA"], "type": [name]},
        name: [{"asOfDate": d, "reportedValue": _v(v)} for d, v in points.items()],
    }


TIMESERIES = {
    "timeseries": {
        "result": [
            _series("annualTotalRevenue", {"2024-12-31": 290e6, "2025-12-31": 300e6}),
            _series("annualOperatingIncome", {"2024-12-31": 25e6, "2025-12-31": 28e6}),
            _series("trailingTotalRevenue", {"2026-06-30": 307.86e6}),
            _series("trailingOperatingIncome", {"2026-06-30": 29e6}),
            _series("trailingPretaxIncome", {"2026-06-30": 31e6}),
            _series("trailingTaxProvision", {"2026-06-30": 8e6}),
            _series("annualTotalDebt", {"2025-12-31": 20e6}),
            _series("annualCashCashEquivalentsAndShortTermInvestments", {"2025-12-31": 94.33e6}),
            _series("annualStockholdersEquity", {"2025-12-31": 110e6}),
            _series("annualCapitalExpenditure", {"2025-12-31": -3e6}),
            {"meta": {"symbol": ["INF.PA"], "type": ["annualMinorityInterest"]}},  # no data: skipped
        ]
    }
}


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(path: str, params: dict[str, str]) -> Any:
        return SUMMARY if path == "stock/get-fundamentals" else TIMESERIES

    monkeypatch.setattr(rapidapi, "_get", fake_get)
    monkeypatch.setenv("EQUIVAL_DATA_SOURCE", "rapidapi")
    yahoo._snapshot.cache_clear()


def test_snapshot_from_api_dojo(api: None) -> None:
    snap = yahoo.snapshot("inf.pa")
    assert snap.name == "Infotel SA"
    assert snap.financial_currency == "EUR"
    assert snap.as_of == "2026-06-30"
    assert snap.get("revenue") == pytest.approx(307.86e6)
    assert snap.get("operating_income") == pytest.approx(29e6)
    assert snap.get("cash") == pytest.approx(94.33e6)
    assert snap.get("shares") == pytest.approx(6_830_000)
    assert snap.get("minority_interest") is None
    assert [h["year"] for h in snap.history] == ["2024-12-31", "2025-12-31"]
    assert snap.estimates["+1y"]["growth"] == pytest.approx(0.05)
    assert "API Dojo" in snap.fields["price"].note


def test_quote_reads_the_price_module(api: None) -> None:
    assert rapidapi.quote("^TNX") == (42.05, "2026-12-10")
