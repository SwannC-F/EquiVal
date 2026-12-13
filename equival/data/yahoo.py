"""Company and market data from Yahoo Finance (through yfinance), and the euro risk-free rate
from the European Central Bank.

Everything here is I/O. It returns a `Snapshot` of plain numbers, each kept with a note on
where it was read, and never decides an assumption: that is `equival.build`'s job.
"""

from __future__ import annotations

import json
import logging
import math
import os
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any

import pandas as pd
import yfinance as yf

from equival.core.provenance import Source, Sourced
from equival.data import rapidapi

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
    private: bool = False  # entered by hand (equival.data.private), not read from Yahoo
    plan: list[dict[str, Any]] = field(default_factory=list)  # a private company's business plan, oldest first
    statements: str = "Yahoo Finance"  # where the accounts come from: Yahoo, or the SEC filings for US companies
    checks: list[dict[str, str]] = field(default_factory=list)  # alerts raised while reading the data
    # R&D expense of each fiscal year from the annual reports, oldest first: {"year", "value", "source"}
    research: list[dict[str, Any]] = field(default_factory=list)
    # Operating margin of each fiscal year over the last cycle (up to ten annual reports), oldest first:
    # {"year", "margin", "source"}; the cyclical rule averages it, as Damodaran normalizes over a cycle.
    cycle: list[dict[str, Any]] = field(default_factory=list)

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


def source() -> str:
    """`yfinance` (default) or `rapidapi`, from EQUIVAL_DATA_SOURCE.

    yfinance talks to Yahoo directly and works from a laptop. Yahoo refuses many requests from
    cloud servers, so a deployment sets `rapidapi` and a RAPIDAPI_KEY.
    """
    return os.environ.get("EQUIVAL_DATA_SOURCE", "yfinance").lower()


def _via() -> str:
    return "Yahoo Finance via API Dojo (RapidAPI)" if source() == "rapidapi" else "Yahoo Finance"


def _info(ticker: str) -> dict[str, Any]:
    try:
        if source() == "rapidapi":
            return rapidapi.info(ticker)
        return dict(yf.Ticker(ticker).info or {})
    except rapidapi.RapidAPIError as exc:
        raise DataError(str(exc)) from exc
    except Exception as exc:
        log.warning("info(%s) failed: %s", ticker, exc)
        return {}


def _statements(ticker: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    if source() == "rapidapi":
        try:
            return rapidapi.statements(ticker)
        except rapidapi.RapidAPIError as exc:
            raise DataError(str(exc)) from exc
    t = yf.Ticker(ticker)
    return (
        t.get_income_stmt(freq="trailing", pretty=False),
        t.get_income_stmt(freq="yearly", pretty=False),
        t.get_balance_sheet(freq="yearly", pretty=False),
        t.get_cash_flow(freq="yearly", pretty=False),
    )


def _estimates_yf(ticker: str) -> dict[str, Any]:
    estimates: dict[str, Any] = {}
    try:
        est = yf.Ticker(ticker).revenue_estimate
        if est is not None and not est.empty:
            for period_key in ("0y", "+1y"):
                if period_key in est.index and pd.notna(est.at[period_key, "growth"]):
                    base = est.at[period_key, "yearAgoRevenue"] if "yearAgoRevenue" in est.columns else None
                    spread = {}
                    if base is not None and pd.notna(base) and float(base) > 0:
                        for edge in ("low", "high"):
                            if edge in est.columns and pd.notna(est.at[period_key, edge]):
                                spread[f"growth_{edge}"] = float(est.at[period_key, edge]) / float(base) - 1
                    levels = {
                        f"revenue_{edge}": float(est.at[period_key, edge])
                        for edge in ("low", "high")
                        if edge in est.columns and pd.notna(est.at[period_key, edge])
                    }
                    estimates[period_key] = {
                        **spread,
                        **levels,
                        "growth": float(est.at[period_key, "growth"]),
                        "revenue": float(est.at[period_key, "avg"]),
                        "analysts": int(est.at[period_key, "numberOfAnalysts"])
                        if "numberOfAnalysts" in est.columns and pd.notna(est.at[period_key, "numberOfAnalysts"])
                        else None,
                    }
    except Exception as exc:  # analyst data is a bonus, never a reason to fail
        log.info("no revenue estimates for %s: %s", ticker, exc)
    return estimates


def _day_bucket() -> str:
    """Part of the cache key, so a long-running server refreshes its data every few hours."""
    now = datetime.now(UTC)
    return f"{now.date()}-{now.hour // 6}"


def snapshot(ticker: str) -> Snapshot:
    from equival.data import sec

    bucket = _day_bucket()
    return sec.enrich(_snapshot(ticker.strip().upper(), bucket, source()), bucket)


@lru_cache(maxsize=128)
def _snapshot(ticker: str, _bucket: str, _source: str) -> Snapshot:
    info = _info(ticker)
    if not info.get("quoteType"):
        raise DataError(
            f"{_via()} returned nothing for {ticker}. Check the ticker (Paris listings end in .PA); "
            "if it is right, the data source is refusing this server."
        )
    if info.get("quoteType") != "EQUITY":
        raise DataError(f"{ticker} is a {info.get('quoteType') or 'quote'} on {_via()}, not a listed company.")

    ttm, annual_is, annual_bs, annual_cf = _statements(ticker)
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
    # Operating working capital, for the buyout's cash needs as the business grows.
    put(
        "receivables",
        _first(annual_bs, ("AccountsReceivable", "Receivables")),
        Source.REPORTED,
        f"balance sheet {bs_date}",
    )
    put("inventory", _first(annual_bs, ("Inventory",)), Source.REPORTED, f"balance sheet {bs_date}")
    put("payables", _first(annual_bs, ("AccountsPayable", "Payables")), Source.REPORTED, f"balance sheet {bs_date}")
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
    put("goodwill", _first(annual_bs, ("Goodwill",)), Source.REPORTED, f"balance sheet {bs_date}")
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
        f["price"] = Sourced(float(price), Source.MARKET, f"{_via()} quote, {date.today().isoformat()}")
    shares = info.get("sharesOutstanding") or info.get("impliedSharesOutstanding")
    if shares:
        f["shares"] = Sourced(float(shares), Source.MARKET, f"shares outstanding, {_via()}")
    if info.get("marketCap"):
        f["market_cap"] = Sourced(float(info["marketCap"]), Source.MARKET, _via())
    if info.get("beta") is not None:
        f["regression_beta"] = Sourced(float(info["beta"]), Source.MARKET, f"5-year monthly regression, {_via()}")

    missing = [k for k in ("revenue", "operating_income", "price", "shares") if k not in f]
    if missing:
        raise DataError(f"{_via()} is missing {', '.join(missing)} for {ticker}.")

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
            ("leases", ("CapitalLeaseObligations",), annual_bs),
            ("cash", CASH, annual_bs),
            ("goodwill", ("Goodwill",), annual_bs),
            ("da", ("DepreciationAndAmortization", "DepreciationAmortizationDepletion"), annual_cf),
            ("capex", ("CapitalExpenditure",), annual_cf),
        ):
            got = _first(frame, rows, col) if col in getattr(frame, "columns", []) else None
            row[key] = None if got is None else got[0]
        history.append(row)

    estimates = info.get("_estimates") if source() == "rapidapi" else _estimates_yf(ticker)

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
        estimates=estimates or {},
    )


def fx_rate(from_currency: str, to_currency: str) -> Sourced:
    """Units of `to_currency` per unit of `from_currency`."""
    return _fx_rate(from_currency, to_currency, _day_bucket(), source())


@lru_cache(maxsize=32)
def _fx_rate(from_currency: str, to_currency: str, _bucket: str, _source: str) -> Sourced:
    if from_currency == to_currency:
        return Sourced(1.0, Source.DEFAULT, "same currency")
    pair = f"{from_currency}{to_currency}=X"
    q = _quote(pair)
    if q is None:
        raise DataError(f"No exchange rate for {pair}.")
    return Sourced(q[0], Source.MARKET, f"{pair}, {_via()}, {q[1]}")


def _quote(symbol: str) -> tuple[float, str] | None:
    if source() == "rapidapi":
        try:
            return rapidapi.quote(symbol)
        except rapidapi.RapidAPIError as exc:
            log.warning("quote(%s) failed: %s", symbol, exc)
            return None
    hist = yf.Ticker(symbol).history(period="5d")
    if hist.empty:
        return None
    return float(hist["Close"].iloc[-1]), _date(hist.index[-1])


def risk_free(currency: str) -> Sourced:
    """Ten-year default-free rate in the currency of the cash flows."""
    return _risk_free(currency, _day_bucket(), source())


@lru_cache(maxsize=32)
def _risk_free(currency: str, _bucket: str, _source: str) -> Sourced:
    if currency == "USD":
        q = _quote("^TNX")
        if q is not None:
            return Sourced(q[0] / 100, Source.MARKET, f"US 10-year Treasury yield (^TNX), {q[1]}")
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
    info = _info(ticker.strip().upper())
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
        "sector": str(info.get("sector") or ""),
        "industry": str(info.get("industry") or ""),
    }


RECOMMENDATIONS = "https://query2.finance.yahoo.com/v6/finance/recommendationsbysymbol/"


def _similar(ticker: str) -> list[str]:
    if source() == "rapidapi":
        return rapidapi.similar(ticker)
    try:  # yfinance has no wrapper for this endpoint; its session carries Yahoo's cookie
        data = yf.Ticker(ticker)._data.get_raw_json(RECOMMENDATIONS + ticker)
        return [str(r["symbol"]) for r in data["finance"]["result"][0]["recommendedSymbols"]]
    except Exception as exc:
        log.warning("similar companies unavailable for %s: %s", ticker, exc)
        return []


def _industry_leaders(ticker: str) -> list[str]:
    """Largest companies in the same Yahoo industry, often American: only offered by yfinance."""
    if source() == "rapidapi":
        return []
    try:
        key = (yf.Ticker(ticker).info or {}).get("industryKey")
        top = yf.Industry(key).top_companies if key else None
    except Exception:
        return []
    return [] if top is None or top.empty else [str(s) for s in top.index]


# A convention, not data: a peer more than ten times larger or smaller trades on other things
# (liquidity, index weight, diversification) than the business being valued.
SIZE_BAND = 10.0


def usd(amount: float, currency: str | None) -> float:
    if not currency or currency == "USD":
        return amount
    try:
        return amount * fx_rate(currency, "USD").value
    except Exception:
        return amount


@lru_cache(maxsize=64)
def suggested_peers(
    ticker: str, sector: str, industry: str, market_cap_usd: float, limit: int = 8
) -> dict[str, list[dict[str, str]]]:
    """A starting list to edit, not a peer set. Candidates come from Yahoo's "similar companies"
    (what readers look at next) and, locally, the industry's largest names; only those in the same
    industry, then the same sector, and within a factor of ten in size are kept. Each carries the
    reason it is there, or the reason it was left out."""
    ticker = ticker.upper()
    seen: set[str] = {ticker}
    candidates: list[tuple[str, str]] = []
    for symbol, origin in [(s, "Yahoo's similar companies") for s in _similar(ticker)] + [
        (s, "largest in the industry") for s in _industry_leaders(ticker)
    ]:
        if symbol.upper() not in seen:
            seen.add(symbol.upper())
            candidates.append((symbol.upper(), origin))
    same_industry: list[dict[str, str]] = []
    same_sector: list[dict[str, str]] = []
    left_out: list[dict[str, str]] = []
    for symbol, origin in candidates[: limit * 3]:
        m = peer_metrics(symbol)
        if m is None:
            continue
        entry = {"ticker": symbol, "name": m["name"]}
        size = usd(m["market_cap"], m["currency"]) / market_cap_usd if market_cap_usd > 0 else 1.0
        if not 1 / SIZE_BAND <= size <= SIZE_BAND:
            left_out.append({**entry, "why": f"{size:.0f}x larger" if size > 1 else f"{1 / size:.0f}x smaller"})
        elif industry and m["industry"] == industry:
            same_industry.append({**entry, "why": f"same industry, {origin}"})
        elif sector and m["sector"] == sector:
            same_sector.append({**entry, "why": f"same sector ({m['industry']}), {origin}"})
        else:
            left_out.append({**entry, "why": m["sector"] or "sector unknown"})
    return {"peers": (same_industry + same_sector)[:limit], "left_out": left_out}
