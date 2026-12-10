"""Defaults, provenance, and the Excel export recalculated by an independent engine."""

import io
import tempfile
from pathlib import Path

import formulas
import openpyxl
import pytest

from equival.build import build, lbo_case
from equival.core import lbo
from equival.core.provenance import Source
from equival.data.yahoo import Snapshot
from equival.report.excel import workbook


def test_every_assumption_has_a_source(snap: Snapshot) -> None:
    case = build(snap)
    for key, s in case.assumptions.items():
        assert s.note, f"{key} has no note"
        assert s.source in Source


def test_defaults_follow_the_stated_rules(snap: Snapshot) -> None:
    case = build(snap)
    a = case.assumptions
    assert a["growth_next_year"].value == pytest.approx(0.06)
    assert a["growth_next_year"].source == Source.MARKET
    assert a["target_margin"].value == pytest.approx(0.15)
    assert a["terminal_growth"].value == pytest.approx(0.04)
    assert a["invested_capital"].value == pytest.approx(5_000 + 3_000 - 800)
    assert a["effective_tax"].value == pytest.approx(300 / 1_350)
    assert a["marginal_tax"].source == Source.REFERENCE
    assert case.industry == "Machinery"
    assert a["wacc_terminal"].value <= a["wacc_initial"].value + 1e-12


def test_overrides_are_marked_as_yours(snap: Snapshot) -> None:
    case = build(snap, {"growth_years_2_5": 0.12, "risk_free": 0.03})
    assert case.assumptions["growth_years_2_5"].source == Source.USER
    assert case.drivers.growth_years_2_5 == pytest.approx(0.12)
    # The cost of capital is rebuilt from the new risk-free rate.
    assert case.cost_of_capital.risk_free == pytest.approx(0.03)


def _recalculate(data: bytes) -> float:
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "model.xlsx"
        path.write_bytes(data)
        solution = formulas.ExcelModel().loads(str(path)).finish().calculate()
    cell = next(v for k, v in solution.items() if k.upper().endswith("VALUATION'!B15"))
    return float(cell.value[0, 0])


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"nol": 2_000.0, "probability_of_failure": 0.1, "mid_year": 1, "growth_next_year": 0.3},
        {"wacc_initial": 0.11, "target_margin": 0.25, "margin_convergence_year": 3},
    ],
)
def test_excel_lands_on_the_same_value(snap: Snapshot, overrides: dict[str, float]) -> None:
    case = build(snap, overrides)
    assert _recalculate(workbook(case)) == pytest.approx(case.valuation().value_per_share, rel=1e-9)


def test_excel_inputs_carry_their_source(snap: Snapshot) -> None:
    wb = openpyxl.load_workbook(io.BytesIO(workbook(build(snap))))
    ws = wb["Inputs"]
    rows = {ws.cell(r, 1).value: (ws.cell(r, 3).value, ws.cell(r, 4).value) for r in range(5, ws.max_row + 1)}
    assert rows["Revenue, last twelve months"][0] == "reported"
    assert "Damodaran" in rows["Mature equity risk premium"][1]


def test_lbo_on_the_dcf_story(snap: Snapshot) -> None:
    inputs, assumptions = lbo_case(build(snap))
    result = lbo.run(inputs)
    assert result.irr is not None
    gain = result.exit["equity"] - result.sources["sponsor_equity"]
    parts = sum(
        result.exit[k]
        for k in (
            "bridge_ebitda_growth",
            "bridge_multiple",
            "bridge_deleveraging",
            "bridge_fees_and_other",
        )
    )
    assert parts == pytest.approx(gain)
    assert assumptions["entry_multiple"].source == Source.MARKET
