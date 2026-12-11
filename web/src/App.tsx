import { useEffect, useMemo, useState } from 'react'
import { api, type CaseRequest, type MonteCarlo, type Reference, type ValueResponse } from './api'
import { PriceRuler } from './charts'
import { num, signedPct } from './format'
import { Story, type TipState } from './Story'
import { LBOTab, MarketTab, ModelTab, RiskTab } from './tabs'

const EXAMPLES = ['AAPL', 'MC.PA', 'NVDA', 'AIR.PA', 'RIVN']

function readUrl(): CaseRequest | null {
  const p = new URLSearchParams(window.location.search)
  const ticker = p.get('t')
  if (!ticker) return null
  let overrides: Record<string, number> = {}
  try {
    overrides = JSON.parse(p.get('o') ?? '{}')
  } catch {
    /* ignore a broken link */
  }
  return { ticker, overrides, industry: p.get('i') }
}

function writeUrl(req: CaseRequest | null) {
  const p = new URLSearchParams()
  if (req) {
    p.set('t', req.ticker)
    if (Object.keys(req.overrides).length) p.set('o', JSON.stringify(req.overrides))
    if (req.industry) p.set('i', req.industry)
  }
  const q = p.toString()
  window.history.replaceState(null, '', q ? `?${q}` : window.location.pathname)
}

function Start({ onGo, error, busy }: { onGo: (t: string) => void; error: string | null; busy: boolean }) {
  const [t, setT] = useState('')
  return (
    <main className="start">
      <div className="start-inner">
        <h1>What is the business worth, and what are you assuming to say so?</h1>
        <p className="lede">
          Type a ticker. EquiVal builds a discounted cash flow valuation from the company's filings, market data and Damodaran's
          industry figures, and tells you where every number came from so you can change the ones you disagree with.
        </p>
        <form
          className="ticker-form"
          onSubmit={(e) => {
            e.preventDefault()
            if (t.trim()) onGo(t.trim().toUpperCase())
          }}
        >
          <input value={t} onChange={(e) => setT(e.target.value)} placeholder="Ticker, e.g. MC.PA" aria-label="Ticker" autoFocus />
          <button className="btn" disabled={busy}>
            {busy ? 'Valuing…' : 'Value it'}
          </button>
        </form>
        <p className="examples">
          Or try
          {EXAMPLES.map((e) => (
            <button key={e} onClick={() => onGo(e)} disabled={busy}>
              {e}
            </button>
          ))}
        </p>
        {error && <p className="error">{error}</p>}
      </div>
    </main>
  )
}

type Tab = 'model' | 'market' | 'risk' | 'lbo'
const TABS: [Tab, string][] = [
  ['model', 'The model'],
  ['market', 'Against the market'],
  ['risk', 'Uncertainty'],
  ['lbo', 'As a buyout'],
]

export default function App() {
  const [req, setReq] = useState<CaseRequest | null>(readUrl)
  const [data, setData] = useState<ValueResponse | null>(null)
  const [mc, setMc] = useState<MonteCarlo | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [tab, setTab] = useState<Tab>('model')
  const [tip, setTip] = useState<TipState | null>(null)
  const [reference, setReference] = useState<Reference | null>(null)
  const [exporting, setExporting] = useState(false)
  const [scale, setScale] = useState('auto')

  useEffect(() => {
    api.reference().then(setReference).catch(() => setReference(null))
  }, [])

  const key = JSON.stringify(req)
  useEffect(() => {
    writeUrl(req)
    if (!req) return
    const ctrl = new AbortController()
    const timer = setTimeout(() => {
      setBusy(true)
      setError(null)
      api
        .value(req, ctrl.signal)
        .then((d) => {
          setData(d)
          setBusy(false)
          document.title = `${d.company.name}: EquiVal`
          return api.montecarlo({ ...req, n: 10000 }, ctrl.signal).then(setMc)
        })
        .catch((e: Error) => {
          if (e.name === 'AbortError') return
          setBusy(false)
          setError(e.message)
          setMc(null)
        })
    }, 180)
    return () => {
      clearTimeout(timer)
      ctrl.abort()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  const band = useMemo(() => (mc ? { p5: mc.percentiles.p5, p25: mc.percentiles.p25, p50: mc.percentiles.p50, p75: mc.percentiles.p75, p95: mc.percentiles.p95 } : null), [mc])

  if (!req || (!data && error)) {
    return (
      <Start
        onGo={(t) => {
          setData(null)
          setMc(null)
          setReq({ ticker: t, overrides: {}, industry: null })
        }}
        error={error}
        busy={busy}
      />
    )
  }
  if (!data) {
    return (
      <main className="start">
        <p className="loading">Reading {req.ticker}'s statements and market data…</p>
      </main>
    )
  }

  const v = data.valuation
  const c = data.company
  const up = v.upside != null && v.upside >= 0
  const set = (patch: Partial<CaseRequest>) => setReq((r) => (r ? { ...r, ...patch } : r))
  const overrides = req.overrides
  const checks = [...data.case.notes, ...v.checks]

  return (
    <div className="bench">
      <Story
        assumptions={data.case.assumptions}
        industry={data.case.industry}
        industryMatch={data.case.industry_match}
        yahooIndustry={c.industry}
        reference={reference}
        onSet={(k, val) => set({ overrides: { ...overrides, [k]: val } })}
        onReset={(k) => {
          const o = { ...overrides }
          delete o[k]
          set({ overrides: o })
        }}
        onResetAll={() => set({ overrides: {}, industry: null })}
        overrideCount={Object.keys(overrides).length + (req.industry ? 1 : 0)}
        onIndustry={(name) => set({ industry: name })}
        onTip={setTip}
        onHome={() => {
          setReq(null)
          setData(null)
          setMc(null)
          document.title = 'EquiVal'
        }}
      />

      <main className={`results${busy ? ' busy' : ''}`}>
        <div className="title-row">
          <div className="company">
            <h1>{c.name}</h1>
            <p className="facts">
              {c.ticker}, {c.industry}, {c.country}. Statements to {c.as_of}, in {c.financial_currency}.
            </p>
          </div>
          <div className="actions">
            <button
              className="btn small quiet"
              onClick={() => navigator.clipboard?.writeText(window.location.href)}
              title="Copy a link that reopens this case with your changes"
            >
              Copy link
            </button>
            <select
              className="btn small quiet"
              value={scale}
              onChange={(e) => setScale(e.target.value)}
              aria-label="How amounts are shown in the Excel export"
              title="How amounts are shown in the Excel export; the cells keep full values"
            >
              <option value="auto">Amounts: auto</option>
              <option value="millions">In millions</option>
              <option value="thousands">In thousands</option>
              <option value="units">In units</option>
            </select>
            <button
              className="btn small"
              disabled={exporting}
              onClick={async () => {
                setExporting(true)
                try {
                  const { blob, name } = await api.exportXlsx(req, scale)
                  const a = document.createElement('a')
                  a.href = URL.createObjectURL(blob)
                  a.download = name
                  a.click()
                  URL.revokeObjectURL(a.href)
                } catch (e) {
                  setError((e as Error).message)
                } finally {
                  setExporting(false)
                }
              }}
            >
              {exporting ? 'Exporting…' : 'Export to Excel'}
            </button>
          </div>
        </div>

        <section className="headline" aria-label="Value against price">
          <div className="verdict">
            <div className="big">
              {num(v.value_per_share)}
              <small>{c.financial_currency} a share</small>
            </div>
            <div className="vs">
              {v.price != null ? (
                <>
                  <span className={up ? 'gain' : 'loss'}>{signedPct(v.upside)}</span> against a price of {num(v.price)}
                </>
              ) : (
                'No market price'
              )}
            </div>
          </div>
          <PriceRuler value={v.value_per_share} price={v.price} band={band} currency={c.financial_currency} />
        </section>

        {checks.length > 0 && (
          <div className="checks" aria-label="Review points">
            {checks.map((ch) => (
              <p className="check" data-level={ch.level} key={ch.message}>
                {ch.message}
              </p>
            ))}
          </div>
        )}
        {error && <p className="error">{error}</p>}

        <nav className="tabs" role="tablist">
          {TABS.map(([k, label]) => (
            <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>
              {label}
            </button>
          ))}
        </nav>
        {tab === 'model' && <ModelTab v={data} />}
        {tab === 'market' && <MarketTab req={req} v={data} />}
        {tab === 'risk' && (
          <RiskTab
            req={req}
            v={data}
            mc={mc}
            onTip={setTip}
            onSet={(k, val) => {
              const o = { ...overrides }
              if (val == null) delete o[k]
              else o[k] = val
              set({ overrides: o })
            }}
          />
        )}
        {tab === 'lbo' && <LBOTab req={req} v={data} />}
      </main>

      {tip && (
        <div className="tip" style={{ left: Math.min(tip.x, window.innerWidth - 360), top: tip.y }} role="tooltip">
          <b>{tip.title}</b>
          <br />
          {tip.body}
        </div>
      )}
    </div>
  )
}
