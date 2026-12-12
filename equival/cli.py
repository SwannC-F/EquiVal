"""Command line: `equival value MC.PA`, `equival export MC.PA`, `equival serve`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="equival", description="Intrinsic valuation with sourced assumptions.")
    sub = parser.add_subparsers(dest="command", required=True)
    v = sub.add_parser("value", help="value a ticker and print the case")
    v.add_argument("ticker")
    v.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override an assumption")
    e = sub.add_parser("export", help="write the live Excel model")
    e.add_argument("ticker")
    e.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    e.add_argument("--lbo", action="append", default=[], metavar="KEY=VALUE", help="override an LBO assumption")
    e.add_argument(
        "--scale", choices=["auto", "units", "thousands", "millions"], default="auto", help="how amounts are shown"
    )
    e.add_argument("-o", "--output", type=Path)
    sub.add_parser("mcp", help="run the MCP server over stdio, for an AI agent")
    s = sub.add_parser("serve", help="run the web app")
    s.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    if args.command == "mcp":
        from equival.mcp_server import main as serve_mcp

        serve_mcp()
        return 0
    if args.command == "serve":
        import uvicorn

        uvicorn.run("equival.api.main:app", port=args.port)
        return 0

    from equival.build import build
    from equival.data.yahoo import snapshot

    overrides = {}
    for item in args.set:
        key, _, raw = item.partition("=")
        overrides[key.strip()] = float(raw)
    case = build(snapshot(args.ticker), overrides)

    if args.command == "export":
        from equival.build import scenarios
        from equival.report.excel import workbook

        out = args.output or Path(f"EquiVal_{case.snapshot.ticker}_{case.snapshot.as_of}.xlsx")
        lbo = {k.strip(): float(v) for k, _, v in (item.partition("=") for item in args.lbo)}
        from equival.api.main import _default_axis
        from equival.core import analysis

        sens = analysis.sensitivity(
            case.drivers, case.bridge,
            "wacc", _default_axis(case, "wacc"), "terminal_growth", _default_axis(case, "terminal_growth"),
        )  # fmt: skip
        out.write_bytes(
            workbook(
                case,
                sens,
                scenarios(case, overrides),
                lbo_overrides=lbo,
                story_overrides=overrides,
                scale=args.scale,
            )
        )
        print(out)
        return 0

    val = case.valuation()
    cur = case.snapshot.financial_currency
    print(f"{case.snapshot.name} ({case.snapshot.ticker}), {case.industry}")
    print(f"  value per share  {val.value_per_share:>12,.2f} {cur}")
    if val.price:
        print(f"  price            {val.price:>12,.2f} {cur}   ({val.upside:+.1%})")
    print(f"  terminal share   {val.terminal_share:>12.0%}")
    print()
    width = max(len(k) for k in case.assumptions)
    for key, sourced in case.assumptions.items():
        print(f"  {key:<{width}}  {sourced.value:>16,.4f}  {sourced.source:<9}  {sourced.note}")
    for check in [*case.notes, *val.checks]:
        print(f"! {check['message']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
