"""The SEC layer's rules, on facts made up to look like edgartools' (no network)."""

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pytest

from equival import build as build_module
from equival.data import sec
from equival.data.yahoo import Snapshot

END = "2026-09-30"


@dataclass
class Fact:
    concept: str
    numeric_value: float
    period_end: date = date(2026, 9, 30)
    period_type: str = "instant"
    form_type: str = "10-Q"
    filing_date: date = date(2026, 10, 30)
    accession: str = "0000000000-26-000001"
    is_dimensioned: bool = False


@dataclass
class TTM:
    value: float
    as_of_date: date = date(2026, 9, 30)
    period_facts: list[Fact] = field(default_factory=lambda: [Fact("x", 0.0, period_type="duration")])


class Facts:
    """Just enough of edgartools' EntityFacts: trailing twelve months by tag, and balance sheet facts."""

    def __init__(self, ttm: dict[str, Any], balance: dict[str, float]) -> None:
        self.ttm = {k: (v if isinstance(v, TTM) else TTM(v)) for k, v in ttm.items()}
        self.balance = [Fact("us-gaap:" + k, v) for k, v in balance.items()]

    def get_ttm(self, tag: str) -> TTM:
        if tag not in self.ttm:
            raise KeyError(tag)
        return self.ttm[tag]

    def get_all_facts(self) -> list[Fact]:
        return self.balance


BASE_BALANCE = {"Assets": 50_000.0, "CashAndCashEquivalentsAtCarryingValue": 900.0, "StockholdersEquity": 6_000.0}


def test_revenue_is_the_largest_tag_still_filed() -> None:
    stale = TTM(9_999_999.0, as_of_date=date(2020, 8, 31))  # a tag the company stopped using
    facts = Facts(
        {
            "Revenues": stale,
            "RevenueFromContractWithCustomerExcludingAssessedTax": 10_000.0,
            "RevenueFromContractWithCustomerIncludingAssessedTax": 10_200.0,
        },
        BASE_BALANCE,
    )
    f = sec.accounts(facts)
    assert f["revenue"].value == 10_200.0
    assert "IncludingAssessedTax" in f["revenue"].note and "SEC 10-Q" in f["revenue"].note


def test_flows_must_cover_the_same_twelve_months_as_revenue() -> None:
    facts = Facts(
        {
            "Revenues": 10_000.0,
            "DepreciationDepletionAndAmortization": TTM(400.0, as_of_date=date(2020, 8, 31)),
            "Depreciation": 300.0,
            "AmortizationOfIntangibleAssets": 200.0,
            "PaymentsToAcquirePropertyPlantAndEquipment": 650.0,
        },
        BASE_BALANCE,
    )
    f = sec.accounts(facts)
    assert f["da"].value == 500.0  # the stale combined tag is ignored, the two parts are added
    assert f["capex"].value == -650.0  # an outflow, as in Yahoo's convention


def test_debt_keeps_the_most_complete_sum_and_adds_the_leases() -> None:
    balance = BASE_BALANCE | {
        "DebtCurrent": 100.0,  # only the current part
        "LongTermDebtAndCapitalLeaseObligations": 9_900.0,
        "OperatingLeaseLiability": 700.0,
    }
    f = sec.accounts(Facts({"Revenues": 10_000.0}, balance))
    assert f["debt"].value == 9_900.0 + 100.0 + 700.0
    assert f["leases"].value == 700.0


def test_notes_and_loans_count_as_debt() -> None:
    balance = BASE_BALANCE | {"LongTermNotesAndLoans": 5_000.0, "NotesPayableCurrent": 400.0}
    f = sec.accounts(Facts({"Revenues": 10_000.0}, balance))
    assert f["debt"].value == 5_400.0


def test_cash_includes_short_term_investments() -> None:
    balance = BASE_BALANCE | {"MarketableSecuritiesCurrent": 1_100.0}
    f = sec.accounts(Facts({"Revenues": 10_000.0}, balance))
    assert f["cash"].value == 2_000.0


def _with_filings(monkeypatch: pytest.MonkeyPatch, facts: Facts) -> None:
    monkeypatch.setenv(sec.IDENTITY_VAR, "EquiVal test test@example.com")
    sec._accounts.cache_clear()
    monkeypatch.setattr(sec, "_load_facts", lambda ticker: facts)


def test_enrich_uses_the_filings_and_flags_a_gap_with_yahoo(snap: Snapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    _with_filings(monkeypatch, Facts({"Revenues": 13_000.0, "OperatingIncomeLoss": 1_550.0}, BASE_BALANCE))
    e = sec.enrich(snap, "test")
    assert e.statements == "SEC filings"
    assert e.fields["revenue"].value == 13_000.0 and e.fields["price"] is snap.fields["price"]
    assert len(e.checks) == 1 and "+30%" in e.checks[0]["message"]  # revenue; operating income is within 10 %
    assert any(n["message"] == e.checks[0]["message"] for n in build_module.build(e).notes)
    assert snap.fields["revenue"].value == 10_000.0  # Yahoo's snapshot, cached elsewhere, is untouched


def test_enrich_keeps_yahoo_debt_when_the_filing_only_shows_leases(
    snap: Snapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_filings(monkeypatch, Facts({"Revenues": 10_000.0}, BASE_BALANCE | {"OperatingLeaseLiability": 300.0}))
    e = sec.enrich(snap, "test")
    assert e.fields["debt"].value == 3_000.0  # Yahoo's
    assert any("keeps Yahoo's figure" in c["message"] for c in e.checks)


def test_no_identity_no_sec(snap: Snapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(sec.IDENTITY_VAR, raising=False)
    monkeypatch.setattr(sec, "_load_facts", lambda t: pytest.fail("the SEC must not be called without an identity"))
    assert sec.enrich(snap, "test") is snap


def test_foreign_listings_are_left_to_yahoo(snap: Snapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    _with_filings(monkeypatch, Facts({"Revenues": 1.0}, BASE_BALANCE))
    from dataclasses import replace

    assert sec.enrich(replace(snap, ticker="MC.PA"), "test").statements == "Yahoo Finance"
