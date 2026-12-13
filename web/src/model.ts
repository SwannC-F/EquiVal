import type { Kind } from './format'

export interface Field {
  key: string
  label: string
  kind: Kind
  hint?: string
}

export interface Group {
  title: string
  question: string
  fields: Field[]
}

/** The assumptions panel follows the order a valuation is argued in, not the order of the code. */
export const GROUPS: Group[] = [
  {
    title: 'Growth',
    question: 'How fast will revenue grow?',
    fields: [
      { key: 'growth_next_year', label: 'Next year', kind: 'pct' },
      { key: 'growth_years_2_5', label: 'Years 2 to 5', kind: 'pct', hint: 'Then fades in a straight line to stable growth by year 10.' },
    ],
  },
  {
    title: 'Profitability',
    question: 'What margin will the business earn?',
    fields: [
      { key: 'target_margin', label: 'Target operating margin', kind: 'pct' },
      { key: 'margin_convergence_year', label: 'Reached in', kind: 'year' },
      {
        key: 'lease_adjustment',
        label: 'Add back lease interest',
        kind: 'flag',
        hint: 'US GAAP leaves the whole rent in operating income while the lease liability counts as debt. Yes adds the interest part back.',
      },
      {
        key: 'rd_capitalised',
        label: 'Treat R&D as an investment',
        kind: 'flag',
        hint: 'Yes, as Damodaran does: R&D pays off over years, so this year’s is added back to operating income, less the amortization of past years’, and what is not amortized yet joins invested capital. No leaves it an expense.',
      },
    ],
  },
  {
    title: 'Reinvestment',
    question: 'What does growth cost?',
    fields: [
      { key: 'sales_to_capital_1_5', label: 'Sales to capital, years 1–5', kind: 'ratio', hint: 'Revenue added per unit of capital invested. Higher means cheaper growth.' },
      { key: 'sales_to_capital_6_10', label: 'Sales to capital, years 6–10', kind: 'ratio' },
      {
        key: 'goodwill_excluded',
        label: 'Leave goodwill out',
        kind: 'flag',
        hint: 'Yes: growth is organic and does not buy again the premiums paid for past acquisitions. No: goodwill stays in capital, as in Damodaran’s spreadsheet, for a company that grows by buying others.',
      },
    ],
  },
  {
    title: 'Risk',
    question: 'What return do investors need?',
    fields: [
      { key: 'risk_free', label: 'Risk-free rate', kind: 'pct' },
      { key: 'equity_risk_premium', label: 'Equity risk premium', kind: 'pct' },
      { key: 'country_risk_premium', label: 'Country risk premium', kind: 'pct' },
      { key: 'unlevered_beta', label: 'Unlevered beta', kind: 'ratio' },
      { key: 'pre_tax_cost_of_debt', label: 'Pre-tax cost of debt', kind: 'pct' },
      { key: 'wacc_initial', label: 'Cost of capital, years 1–5', kind: 'pct', hint: 'Computed from the lines above unless you set it.' },
      { key: 'probability_of_failure', label: 'Probability of failure', kind: 'pct' },
    ],
  },
  {
    title: 'Taxes',
    question: 'How much of the profit does the state take?',
    fields: [
      { key: 'effective_tax', label: 'Effective rate today', kind: 'pct' },
      { key: 'marginal_tax', label: 'Marginal rate, by year 10', kind: 'pct' },
      { key: 'nol', label: 'Losses carried forward', kind: 'money' },
    ],
  },
  {
    title: 'Stable growth',
    question: 'What happens after year 10?',
    fields: [
      { key: 'terminal_growth', label: 'Growth forever', kind: 'pct' },
      { key: 'wacc_terminal', label: 'Cost of capital', kind: 'pct' },
      { key: 'terminal_roic', label: 'Return on new capital', kind: 'pct', hint: 'Equal to the cost of capital means growth adds no value.' },
    ],
  },
  {
    title: 'To one share',
    question: 'What sits between the business and the shareholder?',
    fields: [
      { key: 'debt', label: 'Debt, with leases', kind: 'money' },
      { key: 'leases', label: 'of which leases', kind: 'money' },
      { key: 'cash', label: 'Cash', kind: 'money' },
      { key: 'non_operating_assets', label: 'Non-operating assets', kind: 'money' },
      { key: 'minority_interest', label: 'Minority interests', kind: 'money' },
      { key: 'options_value', label: 'Employee options', kind: 'money' },
      { key: 'shares', label: 'Shares outstanding', kind: 'count' },
    ],
  },
]

export const DRIVER_LABEL: Record<string, string> = {
  growth_years_2_5: 'Growth, years 2–5',
  growth: 'Revenue growth',
  target_margin: 'Target margin',
  sales_to_capital_1_5: 'Sales to capital',
  sales_to_capital: 'Sales to capital',
  wacc_initial: 'Cost of capital, years 1–5',
  wacc: 'Cost of capital',
  wacc_terminal: 'Stable cost of capital',
  terminal_growth: 'Stable growth',
  marginal_tax: 'Marginal tax rate',
}

export const DRIVER_KIND: Record<string, Kind> = {
  sales_to_capital_1_5: 'ratio',
  sales_to_capital: 'ratio',
}
