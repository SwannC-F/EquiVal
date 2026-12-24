"""Company accounts from the filings themselves: the XBRL facts US companies file with the SEC.

Yahoo stays the source of the market (price, shares, beta) and of the analysts' estimates. For a
company that files with the SEC, the accounts are read from its 10-K and 10-Q instead, through
edgartools (https://github.com/dgunning/edgartools), and every figure names the filing it comes from.

The XBRL format is standard, but the tags are not used the same way by everyone. edgartools fetches
the facts, respects the SEC's rate limit and computes the trailing twelve months; the rules below are
EquiVal's, each one learnt on a real company:

- revenue: the largest of the revenue tags, among those that are still filed. Costco files its
  membership fees outside contract revenue, and stopped using `Revenues` in 2026.
- D&A: the combined tag, else depreciation plus amortisation of intangibles (Broadcom files them apart).
- debt: several ways of adding it up, keeping the most complete one (Accenture files its debt with
  its finance leases), then the lease liabilities, as Yahoo's total debt includes them.
- cash: cash plus short-term investments, as Yahoo counts them.

The SEC asks every client to say who it is. EquiVal reads it from EDGAR_IDENTITY (a name and an email)
and does not call the SEC without it: edgartools would otherwise stop and ask for one on the keyboard.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from equival.core.provenance import Source, Sourced

if TYPE_CHECKING:
    from equival.data.yahoo import Snapshot

IDENTITY_VAR = "EDGAR_IDENTITY"
# The band used to compare the two sources on the 45 US companies of the calibration: within it,
# a gap is usually a matter of period or definition; beyond it, one of the two is worth checking.
# Yahoo rounds a fiscal quarter to its month end, so dates a few days apart are the same quarter; half a quarter
# apart, they are not, and the older accounts are out of date.
SAME_QUARTER_DAYS = 45
# The oldest a punctual filer's accounts can be: a quarter, plus the 90 days a small company has to file its 10-K.
LATE_DAYS = 92 + 90
CROSS_CHECK_GAP = 0.10

REVENUE = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
    "RegulatedAndUnregulatedOperatingRevenue",
)
# R&D expense, before Damodaran capitalises it (equival.build): the plain tag, or the one that leaves out
# research bought with an acquisition, which is an acquisition, not this year's R&D.
RD = (
    "ResearchAndDevelopmentExpense",
    "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
    "ResearchAndDevelopmentExpenseSoftwareExcludingAcquiredInProcessCost",
)
CYCLE_YEARS = 10  # a full business cycle, the span of Damodaran's yearly industry margins
RESEARCH_YEARS = 11  # Damodaran's longest amortizable life is ten years, plus the year it is measured at

FLOWS: dict[str, tuple[str, ...]] = {
    "operating_income": ("OperatingIncomeLoss",),
    "pretax_income": (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ),
    "tax_provision": ("IncomeTaxExpenseBenefit",),
    "interest_expense": (
        "InterestExpense",
        "InterestExpenseNonoperating",
        "InterestAndDebtExpense",
        "InterestExpenseDebt",
    ),
    "net_income": ("NetIncomeLossAvailableToCommonStockholdersBasic", "NetIncomeLoss"),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
    "rd": RD,
}
PRETAX_PARTS = (
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesForeign",
)
DA_COMBINED = (
    "DepreciationDepletionAndAmortization",
    "DepreciationAndAmortization",
    "DepreciationAmortizationAndAccretionNet",
)
CASH = (
    "CashAndCashEquivalentsAtCarryingValue",
    "Cash",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
)
SHORT_TERM_INVESTMENTS = (
    "ShortTermInvestments",
    "MarketableSecuritiesCurrent",
    "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
    "DebtSecuritiesCurrent",
)
BALANCE: dict[str, tuple[str, ...]] = {
    "book_equity": ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
    "minority_interest": ("MinorityInterest",),
    "receivables": ("AccountsReceivableNetCurrent", "ReceivablesNetCurrent"),
    "inventory": ("InventoryNet",),
    "payables": ("AccountsPayableCurrent", "AccountsPayableTradeCurrent"),
    "goodwill": ("Goodwill",),
}
# One-off write-downs filed inside operating income. Damodaran values the business before one-time charges,
# so they are added back. The combined tag first; otherwise its two parts, which add up to it. The broader
# AssetImpairmentCharges is left out: companies file restructuring and lease write-downs under it.
IMPAIRMENT_TOTAL = "GoodwillAndIntangibleAssetImpairment"
IMPAIRMENT_PARTS = ("GoodwillImpairmentLoss", "ImpairmentOfIntangibleAssetsExcludingGoodwill")
# Only the trailing-twelve-month lines: Yahoo's balance sheet is the annual one, the SEC's the latest quarter,
# so a gap on debt or cash would mostly be the date.
CROSS_CHECKED = {"revenue": "revenue", "operating_income": "operating income"}


def available() -> bool:
    return bool(os.environ.get(IDENTITY_VAR, "").strip())


def files_with_sec(ticker: str) -> bool:
    """A US listing: Yahoo gives other exchanges a suffix (MC.PA, SAP.DE)."""
    return "." not in ticker


@dataclass(frozen=True)
class Filed:
    value: float
    concept: str
    form: str
    filed: str
    accession: str
    period: str  # "trailing twelve months to 2026-08-30" or "balance sheet 2026-08-30"

    def sourced(self, value: float | None = None, concept: str | None = None) -> Sourced:
        what = concept or self.concept
        return Sourced(
            self.value if value is None else value,
            Source.REPORTED,
            f"SEC {self.form} filed {self.filed}, {what}, {self.period} (accession {self.accession})",
        )


def _iso(d: Any) -> str:
    return d.isoformat() if isinstance(d, date) else str(d)


# --- reading the facts -------------------------------------------------------------------------


def _ttm(facts: Any, tags: tuple[str, ...]) -> list[Filed]:
    out = []
    for tag in tags:
        try:
            m = facts.get_ttm(tag)
        except Exception:  # not enough quarters, unknown tag: the tag is simply not usable
            continue
        if m is None or m.value is None or not m.period_facts:
            continue
        last = m.period_facts[-1]
        out.append(
            Filed(
                float(m.value),
                tag,
                str(last.form_type),
                _iso(last.filing_date),
                str(last.accession),
                f"trailing twelve months to {_iso(m.as_of_date)}",
            )
        )
    return out


def _freshest(found: list[Filed]) -> list[Filed]:
    """Only the figures for the latest period: a tag the company stopped filing is stale."""
    if not found:
        return []
    latest = max(f.period for f in found)
    return [f for f in found if f.period == latest]


FORMS = ("10-K", "10-Q", "10-K/A", "10-Q/A", "10-KT")
ANNUAL_FORMS = ("10-K", "10-K/A", "10-KT")


def _today() -> date:
    return date.today()


def _days(start: Any, end: Any) -> int:
    return (date.fromisoformat(_iso(end)[:10]) - date.fromisoformat(_iso(start)[:10])).days


def _indexes(facts: Any) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Undimensioned us-gaap facts, the latest filing of each: balance sheet values by date, and
    full-year flows from annual reports by year end. A later filing wins, so restatements count."""
    instants: dict[str, dict[str, Any]] = {}
    annual: dict[str, dict[str, Any]] = {}
    for x in facts.get_all_facts():
        if x.is_dimensioned or x.numeric_value is None or not str(x.concept).startswith("us-gaap:"):
            continue
        if x.form_type not in FORMS:
            continue
        tag = str(x.concept).split(":", 1)[1]
        end = _iso(x.period_end)[:10]
        if x.period_type == "instant":
            book = instants.setdefault(end, {})
        elif x.form_type in ANNUAL_FORMS and x.period_start and 350 <= _days(x.period_start, x.period_end) <= 380:
            book = annual.setdefault(end, {})
        else:
            continue
        if tag not in book or _iso(x.filing_date) > _iso(book[tag].filing_date):
            book[tag] = x
    return instants, annual


# Employees' unvested shares and options. Damodaran counts the shares and subtracts the options' value; the
# filings' facts rarely give unvested shares undimensioned, so the diluted share count stands in for both:
# the latest period that reports diluted and basic weighted shares side by side gives the ratio.
DILUTED, BASIC = "WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"
OPTIONS = "ShareBasedCompensationArrangementByShareBasedPaymentAwardOptionsOutstanding"
NOL_TAX_ASSET = "DeferredTaxAssetsOperatingLossCarryforwards"
FRESH_DAYS = 400  # an annual report's figure, at most a year and a month old (a convention)
# The diluted count also converts convertible bonds into shares, but they are already in debt: for a company
# that files any, the diluted count would count them twice (Unity +13 %, Akamai +5 %), so only options count.
CONVERTIBLES = (
    "ConvertibleNotesPayable",
    "ConvertibleNotesPayableCurrent",
    "ConvertibleDebt",
    "ConvertibleDebtNoncurrent",
    "ConvertibleDebtCurrent",
    "ConvertibleSeniorNotesPayable",
    "ConvertibleLongTermNotesPayable",
)


def dilution(facts: Any) -> dict[str, Sourced]:
    """Diluted / basic shares in the latest period filed, and the options outstanding at the last year end."""
    pairs: dict[str, dict[tuple[str, str], Any]] = {DILUTED: {}, BASIC: {}}
    options: dict[str, dict[str, Any]] = {"Number": {}, "WeightedAverageExercisePrice": {}}
    convertible: dict[str, float] = {}
    for x in facts.get_all_facts():
        if x.is_dimensioned or not x.numeric_value or x.form_type not in FORMS:
            continue
        tag = str(x.concept).split(":", 1)[-1]
        if tag in CONVERTIBLES and x.period_type == "instant":
            end = _iso(x.period_end)[:10]
            convertible[end] = convertible.get(end, 0.0) + float(x.numeric_value)
        elif tag in pairs and x.period_start:
            key = (_iso(x.period_start)[:10], _iso(x.period_end)[:10])
            if key not in pairs[tag] or _iso(x.filing_date) > _iso(pairs[tag][key].filing_date):
                pairs[tag][key] = x
        elif tag.startswith(OPTIONS) and tag[len(OPTIONS) :] in options:
            book = options[tag[len(OPTIONS) :]]
            end = _iso(x.period_end)[:10]
            if end not in book or _iso(x.filing_date) > _iso(book[end].filing_date):
                book[end] = x
    out: dict[str, Sourced] = {}
    both = sorted(set(pairs[DILUTED]) & set(pairs[BASIC]), key=lambda k: (k[1], k[0]))
    if not both:
        return out
    start, end = both[-1]
    diluted, basic = pairs[DILUTED][(start, end)], pairs[BASIC][(start, end)]
    out["dilution"] = Sourced(
        float(diluted.numeric_value) / float(basic.numeric_value),
        Source.REPORTED,
        f"SEC {diluted.form_type} filed {_iso(diluted.filing_date)[:10]}, diluted / basic weighted shares, "
        f"{start} to {end} (accession {diluted.accession})",
    )
    if convertible and convertible[max(convertible)] > 0 and _days(max(convertible), end) <= FRESH_DAYS:
        out["convertible"] = Sourced(
            convertible[max(convertible)], Source.REPORTED, f"convertible debt at {max(convertible)}"
        )
    dates = sorted(set(options["Number"]) & set(options["WeightedAverageExercisePrice"]))
    if dates and _days(dates[-1], end) <= FRESH_DAYS:
        n, k = options["Number"][dates[-1]], options["WeightedAverageExercisePrice"][dates[-1]]
        note = (
            f"SEC {n.form_type} filed {_iso(n.filing_date)[:10]}, options outstanding at {dates[-1]} "
            f"(accession {n.accession})"
        )
        out["options_outstanding"] = Sourced(float(n.numeric_value), Source.REPORTED, note)
        out["options_strike"] = Sourced(float(k.numeric_value), Source.REPORTED, note + ", weighted exercise price")
    return out


def _at(index: dict[str, Any], end: str, tag: str) -> Filed | None:
    x = index.get(tag)
    if x is None:
        return None
    return Filed(
        float(x.numeric_value), tag, str(x.form_type), _iso(x.filing_date), str(x.accession), f"balance sheet {end}"
    )


def _first_at(index: dict[str, Any], end: str, tags: tuple[str, ...]) -> Filed | None:
    for t in tags:
        got = _at(index, end, t)
        if got is not None:
            return got
    return None


def _debt(index: dict[str, Any], end: str) -> tuple[float, str, Filed] | None:
    """Financial debt, adding it up several ways and keeping the most complete."""

    def v(tag: str) -> float | None:
        got = _at(index, end, tag)
        return None if got is None else got.value

    short = (v("CommercialPaper") or 0.0) + (v("ShortTermBorrowings") or 0.0)
    ways: list[tuple[float, str, str]] = []
    if v("LongTermDebt") is not None:
        ways.append((v("LongTermDebt") + short, "LongTermDebt + short-term borrowings", "LongTermDebt"))  # type: ignore[operator]
    if v("DebtCurrent") is not None or v("LongTermDebtNoncurrent") is not None:
        current = v("DebtCurrent")
        current = current if current is not None else (v("LongTermDebtCurrent") or 0.0) + short
        ways.append((current + (v("LongTermDebtNoncurrent") or 0.0), "current + non-current debt", "DebtCurrent"))
    if v("LongTermDebtAndCapitalLeaseObligations") is not None:
        current = v("LongTermDebtAndCapitalLeaseObligationsCurrent") or v("DebtCurrent") or 0.0
        ways.append(
            (
                v("LongTermDebtAndCapitalLeaseObligations") + current + short,  # type: ignore[operator]
                "debt and finance leases",
                "LongTermDebtAndCapitalLeaseObligations",
            )
        )
    # Notes and loans, for companies that file no debt total (Oracle).
    # LongTermNotesAndLoans is the total of the two others: never add it to them.
    if v("LongTermNotesAndLoans") is not None:
        notes, anchor = v("LongTermNotesAndLoans"), "LongTermNotesAndLoans"
    else:
        parts = [t for t in ("LongTermNotesPayable", "LongTermLoansPayable") if v(t) is not None]
        notes, anchor = (sum(v(t) or 0.0 for t in parts), parts[0]) if parts else (None, "")
    if notes is not None:
        current = v("DebtCurrent")
        current = (
            current if current is not None else (v("NotesPayableCurrent") or 0.0) + (v("LoansPayableCurrent") or 0.0)
        )
        ways.append((notes + current + short, "notes and loans", anchor))
    if v("DebtLongtermAndShorttermCombinedAmount") is not None:  # a total, current part included
        ways.append(
            (
                v("DebtLongtermAndShorttermCombinedAmount") + (v("CommercialPaper") or 0.0),  # type: ignore[operator]
                "long- and short-term debt combined",
                "DebtLongtermAndShorttermCombinedAmount",
            )
        )
    if not ways:
        return None
    total, how, anchor = max(ways)
    filed = _at(index, end, anchor) or _first_at(index, end, ("LongTermDebtNoncurrent", "DebtCurrent"))
    assert filed is not None
    return total, how, filed


def _balance(index: dict[str, Any], end: str) -> dict[str, Sourced]:
    """Cash, debt with leases, equity and working capital at one balance sheet date."""
    f: dict[str, Sourced] = {}
    cash = _first_at(index, end, CASH)
    if cash is not None:
        sti = _first_at(index, end, SHORT_TERM_INVESTMENTS)
        if sti is None and not any(
            t in index for t in ("MarketableSecuritiesNoncurrent", "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent")
        ):
            sti = _at(index, end, "AvailableForSaleSecuritiesDebtSecurities")  # all current when none is long-term
        f["cash"] = cash.sourced(
            cash.value + (sti.value if sti else 0.0), cash.concept + (f" + {sti.concept}" if sti else "")
        )

    op_leases = _first_at(index, end, ("OperatingLeaseLiability",))
    if op_leases is None:
        parts = [
            p
            for p in (
                _at(index, end, "OperatingLeaseLiabilityCurrent"),
                _at(index, end, "OperatingLeaseLiabilityNoncurrent"),
            )
            if p
        ]
        op_leases = (
            replace(parts[0], value=sum(p.value for p in parts), concept=" + ".join(p.concept for p in parts))
            if parts
            else None
        )
    fin_leases = _first_at(index, end, ("FinanceLeaseLiability",))
    leases = (op_leases.value if op_leases else 0.0) + (fin_leases.value if fin_leases else 0.0)
    if op_leases or fin_leases:
        first = op_leases or fin_leases
        assert first is not None
        names = " + ".join(p.concept for p in (op_leases, fin_leases) if p)
        f["leases"] = first.sourced(leases, names)

    debt = _debt(index, end)
    if debt is not None:
        total, how, filed = debt
        in_debt = fin_leases.value if (fin_leases and "finance leases" in how) else 0.0
        f["debt"] = filed.sourced(total + leases - in_debt, f"{how}, plus lease liabilities")
    elif leases:
        f["debt"] = Sourced(leases, Source.REPORTED, f["leases"].note + "; no financial debt filed")

    for key, tags in BALANCE.items():
        got = _first_at(index, end, tags)
        if got is not None:
            f[key] = got.sourced()

    return f


def accounts(facts: Any) -> dict[str, Sourced]:
    """The accounts EquiVal needs, from one company's SEC facts, each with the filing it comes from."""
    f: dict[str, Sourced] = {}

    revenue = _freshest(_ttm(facts, REVENUE))
    if not revenue:
        return f
    best = max(revenue, key=lambda x: x.value)
    f["revenue"] = best.sourced()
    period = best.period

    def same_period(tags: tuple[str, ...]) -> list[Filed]:
        """Only the twelve months revenue covers: a tag the company stopped filing would be years old."""
        return [x for x in _ttm(facts, tags) if x.period == period]

    for key, tags in FLOWS.items():
        found = same_period(tags)
        if not found:
            continue
        order = {t: i for i, t in enumerate(tags)}
        pick = min(found, key=lambda x: order[x.concept])
        # Yahoo's convention: capital spending is a cash outflow, so negative.
        f[key] = pick.sourced(-abs(pick.value) if key == "capex" else None)

    if "operating_income" not in f and "pretax_income" in f and "interest_expense" in f:
        f["operating_income"] = Sourced(
            f["pretax_income"].value + f["interest_expense"].value,
            Source.DERIVED,
            "pretax income + interest expense, as the SEC filing has no operating income line; "
            + f["pretax_income"].note,
        )

    if "operating_income" in f:
        total = same_period((IMPAIRMENT_TOTAL,))
        charges = total[:1] or [p for t in IMPAIRMENT_PARTS for p in same_period((t,))[:1]]
        written_off = sum(c.value for c in charges if c.value > 0)
        if written_off:  # added back by _before_write_downs, once the annual reports can vouch for it
            f["impairment"] = charges[0].sourced(written_off, " + ".join(c.concept for c in charges))

    da = same_period(DA_COMBINED)
    if da:
        order = {t: i for i, t in enumerate(DA_COMBINED)}
        f["da"] = min(da, key=lambda x: order[x.concept]).sourced()
    else:
        parts = same_period(("Depreciation", "AmortizationOfIntangibleAssets"))
        if parts:
            f["da"] = parts[0].sourced(sum(p.value for p in parts), " + ".join(p.concept for p in parts))

    instants, _ = _indexes(facts)
    dated = [d for d, book in instants.items() if "Assets" in book]
    if dated:
        end = max(dated)
        f.update(_balance(instants[end], end))
        # Tax losses carried forward, from the last annual report's tax note: the gross amount, else the
        # deferred tax asset they give (equival.build turns it back into losses at the marginal rate).
        for key, tag in (("nol", "OperatingLossCarryforwards"), ("nol_tax_asset", NOL_TAX_ASSET)):
            when = [d for d, book in instants.items() if tag in book and _days(d, end) <= FRESH_DAYS]
            if when:
                f[key] = _at(instants[max(when)], max(when), tag).sourced()  # type: ignore[union-attr]
                break

    if "operating_income" in f and "da" in f:
        f["ebitda"] = Sourced(
            f["operating_income"].value + f["da"].value, Source.DERIVED, "operating income + D&A, from the SEC filings"
        )
    return f


HISTORY_YEARS = 4  # as many as Yahoo gives: the calibration and the growth checks were set on four


def history(facts: Any, years: int = HISTORY_YEARS) -> list[dict[str, Any]]:
    """The last fiscal years from the annual reports, oldest first, in the keys of Yahoo's history.

    The same rules as for the current figures, applied year by year; each year names its 10-K.
    """
    instants, annual = _indexes(facts)
    rows: list[dict[str, Any]] = []
    for end in sorted(annual):
        flows = annual[end]
        revenues = [(float(flows[t].numeric_value), t) for t in REVENUE if t in flows]
        if not revenues:
            continue
        revenue, tag = max(revenues)
        x = flows[tag]

        def first(tags: tuple[str, ...], flows: dict[str, Any] = flows) -> float | None:
            return next((float(flows[t].numeric_value) for t in tags if t in flows), None)

        da = first(DA_COMBINED)
        if da is None:
            parts = [
                float(flows[t].numeric_value) for t in ("Depreciation", "AmortizationOfIntangibleAssets") if t in flows
            ]
            da = sum(parts) if parts else None
        capex = first(FLOWS["capex"])
        pretax = first(FLOWS["pretax_income"])
        if pretax is None:  # McDonald's files only its US and foreign parts
            halves = [flows.get(t) for t in PRETAX_PARTS]
            pretax = sum(float(h.numeric_value) for h in halves if h) if all(halves) else None
        operating = first(FLOWS["operating_income"])
        if operating is None and pretax is not None:  # J&J and Exxon file no operating income line
            interest = first(FLOWS["interest_expense"])
            operating = None if interest is None else pretax + interest
        total = first((IMPAIRMENT_TOTAL,))
        parts = [p for p in (first((t,)) for t in IMPAIRMENT_PARTS) if p is not None]
        impairment = max(total if total is not None else sum(parts), 0.0)
        book = instants.get(end, {})
        balance = _balance(book, end) if "Assets" in book else {}
        rows.append(
            {
                "year": end,
                "revenue": revenue,
                "operating_income": operating,
                "pretax_income": pretax,
                "tax_provision": first(FLOWS["tax_provision"]),
                "da": da,
                "capex": None if capex is None else -abs(capex),
                "impairment": impairment,
                **{
                    k: (balance[k].value if k in balance else None)
                    for k in ("book_equity", "debt", "leases", "cash", "goodwill")
                },
                "source": f"SEC {x.form_type} filed {_iso(x.filing_date)[:10]} (accession {x.accession})",
            }
        )
    return rows[-years:]


def cycle(facts: Any) -> list[dict[str, Any]]:
    """Operating margin of each of the last ten fiscal years, with the same rules as the history (and the
    same check before adding a write-down back), for the cyclical rule's average over a cycle."""
    rows = history(facts, years=CYCLE_YEARS)
    _before_write_downs({}, rows)
    return [
        {"year": r["year"], "margin": r["operating_income"] / r["revenue"], "source": r["source"]}
        for r in rows
        if r.get("operating_income") is not None and r.get("revenue")
    ]


def research(facts: Any) -> list[dict[str, Any]]:
    """R&D expense of each fiscal year from the annual reports, oldest first, the latest filing of each."""
    _, annual = _indexes(facts)
    out = []
    for end in sorted(annual):
        x = next((annual[end][t] for t in RD if t in annual[end]), None)
        if x is not None:
            out.append(
                {
                    "year": end,
                    "value": float(x.numeric_value),
                    "source": f"SEC {x.form_type} filed {_iso(x.filing_date)[:10]}, {x.concept.split(':')[-1]} "
                    f"(accession {x.accession})",
                }
            )
    return out[-RESEARCH_YEARS:]


def _merge_history(filed: list[dict[str, Any]], yahoo: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The filings' years, with Yahoo's figure for the same year wherever the filing gives none."""
    out = []
    for row in filed:
        same = next((h for h in yahoo if abs(_days(h["year"], row["year"])) <= 10), None)
        row = dict(row)
        borrowed = []
        for key, value in row.items():
            if value is None and same is not None and same.get(key) is not None:
                row[key] = same[key]
                borrowed.append(key.replace("_", " "))
        if borrowed:
            row["source"] += "; " + ", ".join(borrowed) + " from Yahoo"
        out.append(row)
    return out


# --- combining with Yahoo -----------------------------------------------------------------------


def _load_facts(ticker: str) -> Any:
    from edgar import Company  # imported here: edgartools is heavy and only US companies need it

    return Company(ticker).get_facts()


def _before_write_downs(f: dict[str, Sourced], past: list[dict[str, Any]]) -> None:
    """Add one-off write-downs back to operating income, where the annual reports show they sat inside it.

    Damodaran values the business before one-time charges. But a company may file a write-down that
    sits outside operating income (a stake sold, a discontinued business), so one is added back only if
    the margin it gives is one the company reached in its last annual reports: FIS's 6.8 bn would lift
    a 16 % margin to 69 %, Fiserv's 6.5 bn restores 20 % after four years between 21 % and 29 %.
    """
    margins = [r["operating_income"] / r["revenue"] for r in past if r.get("operating_income") and r.get("revenue")]
    best = max(margins, default=None)
    for row in past:
        charge = row.pop("impairment", 0.0)
        op, revenue = row.get("operating_income"), row.get("revenue")
        if charge and op is not None and revenue and best is not None and (op + charge) / revenue <= best:
            row["operating_income"] = op + charge
    charge = f["impairment"].value if "impairment" in f else 0.0
    op, revenue = f.get("operating_income"), f.get("revenue")
    if charge and op and revenue and best is not None and (op.value + charge) / revenue.value <= best:
        f["operating_income"] = Sourced(
            op.value + charge,
            Source.DERIVED,
            f"operating income before a one-off write-down of {charge / 1e9:,.2f} bn ({f['impairment'].note}), "
            f"added back as Damodaran values the business before one-time charges; {op.note}",
        )


@lru_cache(maxsize=64)
def _accounts(
    ticker: str, _bucket: str
) -> tuple[dict[str, Sourced], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]] | None:
    try:
        facts = _load_facts(ticker)
        filed, past = accounts(facts), history(facts)
        _before_write_downs(filed, past)
        filed.update(dilution(facts))
        return filed, past, research(facts), cycle(facts)
    except Exception:  # not a SEC filer, SEC unreachable: Yahoo's figures stand
        return None


def _amount(x: float, currency: str) -> str:
    return f"{x / 1e9:,.2f} bn {currency}" if abs(x) >= 1e9 else f"{x / 1e6:,.1f} m {currency}"


def _diluted_shares(fields: dict[str, Sourced], filed: dict[str, Sourced]) -> None:
    """The share count with the employees' unvested shares and options, as Damodaran counts them.

    The filing's diluted / basic ratio scales today's shares (Tesla +9 %, Palantir +7 %). A loss-making
    company files no dilution (the shares would reduce the loss per share), so its options are counted the
    same way, by the treasury method: each option is worth (price - strike) / price of a share.
    """
    shares, price = fields.get("shares"), fields.get("price")
    ratio = filed.get("dilution")
    if shares is None or ratio is None or ratio.value < 1:
        return
    extra, how = shares.value * (ratio.value - 1), f"diluted / basic {ratio.value:.4f} ({ratio.note})"
    n, k = filed.get("options_outstanding"), filed.get("options_strike")
    if "convertible" in filed:
        extra, how = 0.0, ""
    if (
        (ratio.value == 1 or "convertible" in filed)
        and n is not None
        and k is not None
        and price is not None
        and price.value > k.value
    ):
        extra = n.value * (price.value - k.value) / price.value
        why = (
            "the diluted count also converts the convertible bonds, already in debt"
            if "convertible" in filed
            else "no dilution filed (operating loss)"
        )
        how = f"{why}, so the options alone, by the treasury method: {n.note}"
    if extra > 0:
        fields["shares"] = Sourced(
            shares.value + extra,
            Source.DERIVED,
            f"{shares.note}, plus employees' unvested shares and options ({extra / shares.value:+.2%}): {how}. "
            "Damodaran counts unvested shares and subtracts the options' value; the dilution stands in for both",
        )


def enrich(snap: Snapshot, bucket: str) -> Snapshot:
    """The snapshot with its accounts read from the SEC filings, Yahoo's kept where the filings say nothing."""
    if snap.private or not available() or not files_with_sec(snap.ticker) or snap.financial_currency != "USD":
        return snap
    got = _accounts(snap.ticker, bucket)
    if not got or "revenue" not in got[0]:
        return snap
    filed, past, rd_years, cycle_years = got
    fields = dict(snap.fields)
    checks = list(snap.checks)
    filed_to = filed["revenue"].note.split("trailing twelve months to ", 1)[-1].split(" ", 1)[0]
    if snap.as_of and _days(filed_to, snap.as_of) > SAME_QUARTER_DAYS:
        # A foreign company's interim reports (6-K) or a late filing: the last twelve months the SEC's data can
        # add up may be years old (Camtek: 2021). Current accounts from Yahoo beat certified ones from the past.
        checks.append(
            {
                "level": "low",
                "message": (
                    f"The latest accounts the SEC's data gives run to {filed_to}, Yahoo's to {snap.as_of}: "
                    "EquiVal uses Yahoo's, which are more recent."
                ),
            }
        )
        return replace(snap, checks=checks)
    if _days(filed_to, _today()) > LATE_DAYS:
        checks.append(
            {
                "level": "high",
                "message": (
                    f"These accounts stop at {filed_to}, and neither the SEC's data nor Yahoo has newer ones: the "
                    "company is late with its reports. The value rests on out-of-date figures."
                ),
            }
        )
    for key, label in CROSS_CHECKED.items():
        new, old = filed.get(key), fields.get(key)
        if new is None or old is None or not old.value:
            continue
        gap = new.value / old.value - 1
        if abs(gap) > CROSS_CHECK_GAP:
            checks.append(
                {
                    "level": "medium",
                    "message": (
                        f"The SEC filing gives {label} of {_amount(new.value, 'USD')}, Yahoo "
                        f"{_amount(old.value, 'USD')}: a {gap:+.0%} gap. EquiVal uses the filing; the two may "
                        "cover different periods or definitions, so check the 10-K if it matters to you."
                    ),
                }
            )
    old_debt, old_leases = fields.get("debt"), fields.get("leases")
    if (
        "no financial debt filed" in filed.get("debt", Sourced(0, Source.REPORTED)).note
        and old_debt is not None
        and old_debt.value > (old_leases.value if old_leases else 0.0) * 1.01
    ):
        # Yahoo sees financial debt the filing's tags did not give: keep it rather than drop it silently.
        filed = {k: v for k, v in filed.items() if k != "debt"}
        checks.append(
            {
                "level": "medium",
                "message": (
                    "The SEC filing has no debt total under a tag EquiVal knows, only lease liabilities, while "
                    f"Yahoo reports {_amount(old_debt.value, 'USD')} of debt: EquiVal keeps Yahoo's figure. "
                    "Check the balance sheet in the 10-Q or 10-K."
                ),
            }
        )
    _diluted_shares(fields, filed)
    fields.update(
        {
            k: v
            for k, v in filed.items()
            if k not in ("dilution", "options_outstanding", "options_strike", "convertible")
        }
    )
    # Two years at least, or the growth checks would have less to go on than with Yahoo's.
    hist = _merge_history(past, snap.history) if len(past) >= 2 else snap.history
    return replace(
        snap,
        fields=fields,
        checks=checks,
        history=hist,
        statements="SEC filings",
        as_of=filed_to or snap.as_of,
        research=rd_years,
        cycle=cycle_years,
    )
