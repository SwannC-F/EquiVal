"""Bear and bull stories: edges from the data, the user's edits on top, values in order."""

from dataclasses import replace

import pytest

from equival.build import SCENARIO_DRIVERS, build, scenarios
from equival.core import analysis
from equival.core.provenance import Source
from equival.data.yahoo import Snapshot


@pytest.fixture
def rich(snap: Snapshot) -> Snapshot:
    """The test company with analyst ranges and four years of margins."""
    estimates = {
        "0y": {"growth": 0.06, "growth_low": 0.02, "growth_high": 0.09, "analysts": 12},
        "+1y": {"growth": 0.05, "growth_low": 0.01, "growth_high": 0.40, "analysts": 10},
    }
    margins = (0.12, 0.18, 0.14, 0.15)
    history = [
        {**h, "operating_income": h["revenue"] * m, "book_equity": 5_000.0, "debt": 3_000.0, "cash": 800.0}
        for h, m in zip(snap.history, margins, strict=True)
    ]
    return replace(snap, estimates=estimates, history=history)


def test_edges_come_from_the_data(rich: Snapshot) -> None:
    s = scenarios(build(rich))["drivers"]
    assert s["growth_next_year"]["bear"]["value"] == pytest.approx(0.02)
    assert s["growth_next_year"]["bear"]["source"] == Source.MARKET
    # The highest estimate is capped like the base case.
    assert s["growth_years_2_5"]["bull"]["value"] == pytest.approx(0.25)
    assert "capped" in s["growth_years_2_5"]["bull"]["note"]
    assert s["target_margin"]["bull"]["value"] == pytest.approx(0.18)
    assert s["target_margin"]["bull"]["source"] == Source.DERIVED
    for key in SCENARIO_DRIVERS:
        assert s[key]["bear"]["value"] <= s[key]["base"] <= s[key]["bull"]["value"]


def test_without_data_the_fallback_says_so(snap: Snapshot) -> None:
    margin = scenarios(build(snap))["drivers"]["target_margin"]
    assert margin["bear"]["source"] == Source.DEFAULT
    assert margin["bear"]["note"].startswith("no data")


def test_values_are_in_order_and_edits_are_yours(rich: Snapshot) -> None:
    case = build(rich)
    out = scenarios(case, {"bull.target_margin": 0.30})
    v = {k: out["values"][k]["value_per_share"] for k in ("bear", "base", "bull")}
    assert v["bear"] < v["base"] < v["bull"]
    assert out["drivers"]["target_margin"]["bull"]["source"] == Source.USER
    assert v["base"] == pytest.approx(case.valuation().value_per_share)


def test_monte_carlo_stays_between_the_stories(rich: Snapshot) -> None:
    case = build(rich)
    out = scenarios(case)
    mc = analysis.monte_carlo(case.drivers, case.bridge, analysis.scenario_distributions(out["drivers"]), n=4000)
    assert out["values"]["bear"]["value_per_share"] <= mc["percentiles"]["p5"]
    assert mc["percentiles"]["p95"] <= out["values"]["bull"]["value_per_share"]


def test_scenarios_sheet_in_the_export(rich: Snapshot) -> None:
    import io

    import openpyxl

    from equival.report.excel import workbook

    case = build(rich)
    out = scenarios(case, {"bull.target_margin": 0.30})
    ws = openpyxl.load_workbook(io.BytesIO(workbook(case, stories=out)))["Scenarios"]
    labels = [ws.cell(r, 1).value for r in range(5, 10)]
    assert labels[:4] == [
        "Revenue growth, next year",
        "Revenue growth, years 2-5",
        "Target operating margin",
        "Sales to capital",
    ]
    assert ws.cell(7, 5).value == pytest.approx(0.30)
    assert str(ws.cell(7, 6).value).startswith("user")
    assert ws.cell(9, 5).value == pytest.approx(out["values"]["bull"]["value_per_share"])
