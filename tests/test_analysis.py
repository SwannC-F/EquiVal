import numpy as np
import pytest

from equival.core import analysis, comps, lbo
from equival.core.dcf import value
from equival.core.wacc import cost_of_capital, relever, synthetic_rating
from tests.test_dcf import BRIDGE, FLAT

GROWING = FLAT.with_(
    growth_next_year=0.08,
    growth_years_2_5=0.08,
    terminal_growth=0.03,
    wacc_terminal=0.09,
    terminal_roic=0.12,
)


def test_reverse_dcf_lands_on_the_price() -> None:
    bridge = BRIDGE.__class__(debt=30, cash=10, shares=10, price=20.0)
    implied = analysis.reverse_dcf(GROWING, bridge, "growth")
    assert implied.implied is not None
    d = GROWING.with_(growth_next_year=implied.implied, growth_years_2_5=implied.implied)
    assert value(d, bridge).value_per_share == pytest.approx(20.0, abs=1e-6)


def test_reverse_dcf_says_when_nothing_works() -> None:
    bridge = BRIDGE.__class__(debt=30, cash=10, shares=10, price=1e9)
    assert analysis.reverse_dcf(GROWING, bridge, "target_margin").implied is None


def test_sensitivity_centre_is_the_base_case() -> None:
    grid = analysis.sensitivity(GROWING, BRIDGE, "wacc", [0.09, 0.10, 0.11], "terminal_growth", [0.02, 0.03, 0.04])
    assert grid["values"][1][1] == pytest.approx(value(GROWING, BRIDGE).value_per_share)


def test_monte_carlo_is_reproducible_and_centred() -> None:
    dists = {
        "growth_years_2_5": analysis.Distribution("triangular", 0.02, GROWING.growth_years_2_5, 0.12),
        "target_margin": analysis.Distribution("triangular", 0.10, GROWING.target_margin, 0.25),
    }
    a = analysis.monte_carlo(GROWING, BRIDGE, dists, n=4000, seed=1)
    b = analysis.monte_carlo(GROWING, BRIDGE, dists, n=4000, seed=1)
    assert a["percentiles"] == b["percentiles"]
    base = value(GROWING, BRIDGE).value_per_share
    assert a["percentiles"]["p5"] < base < a["percentiles"]["p95"]


def test_vectorised_engine_matches_scalar() -> None:
    values = analysis.per_share_many(GROWING, BRIDGE, {"target_margin": np.array([0.15, 0.25])})
    for m, v in zip((0.15, 0.25), values, strict=True):
        assert v == pytest.approx(value(GROWING.with_(target_margin=m), BRIDGE).value_per_share)


def test_wacc_building_blocks() -> None:
    assert relever(1.0, 0.5, 0.25) == pytest.approx(1.375)
    assert synthetic_rating(10.0) == ("AAA", 0.004)
    assert synthetic_rating(0.1)[0] == "D"
    coc = cost_of_capital(
        risk_free=0.04, equity_risk_premium=0.05, unlevered_beta=1.0, market_cap=750, debt=250,
        marginal_tax=0.25, ebit=100, interest_expense=10,
    )  # fmt: skip
    beta = 1.0 * (1 + 0.75 * 250 / 750)
    ke = 0.04 + beta * 0.05
    kd = (0.04 + 0.004) * 0.75
    assert coc.wacc == pytest.approx(0.75 * ke + 0.25 * kd)


def test_irr_of_a_doubling_in_five_years() -> None:
    assert lbo.irr([-100, 0, 0, 0, 0, 200]) == pytest.approx(2 ** (1 / 5) - 1, abs=1e-9)


def test_comps_ignore_negative_denominators() -> None:
    peers = [
        comps.Peer("A", "A", 100, 120, 100, 20, 10, 5),
        comps.Peer("B", "B", 100, 150, 100, 30, 15, -5),
    ]
    target = comps.Peer("T", "T", 0, 0, 50, 10, 5, 4)
    out = comps.analyse(target, peers, net_debt=10, shares=10)
    assert out["stats"]["pe"]["n"] == 1
    assert out["implied_per_share"]["ev_ebitda"]["mid"] == pytest.approx((5.5 * 10 - 10) / 10)


def test_track_record_ratios() -> None:
    from equival.core.history import track_record

    history = [
        {"year": "2023-12-31", "revenue": 100.0, "operating_income": 10.0, "pretax_income": 10.0,
         "tax_provision": 2.5, "book_equity": 50.0, "debt": 20.0, "cash": 10.0},
        {"year": "2024-12-31", "revenue": 121.0, "operating_income": 15.0, "pretax_income": 12.0,
         "tax_provision": 3.0, "book_equity": 60.0, "debt": 20.0, "cash": 10.0},
    ]  # fmt: skip
    out = track_record(history)
    r0, r1 = out["rows"]
    assert r0["growth"] is None
    assert r1["growth"] == pytest.approx(0.21)
    assert r1["margin"] == pytest.approx(15 / 121)
    assert r1["sales_to_capital"] == pytest.approx(121 / 70)
    assert r1["roic"] == pytest.approx(15 * 0.75 / 70)
    s = out["summary"]
    assert s["revenue_cagr"] == pytest.approx(0.21)
    assert s["incremental_sales_to_capital"] == pytest.approx(21 / 10)


def test_peer_check_reads_the_quartiles() -> None:
    from equival.core import comps

    target = comps.Peer("T", "Target", 900.0, 0.0, 1_000.0, 150.0, 100.0, 70.0)
    peers = [
        comps.Peer(f"P{i}", f"Peer {i}", 1.0, m * 50.0, 500.0, 70.0, 50.0, 30.0) for i, m in enumerate((6, 7, 8, 9))
    ]
    stats = comps.analyse(target, peers, 0.0, 1.0)["stats"]
    # Our value says 14x EBIT, the market pays 7x for the company, peers 6.75x to 8.25x: a sector view.
    sector = comps.peer_check(1_400.0, 700.0, target, stats)
    assert sector is not None and sector["label"] == "EV / EBIT"
    assert sector["ours"] == 14.0 and sector["market"] == 7.0 and sector["peers_median"] == 7.5
    assert sector["message"].startswith("The whole peer group")
    # The market discounts this company against its peers too.
    assert comps.peer_check(1_400.0, 400.0, target, stats)["message"].startswith("Your value sits above")
    # Inside the peers' range: nothing to say.
    assert comps.peer_check(750.0, 700.0, target, stats)["message"] is None
    below = comps.peer_check(500.0, 700.0, target, stats)
    assert below["message"] == "Your value sits below the peers' lower quartile."


def test_an_operating_loss_gets_a_going_concern_rating_not_a_default() -> None:
    """Damodaran's Ginzu: an operating loss would give D; use 'a low, but going concern rating like BB'."""
    coc = cost_of_capital(
        risk_free=0.04, equity_risk_premium=0.05, unlevered_beta=1.0, market_cap=750, debt=250,
        marginal_tax=0.25, ebit=-50, interest_expense=10,
    )  # fmt: skip
    assert coc.rating.startswith("BB ")
    assert coc.pre_tax_cost_of_debt == pytest.approx(0.04 + synthetic_rating(2.0)[1])
