"""The MCP server, called through a real MCP client in-process: what an AI agent sees."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from mcp import Client

from equival.mcp_server import server
from tests.test_private import SHEET


def _call(name: str, args: dict[str, Any]) -> tuple[bool, Any]:
    async def go() -> tuple[bool, Any]:
        async with Client(server) as c:
            r = await c.call_tool(name, args)
            if r.is_error:
                return True, r.content[0].text  # type: ignore[union-attr]
            body = r.structured_content
            if body is None:
                body = json.loads(r.content[0].text)  # type: ignore[union-attr]
            return False, body.get("result", body) if name == "what_the_price_assumes" else body

    return asyncio.run(go())


def test_the_agent_sees_seven_tools() -> None:
    async def names() -> set[str]:
        async with Client(server) as c:
            return {t.name for t in (await c.list_tools()).tools}

    assert asyncio.run(names()) == {
        "list_industries_and_countries", "value_listed_company", "value_private_company", "what_the_price_assumes",
        "run_buyout", "compare_with_peers", "export_excel",
    }  # fmt: skip


def test_a_private_company_is_valued_with_its_sources() -> None:
    error, body = _call("value_private_company", {"company": SHEET})
    assert not error
    assert body["result"]["equity_value"] > 0 and body["result"]["value_per_share"] is None
    assert body["assumptions"]["revenue"]["source"] == "user"
    assert "average debt mix" in body["assumptions"]["wacc_initial"]["note"]
    result = body["result"]  # the value as a multiple of operating income, as a deal team reads it
    assert (
        result["ev_to_operating_income"]
        == result["enterprise_value"] / body["assumptions"]["operating_income"]["value"]
    )
    assert result["market_ev_to_operating_income"] is None  # no asking price in this sheet
    error, body = _call("value_private_company", {"company": SHEET, "overrides": {"target_margin": 0.15}})
    assert body["assumptions"]["target_margin"] == {
        "value": 0.15,
        "source": "user",
        "note": body["assumptions"]["target_margin"]["note"],
    }


def test_price_buyout_and_excel_for_a_private_company(tmp_path: Path) -> None:
    priced = {**SHEET, "asking_enterprise_value": 60e6}
    error, implied = _call("what_the_price_assumes", {"company": priced})
    assert not error and {i["driver"] for i in implied} == {"growth", "target_margin", "sales_to_capital", "wacc"}
    error, lbo = _call("run_buyout", {"company": priced, "lbo": {"years": 5}})
    assert not error and lbo["irr"] is not None and set(lbo["stories"]) == {"bear", "base", "bull"}
    error, out = _call("export_excel", {"company": SHEET, "directory": str(tmp_path)})
    assert not error and Path(out["path"]).parent == tmp_path and Path(out["path"]).stat().st_size > 10_000


def test_the_agent_is_told_why_a_request_fails() -> None:
    error, text = _call("what_the_price_assumes", {"ticker": "MC.PA", "company": SHEET})
    assert error and "either a ticker or a company" in text
    error, text = _call("value_private_company", {"company": {**SHEET, "industry": "Nope"}})
    assert error and "Unknown industry" in text
