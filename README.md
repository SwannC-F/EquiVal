# EquiVal

A valuation workbench for listed companies (DCF, LBO, trading multiples), plus a set of scripts that track newly created French companies from public registries.

Personal project, built September–December 2025 during my first year at EPITA.

## What it does

**Valuation app (Streamlit, `src/app.py`)**
- Pulls a company's financial statements from Financial Modeling Prep and Yahoo Finance, then cleans them.
- **DCF**: WACC, projected free cash flows, terminal value, with a WACC × growth sensitivity table.
- **LBO simulator**: purchase price, equity share, interest and repayment rates, exit multiple. It returns IRR and money multiple across a grid of scenarios.
- **DCF vs LBO**: both results side by side.
- **Trading comparables**: EV/EBITDA, EV/Sales, P/E against a peer list.
- **Market context**: earnings volatility and price momentum.
- **Export**: a full valuation report to Excel.

**Company sourcing scripts (`src/sourcing/scripts/`)**
A small pipeline (`main.py`) that does three things:
1. It downloads and normalises the French **Sirene** company register.
2. It compares two monthly dumps to find **new entities**.
3. It enriches them through the **Pappers** API, which adds legal filings, officers and published accounts.

## Run it

```bash
git clone https://github.com/SwannC-F/EquiVal
cd EquiVal
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # add your FMP and Pappers keys
streamlit run src/app.py
```

## Layout

```
src/
  app.py                  Streamlit app
  financial_analysis/     statements, ratios, projections, LBO cash flows
  valuation/              WACC, DCF, sensitivity, comparables, Excel export
  data_ingestion/         loading
  data_preparation/       cleaning
  sourcing/scripts/       Sirene + Pappers pipeline
tests/                    DCF, LBO, financials and data-loading tests
```

## Status

- It is a prototype, not a product.
- Valuation works on listed tickers. The sourcing scripts run as separate steps and aren't wired into the app yet.
- The `architecture` branch, by [Tanguy Ducrocq](https://github.com/tanguydcq), sets up the infrastructure for a next version: Docker Compose, MinIO, Postgres, Airflow, MLflow and DVC.

## Stack

Python 3.12 · pandas · NumPy · numpy-financial · Streamlit · Plotly · yfinance · FMP · Pappers API · openpyxl
