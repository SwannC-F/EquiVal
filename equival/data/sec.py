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
CROSS_CHECK_GAP = 0.10

REVENUE = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
    "RegulatedAndUnregulatedOperatingRevenue",
)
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
}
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
}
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


def _balance_index(facts: Any) -> tuple[str | None, dict[str, Any]]:
    """The latest balance sheet date, and each us-gaap concept's undimensioned fact at that date."""
    latest: dict[str, Any] = {}
    for x in facts.get_all_facts():
        if x.period_type != "instant" or x.is_dimensioned or not str(x.concept).startswith("us-gaap:"):
            continue
        if x.numeric_value is None or x.form_type not in ("10-K", "10-Q", "10-K/A", "10-Q/A"):
            continue
        tag = str(x.concept).split(":", 1)[1]
        key = (_iso(x.period_end), _iso(x.filing_date))
        if tag not in latest or key > latest[tag][0]:
            latest[tag] = (key, x)
    assets = latest.get("Assets")
    if assets is None:
        return None, {}
    end = assets[0][0]
    return end, {tag: x for tag, ((d, _), x) in latest.items() if d == end}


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
    notes = [t for t in ("LongTermNotesAndLoans", "LongTermNotesPayable", "LongTermLoansPayable") if v(t) is not None]
    if notes:
        current = (v("NotesPayableCurrent") or 0.0) + (v("LoansPayableCurrent") or 0.0) + short
        ways.append((sum(v(t) or 0.0 for t in notes) + current, "notes and loans", notes[0]))
    if not ways:
        return None
    total, how, anchor = max(ways)
    filed = _at(index, end, anchor) or _first_at(index, end, ("LongTermDebtNoncurrent", "DebtCurrent"))
    assert filed is not None
    return total, how, filed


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

    da = same_period(DA_COMBINED)
    if da:
        order = {t: i for i, t in enumerate(DA_COMBINED)}
        f["da"] = min(da, key=lambda x: order[x.concept]).sourced()
    else:
        parts = same_period(("Depreciation", "AmortizationOfIntangibleAssets"))
        if parts:
            f["da"] = parts[0].sourced(sum(p.value for p in parts), " + ".join(p.concept for p in parts))

    end, index = _balance_index(facts)
    if end is None:
        return f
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

    if "operating_income" in f and "da" in f:
        f["ebitda"] = Sourced(
            f["operating_income"].value + f["da"].value, Source.DERIVED, "operating income + D&A, from the SEC filings"
        )
    return f


# --- combining with Yahoo -----------------------------------------------------------------------


def _load_facts(ticker: str) -> Any:
    from edgar import Company  # imported here: edgartools is heavy and only US companies need it

    return Company(ticker).get_facts()


@lru_cache(maxsize=64)
def _accounts(ticker: str, _bucket: str) -> dict[str, Sourced] | None:
    try:
        return accounts(_load_facts(ticker))
    except Exception:  # not a SEC filer, SEC unreachable: Yahoo's figures stand
        return None


def _amount(x: float, currency: str) -> str:
    return f"{x / 1e9:,.2f} bn {currency}" if abs(x) >= 1e9 else f"{x / 1e6:,.1f} m {currency}"


def enrich(snap: Snapshot, bucket: str) -> Snapshot:
    """The snapshot with its accounts read from the SEC filings, Yahoo's kept where the filings say nothing."""
    if snap.private or not available() or not files_with_sec(snap.ticker) or snap.financial_currency != "USD":
        return snap
    filed = _accounts(snap.ticker, bucket)
    if not filed or "revenue" not in filed:
        return snap
    fields = dict(snap.fields)
    checks = list(snap.checks)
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
    fields.update(filed)
    as_of = filed["revenue"].note.split("trailing twelve months to ", 1)[-1].split(" ", 1)[0]
    return replace(snap, fields=fields, checks=checks, statements="SEC filings", as_of=as_of or snap.as_of)
