"""After year 10: stable growth at the risk-free rate, and a return on new capital that fades to
the industry's level rather than to the cost of capital."""

from dataclasses import replace
from typing import Any

import pytest

from equival.build import _terminal_roic, build
from equival.core.provenance import Source
from equival.data.yahoo import Snapshot

REF: dict[str, Any] = {
    "country": {"updated": "2026-01-01"},
    "returns": {
        "US": {"Machinery": {"firms": 80, "roc": 0.20}, "Tiny": {"firms": 5, "roc": 0.50}},
        "Global": {"Machinery": {"firms": 900, "roc": 0.14}, "Tiny": {"firms": 300, "roc": 0.11}},
    },
}


def _with_roic(snap: Snapshot, roic: float) -> Snapshot:
    """Four years whose after-tax return on capital is `roic` (tax 20 %, capital 7,200)."""
    capital = 5_000.0 + 3_000.0 - 800.0
    ebit = roic * capital / 0.8
    history = [
        {**h, "operating_income": ebit, "pretax_income": 1_000.0, "tax_provision": 200.0,
         "book_equity": 5_000.0, "debt": 3_000.0, "cash": 800.0}
        for h in snap.history
    ]  # fmt: skip
    return replace(snap, history=history)


def test_stable_growth_is_the_risk_free_rate(snap: Snapshot) -> None:
    case = build(snap)
    assert case.drivers.terminal_growth == pytest.approx(case.assumptions["risk_free"].value)


def test_industry_level_when_the_company_beats_it(snap: Snapshot) -> None:
    s = _terminal_roic(_with_roic(snap, 0.35), "Machinery", 0.09, 0.0, REF)
    assert s.value == pytest.approx(0.20)
    assert s.source == Source.REFERENCE
    assert "35.0%" in s.note and "20.0%" in s.note


def test_own_level_when_the_company_trails_its_industry(snap: Snapshot) -> None:
    s = _terminal_roic(_with_roic(snap, 0.12), "Machinery", 0.09, 0.0, REF)
    assert s.value == pytest.approx(0.12)
    assert s.source == Source.DERIVED


def test_never_below_the_cost_of_capital(snap: Snapshot) -> None:
    s = _terminal_roic(_with_roic(snap, 0.05), "Machinery", 0.09, 0.0, REF)
    assert s.value == pytest.approx(0.09)
    assert "does not beat it" in s.note


def test_thin_industries_fall_back_to_the_world(snap: Snapshot) -> None:
    s = _terminal_roic(_with_roic(snap, 0.35), "Tiny", 0.09, 0.0, REF)
    assert s.value == pytest.approx(0.11)
    assert "Global" in s.note


def test_banks_keep_the_cost_of_capital(snap: Snapshot) -> None:
    s = _terminal_roic(_with_roic(snap, 0.35), "Bank (Money Center)", 0.08, 0.0, REF)
    assert s.value == pytest.approx(0.08)
