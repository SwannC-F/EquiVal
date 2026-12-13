"""The DCF engine against cases worked out by hand."""

import math

import pytest

from equival.core.dcf import Bridge, Drivers, ModelError, value

FLAT = Drivers(
    revenue=100.0,
    operating_income=20.0,
    invested_capital=150.0,
    growth_next_year=0.0,
    growth_years_2_5=0.0,
    target_margin=0.20,
    sales_to_capital_1_5=2.0,
    sales_to_capital_6_10=2.0,
    effective_tax=0.25,
    marginal_tax=0.25,
    wacc_initial=0.10,
    wacc_terminal=0.10,
    terminal_growth=0.0,
    terminal_roic=0.10,
)
BRIDGE = Bridge(debt=30.0, cash=10.0, shares=10.0, price=12.0)


def test_no_growth_is_a_perpetuity() -> None:
    # 20 of operating income taxed at 25 % = 15 a year, forever, at 10 %: 150.
    v = value(FLAT, BRIDGE)
    assert v.operating_value == pytest.approx(150.0)
    assert v.equity_value == pytest.approx(150 - 30 + 10)
    assert v.value_per_share == pytest.approx(13.0)
    assert v.upside == pytest.approx(13 / 12 - 1)


def test_growth_at_roic_equal_to_wacc_adds_no_value() -> None:
    # In stable growth, a return on new capital equal to the cost of capital makes the terminal
    # value that of a company that stops growing: NOPAT / r. Reinvestment eats what growth earns.
    t = value(FLAT.with_(terminal_growth=0.03), BRIDGE).terminal
    assert t["terminal_value"] == pytest.approx(t["t_nopat"] / 0.10)


def test_year_one_by_hand() -> None:
    d = FLAT.with_(growth_next_year=0.10, growth_years_2_5=0.10, target_margin=0.30, margin_convergence_year=2)
    y = value(d, BRIDGE).years
    revenue = 110.0
    margin = 0.20  # year 1 keeps today's margin, as in Damodaran's spreadsheet
    ebit = revenue * margin
    nopat = ebit * 0.75
    reinvestment = (revenue * 1.10 - revenue) / 2.0  # Ginzu's lag: year 1 pays for year 2's growth
    assert y["revenue"][0] == pytest.approx(revenue)
    assert y["margin"][0] == pytest.approx(margin)
    assert y["fcff"][0] == pytest.approx(nopat - reinvestment)
    assert y["pv_fcff"][0] == pytest.approx((nopat - reinvestment) / 1.10)
    assert y["margin"][1] == pytest.approx(0.30)  # reached in the convergence year
    assert y["margin"][4] == pytest.approx(0.30)


def test_growth_fades_to_stable_by_year_ten() -> None:
    d = FLAT.with_(growth_next_year=0.20, growth_years_2_5=0.15, terminal_growth=0.03, wacc_terminal=0.09)
    g = value(d, BRIDGE).years["growth"]
    assert g[0] == pytest.approx(0.20)
    assert g[1:5] == pytest.approx([0.15] * 4)
    assert g[5] == pytest.approx(0.15 - 0.12 * 1 / 5)
    assert g[9] == pytest.approx(0.03)


def test_losses_are_carried_forward_before_tax() -> None:
    d = FLAT.with_(nol=50.0)
    y = value(d, BRIDGE).years
    # 20 of profit a year uses 20 of the 50 of losses: no tax for two years, then half a year's tax.
    assert y["taxes"][:3] == pytest.approx([0.0, 0.0, 10 * 0.25])
    assert y["taxes"][3] == pytest.approx(5.0)


def test_failure_probability() -> None:
    d = FLAT.with_(probability_of_failure=0.2, distress_proceeds=0.5)
    v = value(d, BRIDGE)
    assert v.operating_value_after_failure == pytest.approx(150 * 0.8 + 150 * 0.5 * 0.2)


def test_mid_year_raises_value_by_half_a_year_of_discounting() -> None:
    mid = value(FLAT.with_(mid_year=True), BRIDGE)
    end = value(FLAT, BRIDGE)
    assert mid.pv_cash_flows == pytest.approx(end.pv_cash_flows * math.sqrt(1.10))
    assert mid.pv_terminal_value == pytest.approx(end.pv_terminal_value)


def test_refuses_growth_above_cost_of_capital() -> None:
    with pytest.raises(ModelError):
        value(FLAT.with_(terminal_growth=0.11), BRIDGE)


def test_flags_terminal_growth_above_riskfree() -> None:
    v = value(FLAT.with_(terminal_growth=0.05, terminal_roic=0.10), BRIDGE, risk_free=0.04)
    assert any(c["code"] == "growth_above_riskfree" for c in v.checks)


def test_damodarans_own_spreadsheet_example() -> None:
    """The example shipped in fcffsimpleginzu.xlsx (Almarai, inputs and cached output, January 2026 file):
    the engine gives his value per share to the cent, year by year."""
    d = Drivers(
        revenue=21765.4, operating_income=3060.9, invested_capital=10667.8 + 45063 - 19000,
        growth_next_year=0.05, growth_years_2_5=0.05, target_margin=0.14063146094259696,
        sales_to_capital_1_5=1.7085376710318929, sales_to_capital_6_10=1.7085376710318929,
        effective_tax=0.175, marginal_tax=0.25, wacc_initial=0.070550157406465405, wacc_terminal=0.0881,
        terminal_growth=0.0458, terminal_roic=0.0881,
    )  # fmt: skip
    b = Bridge(debt=45063, cash=19000, shares=4315, price=72.28, minority_interest=1558, non_operating_assets=21119)
    v = value(d, b)
    ginzu_fcff = [
        1982.6967,
        2081.8316,
        2185.9231,
        2295.2193,
        2423.6377,
        2495.6332,
        2566.7934,
        2636.8891,
        2705.6832,
        2755.7086,
    ]
    assert list(v.years["fcff"]) == pytest.approx(ginzu_fcff, abs=1e-3)
    assert v.pv_terminal_value == pytest.approx(21122.991836222696)
    assert v.value_per_share == pytest.approx(7.1878402700621136, rel=1e-12)
