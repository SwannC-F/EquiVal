import { useEffect, useState } from 'react'
import { api, type PrivateSheet, type Reference } from './api'

/** How amounts are typed. The sheet itself is always sent in units. */
const UNITS: Record<string, number> = { units: 1, thousands: 1e3, millions: 1e6 }

type Field = { key: keyof PrivateSheet; label: string; required?: boolean; hint?: string }

const LAST_YEAR: Field[] = [
  { key: 'revenue', label: 'Revenue', required: true },
  { key: 'operating_income', label: 'Operating income (EBIT)', required: true, hint: 'Negative for a loss' },
  { key: 'depreciation', label: 'Depreciation and amortisation', hint: 'Gives EBITDA for the buyout' },
  { key: 'capex', label: 'Capital expenditure', hint: 'As a positive number' },
  { key: 'interest_expense', label: 'Interest expense', hint: 'Sets the credit rating' },
  { key: 'pretax_income', label: 'Pre-tax income' },
  { key: 'tax_provision', label: 'Income tax' },
]

const BALANCE: Field[] = [
  { key: 'debt', label: 'Financial debt, leases included', required: true },
  { key: 'cash', label: 'Cash', required: true },
  { key: 'leases', label: 'Of which lease liabilities' },
  { key: 'book_equity', label: "Shareholders' equity", hint: 'Gives the invested capital' },
  { key: 'minority_interest', label: 'Minority interests' },
  { key: 'non_operating_assets', label: 'Non-operating assets' },
]

const AMOUNTS = [...LAST_YEAR, ...BALANCE].map((f) => f.key as string).concat('asking_enterprise_value')

type Row = { year: string; revenue: string; operating_income: string }
type Draft = Record<string, string>

const lastYearEnd = () => `${new Date().getFullYear() - 1}-12-31`

function blank(): { draft: Draft; rows: Row[] } {
  return {
    draft: { name: '', country: 'France', industry: '', currency: 'EUR', as_of: lastYearEnd() },
    rows: [0, 1, 2].map(() => ({ year: '', revenue: '', operating_income: '' })),
  }
}

/** A typed amount, scaled to units; spaces and thousands separators are tolerated. */
function amount(s: string | undefined, unit: number): number | null {
  if (s == null || s.trim() === '') return null
  const n = Number(s.replace(/[\s ,]/g, ''))
  return Number.isFinite(n) ? n * unit : NaN
}

function show(n: number | null | undefined, unit: number): string {
  return n == null ? '' : String(Math.round((n / unit) * 1000) / 1000)
}

function fromSheet(s: PrivateSheet, unit: number): { draft: Draft; rows: Row[] } {
  const draft: Draft = { name: s.name, country: s.country, industry: s.industry, currency: s.currency, as_of: s.as_of }
  for (const k of AMOUNTS) draft[k] = show(s[k as keyof PrivateSheet] as number | null, unit)
  const rows = s.history.map((h) => ({ year: h.year, revenue: show(h.revenue, unit), operating_income: show(h.operating_income, unit) }))
  while (rows.length < 3) rows.push({ year: '', revenue: '', operating_income: '' })
  return { draft, rows }
}

function toBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result).split(',')[1] ?? '')
    r.onerror = () => reject(new Error('The file could not be read.'))
    r.readAsDataURL(file)
  })
}

export function PrivateForm({
  reference,
  initial,
  onValue,
  onBack,
  busy,
  error,
}: {
  reference: Reference | null
  initial: PrivateSheet | null
  onValue: (s: PrivateSheet) => void
  onBack: () => void
  busy: boolean
  error: string | null
}) {
  const [unitName, setUnitName] = useState('millions')
  const unit = UNITS[unitName]
  const [{ draft, rows }, setState] = useState(() => (initial ? fromSheet(initial, 1e6) : blank()))
  const [problem, setProblem] = useState<string | null>(null)
  const [importing, setImporting] = useState(false)

  useEffect(() => setProblem(error), [error])

  const set = (k: string, v: string) => setState((s) => ({ ...s, draft: { ...s.draft, [k]: v } }))
  const setRow = (i: number, k: keyof Row, v: string) =>
    setState((s) => ({ ...s, rows: s.rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)) }))

  const industries = reference ? Object.keys(reference.industries).sort() : []

  function build(): PrivateSheet | string {
    for (const f of ['name', 'country', 'industry', 'currency', 'as_of']) if (!draft[f]?.trim()) return `Fill in the ${f.replace('_', ' ')}.`
    const out: Record<string, unknown> = {
      name: draft.name.trim(),
      country: draft.country.trim(),
      industry: draft.industry,
      currency: draft.currency.trim().toUpperCase(),
      as_of: draft.as_of,
    }
    for (const k of AMOUNTS) {
      const n = amount(draft[k], unit)
      if (Number.isNaN(n)) return `${k.replace(/_/g, ' ')}: not a number.`
      if (n != null) out[k] = n
    }
    for (const f of [...LAST_YEAR, ...BALANCE]) if (f.required && out[f.key] == null) return `Fill in ${f.label.toLowerCase()}.`
    const history = []
    for (const r of rows) {
      if (!r.year.trim() && !r.revenue.trim()) continue
      const revenue = amount(r.revenue, unit)
      const oi = amount(r.operating_income, unit)
      if (!r.year.trim() || revenue == null || Number.isNaN(revenue)) return 'Each earlier year needs its year and its revenue.'
      if (Number.isNaN(oi)) return `Operating income for ${r.year}: not a number.`
      history.push({ year: r.year.trim(), revenue, operating_income: oi })
    }
    out.history = history
    return out as unknown as PrivateSheet
  }

  async function importFile(file: File) {
    setImporting(true)
    setProblem(null)
    try {
      const { company, unit: u } = await api.importSheet(await toBase64(file))
      setUnitName(u in UNITS ? u : 'units')
      setState(fromSheet(company, UNITS[u] ?? 1))
    } catch (e) {
      setProblem((e as Error).message)
    } finally {
      setImporting(false)
    }
  }

  const input = (f: Field) => (
    <label key={f.key} className={f.required ? 'req' : undefined}>
      <span>{f.label}</span>
      <input inputMode="decimal" value={draft[f.key] ?? ''} onChange={(e) => set(f.key, e.target.value)} placeholder={f.required ? 'required' : ''} />
      {f.hint && <small>{f.hint}</small>}
    </label>
  )

  return (
    <main className="start sheet-page">
      <div className="sheet">
        <button className="back" onClick={onBack}>
          Back to listed companies
        </button>
        <h1>Value a private company</h1>
        <p className="lede">
          Enter the last accounts, or fill in the Excel template and import it. EquiVal applies Damodaran's method as for a listed company, with the
          industry's average debt mix in place of a market value. Nothing you enter is kept.
        </p>

        <div className="sheet-tools">
          <a className="btn small quiet" href="/api/template" download>
            Download the Excel template
          </a>
          <label className="btn small quiet file">
            {importing ? 'Reading…' : 'Import a filled template'}
            <input
              type="file"
              accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void importFile(f)
                e.target.value = ''
              }}
            />
          </label>
          <label className="unit">
            Amounts in
            <select value={unitName} onChange={(e) => setUnitName(e.target.value)}>
              <option value="units">units</option>
              <option value="thousands">thousands</option>
              <option value="millions">millions</option>
            </select>
          </label>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault()
            const s = build()
            if (typeof s === 'string') setProblem(s)
            else {
              setProblem(null)
              onValue(s)
            }
          }}
        >
          <fieldset>
            <legend>The company</legend>
            <div className="sheet-grid">
              <label className="req wide">
                <span>Name</span>
                <input value={draft.name} onChange={(e) => set('name', e.target.value)} />
              </label>
              <label className="req">
                <span>Country</span>
                <input list="countries" value={draft.country} onChange={(e) => set('country', e.target.value)} />
                <datalist id="countries">{reference?.countries.map((c) => <option key={c} value={c} />)}</datalist>
              </label>
              <label className="req">
                <span>Industry (Damodaran)</span>
                <select value={draft.industry} onChange={(e) => set('industry', e.target.value)}>
                  <option value="">Choose…</option>
                  {industries.map((i) => (
                    <option key={i}>{i}</option>
                  ))}
                </select>
              </label>
              <label className="req">
                <span>Currency</span>
                <input value={draft.currency} maxLength={3} onChange={(e) => set('currency', e.target.value)} />
              </label>
              <label className="req">
                <span>Date of the last figures</span>
                <input type="date" value={draft.as_of} onChange={(e) => set('as_of', e.target.value)} />
              </label>
            </div>
          </fieldset>

          <fieldset>
            <legend>Last fiscal year, in {unitName}</legend>
            <div className="sheet-grid">{LAST_YEAR.map(input)}</div>
          </fieldset>

          <fieldset>
            <legend>Balance sheet at the same date</legend>
            <div className="sheet-grid">{BALANCE.map(input)}</div>
          </fieldset>

          <fieldset>
            <legend>Earlier years</legend>
            <p className="fine">Revenue is enough; with no consensus to go by, growth comes from this record.</p>
            <table className="sheet-history">
              <thead>
                <tr>
                  <th>Year</th>
                  <th>Revenue</th>
                  <th>Operating income</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i}>
                    <td>
                      <input value={r.year} placeholder={String(new Date().getFullYear() - 2 - i)} onChange={(e) => setRow(i, 'year', e.target.value)} aria-label={`Year ${i + 1}`} />
                    </td>
                    <td>
                      <input inputMode="decimal" value={r.revenue} onChange={(e) => setRow(i, 'revenue', e.target.value)} aria-label={`Revenue, year ${i + 1}`} />
                    </td>
                    <td>
                      <input inputMode="decimal" value={r.operating_income} onChange={(e) => setRow(i, 'operating_income', e.target.value)} aria-label={`Operating income, year ${i + 1}`} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <button type="button" className="add-year" onClick={() => setState((s) => ({ ...s, rows: [...s.rows, { year: '', revenue: '', operating_income: '' }] }))}>
              Add a year
            </button>
          </fieldset>

          <fieldset>
            <legend>Asking price (optional)</legend>
            <div className="sheet-grid">
              <label className="wide">
                <span>Enterprise value the seller asks, debt included</span>
                <input inputMode="decimal" value={draft.asking_enterprise_value ?? ''} onChange={(e) => set('asking_enterprise_value', e.target.value)} />
                <small>With it, EquiVal shows what the price assumes and starts the buyout from it.</small>
              </label>
            </div>
          </fieldset>

          {problem && <p className="error">{problem}</p>}
          <div className="sheet-submit">
            <button className="btn" disabled={busy}>
              {busy ? 'Valuing…' : 'Value it'}
            </button>
          </div>
        </form>
      </div>
    </main>
  )
}
