"""EquiVal as an MCP server: an AI agent drives the valuation, the engine does the arithmetic.

The split is deliberate. A language model is good at reading an annual report and bad at
discounting cash flows the same way twice, so the agent never computes a value itself: it calls
these tools, reads where every assumption came from and what the data checks flagged, corrects
what it can source (the debt from the annual report, say) and runs the case again.

The tools are thin wrappers over the web API's own handlers, so the agent sees exactly what the
site shows. Run it locally over stdio:

    pip install "equival[mcp] @ git+https://github.com/SwannC-F/EquiVal"
    equival-mcp
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated, Any

from fastapi import HTTPException
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError  # its message reaches the agent; other errors do not
from pydantic import Field

from equival.api import main as api
from equival.core.wacc import reference
from equival.data.private import PrivateCompany

INSTRUCTIONS = """\
EquiVal values a company with Aswath Damodaran's method: a ten-year free cash flow to the firm, a
cost of capital built from his published industry and country data, and a terminal value. Every
assumption comes back with its value, its source (reported, market, derived, reference, default
or user) and a note saying where it came from.

How to work with it:
1. Value the company: value_listed_company for a ticker, value_private_company for a company
   described by its figures (read them from the accounts the user gives you).
2. Read the notes. High-level notes flag data that is probably wrong (debt missing from the data,
   leases reported as the only debt, a change of scope). If you can source the right figure, for
   instance from the annual report, run the valuation again with it in `overrides`, and say where
   it came from.
3. Challenge the story: what_the_price_assumes shows what the market price (or a seller's asking
   price) implies for growth, margin, reinvestment and the cost of capital. compare_with_peers
   sets the value against peer multiples. run_buyout runs an LBO on the same operating story.
4. export_excel writes the live Excel model, where every cell is a formula.

Never compute a valuation figure yourself, and never present a number the tools did not return.
Overrides are decimals for rates (0.08 for 8 %) and units of the statements' currency for
amounts. This is an educational tool, not investment advice.
"""

server = MCPServer(
    name="EquiVal",
    instructions=INSTRUCTIONS,
    website_url="https://equival.onrender.com",
    version="0.3.0",
)


def _call(handler: Any, request: Any) -> Any:
    try:
        response = handler(request)
    except HTTPException as exc:
        raise ToolError(str(exc.detail)) from exc
    return json.loads(response.body)


def _request(cls: type[api.CaseRequest], ticker: str | None, company: PrivateCompany | None, **kw: Any) -> Any:
    if bool(ticker) == (company is not None):
        raise ToolError("Give either a ticker or a company, not both and not neither.")
    return cls(ticker=ticker or "", company=company, **kw)


def _summary(body: dict[str, Any]) -> dict[str, Any]:
    """What an agent needs from a valuation, without the chart data the site draws from."""
    v, case, company = body["valuation"], body["case"], body["company"]
    a = case["assumptions"]
    shares = a["shares"]["value"]
    fx = case["fx_to_price_currency"]["value"] or 1.0
    claims = (
        a["debt"]["value"] + a["minority_interest"]["value"] + a["options_value"]["value"]
        - a["cash"]["value"] - a["non_operating_assets"]["value"]
    ) * fx  # fmt: skip
    equity = v["value_per_share"] * shares
    ebit = (a["operating_income"]["value"] + a["lease_interest"]["value"]) * fx
    market = v["price"] * shares if v["price"] else None
    years = v["years"]
    keep = ("growth", "revenue", "margin", "ebit", "reinvestment", "fcff", "roic", "wacc")
    return {
        "company": {
            k: company[k] for k in ("name", "ticker", "private", "industry", "country", "financial_currency", "as_of")
        },
        "industry_group": case["industry"],
        "industry_match": case["industry_match"],
        "result": {
            "equity_value": equity,
            "enterprise_value": equity + claims,
            "value_per_share": None if company["private"] else v["value_per_share"],
            "price_per_share": None if company["private"] else v["price"],
            "market_or_asking_equity_value": market,
            "gap": v["upside"],
            "terminal_value_share": v["terminal_share"],
            "ev_to_operating_income": (equity + claims) / ebit if ebit > 0 else None,
            "market_ev_to_operating_income": (market + claims) / ebit if market is not None and ebit > 0 else None,
            "currency": company["currency"],
        },
        "notes": case["notes"] + v["checks"],
        "assumptions": {k: {"value": s["value"], "source": s["source"], "note": s["note"]} for k, s in a.items()},
        "cost_of_capital": case["cost_of_capital"],
        "forecast": {k: years[k] for k in keep if k in years},
        "track_record": company["track_record"]["rows"],
    }


OVERRIDES_HELP = (
    "Assumptions to replace, by key as value_* returns them, e.g. {'debt': 4.2e10, 'growth_years_2_5': 0.05}"
)
TickerArg = Annotated[str | None, Field(description="A listed company's Yahoo Finance ticker, e.g. MC.PA or AAPL")]
CompanyArg = Annotated[PrivateCompany | None, Field(description="A private company's figures, instead of a ticker")]
OverridesArg = Annotated[
    dict[str, float] | None,
    Field(description=OVERRIDES_HELP),
]
LBOArg = Annotated[
    dict[str, float] | None,
    Field(description="Buyout assumptions to replace, e.g. {'entry_multiple': 11, 'senior_multiple': 4.5, 'years': 5}"),
]


@server.tool(description="List Damodaran's industry groups and the countries the reference data covers.")
def list_industries_and_countries() -> dict[str, Any]:
    ref = reference()
    return {
        "industries": sorted(ref["industries"]),
        "countries": sorted(ref["country"]["crp"]),
        "data": f"{ref['source']}, updated {ref['country']['updated']}",
    }


@server.tool(
    description="Value a listed company from its ticker: the value of equity against the market, every assumption "
    "with its source, and the review notes on the data."
)
def value_listed_company(
    ticker: Annotated[str, Field(description="Yahoo Finance ticker, e.g. MC.PA, AIR.PA or AAPL")],
    overrides: OverridesArg = None,
    industry: Annotated[str | None, Field(description="A Damodaran group to use instead of the matched one")] = None,
) -> dict[str, Any]:
    req = api.CaseRequest(ticker=ticker, overrides=overrides or {}, industry=industry)
    return _summary(_call(api.value, req))


@server.tool(
    description="Value a private company from its figures. With no market value, the cost of capital uses the "
    "industry's average debt mix and growth comes from the revenue record. An asking enterprise value, if given, "
    "plays the part of the market price."
)
def value_private_company(company: PrivateCompany, overrides: OverridesArg = None) -> dict[str, Any]:
    return _summary(_call(api.value, api.CaseRequest(company=company, overrides=overrides or {})))


@server.tool(
    description="Reverse DCF: what the market price (or the asking price) implies for revenue growth, target margin, "
    "sales-to-capital and the cost of capital, each solved for alone with the rest of the story held."
)
def what_the_price_assumes(
    ticker: TickerArg = None, company: CompanyArg = None, overrides: OverridesArg = None
) -> list[dict[str, Any]]:
    return list(_call(api.reverse, _request(api.ReverseRequest, ticker, company, overrides=overrides or {})))


@server.tool(
    description="An LBO on the same operating story: sources and uses, senior and subordinated debt, revolver, "
    "covenants tested each period, IRR and multiple of money, on the base, bear and bull stories."
)
def run_buyout(
    ticker: TickerArg = None, company: CompanyArg = None, overrides: OverridesArg = None, lbo: LBOArg = None
) -> dict[str, Any]:
    req = _request(api.LBORequest, ticker, company, overrides=overrides or {}, lbo=lbo or {})
    body = _call(api.run_lbo, req)
    r = body["result"]
    return {
        "assumptions": body["assumptions"],
        "ltm_ebitda": body["ltm_ebitda"],
        "sources": r["sources"],
        "uses": r["uses"],
        "exit": r["exit"],
        "irr": r["irr"],
        "moic": r["moic"],
        "covenants": r["covenants"],
        "checks": r["checks"],
        "stories": body["stories"],
        "irr_by_entry_and_exit_multiple": body["grid"],
    }


@server.tool(
    description="Peer multiples (EV/Revenue, EV/EBITDA, EV/EBIT, P/E) applied to the company's own figures, with "
    "Damodaran's industry benchmark and a check of the multiple the DCF value implies against the peers."
)
def compare_with_peers(
    ticker: TickerArg = None,
    company: CompanyArg = None,
    peers: Annotated[
        list[str] | None,
        Field(
            description="Peer tickers. Leave out for a listed company to get a suggested set; needed for a private one."
        ),
    ] = None,
    overrides: OverridesArg = None,
) -> dict[str, Any]:
    req = _request(api.CompsRequest, ticker, company, overrides=overrides or {}, peers=peers)
    out: dict[str, Any] = _call(api.run_comps, req)
    return out


def _downloads() -> Path:
    home = Path.home()
    return home / "Downloads" if (home / "Downloads").is_dir() else home


@server.tool(
    description="Write the live Excel model (DCF, cost of capital, scenarios, LBO, debt schedule; every cell a "
    "formula) to a file on this computer and return its path."
)
def export_excel(
    ticker: TickerArg = None,
    company: CompanyArg = None,
    overrides: OverridesArg = None,
    lbo: LBOArg = None,
    scale: Annotated[str, Field(description="How amounts are shown: auto, units, thousands or millions")] = "auto",
    directory: Annotated[str | None, Field(description="Folder to write to; the Downloads folder by default")] = None,
) -> dict[str, str]:
    req = _request(api.ExportRequest, ticker, company, overrides=overrides or {}, lbo=lbo or {}, scale=scale)
    try:
        response = api.export(req)
    except HTTPException as exc:
        raise ToolError(str(exc.detail)) from exc
    name = response.headers["content-disposition"].split('filename="')[1].rstrip('"')
    folder = Path(os.path.expanduser(directory)) if directory else _downloads()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(bytes(response.body))
    return {"path": str(path), "note": "Every cell is a formula: change a blue input and the model recalculates."}


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
