"""HTTP API for the web app. Run with `uvicorn equival.api.main:app --reload`."""

from __future__ import annotations

import base64
import math
import os
import re
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from equival.build import Case, build, lbo_case, lbo_stories, scenarios
from equival.core import analysis, comps, lbo
from equival.core.dcf import ModelError
from equival.core.history import track_record
from equival.core.wacc import reference
from equival.data import store, yahoo
from equival.data.industries import region
from equival.data.private import PrivateCompany
from equival.report.excel import workbook
from equival.report.template import TemplateError, read_template, write_template

app = FastAPI(title="EquiVal", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def clean(x: Any) -> Any:
    """JSON has no NaN or infinity: send them as null."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [clean(v) for v in x]
    return x


class CaseRequest(BaseModel):
    """A listed company by its ticker, or a private one by its company sheet: one of the two."""

    ticker: str = ""
    company: PrivateCompany | None = None
    overrides: dict[str, float] = Field(default_factory=dict)
    industry: str | None = None


def load(req: CaseRequest) -> Case:
    if bool(req.ticker) == (req.company is not None):
        raise HTTPException(422, "Give either a ticker or a company sheet, not both and not neither.")
    try:
        if req.company is not None:
            if req.company.industry not in reference()["industries"]:
                raise HTTPException(422, f"Unknown industry '{req.company.industry}': use a group from /api/reference.")
            return build(req.company.to_snapshot(), req.overrides, req.industry)
        return build(yahoo.snapshot(req.ticker), req.overrides, req.industry)
    except yahoo.DataError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ModelError, ValueError, ZeroDivisionError) as exc:
        raise HTTPException(422, str(exc)) from exc


def guard(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except ModelError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/reference")
def reference_data() -> Any:
    ref = reference()
    return clean({
        "source": ref["source"],
        "updated": ref["country"]["updated"],
        "mature_erp": ref["country"]["mature_erp"],
        "industries": ref["industries"],
        "countries": sorted(ref["country"]["crp"]),
    })  # fmt: skip


@app.get("/api/template")
def template() -> Response:
    """The company sheet as an Excel workbook, to fill in and import back."""
    ref = reference()
    data = write_template(list(ref["industries"]), list(ref["country"]["crp"]))
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="EquiVal_company_sheet.xlsx"'},
    )


class ImportRequest(BaseModel):
    file: str  # the filled-in template, base64


@app.post("/api/import")
def import_sheet(req: ImportRequest) -> JSONResponse:
    """Read a filled-in template back and check it, without valuing anything or keeping the file."""
    try:
        data = base64.b64decode(req.file, validate=True)
    except ValueError as exc:
        raise HTTPException(422, "The file could not be read.") from exc
    if len(data) > 2_000_000:
        raise HTTPException(413, "The file is over 2 MB: a company sheet is far smaller.")
    try:
        read = read_template(data)
        sheet = PrivateCompany(**read["company"])
    except TemplateError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())
        raise HTTPException(422, f"The sheet does not add up: {problems}") from exc
    if sheet.industry not in reference()["industries"]:
        raise HTTPException(422, f"Unknown industry '{sheet.industry}': pick one from the list in the template.")
    return JSONResponse(clean({"company": sheet.model_dump(), "unit": read["unit"]}))


@app.post("/api/value")
def value(req: CaseRequest) -> JSONResponse:
    case = load(req)
    v = guard(case.valuation)
    snap = case.snapshot
    body = {
        "company": {
            "ticker": snap.ticker,
            "private": snap.private,
            "name": snap.name,
            "currency": snap.currency,
            "financial_currency": snap.financial_currency,
            "country": snap.country,
            "sector": snap.sector,
            "industry": snap.industry,
            "summary": snap.summary,
            "as_of": snap.as_of,
            "statements": snap.statements,
            "history": snap.history,
            "track_record": track_record(
                snap.history,
                case.assumptions["pre_tax_cost_of_debt"].value if case.assumptions["lease_interest"].value else 0.0,
            ),
            "fields": {k: s.to_dict() for k, s in snap.fields.items()},
        },
        "case": case.to_dict(),
        "valuation": v.to_dict(),
        "tornado": guard(analysis.tornado, case.drivers, case.bridge),
    }
    # Only the default story of a listed company is worth showing others; a private sheet stays private.
    if not req.overrides and not req.industry and not snap.private:
        _remember(case, v)
    return JSONResponse(clean(body))


# The home page lists recent valuations as examples. Those with a data alert are shown with it, so
# a visitor sees what EquiVal doubts; only gaps far out of the usual range are left off. The bounds
# are measured, not chosen: on the calibration sample of 108 large companies (CAC 40,
# DAX 40 and 50 US names, 12/12/2026), 80 % of values fell between -74 % and +98 % of the price;
# further out, the cause was almost always the data.
SHOWCASE_GAP = (-0.75, 1.00)


def _remember(case: Case, v: Any) -> None:
    a, snap = case.assumptions, case.snapshot
    shares, price = a["shares"].value, a["price"].value
    if not (shares and price and math.isfinite(v.value_per_share)):
        return
    gap = v.value_per_share / price - 1
    if not SHOWCASE_GAP[0] <= gap <= SHOWCASE_GAP[1]:
        store.forget(snap.ticker)
        return
    # Only high-level alerts mark the list: nearly every company has a medium review point, and a
    # mark on every line would say nothing.
    flagged = [n["message"] for n in [*case.notes, *v.checks] if n["level"] == "high"]
    alert = {"level": "high", "message": flagged[0], "count": len(flagged)} if flagged else None
    store.remember({
        "ticker": snap.ticker,
        "name": snap.name,
        "currency": snap.currency,
        "value_per_share": v.value_per_share,
        "price": price,
        "equity_value": v.value_per_share * shares,
        "market_cap": price * shares,
        "alert": alert,
        "at": int(time.time()),
    })  # fmt: skip


@app.get("/api/recent")
def recent() -> JSONResponse:
    """Companies valued lately, newest first: tickers and results only, nothing about who asked."""
    return JSONResponse(clean(store.recent()))


class ReverseRequest(CaseRequest):
    solve_for: Literal["growth", "target_margin", "sales_to_capital", "wacc"] = "growth"


@app.post("/api/reverse")
def reverse(req: ReverseRequest) -> JSONResponse:
    case = load(req)
    out = [
        guard(analysis.reverse_dcf, case.drivers, case.bridge, key)
        for key in ("growth", "target_margin", "sales_to_capital", "wacc")
    ]
    return JSONResponse(clean([asdict(o) for o in out]))


class SensitivityRequest(CaseRequest):
    x: str = "wacc"
    x_values: list[float] | None = None
    y: str = "terminal_growth"
    y_values: list[float] | None = None


def _around(center: float, step: float, n: int = 2) -> list[float]:
    return [round(center + step * i, 6) for i in range(-n, n + 1)]


def _default_axis(case: Case, name: str) -> list[float]:
    d = case.drivers
    centers = {
        "wacc": (d.wacc_initial, 0.01),
        "terminal_growth": (d.terminal_growth, 0.005),
        "growth": (d.growth_years_2_5, 0.03),
        "target_margin": (d.target_margin, 0.03),
        "sales_to_capital_1_5": (d.sales_to_capital_1_5, d.sales_to_capital_1_5 * 0.2),
    }
    center, step = centers.get(name, (getattr(d, name, 0.0), 0.01))
    return _around(center, step)


@app.post("/api/sensitivity")
def sensitivity(req: SensitivityRequest) -> JSONResponse:
    case = load(req)
    xs = req.x_values or _default_axis(case, req.x)
    ys = req.y_values or _default_axis(case, req.y)
    return JSONResponse(clean(guard(analysis.sensitivity, case.drivers, case.bridge, req.x, xs, req.y, ys)))


class DistributionIn(BaseModel):
    kind: Literal["normal", "triangular", "uniform"]
    a: float
    b: float
    c: float = 0.0


class MonteCarloRequest(CaseRequest):
    n: int = Field(10_000, ge=100, le=100_000)
    seed: int = 7
    distributions: dict[str, DistributionIn] | None = None


@app.post("/api/scenarios")
def run_scenarios(req: CaseRequest) -> JSONResponse:
    case = load(req)
    return JSONResponse(clean(scenarios(case, req.overrides)))


@app.post("/api/montecarlo")
def montecarlo(req: MonteCarloRequest) -> JSONResponse:
    case = load(req)
    dists = (
        {k: analysis.Distribution(v.kind, v.a, v.b, v.c) for k, v in req.distributions.items()}
        if req.distributions
        else analysis.scenario_distributions(scenarios(case, req.overrides)["drivers"])
    )
    return JSONResponse(clean(guard(analysis.monte_carlo, case.drivers, case.bridge, dists, req.n, req.seed)))


class LBORequest(CaseRequest):
    lbo: dict[str, float] = Field(default_factory=dict)


@app.post("/api/lbo")
def run_lbo(req: LBORequest) -> JSONResponse:
    case = load(req)
    inputs, assumptions = lbo_case(case, req.lbo)
    result = lbo.run(inputs)
    e = inputs.entry_multiple
    grid = lbo.grid(
        inputs,
        [round(e + s, 2) for s in (-2, -1, 0, 1, 2)],
        [round(e + s, 2) for s in (-2, -1, 0, 1, 2)],
    )
    return JSONResponse(
        clean(
            {
                "assumptions": {k: v.to_dict() for k, v in assumptions.items()},
                "result": result.to_dict(),
                "grid": grid,
                "ltm_ebitda": inputs.ltm_ebitda,
                "stories": guard(lbo_stories, case, req.lbo, req.overrides),
            }
        )
    )


class CompsRequest(CaseRequest):
    peers: list[str] | None = None


@app.post("/api/comps")
def run_comps(req: CompsRequest) -> JSONResponse:
    case = load(req)
    snap = case.snapshot
    suggestion = None
    if req.peers is None and snap.private:
        tickers: list[str] = []  # no Yahoo neighbours for a private company: the user names the peers
    elif req.peers is None:
        cap = (case.bridge.price or 0.0) * case.bridge.shares
        cap_usd = yahoo.usd(cap, snap.financial_currency)  # the bridge price is in the statements currency
        suggestion = yahoo.suggested_peers(snap.ticker, snap.sector, snap.industry, round(cap_usd, -6))
        tickers = [p["ticker"] for p in suggestion["peers"]]
    else:
        tickers = req.peers
    peers = []
    for t in tickers[:15]:
        m = yahoo.peer_metrics(t)
        if m:
            peers.append(comps.Peer(**{k: v for k, v in m.items() if k not in ("currency", "sector", "industry")}))
    target = comps.Peer(
        ticker=snap.ticker,
        name=snap.name,
        market_cap=case.bridge.price * case.bridge.shares if case.bridge.price else 0.0,
        enterprise_value=0.0,
        revenue=snap.get("revenue"),
        ebitda=snap.get("ebitda"),
        ebit=snap.get("operating_income"),
        net_income=snap.get("net_income"),
    )
    net_debt = case.bridge.debt + case.bridge.minority_interest - case.bridge.cash - case.bridge.non_operating_assets
    out = comps.analyse(target, peers, net_debt, case.bridge.shares)
    our_ev = guard(case.valuation).operating_value_after_failure
    out["peer_check"] = comps.peer_check(our_ev, target.market_cap + net_debt, target, out["stats"])
    out["suggested"] = req.peers is None
    if suggestion is not None:
        out["why"] = {p["ticker"]: p["why"] for p in suggestion["peers"]}
        out["left_out"] = suggestion["left_out"]
    ref = reference()
    area = region(snap.country)
    row = ref["multiples"][area].get(case.industry) or {}
    out["benchmark"] = {
        "industry": case.industry,
        "region": area,
        "firms": row.get("firms"),
        "dated": f"Damodaran, {area} data, January {ref['country']['updated'][:4]}",
        "rows": comps.benchmark(target, row, net_debt, case.bridge.shares),
    }
    out["note"] = (
        "Peer multiples are Yahoo Finance trailing figures in each peer's own currency; "
        "multiples are currency-free, the implied values are in "
        f"{snap.financial_currency}."
    )
    return JSONResponse(clean(out))


class ExportRequest(SensitivityRequest):
    lbo: dict[str, float] = Field(default_factory=dict)
    scale: str = "auto"  # how amounts are shown: auto, units, thousands or millions


@app.post("/api/export")
def export(req: ExportRequest) -> Response:
    case = load(req)
    sens = guard(
        analysis.sensitivity, case.drivers, case.bridge,
        req.x, req.x_values or _default_axis(case, req.x),
        req.y, req.y_values or _default_axis(case, req.y),
    )  # fmt: skip
    data = workbook(
        case, sens, guard(scenarios, case, req.overrides),
        lbo_overrides=req.lbo, story_overrides=req.overrides, scale=req.scale,
    )  # fmt: skip
    label = case.snapshot.ticker or re.sub(r"[^A-Za-z0-9]+", "_", case.snapshot.name).strip("_") or "company"
    name = f"EquiVal_{label}_{case.snapshot.as_of}.xlsx"
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


# The built web app, when present, is served from the same origin.
WEB = Path(os.environ.get("EQUIVAL_WEB_DIR") or Path(__file__).resolve().parents[2] / "web" / "dist")
if WEB.exists():
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        target = WEB / path
        return FileResponse(target if target.is_file() else WEB / "index.html")
