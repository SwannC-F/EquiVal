"""A company invented for the tests, so that nothing here touches the network."""

import tempfile
from collections.abc import Callable
from datetime import date
from pathlib import Path

import formulas
import pytest

from equival import build as build_module
from equival.core.provenance import Source, Sourced
from equival.data import sec
from equival.data.yahoo import Snapshot


def _r(v: float, note: str = "fixture") -> Sourced:
    return Sourced(v, Source.REPORTED, note)


@pytest.fixture
def snap() -> Snapshot:
    return Snapshot(
        ticker="TEST",
        name="Test Industries",
        currency="USD",
        financial_currency="USD",
        country="United States",
        sector="Industrials",
        industry="Electrical Equipment & Parts",
        summary="",
        as_of="2026-09-30",
        fields={
            "revenue": _r(10_000.0),
            "operating_income": _r(1_500.0),
            "interest_expense": _r(150.0),
            "tax_provision": _r(300.0),
            "pretax_income": _r(1_350.0),
            "net_income": _r(1_050.0),
            "ebitda": _r(2_000.0),
            "debt": _r(3_000.0),
            "cash": _r(800.0),
            "book_equity": _r(5_000.0),
            "da": _r(500.0),
            "capex": _r(-600.0),
            "price": Sourced(50.0, Source.MARKET, "fixture"),
            "shares": Sourced(400.0, Source.MARKET, "fixture"),
        },
        history=[
            {"year": "2023-09-30", "revenue": 8_000.0},
            {"year": "2024-09-30", "revenue": 8_800.0},
            {"year": "2025-09-30", "revenue": 9_400.0},
            {"year": "2026-09-30", "revenue": 10_000.0},
        ],
        estimates={"0y": {"growth": 0.06, "analysts": 12}, "+1y": {"growth": 0.05, "analysts": 10}},
    )


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EDGAR_IDENTITY", raising=False)  # no SEC calls unless a test asks for them
    monkeypatch.setattr(sec, "_today", lambda: date(2026, 12, 15))  # the fixture's accounts run to 2026-09-30
    monkeypatch.setattr(build_module, "risk_free", lambda cur: Sourced(0.04, Source.MARKET, "fixture"))
    monkeypatch.setattr(build_module, "fx_rate", lambda a, b: Sourced(1.0, Source.DEFAULT, "fixture"))


Recalc = Callable[[bytes], float]


def _recalculate(data: bytes) -> float:
    """Recalculate a workbook with an engine independent of Excel and return the value per share."""
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "model.xlsx"
        path.write_bytes(data)
        solution = formulas.ExcelModel().loads(str(path)).finish().calculate()
    cell = next(v for k, v in solution.items() if k.upper().endswith("VALUATION'!B15"))
    return float(cell.value[0, 0])


@pytest.fixture
def recalculate() -> Recalc:
    return _recalculate
