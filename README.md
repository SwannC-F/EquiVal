# EquiVal – Automated Deal Sourcing, Scoring & Pre-Valuation Platform

## Project Overview
EquiVal is a SaaS-oriented platform built for M&A analysts, Private Equity teams, and search funds.  
Its goal is to automate deal sourcing, deliver a smart scoring engine, and provide instant pre-valuation models using public data, weak signals, and ML techniques.

The platform is structured around three core pillars:
1. Automated sourcing through public datasets and government APIs  
2. Intelligent scoring mixing financials, signals, corporate events, and ML  
3. Automated pre-valuation (DCF, comparables, LBO)

---

## Core Features

### 1. Automated Sourcing
- Integration with APIs: INPI, BODACC, Sirene, RNCS  
- Corporate event tracking (new directors, brand filings, patents, legal filings)  
- Weak signal aggregation  
- Real-time cleaning and structuring

### 2. EquiVal Scoring Engine
- Growth score  
- Risk score  
- Corporate momentum  
- Sector attractiveness  
- ML model for emerging-company detection

### 3. Automated Pre-Valuation
- Automated DCF with projected FCF  
- Comparable multiples: EV/EBITDA, EV/Sales, P/E  
- Lightweight LBO module (leverage, exit multiple, IRR)  
- “Top 10 opportunities” automatically pre-valued after scoring

---

## Current Status (2025)

### Repository Migration
Main repository is now hosted on GitHub:  
https://github.com/SwannC-F/EquiVal

Legacy GitLab repo remains linked as a secondary remote for merging historical work.

### Project Progress
- Repository structure created  
- Initial data connectors drafted  
- `src/` organized into sourcing, scoring, valuation modules  
- Git remotes cleaned and synchronized

---

## Technical Stack
- **Language:** Python 3.12  
- **Libraries:** pandas, numpy, requests, scikit-learn  
- **Frontend:** Streamlit  
- **Dashboards:** Power BI  
- **Infrastructure:** GitHub, GitHub Actions  
- **APIs:** INPI, BODACC, Sirene, RNCS, datagouv

---

## Installation
```bash
git clone https://github.com/SwannC-F/EquiVal
cd EquiVal

python -m venv venv
source venv/bin/activate      # Mac/Linux
venv\Scripts\activate         # Windows

pip install -r requirements.txt

streamlit run src/app.py
