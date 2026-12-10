"""Company and market data from Yahoo Finance (through yfinance), and the euro risk-free rate
from the European Central Bank.

Everything here is I/O. It returns a `Snapshot` of plain numbers, each kept with a note on
where it was read, and never decides an assumption: that is `equival.build`'s job.
"""

from __future__ import annotations

import json
import logging
import math
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import date
from functools import lru_cache
from typing import Any

import pandas as pd
import yfinance as yf

from equival.core.provenance import Source, Sourced

log = logging.getLogger(__name__)

ECB_EUR_10Y = (
    "https://data-api.ecb.europa.eu/service/data/YC/"
    "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y?lastNObservations=1&format=jsondata"
)


class DataError(LookupError):
    """The ticker is unknown or Yahoo returned too little to value it."""


@dataclass
class Snapshot:
    ticker: str
    name: str
    currency: str  # currency of the share price
    financial_currency: str  # currency of the statements
    country: str
    sector: str
    industry: str
    summary: str
    as_of: str  # date of the trailing-twelve-month figures
    fields: dict[str, Sourced] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)  # annual, oldest first
    estimates: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str) -> float | None:
        s = self.fields.get(key)
        return None if s is None else s.value

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["fields"] = {k: v.to_dict() for k, v in self.fields.items()}
        return d


def _first(frame: pd.DataFrame, rows: tuple[str, ...], column: Any = None) -> tuple[float, str] | None:
    """The first of `rows` that has a number in `column` (default: most recent)."""
    if frame is None or frame.empty:
        return None
    col = frame.columns[0] if column is None else column
    for row in rows:
        if row in frame.index:
            v = frame.at[row, col]
            if v is not None and not (isinstance(v, float) and math.isnan(v)):
                return float(v), row
    return None


def _date(ts: Any) -> str:
    return str(pd.Timestamp(ts).date().isoformat())


REVENUE = ("TotalRevenue", "OperatingRevenue")
EBIT = ("OperatingIncome", "EBIT", "TotalOperatingIncomeAsReported")
DEBT = ("TotalDebt",)
CASH = ("CashCashEquivalentsAndShortTermInvestments", "CashAndCashEquivalents")
NON_OPERATING = (
    "InvestmentsAndAdvances",
    "LongTermEquityInvestment",
    "InvestmentinFinancialAssets",
)


@lru_cache(maxsize=64)
def snapshot(ticker: str) -> Snapshot:
    ticker = ticker.strip().upper()
    t = yf.Ticker(ticker)
    info: dict[str, Any] = t.info or {}
    if not info.get("quoteType") or info.get("quoteType") not in ("EQUITY",):
        raise DataError(f"{ticker} is not a listed equity Yahoo Finance knows.")

    ttm = t.get_income_stmt(freq="trailing", pretty=False)
    annual_is = t.get_income_stmt(freq="yearly", pretty=False)
    annual_bs = t.get_balance_sheet(freq="yearly", pretty=False)
    annual_cf = t.get_cash_flow(freq="yearly", pretty=False)
    if annual_is is None or annual_is.empty or annual_bs is None or annual_bs.empty:
        raise DataError(f"Yahoo Finance has no annual statements for {ticker}.")
    income = ttm if ttm is not None and not ttm.empty else annual_is
    period = "trailing twelve months" if income is ttm else "last fiscal year"
    as_of = _date(income.columns[0])
    bs_date = _date(annual_bs.columns[0])

    f: dict[str, Sourced] = {}

    def put(key: str, found: tuple[float, str] | None, source: Source, where: str) -> None:
        if found is not None:
            f[key] = Sourced(found[0], source, f"{found[1]}, {where}")

    put("revenue", _first(income, REVENUE), Source.REPORTED, f"{period} to {as_of}")
    put("operating_income", _first(income, EBIT), Source.REPORTED, f"{period} to {as_of}")
    put(
        "interest_expense",
        _first(income, ("InterestExpense", "InterestExpenseNonOperating")),
        Source.REPORTED,
        f"{period} to {as_of}",
    )
    put("tax_provision", _first(income, ("TaxProvision",)), Source.REPORTED, f"{period} to {as_of}")
    put("pretax_income", _first(income, ("PretaxIncome",)), Source.REPORTED, f"{period} to {as_of}")
    put(
        "net_income",
        _first(income, ("NetIncomeCommonStockholders", "NetIncome")),
        Source.REPORTED,
        f"{period} to {as_of}",
    )
    put(
        "ebitda",
        _first(income, ("EBITDA", "NormalizedEBITDA")),
        Source.REPORTED,
        f"{period} to {as_of}",
    )
    put(
        "debt",
        _first(annual_bs, DEBT),
        Source.REPORTED,
        f"balance sheet {bs_date}, includes lease liabilities",
    )
    put(
        "leases",
        _first(annual_bs, ("CapitalLeaseObligations",)),
        Source.REPORTED,
        f"balance sheet {bs_date}",
    )
    put("cash", _first(annual_bs, CASH), Source.REPORTED, f"balance sheet {bs_date}")
    put(
        "non_operating_assets",
        _first(annual_bs, NON_OPERATING),
        Source.REPORTED,
        f"balance sheet {bs_date}, long-term investments",
    )
    put(
        "minority_interest",
        _first(annual_bs, ("MinorityInterest",)),
        Source.REPORTED,
        f"balance sheet {bs_date}, book value",
    )
    put(
        "book_equity",
        _first(annual_bs, ("StockholdersEquity", "CommonStockEquity")),
        Source.REPORTED,
        f"balance sheet {bs_date}",
    )
    put(
        "da",
        _first(annual_cf, ("DepreciationAndAmortization", "DepreciationAmortizationDepletion")),
        Source.REPORTED,
        "last fiscal year cash flow statement",
    )
    put(
        "capex",
        _first(annual_cf, ("CapitalExpenditure",)),
        Source.REPORTED,
        "last fiscal year cash flow statement",
    )

    price = info.get("currentPrice") or info.get("regularMarketPrice")
    if price:
        f["price"] = Sourced(float(price), Source.MARKET, f"Yahoo Finance quote, {date.today().isoformat()}")
    shares = info.get("sharesOutstanding") or info.get("impliedSharesOutstanding")
    if shares:
        f["shares"] = Sourced(float(shares), Source.MARKET, "shares outstanding, Yahoo Finance")
    if info.get("marketCap"):
        f["market_cap"] = Sourced(float(info["marketCap"]), Source.MARKET, "Yahoo Finance")
    if info.get("beta") is not None:
        f["regression_beta"] = Sourced(float(info["beta"]), Source.MARKET, "5-year monthly regression, Yahoo Finance")

    missing = [k for k in ("revenue", "operating_income", "price", "shares") if k not in f]
    if missing:
        raise DataError(f"Yahoo Finance is missing {', '.join(missing)} for {ticker}.")

    history: list[dict[str, Any]] = []
    for col in reversed(list(annual_is.columns)):
        rev = _first(annual_is, REVENUE, col)
        if rev is None:
            continue
        row: dict[str, Any] = {"year": _date(col), "revenue": rev[0]}
        for key, rows, frame in (
            ("operating_income", EBIT, annual_is),
            ("tax_provision", ("TaxProvision",), annual_is),
            ("pretax_income", ("PretaxIncome",), annual_is),
            ("book_equity", ("StockholdersEquity", "CommonStockEquity"), annual_bs),
            ("debt", DEBT, annual_bs),
            ("cash", CASH, annual_bs),
            ("da", ("DepreciationAndAmortization", "DepreciationAmortizationDepletion"), annual_cf),
            ("capex", ("CapitalExpenditure",), annual_cf),
        ):
            got = _first(frame, rows, col) if col in getattr(frame, "columns", []) else None
            row[key] = None if got is None else got[0]
        history.append(row)

    estimates: dict[str, Any] = {}
    try:
        est = t.revenue_estimate
        if est is not None and not est.empty:
            for period_key in ("0y", "+1y"):
                if period_key in est.index and pd.notna(est.at[period_key, "growth"]):
                    estimates[period_key] = {
                        "growth": float(est.at[period_key, "growth"]),
                        "revenue": float(est.at[period_key, "avg"]),
                        "analysts": int(est.at[period_key, "numberOfAnalysts"])
                        if "numberOfAnalysts" in est.columns and pd.notna(est.at[period_key, "numberOfAnalysts"])
                        else None,
                    }
    except Exception as exc:  # analyst data is a bonus, never a reason to fail
        log.info("no revenue estimates for %s: %s", ticker, exc)

    return Snapshot(
        ticker=ticker,
        name=str(info.get("longName") or info.get("shortName") or ticker),
        currency=str(info.get("currency") or "USD"),
        financial_currency=str(info.get("financialCurrency") or info.get("currency") or "USD"),
        country=str(info.get("country") or ""),
        sector=str(info.get("sector") or ""),
        industry=str(info.get("industry") or ""),
        summary=str(info.get("longBusinessSummary") or ""),
        as_of=as_of,
        fields=f,
        history=history,
        estimates=estimates,
    )


@lru_cache(maxsize=16)
def fx_rate(from_currency: str, to_currency: str) -> Sourced:
    """Units of `to_currency` per unit of `from_currency`."""
    if from_currency == to_currency:
        return Sourced(1.0, Source.DEFAULT, "same currency")
    pair = f"{from_currency}{to_currency}=X"
    hist = yf.Ticker(pair).history(period="5d")
    if hist.empty:
        raise DataError(f"No exchange rate for {pair}.")
    return Sourced(
        float(hist["Close"].iloc[-1]),
        Source.MARKET,
        f"{pair}, Yahoo Finance, {_date(hist.index[-1])}",
    )


@lru_cache(maxsize=16)
def risk_free(currency: str) -> Sourced:
    """Ten-year default-free rate in the currency of the cash flows."""
    if currency == "USD":
        hist = yf.Ticker("^TNX").history(period="5d")
        if not hist.empty:
            return Sourced(
                float(hist["Close"].iloc[-1]) / 100,
                Source.MARKET,
                f"US 10-year Treasury yield (^TNX), {_date(hist.index[-1])}",
            )
    if currency == "EUR":
        try:
            with urllib.request.urlopen(ECB_EUR_10Y, timeout=20) as r:
                data = json.load(r)
            series = next(iter(data["dataSets"][0]["series"].values()))
            value = next(iter(series["observations"].values()))[0]
            day = data["structure"]["dimensions"]["observation"][0]["values"][-1]["id"]
            return Sourced(float(value) / 100, Source.MARKET, f"ECB euro area AAA 10-year spot yield, {day}")
        except Exception as exc:
            log.warning("ECB yield unavailable: %s", exc)
    usd = risk_free("USD") if currency != "USD" else None
    if usd is not None:
        return Sourced(
            usd.value,
            Source.DEFAULT,
            f"No {currency} risk-free source wired in: US Treasury used as a proxy. "
            f"Override it with the 10-year yield of a AAA-rated {currency} government bond.",
        )
    raise DataError("No risk-free rate available.")


@lru_cache(maxsize=256)
def peer_metrics(ticker: str) -> dict[str, Any] | None:
    """The figures a comparables table needs, from Yahoo's summary (trailing twelve months)."""
    info: dict[str, Any] = yf.Ticker(ticker.strip().upper()).info or {}
    if info.get("quoteType") != "EQUITY" or not info.get("marketCap"):
        return None
    revenue = info.get("totalRevenue")
    margin = info.get("operatingMargins")
    return {
        "ticker": ticker.strip().upper(),
        "name": str(info.get("shortName") or info.get("longName") or ticker),
        "currency": info.get("currency"),
        "market_cap": float(info["marketCap"]),
        "enterprise_value": float(info.get("enterpriseValue") or info["marketCap"]),
        "revenue": float(revenue) if revenue else None,
        "ebitda": float(info["ebitda"]) if info.get("ebitda") else None,
        "ebit": float(revenue * margin) if revenue and margin is not None else None,
        "net_income": float(info["netIncomeToCommon"]) if info.get("netIncomeToCommon") else None,
        "revenue_growth": info.get("revenueGrowth"),
        "operating_margin": margin,
    }


@lru_cache(maxsize=64)
def suggested_peers(ticker: str, limit: int = 8) -> list[str]:
    """Largest companies in the same Yahoo industry: a starting list to edit, not a peer set."""
    info: dict[str, Any] = yf.Ticker(ticker).info or {}
    key = info.get("industryKey")
    if not key:
        return []
    try:
        top = yf.Industry(key).top_companies
    except Exception:
        return []
    if top is None or top.empty:
        return []
    return [str(s) for s in top.index if str(s).upper() != ticker.upper()][:limit]
