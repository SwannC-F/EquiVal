"""Yahoo Finance data through API Dojo's RapidAPI service ("Yahu Financials").

Yahoo refuses many requests that come from cloud servers, so a deployed EquiVal cannot rely on
yfinance. API Dojo relays the same Yahoo endpoints behind a RapidAPI key:

* `stock/get-fundamentals` is Yahoo's quoteSummary: price, profile, statistics, consensus;
* `stock/v2/get-timeseries` is Yahoo's fundamentals time series: the income statement, balance
  sheet and cash flow lines, annual and trailing.

Both answer in Yahoo's own JSON, which this module turns into the same shapes yfinance gives,
so the rest of EquiVal does not know which source it read. The free plan allows 500 requests a
month: every answer is cached for a few hours.

Set `RAPIDAPI_KEY` to use it.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from equival.data import store

HOST = "apidojo-yahoo-finance-v1.p.rapidapi.com"  # API Dojo's "Yahu Financials"
# How long an answer is reused. Statements change when a company publishes, a few times a
# year; a week keeps them fresh enough while costing one request per company per week. Prices
# and the consensus move every day.
TTL_SECONDS = {
    "stock/v2/get-timeseries": 7 * 86400,
    "stock/get-fundamentals": 6 * 3600,
    "stock/v2/get-recommendations": 7 * 86400,
}

MODULES = "price,assetProfile,summaryDetail,defaultKeyStatistics,financialData,earningsTrend"

INCOME = [
    "TotalRevenue", "OperatingRevenue", "OperatingIncome", "EBIT", "TotalOperatingIncomeAsReported",
    "InterestExpense", "InterestExpenseNonOperating", "TaxProvision", "PretaxIncome",
    "NetIncomeCommonStockholders", "NetIncome", "EBITDA", "NormalizedEBITDA",
]  # fmt: skip
BALANCE = [
    "TotalDebt", "CapitalLeaseObligations", "CashCashEquivalentsAndShortTermInvestments",
    "CashAndCashEquivalents", "InvestmentsAndAdvances", "LongTermEquityInvestment",
    "InvestmentinFinancialAssets", "MinorityInterest", "StockholdersEquity", "CommonStockEquity",
    "AccountsReceivable", "Receivables", "Inventory", "AccountsPayable", "Payables",
]  # fmt: skip
CASH_FLOW = ["DepreciationAndAmortization", "DepreciationAmortizationDepletion", "CapitalExpenditure"]

calls = {"count": 0}  # requests sent since start, for the logs


class RapidAPIError(LookupError):
    pass


def key() -> str | None:
    return os.environ.get("RAPIDAPI_KEY") or None


def _get(path: str, params: dict[str, str]) -> Any:
    query = urllib.parse.urlencode(sorted(params.items()))
    url = f"https://{HOST}/{path}?{query}"
    cache_key = f"rapidapi:{path}?{_stable(params)}"
    hit = store.get(cache_key)
    if hit is not None:
        return hit
    api_key = key()
    if not api_key:
        raise RapidAPIError("RAPIDAPI_KEY is not set.")
    req = urllib.request.Request(url, headers={"x-rapidapi-key": api_key, "x-rapidapi-host": HOST})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise RapidAPIError("The RapidAPI quota for this month is used up.") from exc
        if exc.code in (401, 403):
            raise RapidAPIError("RapidAPI refused the key: check the subscription to API Dojo's plan.") from exc
        raise RapidAPIError(f"RapidAPI answered {exc.code} for {path}.") from exc
    calls["count"] += 1
    store.put(cache_key, data, TTL_SECONDS.get(path, 6 * 3600))
    return data


def _stable(params: dict[str, str]) -> str:
    """The query without the time window, so a statements request made an hour later hits the cache."""
    kept = {k: v for k, v in params.items() if k not in ("period1", "period2")}
    return urllib.parse.urlencode(sorted(kept.items()))


def _raw(v: Any) -> Any:
    """Yahoo wraps numbers as {"raw": 1.0, "fmt": "1.00"}; an empty dict means no value."""
    if isinstance(v, dict):
        return v.get("raw")
    return v


def summary(symbol: str, modules: str = MODULES) -> dict[str, Any]:
    data = _get("stock/get-fundamentals", {"symbol": symbol, "modules": modules, "region": "US", "lang": "en-US"})
    result = (data.get("quoteSummary") or {}).get("result") or []
    return result[0] if result else {}


def info(symbol: str) -> dict[str, Any]:
    """The subset of yfinance's `Ticker.info` that EquiVal reads, rebuilt from quoteSummary."""
    s = summary(symbol)
    if not s:
        return {}
    price = s.get("price") or {}
    profile = s.get("assetProfile") or {}
    stats = s.get("defaultKeyStatistics") or {}
    fin = s.get("financialData") or {}
    detail = s.get("summaryDetail") or {}
    out = {
        "quoteType": price.get("quoteType"),
        "longName": price.get("longName"),
        "shortName": price.get("shortName"),
        "currency": price.get("currency"),
        "financialCurrency": fin.get("financialCurrency"),
        "country": profile.get("country"),
        "sector": profile.get("sector"),
        "industry": profile.get("industry"),
        "industryKey": profile.get("industryKey"),
        "longBusinessSummary": profile.get("longBusinessSummary"),
        "currentPrice": _raw(fin.get("currentPrice")) or _raw(price.get("regularMarketPrice")),
        "regularMarketPrice": _raw(price.get("regularMarketPrice")),
        "marketCap": _raw(price.get("marketCap")) or _raw(detail.get("marketCap")),
        "sharesOutstanding": _raw(stats.get("sharesOutstanding")),
        "impliedSharesOutstanding": _raw(stats.get("impliedSharesOutstanding")),
        "beta": _raw(detail.get("beta")) or _raw(stats.get("beta")),
        "enterpriseValue": _raw(stats.get("enterpriseValue")),
        "totalRevenue": _raw(fin.get("totalRevenue")),
        "ebitda": _raw(fin.get("ebitda")),
        "operatingMargins": _raw(fin.get("operatingMargins")),
        "revenueGrowth": _raw(fin.get("revenueGrowth")),
        "netIncomeToCommon": _raw(stats.get("netIncomeToCommon")),
    }
    out["_estimates"] = _estimates(s)
    return out


def _estimates(s: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in (s.get("earningsTrend") or {}).get("trend") or []:
        period = row.get("period")
        rev = row.get("revenueEstimate") or {}
        growth = _raw(rev.get("growth"))
        if period in ("0y", "+1y") and growth is not None:
            analysts = _raw(rev.get("numberOfAnalysts"))
            base = _raw(rev.get("yearAgoRevenue"))
            spread = {}
            if base:
                for edge in ("low", "high"):
                    if _raw(rev.get(edge)) is not None:
                        spread[f"growth_{edge}"] = float(_raw(rev.get(edge))) / float(base) - 1
            levels = {
                f"revenue_{edge}": float(_raw(rev.get(edge)))
                for edge in ("low", "high")
                if _raw(rev.get(edge)) is not None
            }
            out[period] = {
                **spread,
                **levels,
                "growth": float(growth),
                "revenue": _raw(rev.get("avg")),
                "analysts": int(analysts) if analysts else None,
            }
    return out


def statements(symbol: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Trailing income statement, then annual income statement, balance sheet and cash flow.

    Each frame looks like yfinance's `pretty=False` output: one row per line item, one column
    per period, most recent first.
    """
    types = [f"annual{t}" for t in INCOME + BALANCE + CASH_FLOW] + [f"trailing{t}" for t in INCOME]
    now = int(datetime.now(UTC).timestamp())
    data = _get(
        "stock/v2/get-timeseries",
        {
            "symbol": symbol,
            "region": "US",
            "period1": str(now - 6 * 365 * 86400),
            "period2": str(now),
            "type": ",".join(types),
        },
    )
    series: dict[str, dict[pd.Timestamp, float]] = {}
    for item in (data.get("timeseries") or {}).get("result") or []:
        name = ((item.get("meta") or {}).get("type") or [None])[0]
        if not name:
            continue
        points = {}
        for p in item.get(name) or []:
            if p and p.get("asOfDate") and _raw(p.get("reportedValue")) is not None:
                points[pd.Timestamp(p["asOfDate"])] = float(_raw(p["reportedValue"]))
        if points:
            series[name] = points

    def frame(prefix: str, lines: list[str]) -> pd.DataFrame:
        rows = {t: series[prefix + t] for t in lines if prefix + t in series}
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows).T
        return df[sorted(df.columns, reverse=True)]

    return (
        frame("trailing", INCOME),
        frame("annual", INCOME),
        frame("annual", BALANCE),
        frame("annual", CASH_FLOW),
    )


def similar(symbol: str) -> list[str]:
    """Yahoo's "similar companies": what its readers look at next, not an industry list."""
    data = _get("stock/v2/get-recommendations", {"symbol": symbol})
    result = (data.get("finance") or {}).get("result") or []
    quotes = result[0].get("quotes") or [] if result else []
    return [str(q["symbol"]) for q in quotes if q.get("symbol") and q.get("quoteType") == "EQUITY"]


def quote(symbol: str) -> tuple[float, str] | None:
    """Last price of an index or currency pair (^TNX, EURUSD=X) and its date."""
    p = summary(symbol, "price").get("price") or {}
    value = _raw(p.get("regularMarketPrice"))
    if value is None:
        return None
    ts = _raw(p.get("regularMarketTime"))
    day = datetime.fromtimestamp(ts, UTC).date().isoformat() if isinstance(ts, int | float) else "latest"
    return float(value), day
