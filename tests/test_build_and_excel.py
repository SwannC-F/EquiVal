"""Defaults, provenance, and the Excel export recalculated by an independent engine."""

import io
from collections.abc import Callable
from dataclasses import replace

import openpyxl
import pytest

from equival.build import build, lbo_case, reference
from equival.core import lbo
from equival.core.provenance import Source, Sourced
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
    assert case.industry == "Electrical Equipment"
    assert a["wacc_terminal"].value <= a["wacc_initial"].value + 1e-12


def test_overrides_are_marked_as_yours(snap: Snapshot) -> None:
    case = build(snap, {"growth_years_2_5": 0.12, "risk_free": 0.03})
    assert case.assumptions["growth_years_2_5"].source == Source.USER
    assert case.drivers.growth_years_2_5 == pytest.approx(0.12)
    # The cost of capital is rebuilt from the new risk-free rate.
    assert case.cost_of_capital.risk_free == pytest.approx(0.03)


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"nol": 2_000.0, "probability_of_failure": 0.1, "mid_year": 1, "growth_next_year": 0.3},
        {"wacc_initial": 0.11, "target_margin": 0.25, "margin_convergence_year": 3},
    ],
)
def test_excel_lands_on_the_same_value(
    snap: Snapshot, overrides: dict[str, float], recalculate: Callable[[bytes], float]
) -> None:
    case = build(snap, overrides)
    assert recalculate(workbook(case)) == pytest.approx(case.valuation().value_per_share, rel=1e-9)


def test_excel_inputs_carry_their_source(snap: Snapshot) -> None:
    ws = openpyxl.load_workbook(io.BytesIO(workbook(build(snap))))["Inputs"]
    found = {
        ws.cell(r, c).value: (ws.cell(r, c + 2).value, ws.cell(r, c + 1).comment)
        for c in (1, 5, 9)
        for r in range(6, ws.max_row + 1)
        if ws.cell(r, c).value
    }
    assert found["Revenue, last twelve months"][0] == "reported"
    assert "Damodaran" in found["Mature equity risk premium"][1].text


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


def test_steady_sales_to_capital_is_the_companys_own(snap: Snapshot) -> None:
    from dataclasses import replace

    # Revenue 8,000 to 10,000 on 650 to 800 of capital: about 12.5 every year, far above any industry.
    history = [
        {**h, "book_equity": h["revenue"] / 12.5 - 2_200.0, "debt": 3_000.0, "cash": 800.0} for h in snap.history
    ]
    a = build(replace(snap, history=history)).assumptions["sales_to_capital_1_5"]
    assert a.value == pytest.approx(12.5)
    assert a.note.startswith("average revenue / invested capital")


def _solve(data: bytes) -> tuple[dict[str, object], openpyxl.Workbook]:
    """Recalculate a workbook with the `formulas` engine; cells are keyed 'SHEET!A1' in upper case."""
    import tempfile
    from pathlib import Path

    import formulas

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "model.xlsx"
        path.write_bytes(data)
        solution = formulas.ExcelModel().loads(str(path)).finish().calculate()
    cells = {
        k.split("]", 1)[-1].replace("'", "").upper(): v.value[0, 0]
        for k, v in solution.items()
        if "!" in k and ":" not in k
    }
    return cells, openpyxl.load_workbook(io.BytesIO(data))


def _named(cells: dict[str, object], wb: openpyxl.Workbook, name: str) -> object:
    sheet, ref = wb.defined_names[name].attr_text.split("!")
    return cells[f"{sheet.strip(chr(39))}!{ref.replace('$', '')}".upper()]


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"periods_per_year": 1.0},
        {"entry_multiple": 12.0, "exit_multiple": 10.0, "senior_multiple": 5.5, "cash_sweep": 0.5},
        {"max_leverage": 4.0, "min_dscr": 1.6, "senior_amortisation": 0.15, "years": 7},
        # Heavy debt and a tight revolver: the revolver is drawn, then exhausted.
        {"senior_multiple": 6.5, "sub_multiple": 2.0, "senior_amortisation": 0.12, "revolver_multiple": 0.3},
    ],
)
def test_excel_lbo_lands_on_the_same_returns(snap: Snapshot, overrides: dict[str, float]) -> None:
    case = build(snap)
    inputs, _ = lbo_case(case, overrides)
    result = lbo.run(inputs)
    cells, wb = _solve(workbook(case, lbo_overrides=overrides))
    assert float(_named(cells, wb, "LBO_Equity0")) == pytest.approx(result.sources["sponsor_equity"], rel=1e-9)
    assert float(_named(cells, wb, "LBO_ExitEquity")) == pytest.approx(result.exit["equity"], rel=1e-9)
    assert float(_named(cells, wb, "LBO_MOIC")) == pytest.approx(result.moic, rel=1e-9)
    assert float(_named(cells, wb, "LBO_IRR")) == pytest.approx(result.irr, abs=1e-9)
    # The schedule: same revolver path, and every covenant cell says what the Python engine found.
    ws = wb["Debt schedule"]
    labels = {ws.cell(r, 1).value: r for r in range(1, ws.max_row + 1)}
    header = labels["Revenue"] - 1
    # The sheet heads its periods with calendar years (Q1 2027E); the engine counts them (Year 1 Q1).
    heads = [c for c in range(3, ws.max_column + 1) if ws.cell(header, c).value]
    assert len(heads) == len(result.periods["label"])
    cols = dict(zip(result.periods["label"], heads, strict=True))
    for k, label in enumerate(result.periods["label"]):
        col = openpyxl.utils.get_column_letter(cols[label])
        got = float(cells[f"DEBT SCHEDULE!{col}{labels['Revolver, end']}"])
        assert got == pytest.approx(result.periods["revolver_end"][k], rel=1e-9, abs=1e-6)
    found = {
        (label, kind)
        for kind, row in (("leverage", "Covenant: leverage"), ("dscr", "Covenant: debt service"))
        for label, c in cols.items()
        if cells[f"DEBT SCHEDULE!{openpyxl.utils.get_column_letter(c)}{labels[row]}"] == "Breach"
    }
    assert found == {(b["period"], b["covenant"]) for b in result.covenants["breaches"]}


def test_the_revolver_covers_a_short_quarter_then_is_repaid(snap: Snapshot) -> None:
    case = build(snap)
    # A fast amortisation: cash runs short while the senior debt is repaid, then the revolver is paid back.
    heavy = {"senior_multiple": 4.0, "senior_amortisation": 0.25}
    tight, _ = lbo_case(case, {**heavy, "revolver_multiple": 10.0})
    r = lbo.run(tight)
    drawn = r.periods["revolver_end"]
    assert max(drawn) > 0, "a heavy structure needs the revolver"
    assert min(r.periods["cash_end"]) >= -1e-6, "the revolver keeps cash at the minimum"
    assert drawn[-1] < max(drawn), "and is repaid from later cash"
    none, _ = lbo_case(
        case, {"senior_multiple": 6.5, "sub_multiple": 2.0, "senior_amortisation": 0.12, "revolver_multiple": 0.0}
    )
    assert min(lbo.run(none).periods["cash_end"]) < 0


def test_quarterly_and_annual_runs_agree_on_the_operating_case(snap: Snapshot) -> None:
    case = build(snap)
    q = lbo.run(lbo_case(case)[0])
    a = lbo.run(lbo_case(case, {"periods_per_year": 1.0})[0])
    assert q.exit["ebitda"] == pytest.approx(a.exit["ebitda"], rel=1e-12)
    assert sum(q.years["revenue"]) == pytest.approx(sum(a.years["revenue"]), rel=1e-12)
    assert len(q.periods["label"]) == 4 * len(a.periods["label"])
    # Paying down debt every quarter saves interest: a quarterly model returns a little more.
    assert q.irr is not None and a.irr is not None and q.irr >= a.irr - 1e-9


def test_lbo_stories_order_the_returns(snap: Snapshot) -> None:
    from equival.build import lbo_stories

    s = lbo_stories(build(snap))
    assert s["bear"]["irr"] <= s["base"]["irr"] <= s["bull"]["irr"]


def test_display_scale_changes_formats_not_values(snap: Snapshot) -> None:
    case = build(snap)
    for scale, fmt in (("millions", ",,"), ("thousands", ",;"), ("units", "#,##0;")):
        wb = openpyxl.load_workbook(io.BytesIO(workbook(case, scale=scale)))
        cell = wb["Inputs"]["B6"]  # revenue
        assert cell.value == pytest.approx(10_000.0)
        assert fmt in cell.number_format


def test_tight_covenants_are_reported(snap: Snapshot) -> None:
    inputs, _ = lbo_case(build(snap), {"max_leverage": 3.0, "min_dscr": 5.0})
    result = lbo.run(inputs)
    assert {b["covenant"] for b in result.covenants["breaches"]} == {"leverage", "dscr"}
    assert any("covenant breached" in c for c in result.checks)
    loose = lbo.run(lbo_case(build(snap), {"max_leverage": 100.0, "min_dscr": 0.0})[0])
    assert loose.covenants["breaches"] == []


def test_the_workbook_is_dressed_like_a_bankers_model(snap: Snapshot) -> None:
    case = build(snap)
    data = workbook(case)
    wb = openpyxl.load_workbook(io.BytesIO(data))
    assert wb.sheetnames[0] == "Cover"
    assert all(not ws.sheet_view.showGridLines for ws in wb.worksheets)
    # Blue inputs, green links to another sheet, black formulas.
    assert wb["Inputs"]["B6"].font.color.rgb.endswith("0000FF")
    debt = next(r for r in range(1, 30) if wb["Cost of capital"].cell(r, 1).value == "Debt")
    assert wb["Cost of capital"].cell(debt, 2).font.color.rgb.endswith("008000")
    assert wb["DCF"]["D5"].font.color.rgb.endswith("000000")
    # Calendar years over the forecast, and every check passes once Excel recalculates.
    assert wb["DCF"]["C3"].value.endswith("E")
    cells, _ = _solve(data)
    for name in ("Check_Valuation", "Check_LBO", "Check_Schedule"):
        assert _named(cells, wb, name) == "OK"
    cover = wb["Cover"]
    row = next(r for r in range(1, 80) if cover.cell(r, 2).value == "All checks")
    assert cells[f"COVER!C{row}"] == "OK"


def _flat_last_year(snap: Snapshot) -> Snapshot:
    """The fixture, with revenue flat in the last reported year (+1 %) and analysts at 3.5 % then 9 %."""
    from dataclasses import replace

    history = [*snap.history[:-1], {"year": "2026-09-30", "revenue": 9_494.0}]
    estimates = {
        "0y": {"growth": 0.035, "growth_low": 0.02, "growth_high": 0.08, "analysts": 4},
        "+1y": {"growth": 0.09, "growth_low": 0.04, "growth_high": 0.12, "analysts": 4},
    }
    return replace(snap, history=history, estimates=estimates)


def test_growth_far_ahead_of_the_record_is_flagged(snap: Snapshot) -> None:
    case = build(_flat_last_year(snap))
    flagged = [n["message"] for n in case.notes if "last reported year" in n["message"]]
    assert len(flagged) == 1
    g25 = case.assumptions["growth_years_2_5"].value  # analysts' 9 %, halfway to the industry
    assert f"{g25:.1%} for years 2 to 5" in flagged[0] and "1.0%" in flagged[0]
    assert "next year" not in flagged[0]  # 3.5 % is within three points of 1 %
    # In line with the record: nothing to say.
    steady = build(snap, overrides={"growth_years_2_5": 0.05})
    assert not [n for n in steady.notes if "last reported year" in n["message"]]


def test_the_bear_story_starts_from_the_last_reported_year(snap: Snapshot) -> None:
    from equival.build import scenarios

    out = scenarios(build(_flat_last_year(snap)))["drivers"]
    for key in ("growth_next_year", "growth_years_2_5"):
        bear = out[key]["bear"]
        assert bear["value"] == pytest.approx(0.01, abs=1e-9)
        assert bear["source"] == "derived" and "last reported year" in bear["note"]
    assert out["growth_next_year"]["bull"]["value"] == pytest.approx(0.08)


def test_recently_valued_keeps_one_line_per_company() -> None:
    from equival.data import store

    store.clear_memory()
    for t in ("AAA", "BBB", "AAA"):
        store.remember({"ticker": t, "at": 0})
    assert [r["ticker"] for r in store.recent()] == ["AAA", "BBB"]
    for i in range(store.RECENT_KEEP + 5):
        store.remember({"ticker": f"T{i}", "at": i})
    assert len(store.get(store.RECENT_KEY)) == store.RECENT_KEEP
    assert len(store.recent()) == 12


def test_consensus_runs_from_the_last_twelve_months_not_the_last_year(snap: Snapshot) -> None:
    from dataclasses import replace

    from equival.build import consensus_path

    # Fiscal year to December, last twelve months to September: three months of the current year
    # are still to come. Revenue 10,000 over the last twelve months; analysts expect 10,400 for the
    # current year and 11,440 for the next.
    mid = replace(
        snap,
        history=[{"year": "2024-12-31", "revenue": 9_000.0}, {"year": "2025-12-31", "revenue": 9_500.0}],
        estimates={
            "0y": {"growth": 0.0947, "revenue": 10_400.0, "revenue_low": 10_200.0, "revenue_high": 10_600.0},
            "+1y": {"growth": 0.20, "revenue": 11_440.0, "revenue_low": 10_800.0, "revenue_high": 12_000.0},
        },
    )
    path = consensus_path(mid)
    assert path is not None and path["months_left"] == 3
    # Year 1 ends nine months into the next fiscal year: 10,400 + 0.75 x 1,040 = 11,180.
    assert path["growth_next_year"] == pytest.approx(11_180 / 10_000 - 1)
    assert path["growth_years_2_5"] == pytest.approx(0.10)  # 11,440 / 10,400, not Yahoo's 20 %
    assert path["growth_next_year_low"] == pytest.approx((10_200 + 0.75 * 600) / 10_000 - 1)
    assert path["growth_years_2_5_high"] == pytest.approx(12_000 / 10_400 - 1)
    case = build(mid)
    assert case.assumptions["growth_next_year"].value == pytest.approx(0.118)
    assert "twelve months after 2026-09-30" in case.assumptions["growth_next_year"].note
    # When the last twelve months are a closed fiscal year, year 1 is the current year's estimate.
    aligned = replace(
        snap, estimates={"0y": {"growth": 0.06, "revenue": 10_600.0}, "+1y": {"growth": 0.05, "revenue": 11_130.0}}
    )
    assert build(aligned).assumptions["growth_next_year"].value == pytest.approx(0.06)
    # Without revenue levels, the percentages are used as before.
    assert consensus_path(snap) is None


def test_a_sharp_fall_in_consensus_is_flagged_as_a_change_of_scope(snap: Snapshot) -> None:
    from dataclasses import replace

    spun = replace(
        snap, estimates={"0y": {"growth": -0.19, "revenue": 8_100.0}, "+1y": {"growth": 0.09, "revenue": 8_829.0}}
    )
    notes = [n for n in build(spun).notes if "change of scope" in n["message"]]
    assert len(notes) == 1 and notes[0]["level"] == "high"
    assert not [n for n in build(snap).notes if "change of scope" in n["message"]]


def test_a_cyclical_margin_is_the_companys_own_average_over_a_cycle(snap: Snapshot) -> None:
    """Damodaran's relative average: the company's own margin over its last cycle, not its industry's
    point in the cycle (a small chip maker at its own trough while Nvidia lifts the industry)."""
    from equival.build import industry_cycle, scenarios
    from equival.core.wacc import reference

    margins = [0.04, 0.10, 0.20, 0.08, 0.02, 0.06, 0.12, 0.18, 0.09, 0.15]  # ten annual reports
    years = [{"year": f"{2016 + i}-12-31", "margin": m, "source": "10-K"} for i, m in enumerate(margins)]
    case = build(replace(snap, cycle=years), industry="Steel")
    tm = case.assumptions["target_margin"]
    assert tm.value == pytest.approx(sum(margins) / 10)
    assert tm.source == Source.DERIVED and tm.note.startswith("cyclical industry")
    assert "2016-2025 (10 annual reports)" in tm.note
    cycle = industry_cycle(reference(), "Steel")
    edges = scenarios(case)["drivers"]["target_margin"]
    assert edges["bear"]["value"] == pytest.approx(tm.value * cycle["q1"] / cycle["median"])
    assert edges["bull"]["value"] == pytest.approx(tm.value * cycle["q3"] / cycle["median"])
    # Four years are not a cycle: the industry's ten-year median stands in, as Damodaran does for short histories.
    short = build(snap, industry="Steel").assumptions["target_margin"]
    assert short.value == pytest.approx(cycle["median"])
    # A steady industry keeps today's margin.
    assert build(snap).assumptions["target_margin"].value == pytest.approx(0.15)
    assert industry_cycle(reference(), "Computer Services") is None


def test_a_tax_credit_on_a_profit_falls_back_on_the_reported_years(snap: Snapshot) -> None:
    from dataclasses import replace

    from equival.core.provenance import Sourced

    credit = {**snap.fields, "tax_provision": Sourced(-40.0, Source.REPORTED, "fixture")}
    history = [
        {**h, "pretax_income": 1_000.0, "tax_provision": t}
        for h, t in zip(snap.history, (-200.0, 140.0, 160.0, 60.0), strict=True)
    ]
    tax = build(replace(snap, fields=credit, history=history)).assumptions["effective_tax"]
    # The credit year (-20 %) is left out: the average of 14 %, 16 % and 6 %.
    assert tax.value == pytest.approx(0.12)
    assert "one-off" in tax.note and "3 reported years" in tax.note
    # No usable year: the country's marginal rate.
    bare = build(replace(snap, fields=credit)).assumptions
    assert bare["effective_tax"].value == pytest.approx(bare["marginal_tax"].value)


def test_thin_book_equity_uses_the_industrys_sales_to_capital(snap: Snapshot) -> None:
    from dataclasses import replace

    from equival.core.provenance import Sourced
    from equival.core.wacc import reference

    thin = {**snap.fields, "book_equity": Sourced(200.0, Source.REPORTED, "fixture")}
    case = build(replace(snap, fields=thin))
    s2c = case.assumptions["sales_to_capital_1_5"]
    assert s2c.source == Source.REFERENCE and "book equity is 8%" in s2c.note
    assert s2c.value == pytest.approx(reference()["industries"][case.industry]["sales_to_capital"])
    assert build(snap).assumptions["sales_to_capital_1_5"].source != Source.REFERENCE


def test_a_heavily_indebted_car_maker_is_flagged(snap: Snapshot) -> None:
    from dataclasses import replace

    from equival.core.provenance import Sourced

    lender = {**snap.fields, "debt": Sourced(8_000.0, Source.REPORTED, "fixture")}
    notes = build(replace(snap, fields=lender), industry="Auto & Truck").notes
    assert any("lending arm" in n["message"] for n in notes)
    assert not any("lending arm" in n["message"] for n in build(snap, industry="Auto & Truck").notes)


def _messages(case: object) -> str:
    assert hasattr(case, "notes")
    return " | ".join(n["message"] for n in case.notes)


def test_missing_debt_is_flagged(snap: Snapshot) -> None:
    from dataclasses import replace

    from equival.core.provenance import Sourced

    no_debt = {k: v for k, v in snap.fields.items() if k != "debt"}
    assert "Yahoo reports no debt" in _messages(build(replace(snap, fields=no_debt)))
    # Lease liability as the only debt, with interest well above what the leases cost.
    leases_only = {**snap.fields, "debt": Sourced(300.0, Source.REPORTED, "fixture"),
                   "leases": Sourced(300.0, Source.REPORTED, "fixture"),
                   "interest_expense": Sourced(-90.0, Source.REPORTED, "fixture")}  # fmt: skip
    assert "only debt Yahoo reports is the lease liability" in _messages(build(replace(snap, fields=leases_only)))
    # Interest far above the cost of the reported debt.
    dear = {**snap.fields, "interest_expense": Sourced(-1_000.0, Source.REPORTED, "fixture")}
    assert "more than 3 times" in _messages(build(replace(snap, fields=dear)))
    # The fixture itself is clean, and an entered debt silences the checks.
    clean = _messages(build(snap))
    for flag in ("Yahoo reports no debt", "lease liability (", "more than 3 times"):
        assert flag not in clean
    assert "Yahoo reports no debt" not in _messages(build(replace(snap, fields=no_debt), overrides={"debt": 1_500.0}))


def test_large_minority_interest_is_flagged(snap: Snapshot) -> None:
    from dataclasses import replace

    from equival.core.provenance import Sourced

    market_cap = snap.fields["price"].value * snap.fields["shares"].value
    big = {**snap.fields, "minority_interest": Sourced(0.2 * market_cap, Source.REPORTED, "fixture")}
    assert "Minority interests are deducted at their book value" in _messages(build(replace(snap, fields=big)))
    assert "Minority interests are deducted" not in _messages(build(snap))


def test_unknown_industry_and_country_are_flagged(snap: Snapshot) -> None:
    from dataclasses import replace

    blank = build(replace(snap, industry="", country=""))
    assert blank.industry == "Total Market (without financials)"
    text = _messages(blank)
    assert "Yahoo gives no industry" in text and "Yahoo gives no country" in text
    assert "no match among" not in _messages(build(snap))


def test_exchanges_and_unmatched_financials_are_financial(snap: Snapshot) -> None:
    from dataclasses import replace

    from equival.data.industries import FINANCIALS

    exchange = build(replace(snap, industry="Financial Data & Stock Exchanges", sector="Financial Services"))
    assert exchange.industry in FINANCIALS and "financial firm" in _messages(exchange)
    odd = build(replace(snap, industry="Something New", sector="Financial Services"))
    assert odd.industry == "Financial Svcs. (Non-bank & Insurance)"


def test_leases_as_only_debt_is_high_only_with_evidence(snap: Snapshot) -> None:
    from dataclasses import replace

    from equival.core.provenance import Sourced

    leases = {**snap.fields, "debt": Sourced(300.0, Source.REPORTED, "fixture"),
              "leases": Sourced(300.0, Source.REPORTED, "fixture")}  # fmt: skip
    paid = {**leases, "interest_expense": Sourced(-90.0, Source.REPORTED, "fixture")}
    silent = {k: v for k, v in leases.items() if k != "interest_expense"}

    def level(fields: dict[str, Sourced]) -> str | None:
        notes = build(replace(snap, fields=fields)).notes
        return next((n["level"] for n in notes if "only debt Yahoo reports" in n["message"]), None)

    assert level(paid) == "high"  # the interest says there is more debt than the leases
    assert level(silent) == "medium"  # a debt-free company and missing bonds look the same


def test_a_slowing_hypergrowth_is_not_a_change_of_scope(snap: Snapshot) -> None:
    from dataclasses import replace

    history = [*snap.history[:-1], {"year": "2026-09-30", "revenue": 10_000.0}]
    history[-2] = {"year": "2025-09-30", "revenue": 4_700.0}  # +113 % last year
    fast = replace(snap, history=history, estimates={"0y": {"growth": 0.90, "analysts": 12}})
    assert not [n for n in build(fast).notes if "change of scope" in n["message"]]


def test_years_two_to_five_converge_halfway_to_the_industry(snap: Snapshot) -> None:
    from dataclasses import replace

    from equival.build import industry_growth
    from equival.core.wacc import reference

    case = build(_flat_last_year(snap))
    g25 = case.assumptions["growth_years_2_5"]
    found = industry_growth(reference(), snap.country, case.industry)
    assert found is not None
    assert g25.source == "derived" and "halfway between the analysts'" in g25.note and "Damodaran" in g25.note
    own = float(g25.note.split("analysts' ")[1].split("%")[0]) / 100
    assert g25.value == pytest.approx((own + found[0]) / 2, abs=1e-3)
    # A business plan is the user's story: kept as it is.
    planned = replace(snap, plan=[{"year": "2027", "revenue": 11_000.0}, {"year": "2028", "revenue": 12_100.0}])
    assert build(planned).assumptions["growth_years_2_5"].value == pytest.approx(0.10)


def test_an_industry_far_out_is_bounded_by_its_peers() -> None:
    from equival.build import industry_growth
    from equival.core.wacc import reference

    found = industry_growth(reference(), "United States", "Construction Supplies")  # 61 % published
    assert found is not None and found[0] < 0.30 and "bounded" in found[1] and "90th percentile" in found[1]


def _scaling_snap(snap: Snapshot, margins: list[float]) -> Snapshot:
    """A company at a 5 % margin today, growing 30 % next year, with a chosen margin record."""
    from dataclasses import replace

    revenues = [6_000.0, 7_500.0, 9_000.0, 10_000.0]
    history = [
        {"year": f"{2023 + i}-09-30", "revenue": r, "operating_income": r * m}
        for i, (r, m) in enumerate(zip(revenues, margins, strict=True))
    ]
    fields = dict(snap.fields)
    fields["operating_income"] = Sourced(500.0, Source.REPORTED, "fixture")
    return replace(snap, fields=fields, history=history, estimates={"0y": {"growth": 0.30, "analysts": 10}})


def test_a_company_still_scaling_converges_to_its_industry_margin(snap: Snapshot) -> None:
    case = build(_scaling_snap(snap, [0.00, 0.02, 0.035, 0.05]))
    tm = case.assumptions["target_margin"]
    industry = reference()["industries"][case.industry]["operating_margin"]
    assert industry > 0.05
    assert tm.value == industry and "still scaling" in tm.note


def test_a_thin_but_steady_margin_is_kept(snap: Snapshot) -> None:
    # Same company, but its margin has not moved: a business model (Costco), not a firm building scale.
    case = build(_scaling_snap(snap, [0.05, 0.05, 0.05, 0.05]))
    tm = case.assumptions["target_margin"]
    assert tm.value == pytest.approx(0.05) and tm.note.startswith("current operating margin held")


def test_goodwill_is_left_out_of_the_sales_to_capital_ratio(snap: Snapshot) -> None:
    """Organic growth does not buy again the premiums paid for past acquisitions."""
    base = build(snap).assumptions["sales_to_capital_1_5"]
    fields = dict(snap.fields)
    fields["goodwill"] = Sourced(fields["book_equity"].value * 0.5, Source.REPORTED, "balance sheet")
    history = [dict(h, goodwill=fields["goodwill"].value) for h in snap.history]
    with_goodwill = replace(snap, fields=fields, history=history)
    after = build(with_goodwill).assumptions["sales_to_capital_1_5"]
    assert after.value > base.value
    assert "excluding goodwill" in after.note
    # The switch restores Damodaran's convention: goodwill stays in capital.
    kept = build(with_goodwill, {"goodwill_excluded": 0}).assumptions["sales_to_capital_1_5"]
    assert kept.value == pytest.approx(base.value)
    assert "excluding goodwill" not in kept.note


def _with_research(snap: Snapshot) -> Snapshot:
    """Electrical Equipment: Damodaran amortizes its R&D over 10 years. R&D of 100 in 2015, +10 a year."""
    years = [{"year": f"{y}-09-30", "value": 100.0 + 10 * (y - 2015), "source": "10-K"} for y in range(2015, 2026)]
    fields = dict(snap.fields)
    fields["rd"] = Sourced(210.0, Source.REPORTED, "trailing twelve months")
    return replace(snap, fields=fields, research=years)


def test_rd_is_capitalised_as_damodaran_does(snap: Snapshot) -> None:
    base, case = build(snap), build(_with_research(snap))
    a = case.assumptions
    # Past ten years, most recent first: 200, 190, ..., 110; amortized over 10 years.
    past = [200.0 - 10 * i for i in range(10)]
    amortization = sum(past) / 10
    asset = 210.0 + sum(past[i] * (10 - (i + 1)) / 10 for i in range(9))
    assert a["rd_adjustment"].value == pytest.approx(210.0 - amortization)
    assert a["research_asset"].value == pytest.approx(asset)
    assert case.drivers.operating_income == pytest.approx(base.drivers.operating_income + 210.0 - amortization)
    assert case.drivers.invested_capital == pytest.approx(base.drivers.invested_capital + asset)
    assert "amortized over 10 years" in a["rd_capitalised"].note
    # The coverage ratio, and so the cost of debt, stay on reported income, as in Damodaran's spreadsheet.
    assert case.cost_of_capital.pre_tax_cost_of_debt == pytest.approx(base.cost_of_capital.pre_tax_cost_of_debt)


def test_rd_switch_leaves_it_an_expense(snap: Snapshot) -> None:
    base = build(snap)
    off = build(_with_research(snap), {"rd_capitalised": 0})
    assert off.drivers.operating_income == pytest.approx(base.drivers.operating_income)
    assert off.drivers.invested_capital == pytest.approx(base.drivers.invested_capital)


def test_excel_lands_on_the_same_value_with_rd_capitalised(
    snap: Snapshot, recalculate: Callable[[bytes], float]
) -> None:
    case = build(_with_research(snap))
    assert case.assumptions["rd_adjustment"].value > 0
    assert recalculate(workbook(case)) == pytest.approx(case.valuation().value_per_share, rel=1e-9)


def test_an_analyst_forecast_beyond_any_industry_is_pointed_out(snap: Snapshot) -> None:
    """Whose number it is: a quiet note when the analysts' next-year growth outruns its industry and
    nine industries in ten (Damodaran's expected growth by industry)."""
    hot = replace(snap, estimates={"0y": {"growth": 0.80, "analysts": 56}, "+1y": {"growth": 0.25, "analysts": 50}})
    msg = [n for n in build(hot).notes if "forecast of 56 analysts" in n["message"]]
    assert len(msg) == 1 and msg[0]["level"] == "low"
    assert "Yahoo Finance" in msg[0]["message"]
    assert not [n for n in build(snap).notes if "forecast of" in n["message"]]
    # A growth the user typed is theirs: no note.
    assert not [n for n in build(hot, {"growth_next_year": 0.8}).notes if "forecast of" in n["message"]]


def _losing(snap: Snapshot) -> Snapshot:
    fields = dict(snap.fields)
    fields["operating_income"] = Sourced(-300.0, Source.REPORTED, "trailing twelve months")
    fields["interest_expense"] = Sourced(100.0, Source.REPORTED, "trailing twelve months")
    fields["debt"] = Sourced(3_000.0, Source.REPORTED, "balance sheet")
    fields["cash"] = Sourced(800.0, Source.REPORTED, "balance sheet")
    fields["da"] = Sourced(100.0, Source.REPORTED, "cash flow statement")  # EBITDA -200: no cash to pay lenders
    fields.pop("ebitda", None)
    return replace(snap, fields=fields)


def test_a_loss_maker_with_debt_gets_damodarans_chance_of_failure(snap: Snapshot) -> None:
    case = build(_losing(snap))
    a = case.assumptions
    # Coverage is negative, below every class of his table: CCC/C, 50.38 % over ten years.
    assert a["probability_of_failure"].value == pytest.approx(0.5038)
    assert "Damodaran's failure-rate table" in a["probability_of_failure"].note
    book = snap.fields["book_equity"].value + a["debt"].value
    assert a["distress_book_value"].value == pytest.approx(book)
    v = case.valuation()
    assert v.operating_value_after_failure == pytest.approx(v.operating_value * (1 - 0.5038) + book * 0.5 * 0.5038)
    # Nothing changes for a profitable company, nor for a loss-maker whose operating cash flow pays its lenders.
    assert build(snap).assumptions["probability_of_failure"].value == 0
    funded = _losing(snap)
    funded.fields["da"] = Sourced(500.0, Source.REPORTED, "cash flow statement")
    assert build(funded).assumptions["probability_of_failure"].value == 0


def test_excel_lands_on_the_same_value_with_a_chance_of_failure(
    snap: Snapshot, recalculate: Callable[[bytes], float]
) -> None:
    case = build(_losing(snap))
    assert recalculate(workbook(case)) == pytest.approx(case.valuation().value_per_share, rel=1e-9)


def test_losses_carried_forward_from_the_deferred_tax_asset(snap: Snapshot) -> None:
    fields = dict(snap.fields)
    fields["nol_tax_asset"] = Sourced(250.0, Source.REPORTED, "SEC 10-K, balance sheet")
    a = build(replace(snap, fields=fields)).assumptions
    assert a["nol"].value == pytest.approx(250.0 / a["marginal_tax"].value)
    assert "deferred tax asset" in a["nol"].note
