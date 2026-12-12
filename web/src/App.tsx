import { useEffect, useMemo, useState } from 'react'
import { api, type CaseRequest, type MonteCarlo, type PrivateSheet, type Recent, type Reference, type ValueResponse } from './api'
import { EXAMPLE_SHEET } from './example'
import { PrivateForm } from './Private'
import { PriceRuler } from './charts'
import { money, num, signedPct } from './format'
import { Story, type TipState } from './Story'
import { LBOTab, MarketTab, ModelTab, RiskTab } from './tabs'

const EXAMPLES = ['AAPL', 'MC.PA', 'NVDA', 'AIR.PA', 'RIVN']

// A private company's sheet stays in this browser tab: never in the link, never on the server.
const SHEET_KEY = 'equival.private-sheet'

function savedSheet(): PrivateSheet | null {
  try {
    return JSON.parse(sessionStorage.getItem(SHEET_KEY) ?? 'null')
  } catch {
    return null
  }
}

function readUrl(): CaseRequest | null {
  const p = new URLSearchParams(window.location.search)
  const ticker = p.get('t')
  // ?example=1 opens the fictional private company: one link to share, nothing to fill in.
  const sheet = p.get('example') ? EXAMPLE_SHEET : p.get('private') ? savedSheet() : null
  if (!ticker && !sheet) return null
  let overrides: Record<string, number> = {}
  try {
    overrides = JSON.parse(p.get('o') ?? '{}')
  } catch {
    /* ignore a broken link */
  }
  return { ticker: ticker ?? '', company: sheet ?? undefined, overrides, industry: p.get('i') }
}

function writeUrl(req: CaseRequest | null) {
  const p = new URLSearchParams()
  if (req?.company) {
    sessionStorage.setItem(SHEET_KEY, JSON.stringify(req.company))
    p.set('private', '1')
    if (Object.keys(req.overrides).length) p.set('o', JSON.stringify(req.overrides))
    if (req.industry) p.set('i', req.industry)
  } else if (req) {
    p.set('t', req.ticker)
    if (Object.keys(req.overrides).length) p.set('o', JSON.stringify(req.overrides))
    if (req.industry) p.set('i', req.industry)
  }
  const q = p.toString()
  window.history.replaceState(null, '', q ? `?${q}` : window.location.pathname)
}

function ago(at: number): string {
  const m = Math.max(1, Math.round((Date.now() / 1000 - at) / 60))
  if (m < 60) return `${m} min ago`
  const h = Math.round(m / 60)
  if (h < 48) return `${h} h ago`
  return `${Math.round(h / 24)} days ago`
}

/** Companies valued lately: one click reopens them from the cache, with no new data request. */
function RecentList({ items, onGo, busy }: { items: Recent[]; onGo: (t: string) => void; busy: boolean }) {
  return (
    <section className="recent" aria-label="Recently valued">
      <h2>Recently valued</h2>
      <ul>
        {items.map((r) => {
          const gap = r.market_cap ? r.equity_value / r.market_cap - 1 : null
          return (
            <li key={r.ticker}>
              <button onClick={() => onGo(r.ticker)} disabled={busy}>
                <span className="who">
                  <b>{r.name}</b>
                  <span>{r.ticker}</span>
                </span>
                <span className="what">
                  {money(r.equity_value)} {r.currency} against {money(r.market_cap)}
                </span>
                <span className={`${gap != null && gap >= 0 ? 'gain' : 'loss'}${r.alert ? ' flagged' : ''}`}>
                  {signedPct(gap)}
                  {r.alert && (
                    <>
                      <span className="alert-dot" data-level={r.alert.level} aria-hidden="true" />
                      <span className="alert-tip" role="tooltip">
                        <b>Valued with a data alert</b>
                        <br />
                        {r.alert.message}
                        {r.alert.count > 1 ? ` (and ${r.alert.count - 1} more)` : ''}
                      </span>
                    </>
                  )}
                </span>
                <span className="when">{ago(r.at)}</span>
                {r.alert && (
                  <span className="alert-why" data-level={r.alert.level}>
                    {r.alert.message}
                    {r.alert.count > 1 ? ` (and ${r.alert.count - 1} more)` : ''}
                  </span>
                )}
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function Start({
  onGo,
  onPrivate,
  onExample,
  error,
  busy,
}: {
  onGo: (t: string) => void
  onPrivate: () => void
  onExample: () => void
  error: string | null
  busy: boolean
}) {
  const [t, setT] = useState('')
  const [recent, setRecent] = useState<Recent[]>([])
  useEffect(() => {
    api.recent().then(setRecent, () => setRecent([]))
  }, [])
  return (
    <main className="start home">
      <div className="start-inner">
        <h1>What is the business worth, and what are you assuming to say so?</h1>
        <p className="lede">
          EquiVal builds a discounted cash flow valuation the way Damodaran teaches it, and tells you where every number came from so you can change the
          ones you disagree with. Then it checks the story against the price, the peers and a buyout.
        </p>
        <div className="doors">
          <section className="door" aria-labelledby="door-listed">
            <h2 id="door-listed">A listed company</h2>
            <p>Type a ticker: EquiVal reads the filings, the market and the analysts' forecasts.</p>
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
          </section>
          <section className="door" aria-labelledby="door-private">
            <h2 id="door-private">A private company</h2>
            <p>Enter its accounts and the management's business plan, or fill in the Excel template. Nothing you enter is kept.</p>
            <div className="door-actions">
              <button className="btn" onClick={onPrivate} disabled={busy}>
                Enter its figures
              </button>
              <a className="btn quiet" href="/api/template" download>
                Download the template
              </a>
            </div>
            <p className="examples">
              Or try
              <button onClick={onExample} disabled={busy}>
                a fictional machinery maker, with an asking price
              </button>
            </p>
          </section>
        </div>
        {recent.length > 0 && <RecentList items={recent} onGo={onGo} busy={busy} />}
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
  const [sheetForm, setSheetForm] = useState(false)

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

  const goHome = () => {
    setReq(null)
    setData(null)
    setMc(null)
    setSheetForm(false)
    setError(null)
    document.title = 'EquiVal'
  }

  if (sheetForm || (req?.company && !data && error)) {
    return (
      <PrivateForm
        reference={reference}
        initial={req?.company ?? savedSheet()}
        busy={busy}
        error={error}
        onBack={goHome}
        onValue={(s) => {
          setData(null)
          setMc(null)
          setSheetForm(false)
          setReq({ ticker: '', company: s, overrides: {}, industry: null })
        }}
      />
    )
  }
  if (!req || (!data && error)) {
    return (
      <Start
        onPrivate={() => {
          setError(null)
          setSheetForm(true)
        }}
        onExample={() => {
          setError(null)
          setData(null)
          setMc(null)
          setReq({ ticker: '', company: EXAMPLE_SHEET, overrides: {}, industry: null })
        }}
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
        <p className="loading">{req.company ? `Valuing ${req.company.name}…` : `Reading ${req.ticker}'s statements and market data…`}</p>
      </main>
    )
  }

  const v = data.valuation
  const c = data.company
  const up = v.upside != null && v.upside >= 0
  const set = (patch: Partial<CaseRequest>) => setReq((r) => (r ? { ...r, ...patch } : r))
  const overrides = req.overrides
  const checks = [...data.case.notes, ...v.checks]
  // The whole business against what the market pays for it, in the quote currency: equity value
  // against market capitalisation, and enterprise value against the market's enterprise value.
  const a = data.case.assumptions
  const shares = a.shares.value
  const fx = data.case.fx_to_price_currency.value || 1
  const claims = (a.debt.value + a.minority_interest.value + a.options_value.value - a.cash.value - a.non_operating_assets.value) * fx
  const equity = v.value_per_share * shares
  const cap = v.price != null ? v.price * shares : null
  // What the value implies as a multiple, against what the market (or the seller) pays: the same
  // gap, said in the terms a deal team uses. Operating income after the lease adjustment, the figure
  // the model values; revenue when there is no operating profit to divide by.
  const ebit = (a.operating_income.value + (a.lease_interest?.value ?? 0)) * fx
  const base = ebit > 0 ? ebit : a.revenue.value * fx
  const baseLabel = ebit > 0 ? 'operating income' : 'revenue'
  const times = (x: number | null) => (x == null || !Number.isFinite(x) || base <= 0 ? '–' : `${x.toFixed(1)}x`)
  const gap = cap ? equity / cap - 1 : null
  const cur = c.currency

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
        onHome={goHome}
      />

      <main className={`results${busy ? ' busy' : ''}`}>
        <div className="title-row">
          <div className="company">
            <h1>{c.name}</h1>
            <p className="facts">
              {c.private ? 'Private company' : c.ticker}, {c.industry}, {c.country}. {c.private ? 'Figures' : 'Statements'} to {c.as_of}{!c.private && c.statements ? `, from ${c.statements === 'SEC filings' ? 'the SEC filings' : 'Yahoo Finance'}` : ''}, in {c.financial_currency}.
            </p>
          </div>
          <div className="actions">
            {c.private ? (
              <button className="btn small quiet" onClick={() => setSheetForm(true)} title="Change the figures of the company sheet">
                Edit the figures
              </button>
            ) : (
              <button
                className="btn small quiet"
                onClick={() => navigator.clipboard?.writeText(window.location.href)}
                title="Copy a link that reopens this case with your changes"
              >
                Copy link
              </button>
            )}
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
              {money(equity)}
              <small>{cur} of equity value</small>
            </div>
            <div className="vs">
              {cap != null ? (
                <>
                  <span className={gap != null && gap >= 0 ? 'gain' : 'loss'}>{signedPct(gap)}</span>{' '}
                  {c.private ? `against the ${money(cap)} ${cur} of equity the asking price implies` : `against a market capitalisation of ${money(cap)} ${cur}`}
                </>
              ) : c.private ? (
                'No asking price entered: edit the figures to add one and see what it assumes'
              ) : (
                'No market price'
              )}
            </div>
            <dl className="also">
              <div>
                <dt>Enterprise value</dt>
                <dd>
                  {money(equity + claims)} against {cap != null ? money(cap + claims) : '–'} {c.private ? 'asked' : 'at market'}
                </dd>
              </div>
              <div>
                <dt>As a multiple of {baseLabel}</dt>
                <dd>
                  {times((equity + claims) / base)} for this value
                  {cap != null && (
                    <>
                      , against {times((cap + claims) / base)} {c.private ? 'in the asking price' : 'paid by the market'}
                    </>
                  )}
                </dd>
              </div>
              {!c.private && (
                <div>
                  <dt>Per share</dt>
                  <dd>
                    {num(v.value_per_share)} against a price of {num(v.price)}{' '}
                    <span className={up ? 'gain' : 'loss'}>{signedPct(v.upside)}</span>
                  </dd>
                </div>
              )}
            </dl>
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
