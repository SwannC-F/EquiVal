"""Turn a company snapshot into a valuation case: every assumption chosen, sourced and
overridable.

The rules for the defaults follow Damodaran's practice and are written next to each value, so
that someone reading the output can disagree with a specific choice rather than with "the
model".
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field, fields, replace
from datetime import date
from typing import Any

from equival.core.dcf import Bridge, Drivers, ModelError, Valuation, engine, to_arrays, value
from equival.core.history import track_record
from equival.core.lbo import LBOInputs
from equival.core.lbo import run as lbo_run
from equival.core.provenance import Source, Sourced
from equival.core.wacc import CostOfCapital, FirmType, cost_of_capital, reference, synthetic_rating
from equival.data.failure import TEN_YEAR_DEFAULT, rating_class
from equival.data.industries import FINANCIALS, match, region
from equival.data.rd_lives import RD_LIFE
from equival.data.yahoo import Snapshot, fx_rate, risk_free

DRIVER_KEYS = [f.name for f in fields(Drivers)]
BRIDGE_KEYS = [
    "debt",
    "cash",
    "shares",
    "minority_interest",
    "non_operating_assets",
    "options_value",
    "price",
]
WACC_KEYS = [
    "risk_free",
    "equity_risk_premium",
    "country_risk_premium",
    "unlevered_beta",
    "pre_tax_cost_of_debt",
]
# A convention, not data: few companies compound revenue faster than 25 % a year for four years
# running, so a one-year consensus above that is not extrapolated. Override it when you disagree.
MAX_GROWTH_2_5 = 0.25
# Convention: how far the forecast may run ahead of the last reported year before we say so.
GROWTH_GAP = 0.03
# Convention: a forecast this far below the last reported year usually means a change of scope.
SCOPE_GAP = 0.10
# Convention: book equity under this share of invested capital makes the capital base unreliable
# (losses or buybacks wiped the equity), so revenue per unit of capital is the industry's.
THIN_EQUITY = 0.10
# Convention: a car maker with debt above half its revenue is probably carrying a lending arm.
CAPTIVE_DEBT_TO_REVENUE = 0.5
# Conventions for the data checks. Interest more than three times what the reported debt would
# cost means debt is missing from the data; leases are the only debt when the two agree to 1 %;
# minority interests are worth a look once they pass a tenth of the market value.
INTEREST_TO_DEBT_COST = 3.0
LEASE_ONLY_TOLERANCE = 0.01
MINORITY_TO_MARKET_CAP = 0.10
# Industries whose margins follow a commodity or business cycle (a convention): their margin is
# normalised over Damodaran's ten years of industry margins instead of held at today's level.
CYCLICAL = frozenset({
    "Air Transport", "Auto & Truck", "Auto Parts", "Building Materials", "Chemical (Basic)",
    "Chemical (Diversified)", "Chemical (Specialty)", "Coal & Related Energy", "Homebuilding",
    "Machinery", "Metals & Mining", "Oil/Gas (Integrated)", "Oil/Gas (Production and Exploration)",
    "Oilfield Svcs/Equip.", "Paper/Forest Products", "Precious Metals", "Rubber& Tires",
    "Semiconductor", "Semiconductor Equip", "Shipbuilding & Marine", "Steel", "Trucking",
})  # fmt: skip


def industry_cycle(ref: dict[str, Any], group: str) -> dict[str, Any] | None:
    """Where the industry's margin sits in its last ten years: median, quartiles, latest year."""
    hist = (ref.get("margin_history") or {}).get("industries", {}).get(group) or {}
    if group not in CYCLICAL or len(hist) < 5:
        return None
    years = sorted(hist)
    values = sorted(hist[y] for y in years)
    latest = hist[years[-1]]
    if latest <= 0:
        return None

    def q(p: float) -> float:
        i = p * (len(values) - 1)
        lo = int(i)
        return float(values[lo] + (values[min(lo + 1, len(values) - 1)] - values[lo]) * (i - lo))

    return {
        "median": q(0.5), "q1": q(0.25), "q3": q(0.75), "latest": latest,
        "span": f"{years[0]}-{years[-1]}", "last_year": years[-1], "n": len(values),
    }  # fmt: skip


# A convention, not data: an industry average over fewer firms than this, in the company's home
# region, is noise; the global average is used instead.
MIN_INDUSTRY_FIRMS = 20
# A convention, not data: a ratio whose highest reported year is within 1.5 times its lowest is
# steady enough to carry forward, however high or low it is.
STEADY_RATIO_SPREAD = 1.5
SMALL_FIRM_MARKET_CAP_USD = 5e9  # Damodaran's split between his "large" and "small" rating tables
# A convention, not data: Yahoo gives no accounting standard, so a US domicile stands for US GAAP.
# Under US GAAP the whole operating lease cost stays in operating income; under IFRS 16 it is
# already split into depreciation (above EBIT) and interest (below).
US_GAAP_COUNTRIES = frozenset({"United States"})


@dataclass
class Case:
    snapshot: Snapshot
    industry: str
    industry_match: str
    assumptions: dict[str, Sourced]
    cost_of_capital: CostOfCapital
    drivers: Drivers
    bridge: Bridge
    fx_to_price_currency: Sourced
    notes: list[dict[str, str]] = field(default_factory=list)

    def valuation(self) -> Valuation:
        return value(self.drivers, self.bridge, risk_free=self.assumptions["risk_free"].value)

    def to_dict(self) -> dict[str, Any]:
        return {
            "industry": self.industry,
            "industry_match": self.industry_match,
            "assumptions": {k: v.to_dict() for k, v in self.assumptions.items()},
            "cost_of_capital": self.cost_of_capital.to_dict(),
            "fx_to_price_currency": self.fx_to_price_currency.to_dict(),
            "notes": self.notes,
        }


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _months(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month


def consensus_path(snap: Snapshot) -> dict[str, Any] | None:
    """The analysts' revenue estimates as growth from our own base, the last twelve months.

    Yahoo's growth percentages run from the last fiscal year reported. When the last twelve months
    end mid-year they already hold part of that growth, so applying the percentage to them counts
    it twice. The estimates' revenue levels avoid this: year 1 is the revenue expected over the
    twelve months after the last reported quarter, read between the current fiscal year's estimate
    and the next one's by the calendar, and years 2-5 grow as the two estimates do. None when the
    levels are missing; the caller then falls back on the percentages."""
    e0, e1 = snap.estimates.get("0y") or {}, snap.estimates.get("+1y") or {}
    r0, r1, ltm = e0.get("revenue"), e1.get("revenue"), snap.get("revenue")
    if not (r0 and r1 and ltm and ltm > 0 and r0 > 0 and snap.history):
        return None
    try:
        end = date.fromisoformat(str(snap.as_of)[:10])
        fy = date.fromisoformat(str(snap.history[-1]["year"])[:10])
    except (ValueError, KeyError):
        return None
    # The current fiscal year ends twelve months after the last one reported.
    months_left = _months(end, date(fy.year + 1, fy.month, 1))
    if not 0 < months_left <= 12:
        return None
    f = (12 - months_left) / 12  # share of year 1 that falls in the next fiscal year

    def ahead(level0: float | None, level1: float | None) -> float | None:
        return None if level0 is None or level1 is None else (level0 + f * (level1 - level0)) / ltm - 1

    return {
        "growth_next_year": ahead(r0, r1),
        "growth_years_2_5": r1 / r0 - 1,
        "growth_next_year_low": ahead(e0.get("revenue_low"), e1.get("revenue_low")),
        "growth_next_year_high": ahead(e0.get("revenue_high"), e1.get("revenue_high")),
        "growth_years_2_5_low": e1["revenue_low"] / r0 - 1 if e1.get("revenue_low") else None,
        "growth_years_2_5_high": e1["revenue_high"] / r0 - 1 if e1.get("revenue_high") else None,
        "months_left": months_left,
        "analysts": (e0.get("analysts"), e1.get("analysts")),
        "as_of": str(snap.as_of)[:10],
    }


def last_reported_growth(history: list[dict[str, Any]]) -> tuple[float, str] | None:
    """Revenue growth in the last reported fiscal year, and that year."""
    rows = [h for h in history if h.get("revenue")]
    if len(rows) < 2 or rows[-2]["revenue"] <= 0:
        return None
    return rows[-1]["revenue"] / rows[-2]["revenue"] - 1, str(rows[-1]["year"])[:4]


def _cagr(history: list[dict[str, Any]], years: int = 3) -> tuple[float, str] | None:
    rows = [h for h in history if h.get("revenue")]
    if len(rows) < 2:
        return None
    rows = rows[-(years + 1) :]
    first, last, n = rows[0]["revenue"], rows[-1]["revenue"], len(rows) - 1
    if first <= 0 or last <= 0:
        return None
    return (last / first) ** (1 / n) - 1, f"{n}-year revenue CAGR {rows[0]['year'][:4]}-{rows[-1]['year'][:4]}"


def _amount(x: float, currency: str) -> str:
    """An amount as people say it: 2.45 bn EUR, 3.2 m EUR."""
    if abs(x) >= 1e9:
        return f"{x / 1e9:,.2f} bn {currency}"
    if abs(x) >= 1e6:
        return f"{x / 1e6:,.1f} m {currency}"
    return f"{x:,.0f} {currency}"


def growth_band(ref: dict[str, Any], area: str) -> tuple[float, float] | None:
    """Where most industries of a region are expected to grow: the 10th and 90th percentiles of
    Damodaran's expected five-year revenue growth by industry, measured, not chosen."""
    peers = [
        r["expected_revenue_growth_5y"]
        for r in ((ref.get("growth") or {}).get(area) or {}).values()
        if r.get("expected_revenue_growth_5y") is not None and (r.get("firms") or 0) >= MIN_INDUSTRY_FIRMS
    ]
    if len(peers) < 20:
        return None
    cuts = statistics.quantiles(peers, n=10)
    return cuts[0], cuts[-1]


def industry_growth(ref: dict[str, Any], country: str, group: str) -> tuple[float, str] | None:
    """What analysts expect the whole industry's revenue to grow by a year over five years
    (Damodaran's aggregate), in the company's region when enough firms are there, with its source."""
    table = ref.get("growth") or {}
    area = region(country)
    row = (table.get(area) or {}).get(group) or {}
    if (row.get("firms") or 0) < MIN_INDUSTRY_FIRMS or row.get("expected_revenue_growth_5y") is None:
        area, row = "Global", (table.get("Global") or {}).get(group) or {}
    g = row.get("expected_revenue_growth_5y")
    if g is None:
        return None
    source = f"{group}, {int(row['firms'])} firms, Damodaran {area} data, January {ref['country']['updated'][:4]}"
    # The figure averages every firm's forecast, so a few small firms can pull an industry far out
    # (US construction supplies: 61 %). Bounded by where most industries of the region sit: the
    # 10th and 90th percentiles of the same table, measured, not chosen.
    band = growth_band(ref, area)
    if band is not None:
        lo, hi = band
        if not lo <= g <= hi:
            bounded = min(max(g, lo), hi)
            which = "90th percentile" if g > hi else "10th percentile"
            return bounded, f"{source}; {g:.1%} published, bounded to the {area} industries' {which}"
    return float(g), source


def _terminal_roic(snap: Snapshot, group: str, wacc_t: float, lease_rate: float, ref: dict[str, Any]) -> Sourced:
    """Return on new capital after year 10. Excess returns fade, but to the industry's level, not to
    zero: a company keeps the lower of its own record and its industry's, and never less than the
    cost of capital (growth that destroys value forever is a different story, set by hand).

    Damodaran's spreadsheet defaults to the cost of capital, but his own published valuations set it
    higher for firms he sees as lasting: 15 % for Apple, Amazon and Meta, 20 % for Nike in 2024, the
    default only for Intel. A rule cannot judge case by case; capping at the industry comes closest."""
    if group in FINANCIALS:
        return Sourced(wacc_t, Source.DERIVED, "= terminal cost of capital: return on capital means little for a bank")
    area = region(snap.country)
    returns = ref.get("returns", {})
    row = returns.get(area, {}).get(group) or {}
    if (row.get("firms") or 0) < MIN_INDUSTRY_FIRMS:
        area, row = "Global", returns.get("Global", {}).get(group) or {}
    industry = row.get("roc")
    summary = track_record(snap.history, lease_rate)["summary"]
    own = summary["average_roic"]
    years = f"{summary['years']} years" if summary["years"] else ""
    dated = f"Damodaran, {area} data, January {ref['country']['updated'][:4]}"
    parts = []
    if own is not None:
        parts.append(f"the company's own {own:.1%} (average, last {years})")
    if industry is not None:
        parts.append(f"{group}'s {industry:.1%} ({int(row['firms'])} firms, {dated})")
    known = [x for x in (own, industry) if x is not None]
    if not known:
        return Sourced(wacc_t, Source.DERIVED, "= terminal cost of capital: no return on capital to go by")
    chosen = min(known)
    source = Source.REFERENCE if chosen == industry else Source.DERIVED
    note = ("lower of " + " and ".join(parts)) if len(parts) == 2 else parts[0]
    if chosen <= wacc_t:
        return Sourced(wacc_t, Source.DERIVED, f"= terminal cost of capital, since {note} does not beat it")
    return Sourced(chosen, source, f"{note}: excess returns fade to the industry's level, not to zero")


def _research(series: list[dict[str, Any]], end: str, life: int, now: float | None = None) -> dict[str, float] | None:
    """Damodaran's R&D converter at one date: the research asset still paying off, and this year's
    amortization of past R&D, straight-line over `life` years. `now` is this year's R&D (the trailing twelve
    months); else the annual report ending at `end`. None when the reports do not go back `life` years."""
    past = [r["value"] for r in reversed(series) if r["year"] < end]  # most recent first
    if now is None:
        current = next((r["value"] for r in series if r["year"] == end), None)
        if current is None:
            return None
        now = current
    if len(past) < life:
        return None
    asset = now + sum(past[i] * (life - (i + 1)) / life for i in range(life - 1))
    amortization = sum(past[i] / life for i in range(life))
    return {"rd": now, "asset": asset, "amortization": amortization, "adjustment": now - amortization}


def _reports(snap: Snapshot, field: Sourced | None) -> str:
    """Who reports a figure, for the alerts: Yahoo, the SEC filing, or neither of them."""
    if field is not None:
        return "the SEC filing reports" if field.note.startswith("SEC ") else "Yahoo reports"
    return "Neither the SEC filing nor Yahoo reports" if snap.statements == "SEC filings" else "Yahoo reports"


# A convention: how much the operating margin must already have risen over the record before a
# company counts as still scaling (two points), so that a deliberately thin margin (Costco) is kept.
SCALING_MARGIN_RISE = 0.02
# A convention: fewer reported years than this is not a cycle; the industry's median margin stands in.
CYCLE_MIN_YEARS = 5


def _scaling(
    snap: Snapshot,
    margin: float,
    industry_margin: float,
    growth: float,
    industry_g: tuple[float, str] | None,
    lease_rate: float,
) -> str | None:
    """Why the company is still building scale, or None: below its industry's margin, growing faster
    than its industry, and with a margin already rising over the record."""
    if margin >= industry_margin or industry_g is None or growth <= industry_g[0]:
        return None
    rows = [r for r in track_record(snap.history, lease_rate)["rows"] if r["margin"] is not None]
    if len(rows) < 3 or rows[-1]["margin"] - rows[0]["margin"] < SCALING_MARGIN_RISE:
        return None
    first, last = rows[0], rows[-1]
    return (
        f"growing {growth:.1%} next year against {industry_g[0]:.1%} for its industry, and up from "
        f"{first['margin']:.1%} in {str(first['year'])[:4]} to {last['margin']:.1%} in {str(last['year'])[:4]}"
    )


def build(
    snap: Snapshot,
    overrides: dict[str, float] | None = None,
    industry: str | None = None,
) -> Case:
    overrides = overrides or {}
    ref = reference()
    a: dict[str, Sourced] = {}
    notes: list[dict[str, str]] = []
    dated = f"Damodaran, {ref['region']} data, January {ref['country']['updated'][:4]}"

    def note(level: str, message: str) -> None:
        notes.append({"level": level, "message": message})

    for check in snap.checks:  # raised while reading the data, such as the SEC and Yahoo disagreeing
        note(check["level"], check["message"])

    def setv(key: str, default: Sourced) -> float:
        a[key] = default.override(float(overrides[key])) if key in overrides else default
        return a[key].value

    # --- industry ---------------------------------------------------------------------------
    groups = list(ref["industries"])
    if industry and industry in ref["industries"]:
        group, how = industry, "chosen by user"
    elif snap.private and snap.industry in ref["industries"]:
        group, how = snap.industry, "entered in the company sheet"
    else:
        group, how = match(snap.industry, groups, snap.sector)
    if how.startswith("no match"):
        seen = f"Yahoo's industry '{snap.industry}' has" if snap.industry else "Yahoo gives no industry, so it has"
        note(
            "medium",
            f"{seen} no match among Damodaran's groups: betas, margins and returns come from the "
            "market average. Pick the industry in the assumptions.",
        )
    if not snap.country:
        note(
            "medium",
            "Yahoo gives no country for this company: no country risk premium, a 25 % tax rate and "
            "global industry data are used. Check the tax rate and the country premium.",
        )
    ind = ref["industries"][group]
    if group in FINANCIALS:
        note(
            "high",
            f"{snap.name} is a financial firm ({group}). Debt is raw material for a bank, not "
            "capital, so free cash flow to the firm is not meaningful: read this DCF with care "
            "and prefer an equity (dividend or excess-return) model.",
        )

    # --- market and country -----------------------------------------------------------------
    cur = snap.financial_currency
    rf = setv("risk_free", risk_free(cur))
    if a["risk_free"].source == Source.DEFAULT:
        note("medium", a["risk_free"].note)
    erp = setv(
        "equity_risk_premium",
        Sourced(ref["country"]["mature_erp"], Source.REFERENCE, f"implied ERP of the S&P 500, {dated}"),
    )
    crp_default = ref["country"]["crp"].get(snap.country)
    crp = setv(
        "country_risk_premium",
        Sourced(crp_default or 0.0, Source.REFERENCE if crp_default is not None else Source.DEFAULT,
                f"{snap.country}, rating-based, {dated}" if crp_default is not None else f"no premium found for '{snap.country}'"),
    )  # fmt: skip
    tax_default = ref["country"]["tax"].get(snap.country)
    marginal_tax = setv(
        "marginal_tax",
        Sourced(tax_default if tax_default is not None else 0.25,
                Source.REFERENCE if tax_default is not None else Source.DEFAULT,
                f"statutory corporate rate, {snap.country}, {dated}" if tax_default is not None else "no country rate found, 25 % used"),
    )  # fmt: skip
    bu = setv(
        "unlevered_beta",
        Sourced(ind["unlevered_beta"], Source.REFERENCE, f"{group} ({int(ind['firms'])} firms, cash-corrected), {dated}; " + (how if snap.private else f"Yahoo '{snap.industry}', {how}")),
    )  # fmt: skip

    # --- the company's own figures ------------------------------------------------------------
    F = snap.fields

    def reported(key: str, default: float = 0.0, why: str = "not reported") -> Sourced:
        return F[key] if key in F else Sourced(default, Source.DEFAULT, f"{why}: {default:g} used")

    fx = (
        fx_rate(cur, snap.currency)
        if cur != snap.currency
        else Sourced(1.0, Source.DEFAULT, "statements and price share a currency")
    )
    # A private company has a price only when a seller asks one (equival.data.private).
    price_in_cur = F["price"].value / fx.value if "price" in F else None
    revenue = setv("revenue", F["revenue"])
    ebit = setv("operating_income", F["operating_income"])
    debt = setv("debt", reported("debt", 0.0, "no debt reported"))
    cash = setv("cash", reported("cash"))
    shares = setv("shares", F["shares"])
    if price_in_cur is not None:
        price = setv("price", Sourced(price_in_cur, F["price"].source,
                                      F["price"].note + (f", converted to {cur} at {fx.value:.4f}" if fx.value != 1 else "")))  # fmt: skip
    else:
        a["price"] = Sourced(0.0, Source.DEFAULT, "private company, no asking price: nothing to compare the value with")
        price = 0.0
    minority = setv("minority_interest", reported("minority_interest", 0.0, "none reported"))
    non_op = setv("non_operating_assets", reported("non_operating_assets", 0.0, "none reported"))
    options = setv(
        "options_value",
        Sourced(0.0, Source.DEFAULT, "employee options not reported by Yahoo; 0 used"),
    )
    market_cap = price * shares

    book_equity = F["book_equity"].value if "book_equity" in F else 0.0
    book_equity_reported = book_equity
    invested = book_equity + debt - cash
    a["invested_capital"] = Sourced(invested, Source.DERIVED, "book equity + debt − cash, last balance sheet")
    if "invested_capital" in overrides:
        a["invested_capital"] = a["invested_capital"].override(overrides["invested_capital"])
        invested = a["invested_capital"].value

    # --- research and development -------------------------------------------------------------
    # Damodaran capitalises R&D: it pays off over years, like a plant, so this year's R&D is added back to
    # operating income less the amortization of past years', and what is not yet amortized joins invested
    # capital (and book equity). Over his amortizable life for the industry; US companies, whose annual
    # reports go back far enough. The coverage ratio and the cost of debt stay on reported income, as his.
    life = RD_LIFE.get(group)
    research_years = getattr(snap, "research", [])
    rd = (
        _research(research_years, snap.as_of, life, F["rd"].value if "rd" in F else None)
        if life and research_years
        else None
    )
    rd_years = ", ".join(r["year"][:4] for r in research_years[-(life or 0) - 1 :]) if rd else ""
    capitalise = (
        setv(
            "rd_capitalised",
            Sourced(
                1.0 if rd else 0.0,
                Source.DEFAULT,
                f"R&D treated as an investment, amortized over {life} years ({group}, Damodaran's table of "
                "amortizable lives): it is added back to operating income less past R&D's amortization "
                "(0 = left as an expense)"
                if rd
                else "R&D left as an expense: "
                + (
                    "none reported"
                    if not research_years and "rd" not in F
                    else f"the annual reports do not give {life} past years of it"
                    if life
                    else "Damodaran's table gives no amortizable life for this industry"
                ),
            ),
        )
        >= 0.5
        and rd is not None
    )
    rd_adjustment = 0.0
    if capitalise and rd is not None and life:
        rd_adjustment = rd["adjustment"]
        a["rd_adjustment"] = Sourced(
            rd_adjustment,
            Source.DERIVED,
            f"R&D of {_amount(rd['rd'], cur)} less {_amount(rd['amortization'], cur)} of past years' amortized "
            f"over {life} years, from the annual reports ({rd_years})",
        )
        a["research_asset"] = Sourced(
            rd["asset"], Source.DERIVED, f"R&D of the last {life} years not yet amortized, in invested capital"
        )
        book_equity += rd["asset"]
        if "invested_capital" not in overrides:
            invested += rd["asset"]
            a["invested_capital"] = Sourced(
                invested, Source.DERIVED, "book equity + debt − cash + research asset, last balance sheet"
            )
        history = []
        for h in snap.history:  # the same treatment, year by year, so the record compares like with like
            then = _research(research_years, h["year"], life)
            if then is None or h.get("operating_income") is None:
                history.append(h)
            else:
                history.append(
                    {
                        **h,
                        "operating_income": h["operating_income"] + then["adjustment"],
                        "research_asset": then["asset"],
                    }
                )
        snap = replace(snap, history=history)
        if ind.get("operating_margin_rd") is not None:  # Damodaran's industry margin with R&D capitalised too
            ind = {**ind, "operating_margin": ind["operating_margin_rd"]}
    else:
        a["rd_adjustment"] = Sourced(0.0, Source.DEFAULT, "R&D left as an expense")

    pretax = F["pretax_income"].value if "pretax_income" in F else 0.0
    tax_paid = F["tax_provision"].value if "tax_provision" in F else 0.0
    ceiling = max(marginal_tax, 0.0) + 0.10
    if pretax > 0 and 0.0 <= tax_paid / pretax <= ceiling:
        eff_src = Sourced(tax_paid / pretax, Source.DERIVED, f"tax provision / pre-tax income, {snap.as_of}")
    elif pretax > 0:
        # A tax credit on a profit, or a rate above the statutory one, is a one-off (deferred tax
        # recognised, a settlement): the reported years say more than the last twelve months.
        past_rates = [
            r["tax_rate"]
            for r in track_record(snap.history)["rows"]
            if r["tax_rate"] is not None and 0.0 < r["tax_rate"] <= ceiling
        ]
        odd = f"tax provision / pre-tax income is {tax_paid / pretax:.0%} over the last twelve months, a one-off"
        if past_rates:
            eff_src = Sourced(
                sum(past_rates) / len(past_rates),
                Source.DERIVED,
                f"{odd}: average of the {len(past_rates)} reported years with a normal rate",
            )
        else:
            eff_src = Sourced(marginal_tax, Source.REFERENCE, f"{odd}: the country's marginal rate")
    else:
        eff_src = Sourced(0.0, Source.DEFAULT, "no pre-tax profit: no tax until the losses are used")
    effective_tax = setv("effective_tax", eff_src)

    # --- cost of capital ------------------------------------------------------------------------
    market_cap_usd = market_cap * (fx_rate(cur, "USD").value if cur != "USD" else 1.0)
    firm_type: FirmType
    if group in FINANCIALS:
        firm_type = "financial"
    elif market_cap_usd < SMALL_FIRM_MARKET_CAP_USD:
        firm_type = "small"
    else:
        firm_type = "large"
    interest = abs(F["interest_expense"].value) if "interest_expense" in F else 0.0

    def coc_for(op_income: float, interest_paid: float) -> CostOfCapital:
        c = cost_of_capital(
            risk_free=rf,
            equity_risk_premium=erp,
            unlevered_beta=bu,
            market_cap=market_cap,
            debt=debt,
            marginal_tax=marginal_tax,
            ebit=op_income,
            interest_expense=interest_paid,
            country_risk_premium=crp,
            firm_type=firm_type,
            target_de=ind.get("de_ratio") if snap.private else None,
        )
        if "pre_tax_cost_of_debt" in overrides:
            kd = float(overrides["pre_tax_cost_of_debt"])
            after = kd * (1 - marginal_tax)
            c = replace(c, pre_tax_cost_of_debt=kd, after_tax_cost_of_debt=after, rating="set by user",
                        wacc=c.equity_weight * c.cost_of_equity + c.debt_weight * after)  # fmt: skip
        return c

    coc = coc_for(ebit, interest)

    # --- leases ---------------------------------------------------------------------------------
    # The lease liability is part of the debt above. Under US GAAP the operating income still
    # carries the full rent, interest included, so that interest would be counted twice: once in
    # EBIT and once in the debt. Damodaran's fix: add the interest part back to EBIT.
    leases = setv("leases", reported("leases", 0.0, "no lease liability reported"))
    us_gaap = snap.country in US_GAAP_COUNTRIES
    if us_gaap and leases > 0:
        flag_default = Sourced(1.0, Source.DEFAULT,
                               "US GAAP filer (US domicile): rent stays in EBIT whole, so its interest part is added back")  # fmt: skip
    elif us_gaap:
        flag_default = Sourced(0.0, Source.DEFAULT, "no lease liability reported")
    else:
        flag_default = Sourced(0.0, Source.DEFAULT,
                               "IFRS 16 already moves lease interest below EBIT (non-US domicile)")  # fmt: skip
    adjust = setv("lease_adjustment", flag_default) >= 0.5
    if adjust and leases > 0:
        # Coverage with the lease interest on both sides, as a lender would see it; one pass.
        first = leases * coc.pre_tax_cost_of_debt
        coc = coc_for(ebit + first, interest + first)
    lease_interest = leases * coc.pre_tax_cost_of_debt if adjust else 0.0

    # --- checks on the data the bridge rests on ------------------------------------------------
    kd = coc.pre_tax_cost_of_debt
    if "debt" not in overrides:
        if "debt" not in F and interest > 0:
            note(
                "high",
                f"{_reports(snap, None)} {'any' if snap.statements == 'SEC filings' else 'no'} debt, yet the company paid {_amount(interest, cur)} of interest. "
                "The debt is missing from the data, so the value of equity is overstated: enter the "
                "debt from the annual report in Debt.",
            )
        elif (
            leases > 0
            and abs(debt - leases) <= LEASE_ONLY_TOLERANCE * debt
            and ("interest_expense" not in F or interest > 2 * leases * kd)
        ):
            if "interest_expense" in F:  # evidence: the interest says there is more debt than the leases
                note(
                    "high",
                    f"The only debt {_reports(snap, F.get('debt'))} is the lease liability ({_amount(leases, cur)}), and "
                    f"interest paid ({_amount(interest, cur)}) is more than the leases alone would cost. Bonds and "
                    "bank loans are probably missing: check the annual report and enter the total debt, leases "
                    "included, in Debt.",
                )
            else:  # no evidence either way: many cash-rich companies have no financial debt at all
                note(
                    "medium",
                    f"The only debt {_reports(snap, F.get('debt'))} is the lease liability ({_amount(leases, cur)}), and no "
                    "interest is reported to tell whether that is all. The company may have no financial debt, "
                    "or the data may be missing its bonds and loans: check the annual report, and if there is more, "
                    "enter the total debt, leases included, in Debt.",
                )
        elif debt > 0 and interest > INTEREST_TO_DEBT_COST * debt * kd:
            note(
                "medium",
                f"Interest paid ({_amount(interest, cur)}) is {interest / debt:.1%} of the reported "
                f"debt, more than {INTEREST_TO_DEBT_COST:g} times the {kd:.2%} it should cost (a convention). "
                "Either debt is missing from the data or the interest line carries other charges, such as "
                "pension interest: check the annual report.",
            )
    if "minority_interest" not in overrides and market_cap > 0 and minority > MINORITY_TO_MARKET_CAP * market_cap:
        note(
            "medium",
            f"Minority interests are deducted at their book value, {_amount(minority, cur)} "
            f"({minority / market_cap:.0%} of the market value, over {MINORITY_TO_MARKET_CAP:.0%}, a convention). "
            "If the subsidiary they own a share of is listed, their market value can be far higher: "
            "enter that in Minority interest.",
        )
    a["lease_interest"] = Sourced(
        lease_interest,
        Source.DERIVED,
        f"lease liability × {coc.pre_tax_cost_of_debt:.2%} pre-tax cost of debt, added to operating income"
        if adjust
        else "no lease adjustment",
    )
    ebit_adj = ebit + lease_interest + rd_adjustment

    a["pre_tax_cost_of_debt"] = Sourced(
        coc.pre_tax_cost_of_debt,
        Source.USER if "pre_tax_cost_of_debt" in overrides else Source.DERIVED,
        f"risk-free + {coc.default_spread:.2%} spread for a synthetic {coc.rating} rating"
        + (
            f" (interest cover {coc.interest_coverage:.1f}x{', leases included' if lease_interest else ''})"
            if coc.interest_coverage is not None
            else ""
        ),
    )
    wacc0 = setv(
        "wacc_initial",
        Sourced(coc.wacc, Source.DERIVED,
                f"{coc.equity_weight:.0%} equity at {coc.cost_of_equity:.2%} (β {coc.levered_beta:.2f}) + "
                f"{coc.debt_weight:.0%} debt at {coc.after_tax_cost_of_debt:.2%} after tax"
                + (f", the {group} average debt mix (no market value to weigh)" if snap.private else "")),
    )  # fmt: skip
    wacc_t = setv(
        "wacc_terminal",
        Sourced(
            min(wacc0, rf + erp + crp),
            Source.DERIVED,
            "mature company: risk-free + mature ERP + country premium (β of 1), "
            "or today's cost of capital if already lower",
        ),
    )

    # --- growth ---------------------------------------------------------------------------------
    hist = _cagr(snap.history)
    e0, e1 = snap.estimates.get("0y"), snap.estimates.get("+1y")
    path = consensus_path(snap)
    plan = snap.plan
    if plan:
        plan_first, last_p = plan[0], plan[-1]
        plan_g25 = (last_p["revenue"] / plan_first["revenue"]) ** (1 / (len(plan) - 1)) - 1 if len(plan) > 1 else None
    if plan:
        g1_default = Sourced(
            plan_first["revenue"] / revenue - 1,
            Source.USER,
            f"management business plan: revenue {plan_first['revenue']:,.0f} in {str(plan_first['year'])[:4]}, "
            f"against {revenue:,.0f} last year",
        )
    elif path:
        n0, n1 = (n or "?" for n in path["analysts"])
        when = (
            "the current fiscal year's estimate"
            if path["months_left"] == 12
            else f"read between the current and next fiscal years' estimates for the twelve months after {path['as_of']}"
        )
        g1_default = Sourced(
            path["growth_next_year"],
            Source.MARKET,
            f"analysts' revenue estimates ({n0} analysts), {when}, against the last twelve months",
        )
    elif e0:
        g1_default = Sourced(
            e0["growth"],
            Source.MARKET,
            f"analyst consensus, current fiscal year ({e0.get('analysts') or '?'} analysts)",
        )
    elif hist:
        g1_default = Sourced(_clamp(hist[0], -0.10, 0.40), Source.DERIVED, hist[1])
    else:
        g1_default = Sourced(0.03, Source.DEFAULT, "no history or estimate: 3 %")
    g1 = setv("growth_next_year", g1_default)
    if plan and plan_g25 is not None:
        g25 = min(plan_g25, MAX_GROWTH_2_5)
        capped = ", capped at 25 % for four years" if g25 < plan_g25 else ""
        g25_default = Sourced(
            g25,
            Source.USER,
            f"management business plan: yearly growth from {str(plan_first['year'])[:4]} to "
            f"{str(last_p['year'])[:4]}, held for years 2-5{capped}",
        )
    elif plan:
        g25_default = Sourced(g1, Source.USER, "management business plan has one year: same as next year")
    elif path:
        g25 = min(path["growth_years_2_5"], MAX_GROWTH_2_5)
        capped = ", capped at 25 % for four years" if g25 < path["growth_years_2_5"] else ""
        g25_default = Sourced(
            g25,
            Source.MARKET,
            f"growth between the analysts' revenue estimates for the next two fiscal years ({n1} analysts), "
            f"held for years 2-5{capped}",
        )
    elif e1:
        g25 = min(e1["growth"], MAX_GROWTH_2_5)
        capped = ", capped at 25 % for four years" if g25 < e1["growth"] else ""
        g25_default = Sourced(
            g25,
            Source.MARKET,
            f"analyst consensus for next fiscal year ({e1.get('analysts') or '?'} analysts), held for years 2-5{capped}",
        )
    elif hist:
        g25_default = Sourced(
            _clamp(hist[0], -0.05, MAX_GROWTH_2_5),
            Source.DERIVED,
            hist[1] + ", bounded to [−5 %, 25 %]",
        )
    else:
        g25_default = Sourced(g1, Source.DERIVED, "same as next year")
    # Beyond next year, the company's own figure converges halfway to its industry's: analysts know the
    # company best for the year ahead, the industry is the better guide after that (Damodaran's practice
    # of tying a story to its sector). A business plan is the user's story and is kept as it is.
    industry_g = industry_growth(ref, snap.country, group)
    # The analysts' forecast drives the value most when it is far from anything an industry grows at:
    # faster than its own industry and than nine industries in ten. Said plainly, so a first-time
    # reader sees whose number it is (Nvidia: +80 % next year).
    band = growth_band(ref, region(snap.country)) or growth_band(ref, "Global")
    if (
        g1_default.source == Source.MARKET
        and "growth_next_year" not in overrides
        and industry_g is not None
        and band is not None
        and g1 > max(industry_g[0], band[1])
    ):
        count = re.search(r"\((\d+) analysts\)", g1_default.note)
        who = f"{count.group(1)} analysts" if count else "the analysts"
        note(
            "low",
            f"Revenue growth of {g1:+.0%} next year is the forecast of {who}, read from Yahoo Finance, not "
            f"EquiVal's. Its industry is expected to grow {industry_g[0]:.1%} a year ({industry_g[1]}), and "
            f"nine industries in ten less than {band[1]:.1%}. Much of the value rests on that forecast: "
            "check what the analysts see.",
        )
    if industry_g is not None and not plan and g25_default.source != Source.USER:
        own = g25_default.value
        whose = (
            f"the analysts' {own:.1%} for the next fiscal year"
            if g25_default.source == Source.MARKET
            else f"the company's own {own:.1%} ({g25_default.note.split(',')[0]})"
        )
        g25_default = Sourced(
            (own + industry_g[0]) / 2,
            Source.DERIVED,
            f"halfway between {whose} and the {industry_g[0]:.1%} a year expected for its industry over five "
            f"years ({industry_g[1]})",
        )
    g25 = setv("growth_years_2_5", g25_default)
    # The forecast is checked against what the company last did: consensus can run ahead of it.
    last = last_reported_growth(snap.history)
    if last is not None:
        lg, year = last
        ahead = [(label, g) for label, g in (("next year", g1), ("years 2 to 5", g25)) if g - lg > GROWTH_GAP]
        # A fall, not a slowdown: hypergrowth easing from +115 % to +98 % is no change of scope.
        if g1 < 0 and lg - g1 > SCOPE_GAP and a["growth_next_year"].source != Source.USER:
            note(
                "high",
                f"Analysts expect revenue to change by {g1:+.1%} next year, after {lg:+.1%} in the last reported "
                f"year ({year}). A fall that sharp usually means a change of scope, a disposal or a spin-off, "
                "that the accounts do not show yet: the debt, the invested capital and the share count still "
                "include the business that leaves. Treat this value with care.",
            )
        if ahead:
            said = " and ".join(f"{g:.1%} for {label}" for label, g in ahead)
            note(
                "medium",
                f"The forecast grows revenue {said}, against {lg:.1%} in the last reported year ({year}). "
                f"More than {GROWTH_GAP * 100:.0f} points ahead of the record (a convention): check what the "
                + ("business plan sees" if plan else "analysts see")
                + " that the accounts do not, or lower the growth.",
            )
    g_t = setv(
        "terminal_growth",
        Sourced(
            rf,
            Source.DERIVED,
            "= risk-free rate, Damodaran's cap: no company outgrows the economy forever",
        ),
    )

    # --- profitability and reinvestment ---------------------------------------------------------
    current_margin = ebit_adj / revenue
    cycle = industry_cycle(ref, group)
    # The company's own margins over the last cycle, on today's basis: the annual reports give reported
    # margins, so today's lease and R&D adjustment (in margin points) is added to their average.
    own_years = getattr(snap, "cycle", None) or [
        {"year": r["year"], "margin": r["operating_income"] / r["revenue"]}
        for r in snap.history
        if r.get("operating_income") is not None and r.get("revenue")
    ]
    own_cycle: tuple[float, str] | None = None
    if cycle is not None and len(own_years) >= CYCLE_MIN_YEARS:
        average = sum(y["margin"] for y in own_years) / len(own_years) + (current_margin - ebit / revenue)
        if average > 0:
            span = f"{own_years[0]['year'][:4]}-{own_years[-1]['year'][:4]} ({len(own_years)} annual reports)"
            own_cycle = (average, span)
    plan_margin = next(
        ((p["operating_income"] / p["revenue"], p["year"]) for p in reversed(plan) if "operating_income" in p), None
    )
    if plan_margin is not None:
        tm = Sourced(
            plan_margin[0],
            Source.USER,
            f"management business plan: operating margin in {str(plan_margin[1])[:4]} (today {current_margin:.1%}, "
            f"{group} average {ind['operating_margin']:.1%})",
        )
    elif cycle is not None and own_cycle is not None:
        # Damodaran normalizes a cyclical company on its own average margin over a cycle ("relative
        # average"), not on its industry's point in the cycle: a small chip maker at the bottom of its own
        # cycle while Nvidia lifts the industry to a peak would otherwise be pushed lower still.
        tm = Sourced(
            own_cycle[0],
            Source.DERIVED,
            f"cyclical industry: the company's own average operating margin over {own_cycle[1]}, Damodaran's "
            f"margin normalized over a cycle (today {current_margin:.1%}; {group}'s median {cycle['median']:.1%})",
        )
    elif cycle is not None:
        tm = Sourced(
            cycle["median"],
            Source.REFERENCE,
            f"cyclical industry, without {CYCLE_MIN_YEARS} profitable-on-average years of its own on record: "
            f"{group}'s median margin over {cycle['span']}, Damodaran's yearly data, as he uses sector averages "
            "for short histories",
        )
    elif current_margin > 0 and (
        scaling := _scaling(
            snap, current_margin, ind["operating_margin"], g1, industry_g, lease_interest and coc.pre_tax_cost_of_debt
        )
    ):
        tm = Sourced(
            ind["operating_margin"],
            Source.REFERENCE,
            f"still scaling: margin {current_margin:.1%} below the {group} average, {scaling}; it converges to "
            f"the industry average as fixed costs spread over more revenue, as Damodaran does for firms "
            f"still building scale, {dated}",
        )
    elif current_margin > 0:
        tm = Sourced(
            current_margin,
            Source.DERIVED,
            f"current operating margin held{', after the lease adjustment' if lease_interest else ''} "
            f"({group} average: {ind['operating_margin']:.1%})",
        )
    else:
        tm = Sourced(
            ind["operating_margin"],
            Source.REFERENCE,
            f"loss-making today: converges to the {group} average, {dated}",
        )
    target_margin = setv("target_margin", tm)
    if group == "Auto & Truck" and revenue > 0 and debt > CAPTIVE_DEBT_TO_REVENUE * revenue:
        note(
            "high",
            f"Debt is {debt / revenue:.0%} of revenue. A car maker this indebted is probably carrying its "
            "lending arm (the bank that finances its customers), which Yahoo does not separate: that debt "
            "funds loans, not factories, and it inflates leverage, beta and the debt deducted from value. "
            "Enter the industrial net debt from the annual report in Debt.",
        )
    plan_years = len(plan) if plan_margin is not None else 0
    a["margin_convergence_year"] = Sourced(
        float(overrides.get("margin_convergence_year", min(max(plan_years, 1), 10) if plan_years else 5)),
        Source.USER if "margin_convergence_year" in overrides or plan_years else Source.DEFAULT,
        "year the target margin is reached" + (", the business plan's last year" if plan_years else ""),
    )

    # The company's own ratio when its record is steady: a retailer paid before it pays its
    # suppliers (Costco: 13) is not an outlier to replace by its industry's (2.7).
    # Growth is organic: the analysts' forecasts leave out acquisitions to come, and reinvesting for organic
    # growth does not buy again the premiums paid for past ones, so goodwill is left out of the capital the
    # ratio divides by (FIS: 0.36 with it, 1.14 without). Damodaran's spreadsheet keeps it, as a company
    # that grows by buying others pays those premiums again: the switch restores his convention.
    goodwill = F["goodwill"].value if "goodwill" in F and "invested_capital" not in overrides else 0.0
    exclude = (
        setv(
            "goodwill_excluded",
            Sourced(
                1.0 if goodwill > 0 else 0.0,
                Source.DEFAULT,
                "goodwill left out of the capital growth needs, as the forecast growth is organic "
                "(0 = kept in, as in Damodaran's spreadsheet)"
                if goodwill > 0
                else "no goodwill reported",
            ),
        )
        >= 0.5
    )
    goodwill = max(goodwill, 0.0) if exclude else 0.0
    operating_capital = invested - goodwill
    rows = track_record(snap.history, lease_interest and coc.pre_tax_cost_of_debt)["rows"]

    def ratio(r: dict[str, Any]) -> float | None:
        if exclude:
            return r["sales_to_capital"]  # type: ignore[no-any-return]
        capital = r["invested_capital"]
        return r["revenue"] / capital if r["revenue"] and capital and capital > 0 else None

    past = [x for x in map(ratio, rows) if x is not None]
    thin = invested > 0 and book_equity < THIN_EQUITY * invested and "invested_capital" not in overrides
    without_goodwill = (
        f" excluding goodwill ({goodwill / 1e9:,.1f} bn, the premiums paid for acquisitions)" if goodwill > 0 else ""
    )
    if thin:
        s2c = Sourced(
            ind["sales_to_capital"],
            Source.REFERENCE,
            f"{group} average, {dated}: book equity is {book_equity / invested:.0%} of invested capital "
            f"(under {THIN_EQUITY:.0%}, a convention), so the company's capital base is not a reliable guide",
        )
    elif len(past) >= 3 and max(past) / min(past) <= STEADY_RATIO_SPREAD:
        years = [h["year"][:4] for h in snap.history if h.get("revenue")]
        s2c = Sourced(
            sum(past) / len(past),
            Source.DERIVED,
            f"average revenue / invested capital{without_goodwill}, {years[0]}-{years[-1]}, steady between "
            f"{min(past):.2f} and {max(past):.2f} ({group} average: {ind['sales_to_capital']:.2f})",
        )
    elif operating_capital > 0 and 0.2 <= revenue / operating_capital <= 10:
        s2c = Sourced(
            revenue / operating_capital,
            Source.DERIVED,
            f"revenue / invested capital{without_goodwill} today ({group} average: {ind['sales_to_capital']:.2f})",
        )
    else:
        s2c = Sourced(
            ind["sales_to_capital"],
            Source.REFERENCE,
            f"{group} average, {dated} (company ratio unusable)",
        )
    s2c_1 = setv("sales_to_capital_1_5", s2c)
    setv("sales_to_capital_6_10", Sourced(s2c_1, Source.DERIVED, "same as years 1-5"))
    setv("terminal_roic", _terminal_roic(snap, group, wacc_t, lease_interest and coc.pre_tax_cost_of_debt, ref))
    if "nol" in F:
        nol_default = F["nol"]
    elif "nol_tax_asset" in F and marginal_tax > 0:
        nol_default = Sourced(
            F["nol_tax_asset"].value / marginal_tax,
            Source.DERIVED,
            f"deferred tax asset on losses carried forward / {marginal_tax:.0%} marginal rate ({F['nol_tax_asset'].note})",
        )
    else:
        nol_default = Sourced(
            0.0,
            Source.DEFAULT,
            "no tax losses carried forward entered"
            if snap.private
            else "no loss carry-forward found in the filings; enter it from the 10-K if any",
        )
    setv("nol", nol_default)

    # Damodaran's failure adjustment, for a distressed company: the chance it fails within ten years
    # from its bond rating (his table), the proceeds then a share of its book capital, as he ties them for a
    # distressed firm. The rating is read off the interest coverage on reported income, as in his worksheet;
    # an operating loss covers nothing, so it falls in his worst class. A loss-maker without debt has no
    # rating to read: its chance of failure is left for the user to set.
    fail_default = Sourced(0.0, Source.DEFAULT, "going concern")
    book_default = Sourced(0.0, Source.DEFAULT, "proceeds tied to the going-concern value")
    # Distressed, in plain signs, no threshold: losing money, owing more than its cash, and no operating cash
    # flow (EBITDA) to pay its lenders with. A loss from amortizing acquisitions (Take-Two) is not distress.
    ebitda = F["ebitda"].value if "ebitda" in F else ebit + (abs(F["da"].value) if "da" in F else 0.0)
    distressed = ebit <= 0 and interest > 0 and debt > cash and ebitda <= 0
    if distressed and not snap.private:
        coverage = ebit / interest
        cls = rating_class(synthetic_rating(coverage, firm_type)[0])
        fail_default = Sourced(
            TEN_YEAR_DEFAULT[cls],
            Source.REFERENCE,
            f"distressed (operating loss, debt above cash, no operating cash flow): ten-year default probability of "
            f"a {cls} rating (interest cover {coverage:.1f}x), Damodaran's failure-rate table",
        )
        book = max(book_equity_reported + debt, 0.0)
        book_default = Sourced(
            book,
            Source.DERIVED,
            "book equity + debt: a distressed firm's proceeds tied to its book value, as Damodaran does",
        )
    elif ebit <= 0:
        fail_default = Sourced(
            0.0,
            Source.DEFAULT,
            "going concern: losing money, but "
            + (
                "without debt to read a rating from"
                if interest <= 0
                else "with cash above its debt or an operating cash flow"
            )
            + "; set a probability if the cash may run out",
        )
    setv("probability_of_failure", fail_default)
    setv("distress_book_value", book_default)
    setv(
        "distress_proceeds",
        Sourced(
            0.5,
            Source.DEFAULT,
            "share of book capital recovered in a distress sale"
            if book_default.value > 0
            else "share of value recovered in a distress sale",
        ),
    )
    a["mid_year"] = Sourced(
        float(overrides.get("mid_year", 0)),
        Source.USER if "mid_year" in overrides else Source.DEFAULT,
        "1 = cash flows mid-year",
    )

    if ebit_adj <= 0:
        note(
            "medium",
            "Operating loss today: set a loss carry-forward (NOL) and a probability of failure if the company could run out of cash.",
        )
    if g_t > rf:
        note("high", "Terminal growth above the risk-free rate.")
    if target_margin > 0.5:
        note("low", f"Target margin {target_margin:.0%} is unusually high.")

    drivers = Drivers(
        revenue=revenue,
        operating_income=ebit_adj,
        invested_capital=invested,
        growth_next_year=a["growth_next_year"].value,
        growth_years_2_5=a["growth_years_2_5"].value,
        target_margin=target_margin,
        sales_to_capital_1_5=a["sales_to_capital_1_5"].value,
        sales_to_capital_6_10=a["sales_to_capital_6_10"].value,
        effective_tax=effective_tax,
        marginal_tax=marginal_tax,
        wacc_initial=wacc0,
        wacc_terminal=wacc_t,
        terminal_growth=g_t,
        terminal_roic=a["terminal_roic"].value,
        margin_convergence_year=int(a["margin_convergence_year"].value),
        nol=a["nol"].value,
        probability_of_failure=a["probability_of_failure"].value,
        distress_proceeds=a["distress_proceeds"].value,
        distress_book_value=a["distress_book_value"].value,
        mid_year=bool(a["mid_year"].value),
    )
    bridge = Bridge(
        debt=debt, cash=cash, shares=shares, minority_interest=minority,
        non_operating_assets=non_op, options_value=options, price=price or None,
    )  # fmt: skip
    return Case(
        snapshot=snap,
        industry=group,
        industry_match=how,
        assumptions=a,
        cost_of_capital=coc,
        drivers=drivers,
        bridge=bridge,
        fx_to_price_currency=fx,
        notes=notes,
    )


# --------------------------------------------------------------------------- LBO


# A convention: outside these bounds the balance sheet lines are more likely wrong than the business.
NWC_BOUNDS = (-0.30, 0.60)


def _working_capital(fields: dict[str, Sourced], revenue: float) -> Sourced:
    """Cash tied up by each extra unit of revenue: the company's own operating working capital when
    the balance sheet gives it (receivables + inventory - payables), a convention otherwise."""
    parts = [k for k in ("receivables", "inventory", "payables") if k in fields]
    if not parts or revenue <= 0:
        return Sourced(0.10, Source.DEFAULT, "working capital tied up: 10 % of each extra unit of revenue")

    def get(k: str) -> float:
        return fields[k].value if k in fields else 0.0

    ratio = (get("receivables") + get("inventory") - get("payables")) / revenue
    lo, hi = NWC_BOUNDS
    missing = [k for k in ("receivables", "inventory", "payables") if k not in fields]
    note = "operating working capital (receivables + inventory − payables) / revenue, last balance sheet" + (
        f"; {', '.join(missing)} not reported, taken as 0" if missing else ""
    )
    if not lo <= ratio <= hi:
        bound = min(max(ratio, lo), hi)
        return Sourced(bound, Source.DEFAULT, f"{note}: {ratio:.0%}, bounded to {bound:.0%} (a convention)")
    source = Source.USER if any(fields[k].source == Source.USER for k in parts) else Source.DERIVED
    return Sourced(ratio, source, note)


def lbo_case(case: Case, overrides: dict[str, float] | None = None) -> tuple[LBOInputs, dict[str, Sourced]]:
    """An LBO on the DCF's operating case, with a typical sponsor structure as the default."""
    overrides = overrides or {}
    F = case.snapshot.fields
    d = case.drivers
    r = engine(to_arrays(d))
    revenue, ebit = d.revenue, d.operating_income
    a: dict[str, Sourced] = {}

    def setv(key: str, default: Sourced) -> float:
        a[key] = default.override(float(overrides[key])) if key in overrides else default
        return a[key].value

    da_reported = abs(F["da"].value) if "da" in F else None
    da_pct = setv(
        "da_pct_revenue",
        Sourced(da_reported / revenue, Source.DERIVED, "D&A / revenue, last fiscal year")
        if da_reported else Sourced(0.04, Source.DEFAULT, "D&A not reported: 4 % of revenue"),
    )  # fmt: skip
    capex_reported = abs(F["capex"].value) if "capex" in F else None
    setv(
        "capex_pct_revenue",
        Sourced(capex_reported / revenue, Source.DERIVED, "capital expenditure / revenue, last fiscal year")
        if capex_reported else Sourced(da_pct, Source.DEFAULT, "capex not reported: equal to D&A"),
    )  # fmt: skip
    setv("nwc_pct_change_revenue", _working_capital(case.snapshot.fields, revenue))
    ltm_ebitda = ebit + revenue * da_pct
    b = case.bridge
    priced = bool(b.price)
    ev_entry = (
        (b.price or 0.0) * b.shares + b.debt - b.cash if priced else case.valuation().operating_value_after_failure
    )
    if case.snapshot.private and priced:  # back to the seller's figure: the sheet nets minorities off it
        ev_entry += b.minority_interest - b.non_operating_assets
    entry_default = ev_entry / ltm_ebitda if ltm_ebitda > 0 else 10.0
    if ltm_ebitda <= 0:
        entry_src = Sourced(10.0, Source.DEFAULT, "negative EBITDA: 10x placeholder")
    elif case.snapshot.private and priced:
        entry_src = Sourced(entry_default, Source.USER, "the seller's asking enterprise value / EBITDA")
    elif priced:
        entry_src = Sourced(entry_default, Source.MARKET, "today's EV / EBITDA (a buyout would pay a premium on top)")
    else:
        entry_src = Sourced(entry_default, Source.DERIVED, "no price: the DCF value of the business / EBITDA")
    entry = setv("entry_multiple", entry_src)
    setv(
        "exit_multiple",
        Sourced(entry, Source.DERIVED, "= entry multiple: no multiple expansion assumed"),
    )
    rf = case.assumptions["risk_free"].value
    setv(
        "senior_multiple",
        Sourced(4.0, Source.DEFAULT, "senior debt at 4.0x EBITDA, a common sponsor structure"),
    )
    setv("senior_rate", Sourced(rf + 0.035, Source.DEFAULT, "risk-free + 3.5 % margin"))
    setv(
        "senior_amortisation",
        Sourced(0.05, Source.DEFAULT, "5 % of the original senior debt a year"),
    )
    setv("sub_multiple", Sourced(1.5, Source.DEFAULT, "subordinated debt at 1.5x EBITDA"))
    setv("sub_rate", Sourced(rf + 0.07, Source.DEFAULT, "risk-free + 7 % margin"))
    setv("fees_pct", Sourced(0.02, Source.DEFAULT, "transaction fees, 2 % of enterprise value"))
    setv("cash_sweep", Sourced(1.0, Source.DEFAULT, "all excess cash repays senior debt"))
    years = int(setv("years", Sourced(5.0, Source.DEFAULT, "holding period")))
    tax = case.assumptions["marginal_tax"].value

    opening_leverage = a["senior_multiple"].value + a["sub_multiple"].value  # no cash kept at close
    setv(
        "max_leverage",
        Sourced(
            round(opening_leverage * 1.3, 2),
            Source.DEFAULT,
            "convention: opening net debt / EBITDA plus 30 % headroom, how maintenance covenants are set",
        ),
    )
    setv(
        "min_dscr",
        Sourced(1.0, Source.DEFAULT, "1.0x: cash available just covers interest and scheduled repayment"),
    )
    setv(
        "revolver_multiple",
        Sourced(1.0, Source.DEFAULT, "convention: a revolving credit facility of 1.0x EBITDA, undrawn at close"),
    )
    setv("revolver_rate", Sourced(rf + 0.03, Source.DEFAULT, "convention: risk-free + 3 % margin"))
    periods = int(
        setv(
            "periods_per_year",
            Sourced(4.0, Source.DEFAULT, "quarterly: interest, repayments and covenant tests each quarter"),
        )
    )

    inputs = LBOInputs(
        ltm_revenue=revenue,
        revenue=[float(x) for x in r["revenue"][:, 0]],
        ebit=[float(x) for x in r["ebit"][:, 0]],
        ltm_ebitda=ltm_ebitda,
        da_pct_revenue=da_pct,
        capex_pct_revenue=a["capex_pct_revenue"].value,
        nwc_pct_change_revenue=a["nwc_pct_change_revenue"].value,
        tax_rate=tax,
        entry_multiple=entry,
        exit_multiple=a["exit_multiple"].value,
        senior_multiple=a["senior_multiple"].value,
        senior_rate=a["senior_rate"].value,
        senior_amortisation=a["senior_amortisation"].value,
        sub_multiple=a["sub_multiple"].value,
        sub_rate=a["sub_rate"].value,
        fees_pct=a["fees_pct"].value,
        cash_sweep=a["cash_sweep"].value,
        years=max(1, min(years, 10)),
        max_leverage=a["max_leverage"].value,
        min_dscr=a["min_dscr"].value,
        revolver_multiple=a["revolver_multiple"].value,
        revolver_rate=a["revolver_rate"].value,
        periods_per_year=4 if periods >= 4 else 1,
    )
    return inputs, a


def lbo_stories(
    case: Case, lbo_overrides: dict[str, float] | None = None, story_overrides: dict[str, float] | None = None
) -> dict[str, Any]:
    """The same buyout on the bear, base and bull operating stories.

    The purchase price and the debt are sized on last year's EBITDA, so they do not move: only the
    projected revenue and operating income change, each story taking its drivers' edges."""
    inputs, _ = lbo_case(case, lbo_overrides)
    edges = scenarios(case, story_overrides)["drivers"]
    d = case.drivers
    out: dict[str, Any] = {}
    for name in ("bear", "base", "bull"):
        if name == "base":
            story_inputs = inputs
        else:
            story = {k: edges[k][name]["value"] for k in SCENARIO_DRIVERS}
            story["sales_to_capital_6_10"] = (
                d.sales_to_capital_6_10 * story["sales_to_capital_1_5"] / d.sales_to_capital_1_5
            )
            r = engine(to_arrays(replace(d, **story)))
            story_inputs = replace(
                inputs, revenue=[float(x) for x in r["revenue"][:, 0]], ebit=[float(x) for x in r["ebit"][:, 0]]
            )
        res = lbo_run(story_inputs)
        out[name] = {
            "irr": res.irr,
            "moic": res.moic,
            "exit_ebitda": res.exit["ebitda"],
            "exit_equity": res.exit["equity"],
            "peak_revolver": max(res.years["revolver_end"], default=0.0),
            "breaches": len(res.covenants["breaches"]),
            "first_breach": res.covenants["breaches"][0]["period"] if res.covenants["breaches"] else None,
            "drivers": {k: edges[k][name]["value"] if name != "base" else edges[k]["base"] for k in SCENARIO_DRIVERS},
        }
    return out


# --- scenarios ------------------------------------------------------------------------------------
# Three stories told with the same model: only the operating drivers move, each to an edge that
# the data supplies (the analysts' lowest and highest estimates, the company's worst and best
# years). The cost of capital stays put; the sensitivity grid covers it.
SCENARIO_DRIVERS = ("growth_next_year", "growth_years_2_5", "target_margin", "sales_to_capital_1_5")
SCENARIOS = ("bear", "bull")


def _edges(values: list[float], years: list[str], what: str) -> tuple[tuple[float, str], tuple[float, str]] | None:
    if len(values) < 2:
        return None
    span = f"{years[0][:4]}-{years[-1][:4]}"
    lo, hi = min(values), max(values)
    return (lo, f"lowest {what}, {span}"), (hi, f"highest {what}, {span}")


def scenarios(case: Case, overrides: dict[str, float] | None = None) -> dict[str, Any]:
    """Bear and bull edges for each operating driver, sourced, and the value each story gives.

    The user's edits arrive as overrides named `bear.<driver>` or `bull.<driver>`."""
    overrides = overrides or {}
    d, snap, a = case.drivers, case.snapshot, case.assumptions
    lease_rate = a["pre_tax_cost_of_debt"].value if a["lease_interest"].value else 0.0
    rows = track_record(snap.history, lease_rate)["rows"]

    def past(key: str, what: str) -> tuple[tuple[float, str], tuple[float, str]] | None:
        got = [(r[key], r["year"]) for r in rows if r[key] is not None]
        return _edges([v for v, _ in got], [y for _, y in got], what)

    path = consensus_path(snap)

    def analysts(
        period: str, label: str, cap: float | None = None
    ) -> tuple[tuple[float, str], tuple[float, str]] | None:
        e = snap.estimates.get(period) or {}
        key = "growth_next_year" if period == "0y" else "growth_years_2_5"
        if path and path.get(f"{key}_low") is not None and path.get(f"{key}_high") is not None:
            # From the estimates' revenue levels, on the same base as the forecast.
            e = {**e, "growth_low": path[f"{key}_low"], "growth_high": path[f"{key}_high"]}
            label = f"{label}, from revenue estimates"
        if "growth_low" not in e or "growth_high" not in e:
            return None
        n = f"{e.get('analysts') or '?'} analysts"
        high, note = e["growth_high"], f"highest analyst estimate, {label} ({n})"
        if cap is not None and high > cap:
            high, note = cap, note + f", capped at {cap:.0%}"
        return (e["growth_low"], f"lowest analyst estimate, {label} ({n})"), (high, note)

    found: dict[str, tuple[tuple[float, str], tuple[float, str], Source] | None] = {}
    for key, market, history_key, what in (
        ("growth_next_year", analysts("0y", "current fiscal year"), "growth", "annual revenue growth"),
        ("growth_years_2_5", analysts("+1y", "next fiscal year", MAX_GROWTH_2_5), "growth", "annual revenue growth"),
        ("target_margin", None, "margin", "operating margin"),
        ("sales_to_capital_1_5", None, "sales_to_capital", "revenue / invested capital"),
    ):
        if market is not None:
            found[key] = (*market, Source.MARKET)
        else:
            hist = past(history_key, what)
            found[key] = (*hist, Source.DERIVED) if hist is not None else None

    cycle = industry_cycle(reference(), case.industry)
    if cycle is not None:  # a cyclical margin swings with its industry: the industry's quartiles
        base_m, span = float(d.target_margin), cycle["span"]
        found["target_margin"] = (
            (base_m * cycle["q1"] / cycle["median"], f"{case.industry}'s lower-quartile margin over {span}, scaled"),
            (base_m * cycle["q3"] / cycle["median"], f"{case.industry}'s upper-quartile margin over {span}, scaled"),
            Source.DERIVED,
        )

    fallback = {  # conventions, used only when the data has nothing to say
        "growth_next_year": (-0.03, 0.03, "base ± 3 points"),
        "growth_years_2_5": (-0.03, 0.03, "base ± 3 points"),
        "target_margin": (-0.03, 0.03, "base ± 3 points"),
        "sales_to_capital_1_5": (-0.25, 0.25, "base ± 25 %"),
    }
    out_drivers: dict[str, dict[str, Any]] = {}
    for key in SCENARIO_DRIVERS:
        base = float(getattr(d, key))
        f = found[key]
        if f is not None:
            (lo, lo_note), (hi, hi_note), src = f
            bear, bull = Sourced(min(lo, base), src, lo_note), Sourced(max(hi, base), src, hi_note)
        else:
            dl, dh, why = fallback[key]
            scale = base if key == "sales_to_capital_1_5" else 1.0
            bear = Sourced(base + dl * scale, Source.DEFAULT, f"no data: {why}")
            bull = Sourced(base + dh * scale, Source.DEFAULT, f"no data: {why}")
        # The bear story never grows faster than the company last did: analysts' lowest estimate can
        # still sit well above the accounts.
        last = last_reported_growth(snap.history) if key.startswith("growth") else None
        if last is not None and last[0] < bear.value:
            bear = Sourced(last[0], Source.DERIVED, f"revenue growth in the last reported year, {last[1]}")
        edges = {"bear": bear, "bull": bull}
        for name in SCENARIOS:
            if f"{name}.{key}" in overrides:
                edges[name] = edges[name].override(float(overrides[f"{name}.{key}"]))
        out_drivers[key] = {"bear": edges["bear"].to_dict(), "base": base, "bull": edges["bull"].to_dict()}

    rf = a["risk_free"].value
    values: dict[str, dict[str, Any]] = {"base": {"value_per_share": case.valuation().value_per_share}}
    for name in SCENARIOS:
        story = {k: out_drivers[k][name]["value"] for k in SCENARIO_DRIVERS}
        story["sales_to_capital_6_10"] = (
            d.sales_to_capital_6_10 * story["sales_to_capital_1_5"] / d.sales_to_capital_1_5
        )
        try:
            v = value(replace(d, **story), case.bridge, risk_free=rf)
            values[name] = {"value_per_share": v.value_per_share}
        except ModelError as exc:
            values[name] = {"value_per_share": None, "message": str(exc)}
    return {"drivers": out_drivers, "values": values, "price": case.bridge.price}
