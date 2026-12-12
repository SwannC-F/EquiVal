export type Source = 'reported' | 'market' | 'derived' | 'reference' | 'default' | 'user'

export interface Sourced {
  value: number
  source: Source
  note: string
}

export interface Check {
  level: 'high' | 'medium' | 'low'
  code?: string
  message: string
}

export interface Valuation {
  years: Record<string, (number | null)[]>
  terminal: Record<string, number | null>
  pv_cash_flows: number
  pv_terminal_value: number
  operating_value: number
  operating_value_after_failure: number
  equity_value: number
  common_equity_value: number
  value_per_share: number
  price: number | null
  upside: number | null
  terminal_share: number | null
  checks: Check[]
}

export interface CostOfCapital {
  risk_free: number
  equity_risk_premium: number
  country_risk_premium: number
  unlevered_beta: number
  levered_beta: number
  cost_of_equity: number
  interest_coverage: number | null
  rating: string
  default_spread: number
  pre_tax_cost_of_debt: number
  after_tax_cost_of_debt: number
  equity_weight: number
  debt_weight: number
  wacc: number
}

export interface Company {
  ticker: string
  private: boolean
  name: string
  currency: string
  financial_currency: string
  country: string
  sector: string
  industry: string
  summary: string
  as_of: string
  statements?: string // 'SEC filings' for US companies, else 'Yahoo Finance'
  history: Record<string, number | string | null>[]
  track_record: TrackRecord
  fields: Record<string, Sourced>
}

export interface TrackRow {
  year: string
  revenue: number | null
  growth: number | null
  operating_income: number | null
  margin: number | null
  tax_rate: number | null
  invested_capital: number | null
  sales_to_capital: number | null
  roic: number | null
  source?: string | null
}

export interface TrackRecord {
  rows: TrackRow[]
  summary: {
    years: number
    revenue_cagr: number | null
    average_margin: number | null
    average_tax_rate: number | null
    average_sales_to_capital: number | null
    incremental_sales_to_capital: number | null
    average_roic: number | null
  }
}

export interface TornadoRow {
  driver: string
  low_input: number
  high_input: number
  low_value: number | null
  high_value: number | null
  base: number
  range: number | null
}

export interface ValueResponse {
  company: Company
  case: {
    industry: string
    industry_match: string
    assumptions: Record<string, Sourced>
    cost_of_capital: CostOfCapital
    fx_to_price_currency: Sourced
    notes: Check[]
  }
  valuation: Valuation
  tornado: TornadoRow[]
}

export interface Implied {
  driver: string
  implied: number | null
  current: number
  price: number
  message: string
}

export interface Sensitivity {
  x: string
  y: string
  x_values: number[]
  y_values: number[]
  values: (number | null)[][]
}

export interface Scenarios {
  drivers: Record<string, { bear: Sourced; base: number; bull: Sourced }>
  values: Record<'bear' | 'base' | 'bull', { value_per_share: number | null; message?: string }>
  price: number | null
}

export interface MonteCarlo {
  n: number
  mean: number
  std: number
  percentiles: Record<string, number>
  probability_above_price: number | null
  histogram: { edges: number[]; counts: number[] }
}

export interface LBOStory {
  irr: number | null
  moic: number | null
  exit_ebitda: number
  peak_revolver: number
  breaches: number
  first_breach: string | null
  drivers: Record<string, number>
}

export interface LBOResponse {
  assumptions: Record<string, Sourced>
  ltm_ebitda: number
  result: {
    sources: Record<string, number>
    uses: Record<string, number>
    years: Record<string, (number | null)[]>
    exit: Record<string, number>
    irr: number | null
    moic: number | null
    checks: string[]
    covenants: {
      max_leverage: number
      min_dscr: number
      tested: string
      breaches: { period: string; year: number; covenant: 'leverage' | 'dscr'; value: number; limit: number }[]
    }
  }
  stories: Record<'bear' | 'base' | 'bull', LBOStory>
  grid: { entry: number[]; exit: number[]; irr: (number | null)[][] }
}

export interface CompsResponse {
  peers: Record<string, number | string | null>[]
  stats: Record<string, { label: string; n: number; q1: number | null; median: number | null; q3: number | null }>
  implied_per_share: Record<string, { low: number | null; mid: number | null; high: number | null }>
  suggested: boolean
  why?: Record<string, string>
  left_out?: { ticker: string; name: string; why: string }[]
  benchmark: {
    industry: string
    region: string
    firms: number | null
    dated: string
    rows: Record<string, { multiple: number | null; per_share: number | null }>
  }
  note: string
  peer_check: {
    multiple: string
    label: string
    ours: number
    market: number
    peers_q1: number
    peers_median: number
    peers_q3: number
    peers: number
    message: string | null
  } | null
}

export interface Reference {
  source: string
  updated: string
  industries: Record<string, { firms: number; unlevered_beta: number; sales_to_capital: number; operating_margin: number }>
  countries: string[]
}

export interface PastYear {
  year: string
  revenue: number
  operating_income?: number | null
  [other: string]: number | string | null | undefined
}

/** A private company, as the API's PrivateCompany takes it: amounts in units. */
export interface PrivateSheet {
  name: string
  country: string
  industry: string
  currency: string
  as_of: string
  revenue: number
  operating_income: number
  depreciation?: number | null
  capex?: number | null
  interest_expense?: number | null
  pretax_income?: number | null
  tax_provision?: number | null
  non_recurring?: number | null
  debt: number
  cash: number
  leases?: number | null
  book_equity?: number | null
  minority_interest?: number | null
  non_operating_assets?: number | null
  other_debt_like?: number | null
  tax_losses?: number | null
  receivables?: number | null
  inventory?: number | null
  payables?: number | null
  plan: PastYear[]
  history: PastYear[]
  asking_enterprise_value?: number | null
}

export interface CaseRequest {
  ticker: string
  company?: PrivateSheet
  overrides: Record<string, number>
  industry: string | null
}

async function post<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const res = await fetch(`/api/${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const j = await res.json()
      if (typeof j.detail === 'string') detail = j.detail
    } catch {
      /* keep the status text */
    }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

export interface Recent {
  ticker: string
  name: string
  currency: string
  value_per_share: number
  price: number
  equity_value: number
  market_cap: number
  alert?: { level: 'high'; message: string; count: number } | null
  at: number
}

export const api = {
  recent: async (): Promise<Recent[]> => {
    const res = await fetch('/api/recent')
    return res.ok ? res.json() : []
  },
  value: (r: CaseRequest, s?: AbortSignal) => post<ValueResponse>('value', r, s),
  reverse: (r: CaseRequest, s?: AbortSignal) => post<Implied[]>('reverse', r, s),
  sensitivity: (r: CaseRequest & { x: string; y: string }, s?: AbortSignal) => post<Sensitivity>('sensitivity', r, s),
  montecarlo: (r: CaseRequest & { n: number }, s?: AbortSignal) => post<MonteCarlo>('montecarlo', r, s),
  scenarios: (r: CaseRequest, s?: AbortSignal) => post<Scenarios>('scenarios', r, s),
  lbo: (r: CaseRequest & { lbo: Record<string, number> }, s?: AbortSignal) => post<LBOResponse>('lbo', r, s),
  comps: (r: CaseRequest & { peers: string[] | null }, s?: AbortSignal) => post<CompsResponse>('comps', r, s),
  reference: async (): Promise<Reference> => (await fetch('/api/reference')).json(),
  importSheet: (file: string) => post<{ company: PrivateSheet; unit: string }>('import', { file }),
  async exportXlsx(r: CaseRequest, scale = 'auto'): Promise<{ blob: Blob; name: string }> {
    const res = await fetch('/api/export', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...r, scale }),
    })
    if (!res.ok) throw new Error(`Export failed: ${res.status}`)
    const cd = res.headers.get('Content-Disposition') ?? ''
    const name = /filename="([^"]+)"/.exec(cd)?.[1] ?? 'EquiVal.xlsx'
    return { blob: await res.blob(), name }
  },
}
