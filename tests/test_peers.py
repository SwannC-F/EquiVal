"""Peer suggestions and the industry benchmark, with Yahoo replaced by a fixed table."""

from typing import Any

import pytest

from equival.core import comps
from equival.data import yahoo
from equival.data.industries import region

UNIVERSE: dict[str, dict[str, Any]] = {
    # ticker: sector, industry, market cap (USD)
    "TWIN": {"sector": "Industrials", "industry": "Machinery", "market_cap": 25e9},
    "COUSIN": {"sector": "Industrials", "industry": "Airlines", "market_cap": 15e9},
    "GIANT": {"sector": "Industrials", "industry": "Machinery", "market_cap": 900e9},
    "BANK": {"sector": "Financial Services", "industry": "Banks", "market_cap": 20e9},
}


@pytest.fixture(autouse=True)
def fake_yahoo(monkeypatch: pytest.MonkeyPatch) -> None:
    yahoo.suggested_peers.cache_clear()
    monkeypatch.setattr(yahoo, "_similar", lambda t: ["BANK", "COUSIN", "TWIN"])
    monkeypatch.setattr(yahoo, "_industry_leaders", lambda t: ["GIANT", "TWIN", "TEST"])
    monkeypatch.setattr(
        yahoo,
        "peer_metrics",
        lambda t: {"name": t.title(), "currency": "USD", **UNIVERSE[t]} if t in UNIVERSE else None,
    )


def test_same_industry_first_then_same_sector() -> None:
    out = yahoo.suggested_peers("TEST", "Industrials", "Machinery", 20e9)
    assert [p["ticker"] for p in out["peers"]] == ["TWIN", "COUSIN"]
    assert out["peers"][0]["why"].startswith("same industry")
    assert out["peers"][1]["why"].startswith("same sector (Airlines)")


def test_other_sectors_and_other_sizes_are_left_out_with_a_reason() -> None:
    left = {p["ticker"]: p["why"] for p in yahoo.suggested_peers("TEST", "Industrials", "Machinery", 20e9)["left_out"]}
    assert left == {"BANK": "Financial Services", "GIANT": "45x larger"}


def test_regions() -> None:
    assert (region("United States"), region("France"), region("United Kingdom"), region("Japan")) == (
        "US",
        "Europe",
        "Europe",
        "Global",
    )


def test_benchmark_applies_industry_multiples_like_peer_medians() -> None:
    target = comps.Peer("T", "T", market_cap=1_000, enterprise_value=0, revenue=500, ebitda=100, ebit=-5, net_income=40)
    rows = comps.benchmark(target, {"ev_ebitda": 8.0, "ev_ebit": 12.0, "pe": 20.0}, net_debt=200, shares=10)
    assert rows["ev_ebitda"]["per_share"] == pytest.approx((8.0 * 100 - 200) / 10)
    assert rows["pe"]["per_share"] == pytest.approx(20.0 * 40 / 10)
    assert rows["ev_ebit"]["per_share"] is None  # no multiple of a loss
    assert rows["ev_revenue"] == {"multiple": None, "per_share": None}
