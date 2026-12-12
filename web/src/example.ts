import type { PrivateSheet } from './api'

/** A fictional machinery maker, the same as examples/company_sheet_example.xlsx: one click shows what
 *  a private company's valuation looks like, business plan and asking price included. */
export const EXAMPLE_SHEET: PrivateSheet = {
  "name": "Exemple Industrie SAS",
  "country": "France",
  "industry": "Machinery",
  "currency": "EUR",
  "as_of": "2025-12-31",
  "revenue": 120000000.0,
  "operating_income": 11000000.0,
  "depreciation": 4500000.0,
  "capex": 5000000.0,
  "interest_expense": 1600000.0,
  "pretax_income": 9400000.0,
  "tax_provision": 2400000.0,
  "non_recurring": 1500000.0,
  "debt": 38000000.0,
  "cash": 9000000.0,
  "leases": 6000000.0,
  "book_equity": 45000000.0,
  "minority_interest": 0.0,
  "non_operating_assets": 0.0,
  "other_debt_like": 4000000.0,
  "tax_losses": 0.0,
  "receivables": 24000000.0,
  "inventory": 18000000.0,
  "payables": 15000000.0,
  "plan": [
    {
      "year": "2026",
      "revenue": 128000000.0,
      "operating_income": 12500000.0
    },
    {
      "year": "2027",
      "revenue": 137000000.0,
      "operating_income": 14000000.0
    },
    {
      "year": "2028",
      "revenue": 145000000.0,
      "operating_income": 15500000.0
    }
  ],
  "history": [
    {
      "year": "2021",
      "revenue": 96000000.0,
      "operating_income": 8199999.999999999,
      "pretax_income": 6800000.0,
      "tax_provision": 1800000.0,
      "debt": 41000000.0,
      "leases": 7000000.0,
      "cash": 6000000.0,
      "book_equity": 32000000.0
    },
    {
      "year": "2022",
      "revenue": 104000000.0,
      "operating_income": 9000000.0,
      "pretax_income": 7500000.0,
      "tax_provision": 1900000.0,
      "debt": 40000000.0,
      "leases": 7000000.0,
      "cash": 7000000.0,
      "book_equity": 36000000.0
    },
    {
      "year": "2023",
      "revenue": 110000000.0,
      "operating_income": 9900000.0,
      "pretax_income": 8300000.000000001,
      "tax_provision": 2100000.0,
      "debt": 39000000.0,
      "leases": 6500000.0,
      "cash": 8000000.0,
      "book_equity": 39000000.0
    },
    {
      "year": "2024",
      "revenue": 115000000.0,
      "operating_income": 10400000.0,
      "pretax_income": 8800000.0,
      "tax_provision": 2300000.0,
      "debt": 38500000.0,
      "leases": 6200000.0,
      "cash": 8500000.0,
      "book_equity": 42000000.0
    }
  ],
  "asking_enterprise_value": 115000000.0
}
