"""The SEC layer's rules, on facts made up to look like edgartools' (no network)."""

import dataclasses
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pytest

from equival import build as build_module
from equival.core.provenance import Source, Sourced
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
    period_start: date | None = None


@dataclass
class TTM:
    value: float
    as_of_date: date = date(2026, 9, 30)
    period_facts: list[Fact] = field(default_factory=lambda: [Fact("x", 0.0, period_type="duration")])


class Facts:
    """Just enough of edgartools' EntityFacts: trailing twelve months by tag, and balance sheet facts."""

    def __init__(self, ttm: dict[str, Any], balance: dict[str, float], extra: list[Fact] | None = None) -> None:
        self.ttm = {k: (v if isinstance(v, TTM) else TTM(v)) for k, v in ttm.items()}
        self.balance = [Fact("us-gaap:" + k, v) for k, v in balance.items()] + (extra or [])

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


def test_nested_notes_tags_are_not_added_twice() -> None:
    # Oracle files the total and its component at the same value.
    balance = BASE_BALANCE | {"LongTermNotesAndLoans": 122.0, "LongTermNotesPayable": 122.0, "NotesPayableCurrent": 7.0}
    f = sec.accounts(Facts({"Revenues": 10_000.0}, balance))
    assert f["debt"].value == 129.0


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


def _year(end: date, flows: dict[str, float], balance: dict[str, float], filed: date) -> list[Fact]:
    start = date(end.year - 1, end.month, end.day)
    out = [
        Fact("us-gaap:" + k, v, end, "duration", "10-K", filed, f"acc-{end.year}", period_start=start)
        for k, v in flows.items()
    ]
    return out + [Fact("us-gaap:" + k, v, end, "instant", "10-K", filed, f"acc-{end.year}") for k, v in balance.items()]


def test_history_reads_each_annual_report_with_the_same_rules() -> None:
    years = []
    for y, rev in ((2023, 800.0), (2024, 900.0), (2025, 1_000.0)):
        end = date(y, 12, 31)
        years += _year(
            end,
            {
                "Revenues": rev,
                "RevenueFromContractWithCustomerExcludingAssessedTax": rev - 50,
                "Depreciation": 30.0,
                "AmortizationOfIntangibleAssets": 20.0,
                "IncomeTaxExpenseBenefit": 25.0,
            },
            {
                "Assets": 5_000.0,
                "StockholdersEquity": 2_000.0,
                "LongTermDebt": 600.0,
                "OperatingLeaseLiability": 100.0,
                "CashAndCashEquivalentsAtCarryingValue": 300.0,
            },
            date(y + 1, 2, 15),
        )
    # The 2024 revenue restated in the 2025 report: the later filing wins.
    years.append(
        Fact(
            "us-gaap:Revenues",
            950.0,
            date(2024, 12, 31),
            "duration",
            "10-K",
            date(2026, 2, 15),
            "acc-2025",
            period_start=date(2023, 12, 31),
        )
    )
    rows = sec.history(Facts({"Revenues": 1_000.0}, BASE_BALANCE, years), years=2)
    assert [r["year"] for r in rows] == ["2024-12-31", "2025-12-31"]
    assert rows[0]["revenue"] == 950.0 and "acc-2025" in rows[0]["source"]
    assert rows[1]["da"] == 50.0 and rows[1]["debt"] == 700.0 and rows[1]["operating_income"] is None


def test_history_borrows_from_yahoo_only_where_the_filing_is_silent() -> None:
    filed = [{"year": "2025-12-31", "revenue": 1_000.0, "operating_income": None, "source": "SEC 10-K"}]
    yahoo = [{"year": "2025-12-31", "revenue": 990.0, "operating_income": 120.0}]
    row = sec._merge_history(filed, yahoo)[0]
    assert row["revenue"] == 1_000.0 and row["operating_income"] == 120.0
    assert row["source"].endswith("operating income from Yahoo")


def test_pretax_from_its_us_and_foreign_parts_and_operating_income_from_pretax_plus_interest() -> None:
    # McDonald's files its pretax income only as US and foreign parts; J&J files no operating income line.
    end = date(2025, 12, 31)
    facts = Facts(
        {"Revenues": 1_000.0},
        BASE_BALANCE,
        _year(
            end,
            {
                "Revenues": 1_000.0,
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic": 120.0,
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxesForeign": 80.0,
                "InterestExpense": 15.0,
            },
            {"Assets": 5_000.0},
            date(2026, 2, 15),
        ),
    )
    row = sec.history(facts)[-1]
    assert row["pretax_income"] == 200.0
    assert row["operating_income"] == 215.0


def test_current_operating_income_is_derived_when_the_line_is_missing() -> None:
    facts = Facts(
        {
            "Revenues": 1_000.0,
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": 180.0,
            "InterestExpense": 20.0,
        },
        BASE_BALANCE,
    )
    f = sec.accounts(facts)
    assert f["operating_income"].value == 200.0
    assert f["operating_income"].source == "derived" and "no operating income line" in f["operating_income"].note


def _past(margins: list[float]) -> list[dict[str, Any]]:
    return [
        {"year": f"{2022 + i}-12-31", "revenue": 10_000.0, "operating_income": m * 10_000.0, "impairment": 0.0}
        for i, m in enumerate(margins)
    ]


def test_a_write_down_inside_operating_income_is_added_back() -> None:
    """Fiserv: a goodwill write-down turned the margin negative; adding it back restores one it had."""
    facts = Facts(
        {"Revenues": 10_000.0, "OperatingIncomeLoss": -1_000.0, "GoodwillImpairmentLoss": 3_000.0}, BASE_BALANCE
    )
    f = sec.accounts(facts)
    sec._before_write_downs(f, _past([0.21, 0.26, 0.29, 0.27]))
    assert f["operating_income"].value == 2_000.0
    assert "one-off write-down" in f["operating_income"].note and "GoodwillImpairmentLoss" in f["operating_income"].note


def test_a_write_down_outside_operating_income_is_not_added_back() -> None:
    """FIS: adding the write-down back would give a margin the company never had, so it sat elsewhere."""
    facts = Facts(
        {"Revenues": 10_000.0, "OperatingIncomeLoss": 1_600.0, "GoodwillImpairmentLoss": 5_000.0}, BASE_BALANCE
    )
    f = sec.accounts(facts)
    past = _past([0.12, 0.15, 0.17, 0.16])
    sec._before_write_downs(f, past)
    assert f["operating_income"].value == 1_600.0
    assert all("impairment" not in r for r in past)


def test_the_combined_write_down_tag_is_not_added_to_its_parts() -> None:
    facts = Facts(
        {
            "Revenues": 10_000.0,
            "OperatingIncomeLoss": 500.0,
            "GoodwillAndIntangibleAssetImpairment": 1_000.0,
            "GoodwillImpairmentLoss": 800.0,
            "ImpairmentOfIntangibleAssetsExcludingGoodwill": 200.0,
        },
        BASE_BALANCE,
    )
    f = sec.accounts(facts)
    sec._before_write_downs(f, _past([0.15, 0.16, 0.18, 0.17]))
    assert f["operating_income"].value == 1_500.0


def _shares_facts(diluted: float, basic: float, options: tuple[float, float] | None = None) -> Facts:
    q = {"period_type": "duration", "period_start": date(2026, 7, 1)}
    extra = [Fact("us-gaap:" + sec.DILUTED, diluted, **q), Fact("us-gaap:" + sec.BASIC, basic, **q)]  # type: ignore[arg-type]
    if options:
        extra += [
            Fact("us-gaap:" + sec.OPTIONS + "Number", options[0], form_type="10-K"),
            Fact("us-gaap:" + sec.OPTIONS + "WeightedAverageExercisePrice", options[1], form_type="10-K"),
        ]
    return Facts({}, {}, extra)


def _fields(shares: float = 1_000.0, price: float = 100.0) -> dict[str, Any]:
    return {
        "shares": Sourced(shares, Source.MARKET, "shares outstanding"),
        "price": Sourced(price, Source.MARKET, "quote"),
    }


def test_unvested_shares_and_options_come_in_through_the_diluted_count() -> None:
    fields = _fields()
    sec._diluted_shares(fields, sec.dilution(_shares_facts(1_050.0, 1_000.0)))
    assert fields["shares"].value == pytest.approx(1_050.0)
    assert "diluted / basic" in fields["shares"].note and "Damodaran" in fields["shares"].note


def test_a_loss_maker_counts_its_options_by_the_treasury_method() -> None:
    """No dilution is filed on a loss; 40 options struck at 25 are worth 30 shares at a price of 100."""
    fields = _fields()
    sec._diluted_shares(fields, sec.dilution(_shares_facts(1_000.0, 1_000.0, options=(40.0, 25.0))))
    assert fields["shares"].value == pytest.approx(1_030.0)
    assert "treasury method" in fields["shares"].note


def test_convertible_bonds_are_not_counted_twice() -> None:
    """The diluted count would convert the bonds, already in debt: only the options are counted."""
    facts = _shares_facts(1_130.0, 1_000.0, options=(40.0, 25.0))
    facts.balance.append(Fact("us-gaap:ConvertibleNotesPayable", 2_000.0))
    fields = _fields()
    sec._diluted_shares(fields, sec.dilution(facts))
    assert fields["shares"].value == pytest.approx(1_030.0)
    assert "convertible bonds" in fields["shares"].note


def test_losses_carried_forward_are_read_from_the_tax_note() -> None:
    facts = Facts({"Revenues": 10_000.0}, {**BASE_BALANCE, "OperatingLossCarryforwards": 4_000.0})
    f = sec.accounts(facts)
    assert f["nol"].value == 4_000.0 and "OperatingLossCarryforwards" in f["nol"].note


def test_newer_yahoo_accounts_beat_old_filings(snap: Snapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Camtek files its quarters on 6-Ks: the last twelve months the SEC's data adds up ended in 2021."""
    _with_filings(monkeypatch, Facts({"Revenues": TTM(1_690.0, as_of_date=date(2021, 6, 30))}, BASE_BALANCE))
    e = sec.enrich(snap, "test")
    assert e.fields["revenue"] is snap.fields["revenue"] and e.statements == "Yahoo Finance"
    assert e.as_of == snap.as_of
    assert [c["level"] for c in e.checks] == ["low"] and "2021-06-30" in e.checks[0]["message"]


def test_a_fiscal_quarter_ending_days_earlier_is_the_same_quarter(
    snap: Snapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_filings(monkeypatch, Facts({"Revenues": TTM(10_000.0, as_of_date=date(2026, 9, 27))}, BASE_BALANCE))
    assert sec.enrich(snap, "test").statements == "SEC filings"


def test_late_accounts_raise_a_high_alert(snap: Snapshot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hub Group in December 2026: the SEC and Yahoo both stop at September 2025."""
    old = dataclasses.replace(snap, as_of="2025-09-30")
    _with_filings(monkeypatch, Facts({"Revenues": TTM(10_000.0, as_of_date=date(2025, 9, 30))}, BASE_BALANCE))
    e = sec.enrich(old, "test")
    assert e.statements == "SEC filings"
    assert [c["level"] for c in e.checks] == ["high"] and "late with its reports" in e.checks[0]["message"]
