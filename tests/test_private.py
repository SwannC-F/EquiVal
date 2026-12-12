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


def _filled_template(values: dict[str, Any], history: list[tuple[Any, float, float]], unit: str = "millions") -> bytes:
    import io

    from openpyxl import load_workbook

    from equival.report.template import write_template

    ref = reference()
    wb = load_workbook(io.BytesIO(write_template(list(ref["industries"]), list(ref["country"]["crp"]))))
    for row in wb["Company"].iter_rows(min_row=1, max_col=4):
        key = row[3].value
        if key == "unit":
            row[1].value = unit
        elif key in values:
            row[1].value = values[key]
    for i, (year, revenue, ebit) in enumerate(history):
        for col, v in enumerate((year, revenue, ebit), start=1):
            wb["History"].cell(5 + i, col, v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_template_round_trips_through_the_import() -> None:
    import base64

    values = {"name": "Atelier Exemple", "country": "France", "industry": "Computer Services", "revenue": 50,
              "operating_income": 6, "depreciation": 1.5, "debt": 10, "cash": 4, "leases": 3,
              "asking_enterprise_value": 60}  # fmt: skip
    data = _filled_template(values, [(2023, 44, 5), (2024.0, 47, 5.5)])
    c = TestClient(app)
    assert c.get("/api/template").status_code == 200
    out = c.post("/api/import", json={"file": base64.b64encode(data).decode()}).json()
    sheet = out["company"]
    assert out["unit"] == "millions" and sheet["revenue"] == 50e6 and sheet["asking_enterprise_value"] == 60e6
    assert [h["year"] for h in sheet["history"]] == ["2023", "2024"]  # a year typed as a number stays a year
    assert sheet["history"][1]["revenue"] == 47e6
    assert c.post("/api/value", json={"company": sheet}).status_code == 200


def test_import_explains_what_is_wrong() -> None:
    import base64

    c = TestClient(app)

    def imported(data: bytes) -> str:
        r = c.post("/api/import", json={"file": base64.b64encode(data).decode()})
        assert r.status_code == 422
        return str(r.json()["detail"])

    base = {"name": "X", "country": "France", "industry": "Computer Services", "revenue": 50, "operating_income": 6,
            "debt": 10, "cash": 4}  # fmt: skip
    assert "not a number" in imported(_filled_template({**base, "revenue": "fifty"}, []))
    assert "does not add up" in imported(_filled_template({k: v for k, v in base.items() if k != "debt"}, []))
    assert "date and its revenue" in imported(_filled_template(base, [(None, 40, 4)]))
    assert "not an Excel workbook" in imported(b"plain text")


FULL: dict[str, Any] = {
    **SHEET,
    "non_recurring": 1.5e6,
    "other_debt_like": 4e6,
    "tax_losses": 3e6,
    "receivables": 12e6,
    "inventory": 3e6,
    "payables": 5e6,
    "plan": [
        {"year": "2027", "revenue": 60e6, "operating_income": 8.4e6},
        {"year": "2026", "revenue": 55e6, "operating_income": 7.2e6},
        {"year": "2028", "revenue": 66e6, "operating_income": 9.9e6},
    ],
}


def test_business_plan_sets_growth_and_margin() -> None:
    a = build(PrivateCompany(**FULL).to_snapshot()).assumptions
    assert a["growth_next_year"].value == pytest.approx(55 / 50 - 1)
    assert a["growth_years_2_5"].value == pytest.approx((66 / 55) ** 0.5 - 1)
    assert a["target_margin"].value == pytest.approx(9.9 / 66)
    assert a["margin_convergence_year"].value == 3
    for k in ("growth_next_year", "growth_years_2_5", "target_margin"):
        assert a[k].source == Source.USER and "business plan" in a[k].note


def test_one_offs_other_debts_and_tax_losses() -> None:
    sheet = PrivateCompany(**{**FULL, "asking_enterprise_value": 60e6})
    case = build(sheet.to_snapshot())
    a = case.assumptions
    assert a["operating_income"].value == 7.5e6 and "one-off" in a["operating_income"].note
    assert a["debt"].value == 14e6 and "owed like debt" in a["debt"].note
    assert a["nol"].value == 3e6
    assert case.valuation().price == pytest.approx(60e6 - 14e6 + 4e6)  # the asking price nets the other debts too
    inputs, _ = lbo_case(case, {})
    assert inputs.entry_multiple == pytest.approx(60e6 / (7.5e6 + 1.5e6), rel=1e-3)


def test_working_capital_comes_from_the_balance_sheet(snap: Any) -> None:
    from dataclasses import replace

    from equival.core.provenance import Sourced

    _, a = lbo_case(build(PrivateCompany(**FULL).to_snapshot()), {})
    assert a["nwc_pct_change_revenue"].value == pytest.approx((12 + 3 - 5) / 50)
    assert a["nwc_pct_change_revenue"].source == Source.USER
    _, a = lbo_case(build(PrivateCompany(**SHEET).to_snapshot()), {})
    assert a["nwc_pct_change_revenue"].source == Source.DEFAULT  # nothing entered: the 10 % convention
    listed = {**snap.fields, "receivables": Sourced(1_500.0, Source.REPORTED, "fixture"),
              "inventory": Sourced(1_000.0, Source.REPORTED, "fixture"),
              "payables": Sourced(800.0, Source.REPORTED, "fixture")}  # fmt: skip
    _, a = lbo_case(build(replace(snap, fields=listed)), {})
    assert a["nwc_pct_change_revenue"].value == pytest.approx(1_700 / 10_000)
    assert a["nwc_pct_change_revenue"].source == Source.DERIVED
    odd = {**listed, "inventory": Sourced(9_000.0, Source.REPORTED, "fixture")}
    _, a = lbo_case(build(replace(snap, fields=odd)), {})
    assert a["nwc_pct_change_revenue"].value == 0.60 and "bounded" in a["nwc_pct_change_revenue"].note


def test_template_carries_the_business_plan() -> None:
    import base64
    import io

    from openpyxl import load_workbook

    data = _filled_template(
        {"name": "X", "country": "France", "industry": "Computer Services", "revenue": 50, "operating_income": 6,
         "debt": 10, "cash": 4, "other_debt_like": 2, "receivables": 12, "non_recurring": 1},
        [(2024, 47, 5.5)],
    )  # fmt: skip
    wb = load_workbook(io.BytesIO(data))
    for i, (y, rv, oi) in enumerate([(2026, 55, 7.2), (2027, 60, 8.4)]):
        for c, v in enumerate((y, rv, oi), start=1):
            wb["Business plan"].cell(5 + i, c, v)
    buf = io.BytesIO()
    wb.save(buf)
    sheet = (
        TestClient(app).post("/api/import", json={"file": base64.b64encode(buf.getvalue()).decode()}).json()["company"]
    )
    assert [p["year"] for p in sheet["plan"]] == ["2026", "2027"] and sheet["plan"][1]["operating_income"] == 8.4e6
    assert sheet["other_debt_like"] == 2e6 and sheet["receivables"] == 12e6 and sheet["non_recurring"] == 1e6
