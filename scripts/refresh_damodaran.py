"""Rebuild equival/data/damodaran.json from Aswath Damodaran's public datasets (NYU Stern).

Damodaran updates these files every January. Run this once a year:

    python scripts/refresh_damodaran.py            # downloads the files
    python scripts/refresh_damodaran.py --dir DIR  # reads files already downloaded into DIR

The JSON is committed so that EquiVal works offline and every default it uses has a dated source.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import urllib.request
import warnings
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

BASE = "https://pages.stern.nyu.edu/~adamodar/pc/"
FILES = {
    "ratings": "ratings.xls",
    "ctryprem": "datasets/ctryprem.xlsx",
    "betas": "datasets/betaGlobal.xls",
    "capex": "datasets/capexGlobal.xls",
    "margins": "datasets/marginGlobal.xls",
}
# Trading multiples by industry, for three regions: the benchmark row of the comparables.
REGIONS = {"US": "", "Europe": "Europe", "Global": "Global"}
for _region, _suffix in REGIONS.items():
    FILES[f"ev_{_region}"] = f"datasets/vebitda{_suffix}.xls"
    FILES[f"ps_{_region}"] = f"datasets/{'psdata' if not _suffix else 'ps' + _suffix}.xls"
    FILES[f"pe_{_region}"] = f"datasets/{'pedata' if not _suffix else 'pe' + _suffix}.xls"
    FILES[f"eva_{_region}"] = f"datasets/EVA{_suffix}.xls"
    FILES[f"growth_{_region}"] = f"datasets/histgr{_suffix}.xls"
# Ten years of industry operating margins, from Damodaran's yearly archives: the cycle a
# cyclical company's margin is normalised over. Archive NN holds the data for year 20NN.
MARGIN_YEARS = range(2016, 2026)
for _year in MARGIN_YEARS:
    FILES[f"margins_{_year}"] = f"archives/marginGlobal{_year % 100:02d}.xls"
OUT = Path(__file__).resolve().parents[1] / "equival" / "data" / "damodaran.json"


def _read(name: str, directory: Path | None) -> bytes:
    filename = FILES[name]
    if directory is not None:
        return (directory / Path(filename).name).read_bytes()
    with urllib.request.urlopen(BASE + filename, timeout=60) as response:
        return bytes(response.read())


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


def ratings(raw: bytes) -> dict[str, list[dict[str, Any]]]:
    sheet = pd.read_excel(io.BytesIO(raw), header=None)
    tables = {"large": (18, 0), "financial": (18, 5), "small": (37, 0)}
    out: dict[str, list[dict[str, Any]]] = {}
    for key, (row, col) in tables.items():
        block = sheet.iloc[row : row + 15, col : col + 4]
        out[key] = [
            {
                "min_coverage": float(r.iloc[0]),
                "rating": str(r.iloc[2]).split("/")[-1].strip(),
                "spread": float(r.iloc[3]),
            }
            for _, r in block.iterrows()
        ]
        if len(out[key]) != 15:
            raise ValueError(f"ratings table {key} changed layout")
    return out


def country(raw: bytes) -> dict[str, Any]:
    book = pd.read_excel(io.BytesIO(raw), sheet_name=None, header=None)
    erp_sheet = book["ERPs by country"]
    mature_erp = float(erp_sheet.iloc[2, 4])
    updated = pd.Timestamp(erp_sheet.iloc[1, 1]).date().isoformat()
    crp: dict[str, float] = {}
    for _, r in erp_sheet.iloc[8:].iterrows():
        name, premium = r.iloc[0], _num(r.iloc[5])
        if isinstance(name, str) and premium is not None:
            crp[name.strip()] = round(premium, 6)
    tax_sheet = book["Country Tax Rates"]
    tax: dict[str, float] = {}
    for _, r in tax_sheet.iloc[1:].iterrows():
        name, rate = r.iloc[0], _num(r.iloc[2])
        if isinstance(name, str) and rate is not None:
            tax[name.strip()] = rate
    return {"updated": updated, "mature_erp": mature_erp, "crp": crp, "tax": tax}


def industries(betas: bytes, capex: bytes, margins: bytes) -> dict[str, dict[str, float | None]]:
    b = pd.read_excel(io.BytesIO(betas), sheet_name="Industry Averages", header=None).iloc[10:]
    c = pd.read_excel(io.BytesIO(capex), sheet_name="Industry Averages", header=None).iloc[8:]
    m = pd.read_excel(io.BytesIO(margins), sheet_name="Industry Averages", header=None).iloc[9:]
    out: dict[str, dict[str, float | None]] = {}
    for _, r in b.iterrows():
        if isinstance(r.iloc[0], str) and _num(r.iloc[1]):
            out[r.iloc[0].strip()] = {
                "firms": _num(r.iloc[1]),
                "unlevered_beta": _num(r.iloc[7]),  # corrected for cash
                "de_ratio": _num(r.iloc[3]),
            }
    # Column 5: pre-tax unadjusted operating margin; column 9: lease & R&D adjusted, the one to compare
    # with a company whose R&D is capitalised.
    for frame, column, key in ((c, 9, "sales_to_capital"), (m, 5, "operating_margin"), (m, 9, "operating_margin_rd")):
        for _, r in frame.iterrows():
            name = r.iloc[0].strip() if isinstance(r.iloc[0], str) else None
            if name in out:
                out[name][key] = _num(r.iloc[column])
    return out


def _table(raw: bytes, header: int, columns: dict[str, int]) -> dict[str, dict[str, float | None]]:
    sheet = pd.read_excel(io.BytesIO(raw), sheet_name="Industry Averages", header=None)
    if str(sheet.iloc[header, 0]).strip() != "Industry Name":
        raise ValueError("multiples file changed layout")
    out: dict[str, dict[str, float | None]] = {}
    for _, r in sheet.iloc[header + 1 :].iterrows():
        if isinstance(r.iloc[0], str) and _num(r.iloc[1]):
            out[r.iloc[0].strip()] = {"firms": _num(r.iloc[1]), **{k: _num(r.iloc[c]) for k, c in columns.items()}}
    return out


def multiples(raw: dict[str, bytes]) -> dict[str, dict[str, dict[str, float | None]]]:
    """Aggregate multiples (sum of values over sum of earnings), only firms with positive earnings
    for the earnings multiples: the same rule the peer table applies."""
    out: dict[str, dict[str, dict[str, float | None]]] = {}
    for region in REGIONS:
        ev = _table(raw[f"ev_{region}"], 8, {"ev_ebitda": 3, "ev_ebit": 4})
        ps = _table(raw[f"ps_{region}"], 7, {"ev_revenue": 4})
        pe = _table(raw[f"pe_{region}"], 7, {"pe": 7})
        out[region] = {
            name: {**row, **ps.get(name, {}), **{k: v for k, v in pe.get(name, {}).items() if k != "firms"}}
            for name, row in ev.items()
        }
    return out


def returns(raw: dict[str, bytes]) -> dict[str, dict[str, dict[str, float | None]]]:
    """Return on capital (after tax, on book capital net of cash) and cost of capital by industry:
    where the excess returns of a mature company fade to."""
    out: dict[str, dict[str, dict[str, float | None]]] = {}
    for region in REGIONS:
        sheet = pd.read_excel(io.BytesIO(raw[f"eva_{region}"]), sheet_name="Industry Averages", header=None)
        header = next(i for i in range(len(sheet)) if str(sheet.iloc[i, 0]).strip() == "Industry Name")
        names = [str(x).strip() for x in sheet.iloc[header]]
        roc, coc = names.index("ROC"), names.index("Cost of Capital")
        out[region] = {
            r.iloc[0].strip(): {
                "firms": _num(r.iloc[1]),
                "roc": _num(r.iloc[roc]),
                "cost_of_capital": _num(r.iloc[coc]),
            }
            for _, r in sheet.iloc[header + 1 :].iterrows()
            if isinstance(r.iloc[0], str) and _num(r.iloc[1])
        }
    return out


def growth(raw: dict[str, bytes]) -> dict[str, dict[str, dict[str, float | None]]]:
    """Revenue growth by industry: what analysts expect over the next five years, summed over the
    industry, and what it was over the last five. The anchor a company's growth converges to."""
    out: dict[str, dict[str, dict[str, float | None]]] = {}
    for region in REGIONS:
        sheet = pd.read_excel(io.BytesIO(raw[f"growth_{region}"]), sheet_name="Industry Averages", header=None)
        header = next(i for i in range(len(sheet)) if str(sheet.iloc[i, 0]).strip() == "Industry Name")
        names = [str(x).strip() for x in sheet.iloc[header]]
        ahead = names.index("Expected Growth in Revenues - Next 5 years")
        past = names.index("CAGR in Revenues- Last 5 years")
        out[region] = {
            r.iloc[0].strip(): {
                "firms": _num(r.iloc[1]),
                "expected_revenue_growth_5y": _num(r.iloc[ahead]),
                "past_revenue_growth_5y": _num(r.iloc[past]),
            }
            for _, r in sheet.iloc[header + 1 :].iterrows()
            if isinstance(r.iloc[0], str) and _num(r.iloc[1])
        }
    return out


def margin_history(raw: dict[str, bytes]) -> dict[str, Any]:
    """Pre-tax unadjusted operating margin by industry and year (column 5, as for today's margin)."""
    series: dict[str, dict[str, float]] = {}
    for year in MARGIN_YEARS:
        book = pd.read_excel(io.BytesIO(raw[f"margins_{year}"]), sheet_name=None, header=None)
        sheet = book.get("Industry Averages", next(iter(book.values())))
        for row in sheet.iloc[9:].itertuples(index=False):
            name, margin = str(row[0]).strip(), _num(row[5])
            if margin is not None and name and name != "nan" and not name.startswith("Total"):
                series.setdefault(name, {})[str(year)] = margin
    return {"years": [str(y) for y in MARGIN_YEARS], "industries": series}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", type=Path, default=None)
    parser.add_argument(
        "--only-margin-history", action="store_true", help="add the margin history, keep everything else as it is"
    )
    parser.add_argument(
        "--only-growth", action="store_true", help="add the industry growth, keep everything else as it is"
    )
    args = parser.parse_args()
    warnings.simplefilter("ignore")
    if args.only_margin_history:
        raw = {name: _read(name, args.dir) for name in FILES if name.startswith("margins_")}
        data = json.loads(OUT.read_text())
        data["margin_history"] = margin_history(raw)
        OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
        print(f"added the margin history to {OUT} ({len(data['margin_history']['industries'])} industries)")
        return
    if args.only_growth:
        raw = {name: _read(name, args.dir) for name in FILES if name.startswith("growth_")}
        data = json.loads(OUT.read_text())
        data["growth"] = growth(raw)
        OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
        print(f"added the industry growth to {OUT} ({len(data['growth']['Global'])} industries)")
        return
    raw = {name: _read(name, args.dir) for name in FILES}
    data = {
        "source": "Aswath Damodaran, NYU Stern — https://pages.stern.nyu.edu/~adamodar/",
        "retrieved": date.today().isoformat(),
        "region": "Global",
        "ratings": ratings(raw["ratings"]),
        "country": country(raw["ctryprem"]),
        "industries": industries(raw["betas"], raw["capex"], raw["margins"]),
        "multiples": multiples(raw),
        "returns": returns(raw),
        "margin_history": margin_history(raw),
        "growth": growth(raw),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {OUT} ({len(data['industries'])} industries, {len(data['country']['tax'])} tax rates)")


if __name__ == "__main__":
    main()
