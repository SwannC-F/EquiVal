"""A private company: entered by hand, valued with the same engine, weighed on its industry's debt mix."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from equival.api.main import app
from equival.build import build, lbo_case
from equival.core.provenance import Source
from equival.core.wacc import reference
from equival.data.private import PrivateCompany

SHEET: dict[str, Any] = {
    "name": "Atelier Exemple",
    "country": "France",
    "industry": "Computer Services",
    "currency": "eur",
    "as_of": "2025-12-31",
    "revenue": 50e6,
    "operating_income": 6e6,
    "depreciation": 1.5e6,
    "capex": 1.8e6,
    "interest_expense": 0.4e6,
    "pretax_income": 5.6e6,
    "tax_provision": 1.4e6,
    "debt": 10e6,
    "cash": 4e6,
    "leases": 3e6,
    "book_equity": 20e6,
    "history": [
        {"year": "2023-12-31", "revenue": 44e6, "operating_income": 5e6},
        {"year": "2022-12-31", "revenue": 40e6, "operating_income": 4.4e6},
        {"year": "2024-12-31", "revenue": 47e6, "operating_income": 5.5e6},
    ],
}


def test_sheet_becomes_a_snapshot_of_entered_figures() -> None:
    snap = PrivateCompany(**SHEET).to_snapshot()
    assert snap.private and snap.ticker == "" and snap.currency == "EUR"
    assert snap.fields["revenue"].source == Source.USER
    assert snap.fields["capex"].value == -1.8e6  # stored as an outflow, as Yahoo gives it
    assert snap.fields["shares"].value == 1.0 and "price" not in snap.fields
    assert [h["year"][:4] for h in snap.history] == ["2022", "2023", "2024", "2025"]


def test_sheet_rejects_what_cannot_be_right() -> None:
    with pytest.raises(ValidationError):
        PrivateCompany(**{**SHEET, "leases": 12e6})  # leases above total debt
    with pytest.raises(ValidationError):
        PrivateCompany(**{**SHEET, "revenue": 0})
    with pytest.raises(ValueError):
        PrivateCompany(**{**SHEET, "asking_enterprise_value": 5e6}).to_snapshot()  # below net debt


def test_private_company_uses_its_industry_debt_mix_and_its_record() -> None:
    case = build(PrivateCompany(**SHEET).to_snapshot())
    a, coc = case.assumptions, case.cost_of_capital
    assert case.industry == "Computer Services"
    de = reference()["industries"]["Computer Services"]["de_ratio"]
    assert coc.debt_weight == pytest.approx(de / (1 + de))
    assert "average debt mix" in a["wacc_initial"].note
    assert a["growth_next_year"].value == pytest.approx((50 / 40) ** (1 / 3) - 1)
    assert "CAGR" in a["growth_next_year"].note
    v = case.valuation()
    assert v.price is None and v.upside is None and v.value_per_share > 0  # one "share" = the whole equity


def test_asking_price_takes_the_place_of_the_market_price() -> None:
    sheet = PrivateCompany(**{**SHEET, "asking_enterprise_value": 60e6})
    case = build(sheet.to_snapshot())
    v = case.valuation()
    assert v.price == pytest.approx(60e6 - 10e6 + 4e6)
    assert v.upside == pytest.approx(v.value_per_share / v.price - 1)
    inputs, assumptions = lbo_case(case, {})
    ebitda = 6e6 + 1.5e6
    assert inputs.entry_multiple == pytest.approx(60e6 / ebitda, rel=1e-3)
    assert assumptions["entry_multiple"].source == Source.USER


def test_without_a_price_the_buyout_enters_at_the_dcf_value() -> None:
    case = build(PrivateCompany(**SHEET).to_snapshot())
    _, assumptions = lbo_case(case, {})
    assert assumptions["entry_multiple"].source == Source.DERIVED
    assert "DCF value" in assumptions["entry_multiple"].note


def test_api_values_a_company_sheet_end_to_end() -> None:
    c = TestClient(app)
    body = {"company": SHEET}
    assert c.post("/api/value", json=body).status_code == 200
    for path in ("/api/scenarios", "/api/lbo", "/api/comps"):
        assert c.post(path, json=body).status_code == 200, path
    priced = {"company": {**SHEET, "asking_enterprise_value": 60e6}}
    assert c.post("/api/reverse", json={**priced, "solve_for": "growth"}).status_code == 200
    export = c.post("/api/export", json=body)
    assert export.status_code == 200 and "EquiVal_Atelier_Exemple" in export.headers["content-disposition"]
    assert c.post("/api/value", json={"company": {**SHEET, "industry": "Nope"}}).status_code == 422
    assert c.post("/api/value", json={"ticker": "MC.PA", "company": SHEET}).status_code == 422
    assert c.post("/api/value", json={}).status_code == 422


def test_private_sheets_are_never_listed_as_recent(monkeypatch: pytest.MonkeyPatch) -> None:
    from equival.data import store

    seen: list[Any] = []
    monkeypatch.setattr(store, "remember", seen.append)
    TestClient(app).post("/api/value", json={"company": {**SHEET, "asking_enterprise_value": 60e6}})
    assert seen == []


def test_private_workbook_recalculates_to_the_engine(recalculate: Any) -> None:
    from equival.build import scenarios
    from equival.report.excel import workbook

    for sheet in (SHEET, {**SHEET, "asking_enterprise_value": 60e6}):
        case = build(PrivateCompany(**sheet).to_snapshot())
        data = workbook(case, None, scenarios(case, {}))
        assert recalculate(data) == pytest.approx(case.valuation().value_per_share, rel=1e-6)
