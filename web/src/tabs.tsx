import { useEffect, useRef, useState } from 'react'
import { api, type CaseRequest, type CompsResponse, type TrackRow, type Implied, type LBOResponse, type LBOStory, type MonteCarlo, type Scenarios, type Sensitivity, type Sourced, type ValueResponse } from './api'
import { Histogram, ProjectionChart, Tornado } from './charts'
import { axisText, heatColor } from './heat'
import { editable, money, num, parse, pct, show, type Kind, terms } from './format'
import { DRIVER_KIND, DRIVER_LABEL } from './model'
import { Mark, type ShowTip } from './Story'

/** What the accounts say for each driver the price is solved for; cost of capital has no reported figure. */
const LAST_REPORTED: Record<string, (r: TrackRow) => number | null> = {
  growth: (r) => r.growth,
  target_margin: (r) => r.margin,
  sales_to_capital: (r) => r.sales_to_capital,
}

/** Fetch something that depends on the case, cancel it when the case changes. */
function useCase<T>(req: CaseRequest, load: (r: CaseRequest, s: AbortSignal) => Promise<T>, extra = ''): { data: T | null; error: string | null; busy: boolean } {
  const [state, setState] = useState<{ data: T | null; error: string | null; busy: boolean }>({ data: null, error: null, busy: true })
  const key = JSON.stringify(req) + extra
  useEffect(() => {
    const ctrl = new AbortController()
    setState((s) => ({ ...s, busy: true }))
    load(req, ctrl.signal)
      .then((data) => setState({ data, error: null, busy: false }))
      .catch((e: Error) => {
        if (e.name !== 'AbortError') setState({ data: null, error: e.message, busy: false })
      })
    return () => ctrl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return state
}

function Section({ title, sub, children }: { title: string; sub?: string; children: React.ReactNode }) {
  return (
    <section className="section">
      <h3>{title}</h3>
      {sub && <p className="sub">{sub}</p>}
      <div className="body">{children}</div>
    </section>
  )
}

// ------------------------------------------------------------------ the model

const ROWS: { key: string; label: string; f: (v: number | null) => string; total?: boolean; muted?: boolean }[] = [
  { key: 'growth', label: 'Revenue growth', f: (v) => pct(v), muted: true },
  { key: 'revenue', label: 'Revenue', f: (v) => money(v) },
  { key: 'margin', label: 'Operating margin', f: (v) => pct(v), muted: true },
  { key: 'ebit', label: 'Operating income', f: (v) => money(v) },
  { key: 'tax', label: 'Tax rate', f: (v) => pct(v), muted: true },
  { key: 'nopat', label: 'After-tax operating income', f: (v) => money(v) },
  { key: 'reinvestment', label: '− Reinvestment', f: (v) => money(v) },
  { key: 'fcff', label: 'Free cash flow to firm', f: (v) => money(v), total: true },
  { key: 'roic', label: 'Return on capital', f: (v) => pct(v), muted: true },
  { key: 'wacc', label: 'Cost of capital', f: (v) => pct(v, 2), muted: true },
  { key: 'pv_fcff', label: 'Present value', f: (v) => money(v) },
]

/** Which reported ratio sits under each projected row. */
const ACTUAL: Record<string, keyof TrackRow> = {
  growth: 'growth',
  revenue: 'revenue',
  margin: 'margin',
  ebit: 'operating_income',
  tax: 'tax_rate',
  roic: 'roic',
}

const TERMINAL: Record<string, string> = {
  revenue: 't_revenue',
  ebit: 't_ebit',
  nopat: 't_nopat',
  reinvestment: 't_reinvestment',
  fcff: 't_fcff',
}

export function ModelTab({ v }: { v: ValueResponse }) {
  const val = v.valuation
  const y = val.years
  const a = v.case.assumptions
  const cur = v.company.financial_currency
  const record = v.company.track_record
  const past = record.rows.filter((r) => r.revenue != null)
  const pastLabels = past.map((r) => `FY${r.year.slice(2, 4)}`)
  const labels = [...y.revenue.map((_, i) => `Y${i + 1}`), 'Stable']
  const terminalExtra: Record<string, number | null> = {
    growth: a.terminal_growth.value,
    margin: a.target_margin.value,
    tax: a.marginal_tax.value,
    roic: a.terminal_roic.value,
    wacc: a.wacc_terminal.value,
  }
  const bridge: [string, number | null, boolean?][] = [
    ['Present value of cash flows, years 1–10', val.pv_cash_flows],
    ['Present value of the terminal value', val.pv_terminal_value],
    ['Value of the operating business', val.operating_value, true],
  ]
  if (a.probability_of_failure.value > 0) bridge.push(['After the chance of failure', val.operating_value_after_failure, true])
  bridge.push(
    ['− Debt, with leases', -a.debt.value],
    ['− Minority interests', -a.minority_interest.value],
    ['+ Cash', a.cash.value],
    ['+ Non-operating assets', a.non_operating_assets.value],
    ['Value of equity', val.equity_value, true],
  )
  if (a.options_value.value) bridge.push(['− Employee options', -a.options_value.value], ['Value of common equity', val.common_equity_value, true])
  const coc = v.case.cost_of_capital
  return (
    <div className="panel">
      <TrackRecordSection v={v} />

      <Section
        title="Ten years, then stable growth"
        sub={`In ${cur}. Grey columns are reported fiscal years${past.some((r) => r.source?.startsWith('SEC')) ? ', from the annual reports filed with the SEC (hover a year for its filing)' : ''}; year 1 starts after the twelve months to ${v.company.as_of}.`}
      >
        <ProjectionChart
          revenue={[...past.map((r) => r.revenue as number), ...(y.revenue as number[]), val.terminal.t_revenue ?? 0]}
          fcff={[...past.map(() => null), ...(y.fcff as number[]), val.terminal.t_fcff ?? 0]}
          labels={[...pastLabels, ...labels]}
          actual={past.length}
        />
        <div className="table-wrap" style={{ marginTop: 16 }}>
          <table>
            <thead>
              <tr>
                <th />
                {pastLabels.map((l, i) => (
                  <th key={l} className={i === past.length - 1 ? 'actual last' : 'actual'} title={past[i].source ?? undefined}>
                    {l}
                  </th>
                ))}
                {labels.map((l) => (
                  <th key={l} className={l === 'Stable' ? 'terminal' : undefined}>
                    {l}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {ROWS.map((r) => (
                <tr key={r.key} className={r.total ? 'total' : r.muted ? 'muted' : undefined}>
                  <td>{r.label}</td>
                  {past.map((p, i) => (
                    <td key={p.year} className={i === past.length - 1 ? 'actual last' : 'actual'}>
                      {ACTUAL[r.key] ? r.f(p[ACTUAL[r.key]] as number | null) : ''}
                    </td>
                  ))}
                  {(y[r.key] ?? []).map((x, i) => (
                    <td key={i}>{r.f(x)}</td>
                  ))}
                  <td className="terminal">
                    {TERMINAL[r.key] ? r.f(val.terminal[TERMINAL[r.key]]) : r.key in terminalExtra ? r.f(terminalExtra[r.key]) : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <div className="split">
        <Section title="From the business to one share">
          <table className="bridge">
            <tbody>
              {bridge.map(([label, x, total]) => (
                <tr key={label} className={total ? 'total' : undefined}>
                  <td>{label}</td>
                  <td>{money(x)}</td>
                </tr>
              ))}
              <tr className="total">
                <td>
                  {terms(v.company.private).perShare} ({cur})
                </td>
                <td>{num(val.value_per_share)}</td>
              </tr>
            </tbody>
          </table>
          <p className="sub" style={{ marginTop: 12 }}>
            {pct(val.terminal_share, 0)} of the operating value comes after year 10.
          </p>
        </Section>
        <Section title="Cost of capital" sub="Bottom-up: the industry's beta, relevered at the company's own debt.">
          <table className="bridge">
            <tbody>
              <tr><td>Risk-free rate</td><td>{pct(coc.risk_free, 2)}</td></tr>
              <tr><td>Levered beta (unlevered {num(coc.unlevered_beta)})</td><td>{num(coc.levered_beta)}</td></tr>
              <tr><td>× Equity risk premium</td><td>{pct(coc.equity_risk_premium, 2)}</td></tr>
              <tr><td>+ Country risk premium</td><td>{pct(coc.country_risk_premium, 2)}</td></tr>
              <tr className="total"><td>Cost of equity</td><td>{pct(coc.cost_of_equity, 2)}</td></tr>
              <tr><td>Synthetic rating</td><td>{coc.rating}</td></tr>
              <tr><td>After-tax cost of debt</td><td>{pct(coc.after_tax_cost_of_debt, 2)}</td></tr>
              <tr><td>Weights, equity and debt</td><td>{pct(coc.equity_weight, 0)} / {pct(coc.debt_weight, 0)}</td></tr>
              <tr className="total"><td>Cost of capital, years 1–5</td><td>{pct(a.wacc_initial.value, 2)}</td></tr>
            </tbody>
          </table>
        </Section>
      </div>
    </div>
  )
}

function TrackRecordSection({ v }: { v: ValueResponse }) {
  const s = v.company.track_record.summary
  const a = v.case.assumptions
  const roic10 = v.valuation.years.roic?.[9] ?? null
  if (s.years < 2) return null
  const rows: [string, number | null, number | null, string, 'pct' | 'ratio'][] = [
    ['Revenue growth', s.revenue_cagr, a.growth_years_2_5.value, `a year over ${s.years - 1} years; yours for years 2–5`, 'pct'],
    ['Operating margin', s.average_margin, a.target_margin.value, 'average; yours is the target', 'pct'],
    ['Sales to capital', s.incremental_sales_to_capital ?? s.average_sales_to_capital, a.sales_to_capital_1_5.value,
      s.incremental_sales_to_capital != null ? 'extra revenue per extra unit of capital' : 'average', 'ratio'],
    ['Effective tax rate', s.average_tax_rate, a.effective_tax.value, 'average', 'pct'],
    ['Return on capital', s.average_roic, roic10, 'average; yours in year 10', 'pct'],
  ]
  const gap = (past: number | null, yours: number | null, kind: 'pct' | 'ratio') => {
    if (past == null || yours == null) return '–'
    const d = yours - past
    return kind === 'pct' ? `${d >= 0 ? '+' : '−'}${num(Math.abs(d) * 100, 1)} pts` : `${d >= 0 ? '+' : '−'}${num(Math.abs(d), 2)}`
  }
  return (
    <Section
      title="Your story against the record"
      sub={`The last ${s.years} reported fiscal years, in the same terms as the forecast. A wide gap is not wrong, but it needs a reason.`}
    >
      <table className="bridge" style={{ maxWidth: 760 }}>
        <thead>
          <tr>
            <th />
            <th>Reported</th>
            <th>Your story</th>
            <th>Gap</th>
            <th style={{ textAlign: 'left' }}>Measured as</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, past, yours, how, kind]) => (
            <tr key={label}>
              <td>{label}</td>
              <td>{kind === 'pct' ? pct(past) : num(past)}</td>
              <td>{kind === 'pct' ? pct(yours) : num(yours)}</td>
              <td>{gap(past, yours, kind)}</td>
              <td className="muted" style={{ textAlign: 'left', whiteSpace: 'normal' }}>{how}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Section>
  )
}

// ------------------------------------------------------------------ the market

export function MarketTab({ req, v }: { req: CaseRequest; v: ValueResponse }) {
  const rev = useCase<Implied[]>(req, api.reverse)
  const [peerText, setPeerText] = useState<string | null>(null)
  const peers = peerText == null ? null : peerText.split(/[\s,;]+/).filter(Boolean)
  const comps = useCase<CompsResponse>(req, (r, s) => api.comps({ ...r, peers }, s), JSON.stringify(peers))
  const [draft, setDraft] = useState('')
  useEffect(() => {
    if (comps.data && peerText == null) setDraft(comps.data.peers.map((p) => p.ticker).join(', '))
  }, [comps.data, peerText])
  const cur = v.company.financial_currency
  const price = v.valuation.price
  const rows = v.company.track_record.rows
  const last = rows.length ? rows[rows.length - 1] : null
  return (
    <div className="panel">
      <Section
        title="What the price already assumes"
        sub={
          price == null
            ? 'Enter an asking price in the company sheet to see what it assumes.'
            : `To justify ${terms(v.company.private).price} of ${show(price, 'price')}, one driver alone would have to move to the first column, the rest of your story held. Set it against your story and against what the company last reported.`
        }
      >
        {rev.error && <p className="error">{rev.error}</p>}
        <table className={`implied-table${rev.busy ? ' busy' : ''}`}>
          <thead>
            <tr>
              <th></th>
              <th>The price implies</th>
              <th>Your story</th>
              <th>Last reported{last ? ` (${last.year.slice(0, 4)})` : ''}</th>
            </tr>
          </thead>
          <tbody>
            {(rev.data ?? []).map((r) => {
              const kind = DRIVER_KIND[r.driver] ?? 'pct'
              const reported = last ? LAST_REPORTED[r.driver]?.(last) : null
              return (
                <tr key={r.driver}>
                  <th scope="row">{DRIVER_LABEL[r.driver] ?? r.driver}</th>
                  <td className="num">
                    {r.implied == null ? 'none' : show(r.implied, kind)}
                    {r.implied == null && <p className="sub">{r.message}</p>}
                  </td>
                  <td>{show(r.current, kind)}</td>
                  <td className="muted">{reported == null ? 'not reported' : show(reported, kind)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </Section>

      <Section
        title="What the market pays for similar companies"
        sub="Interquartile range of each multiple, applied to this company's own figures. A cross-check, not a second valuation."
      >
        <form
          className="peer-input"
          onSubmit={(e) => {
            e.preventDefault()
            setPeerText(draft)
          }}
        >
          <input value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Peer tickers, comma separated" placeholder="Peer tickers, e.g. RMS.PA, KER.PA" />
          <button className="btn small" type="submit">
            Compare
          </button>
        </form>
        {comps.data?.suggested && comps.data.peers.length > 0 && (
          <p className="sub" style={{ marginBottom: 12 }}>
            Suggested from Yahoo's similar companies and the industry's largest names, kept when they share the industry or the
            sector and are within ten times the size. Edit the list: a good peer set is a judgment, not a lookup.
          </p>
        )}
        {comps.data?.suggested && (comps.data.left_out?.length ?? 0) > 0 && (
          <p className="sub left-out" style={{ marginBottom: 12 }}>
            Left out:{' '}
            {comps.data
              .left_out!.slice(0, 6)
              .map((p) => `${p.name} (${p.why})`)
              .join(', ')}
            {comps.data.left_out!.length > 6 ? ` and ${comps.data.left_out!.length - 6} more` : ''}.
          </p>
        )}
        {comps.data && comps.data.peers.length === 0 && (
          <p className="sub" style={{ marginBottom: 12 }}>
            Type the tickers of comparable companies, separated by commas, then compare.
          </p>
        )}
        {comps.error && <p className="error">{comps.error}</p>}
        {comps.data?.peer_check && (
          <div className="peer-check">
            <p>
              <b>{num(comps.data.peer_check.ours, 1)}x</b> {comps.data.peer_check.label} implied by your value,{' '}
              <b>{num(comps.data.peer_check.market, 1)}x</b> paid by the market for this company,{' '}
              <b>{num(comps.data.peer_check.peers_median, 1)}x</b> median of the {comps.data.peer_check.peers} peers below
              (quartiles {num(comps.data.peer_check.peers_q1, 1)}x to {num(comps.data.peer_check.peers_q3, 1)}x).
            </p>
            {comps.data.peer_check.message && (
              <p className="check" data-level="medium">
                {comps.data.peer_check.message}
              </p>
            )}
          </div>
        )}
        {comps.data && (
          <div className={comps.busy ? 'busy' : undefined}>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Company</th>
                    <th>Market cap</th>
                    <th>Growth</th>
                    <th>Op. margin</th>
                    <th>EV / Revenue</th>
                    <th>EV / EBITDA</th>
                    <th>EV / EBIT</th>
                    <th>P / E</th>
                  </tr>
                </thead>
                <tbody>
                  {comps.data.peers.map((p) => (
                    <tr key={String(p.ticker)}>
                      <td>
                        {String(p.name)} <span className="muted">{String(p.ticker)}</span>
                        {comps.data!.why?.[String(p.ticker)] && <span className="why">{comps.data!.why[String(p.ticker)]}</span>}
                      </td>
                      <td>{money(p.market_cap as number)}</td>
                      <td>{pct(p.revenue_growth as number)}</td>
                      <td>{pct(p.operating_margin as number)}</td>
                      {(['ev_revenue', 'ev_ebitda', 'ev_ebit', 'pe'] as const).map((k) => (
                        <td key={k}>{p[k] == null ? '–' : `${num(p[k] as number, 1)}x`}</td>
                      ))}
                    </tr>
                  ))}
                  {(['q1', 'median', 'q3'] as const).map((q) => (
                    <tr key={q} className={q === 'median' ? 'total' : 'muted'}>
                      <td>{q === 'q1' ? 'Lower quartile' : q === 'median' ? 'Median' : 'Upper quartile'}</td>
                      <td />
                      <td />
                      <td />
                      {(['ev_revenue', 'ev_ebitda', 'ev_ebit', 'pe'] as const).map((k) => (
                        <td key={k}>{comps.data!.stats[k]?.[q] == null ? '–' : `${num(comps.data!.stats[k][q], 1)}x`}</td>
                      ))}
                    </tr>
                  ))}
                  <tr className="benchmark">
                    <td>
                      {comps.data.benchmark.industry}, {comps.data.benchmark.region}
                      <span className="why">
                        {comps.data.benchmark.firms ? `${comps.data.benchmark.firms} firms, ` : ''}
                        {comps.data.benchmark.dated}
                      </span>
                    </td>
                    <td />
                    <td />
                    <td />
                    {(['ev_revenue', 'ev_ebitda', 'ev_ebit', 'pe'] as const).map((k) => {
                      const m = comps.data!.benchmark.rows[k]?.multiple
                      return <td key={k}>{m == null ? '–' : `${num(m, 1)}x`}</td>
                    })}
                  </tr>
                </tbody>
              </table>
            </div>
            <table className="bridge" style={{ marginTop: 24 }}>
              <thead>
                <tr>
                  <th>
                    {terms(v.company.private).perShare} ({cur}) implied by
                  </th>
                  <th>Low</th>
                  <th>Median</th>
                  <th>High</th>
                  <th>Industry</th>
                </tr>
              </thead>
              <tbody>
                {(['ev_revenue', 'ev_ebitda', 'ev_ebit', 'pe'] as const).map((k) => {
                  const i = comps.data!.implied_per_share[k]
                  return (
                    <tr key={k}>
                      <td>{comps.data!.stats[k]?.label}</td>
                      <td>{num(i?.low)}</td>
                      <td>{num(i?.mid)}</td>
                      <td>{num(i?.high)}</td>
                      <td>{num(comps.data!.benchmark.rows[k]?.per_share)}</td>
                    </tr>
                  )
                })}
                <tr className="total">
                  <td>Your DCF</td>
                  <td />
                  <td>{num(v.valuation.value_per_share)}</td>
                  <td className="muted">
                    {terms(v.company.private).priceShort} {num(price)}
                  </td>
                  <td />
                </tr>
              </tbody>
            </table>
            <p className="sub" style={{ marginTop: 12 }}>
              {comps.data.note} The industry line is Damodaran's aggregate multiple (total value over total earnings, profitable
              firms only for the earnings multiples), a reference that does not depend on the peers you pick.
            </p>
          </div>
        )}
        {comps.busy && !comps.data && <p className="loading">Reading peer multiples…</p>}
      </Section>
    </div>
  )
}

// ------------------------------------------------------------------ risk

const AXES = [
  ['wacc', 'Cost of capital'],
  ['terminal_growth', 'Stable growth'],
  ['growth', 'Revenue growth'],
  ['target_margin', 'Target margin'],
  ['sales_to_capital_1_5', 'Sales to capital'],
] as const

const STORY_ROWS: [string, string, Kind][] = [
  ['growth_next_year', 'Revenue growth, next year', 'pct'],
  ['growth_years_2_5', 'Revenue growth, years 2–5', 'pct'],
  ['target_margin', 'Target operating margin', 'pct'],
  ['sales_to_capital_1_5', 'Sales to capital', 'ratio'],
]

function EdgeCell({ s, kind, label, onSet, onReset, onTip }: { s: Sourced; kind: Kind; label: string; onSet: (v: number) => void; onReset: () => void; onTip: ShowTip }) {
  const [draft, setDraft] = useState<string | null>(null)
  // What the cell showed when it took focus: leaving it untouched must not write that back,
  // or a value that changed meanwhile (a refetch in flight) would be overwritten.
  const shown = useRef<string | null>(null)
  const commit = () => {
    if (draft == null) return
    if (draft === shown.current) {
      setDraft(null)
      return
    }
    const v = parse(draft, kind)
    setDraft(null)
    if (v != null && Math.abs(v - s.value) > 1e-12) onSet(v)
  }
  return (
    <td className="edge">
      <Mark s={s} onTip={onTip} label={label} />
      <input
        aria-label={label}
        className={`cell${s.source === 'user' ? ' user' : ''}`}
        value={draft ?? show(s.value, kind)}
        onFocus={(e) => {
          shown.current = editable(s.value, kind)
          setDraft(shown.current)
          requestAnimationFrame(() => e.target.select())
        }}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
          if (e.key === 'Escape') {
            setDraft(null)
            ;(e.target as HTMLInputElement).blur()
          }
        }}
        inputMode="decimal"
        spellCheck={false}
      />
      {s.source === 'user' && (
        <button className="reset" onClick={onReset} title="Back to the edge the data gives">
          reset
        </button>
      )}
    </td>
  )
}

export function RiskTab({
  req,
  v,
  mc,
  onTip,
  onSet,
}: {
  req: CaseRequest
  v: ValueResponse
  mc: MonteCarlo | null
  onTip: ShowTip
  onSet: (key: string, value: number | null) => void
}) {
  const stories = useCase<Scenarios>(req, api.scenarios)
  const [x, setX] = useState<string>('wacc')
  const [y, setY] = useState<string>('terminal_growth')
  const sens = useCase<Sensitivity>(req, (r, s) => api.sensitivity({ ...r, x, y }, s), x + y)
  const price = v.valuation.price
  const base = v.valuation.value_per_share
  const rows = v.tornado
    .filter((t) => t.low_value != null && t.high_value != null)
    .map((t) => {
      const kind = DRIVER_KIND[t.driver] ?? 'pct'
      return { name: t.driver, low: t.low_value!, high: t.high_value!, lowText: show(t.low_input, kind), highText: show(t.high_input, kind) }
    })
  return (
    <div className="panel">
      <Section title="What moves the value most" sub="Each bar swings one driver between a low and a high case and keeps everything else.">
        <Tornado rows={rows} base={base} price={price} label={(n) => DRIVER_LABEL[n] ?? n} />
      </Section>

      <Section
        title="Two drivers at once"
        sub={`${terms(v.company.private).perShare}. Green cells are above ${terms(v.company.private).todays}, red below; the outlined cell is your case.`}
      >
        <div className="peer-input" style={{ maxWidth: 520 }}>
          <select className="industry-select" value={y} onChange={(e) => setY(e.target.value)} aria-label="Rows">
            {AXES.map(([k, l]) => (
              <option key={k} value={k} disabled={k === x}>
                Rows: {l}
              </option>
            ))}
          </select>
          <select className="industry-select" value={x} onChange={(e) => setX(e.target.value)} aria-label="Columns">
            {AXES.map(([k, l]) => (
              <option key={k} value={k} disabled={k === y}>
                Columns: {l}
              </option>
            ))}
          </select>
        </div>
        {sens.error && <p className="error">{sens.error}</p>}
        {sens.data && (
          <div className={`table-wrap${sens.busy ? ' busy' : ''}`}>
            <table className="heat">
              <thead>
                <tr>
                  <th />
                  {sens.data.x_values.map((xv) => (
                    <th key={xv}>{axisText(sens.data!.x, xv)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {sens.data.values.map((row, i) => (
                  <tr key={i}>
                    <td>{axisText(sens.data!.y, sens.data!.y_values[i])}</td>
                    {row.map((cell, j) => (
                      <td key={j} className={i === 2 && j === 2 ? 'base' : undefined} style={{ background: heatColor(cell, price) }}>
                        {num(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section
        title="Three stories"
        sub="The bear and bull edges come from the data: the analysts' lowest and highest revenue estimates, the company's worst and best years. Hover a mark for its source, type to change an edge. The cost of capital stays as in your case; the grid above moves it."
      >
        {stories.error && <p className="error">{stories.error}</p>}
        {stories.data && (
          <div className={`table-wrap${stories.busy ? ' busy' : ''}`}>
            <table className="stories">
              <thead>
                <tr>
                  <th />
                  <th>Bear</th>
                  <th>Your case</th>
                  <th>Bull</th>
                </tr>
              </thead>
              <tbody>
                {STORY_ROWS.map(([key, label, kind]) => {
                  const row = stories.data!.drivers[key]
                  if (!row) return null
                  return (
                    <tr key={key}>
                      <td>{label}</td>
                      {(['bear', 'base', 'bull'] as const).map((name) =>
                        name === 'base' ? (
                          <td key={name} className="base">
                            {show(row.base, kind)}
                          </td>
                        ) : (
                          <EdgeCell
                            key={name}
                            s={row[name]}
                            kind={kind}
                            label={`${label}, ${name}`}
                            onSet={(x) => onSet(`${name}.${key}`, x)}
                            onReset={() => onSet(`${name}.${key}`, null)}
                            onTip={onTip}
                          />
                        ),
                      )}
                    </tr>
                  )
                })}
                <tr className="total">
                  <td>{terms(v.company.private).perShare}</td>
                  {(['bear', 'base', 'bull'] as const).map((name) => (
                    <td key={name} title={stories.data!.values[name]?.message}>
                      {num(stories.data!.values[name]?.value_per_share)}
                    </td>
                  ))}
                </tr>
                <tr className="muted">
                  <td>Against {terms(v.company.private).todays}</td>
                  {(['bear', 'base', 'bull'] as const).map((name) => {
                    const x = stories.data!.values[name]?.value_per_share
                    return <td key={name}>{x == null || !price ? '–' : `${x >= price ? '+' : '−'}${pct(Math.abs(x / price - 1), 0)}`}</td>
                  })}
                </tr>
              </tbody>
            </table>
          </div>
        )}
        {stories.busy && !stories.data && <p className="loading">Reading the analysts' ranges…</p>}
      </Section>

      <Section
        title="Ten thousand draws between the two stories"
        sub="Each driver is drawn on its own between its bear and bull edge, most often near your case. The spread shows how far the evidence lets the value move; it is not a probability of anything."
      >
        {mc ? (
          <>
            <Histogram edges={mc.histogram.edges} counts={mc.histogram.counts} price={price} value={base} />
            <div className="stat-line">
              <span>
                Median <b>{num(mc.percentiles.p50)}</b>
              </span>
              <span>
                Middle half <b>{num(mc.percentiles.p25)}</b> to <b>{num(mc.percentiles.p75)}</b>
              </span>
              <span>
                90 % of draws <b>{num(mc.percentiles.p5)}</b> to <b>{num(mc.percentiles.p95)}</b>
              </span>
              {mc.probability_above_price != null && (
                <span>
                  Above {terms(v.company.private).todays} in <b>{pct(mc.probability_above_price, 0)}</b> of draws
                </span>
              )}
            </div>
          </>
        ) : (
          <p className="loading">Simulating…</p>
        )}
      </Section>
    </div>
  )
}

// ------------------------------------------------------------------ LBO

const LBO_FIELDS: [string, string, 'mult' | 'pct' | 'year'][] = [
  ['entry_multiple', 'Entry EV / EBITDA', 'mult'],
  ['exit_multiple', 'Exit EV / EBITDA', 'mult'],
  ['senior_multiple', 'Senior debt / EBITDA', 'mult'],
  ['senior_rate', 'Senior rate', 'pct'],
  ['sub_multiple', 'Subordinated debt / EBITDA', 'mult'],
  ['sub_rate', 'Subordinated rate', 'pct'],
  ['years', 'Holding period', 'year'],
  ['revolver_multiple', 'Revolver / EBITDA', 'mult'],
  ['revolver_rate', 'Revolver rate', 'pct'],
  ['max_leverage', 'Covenant: max net debt / EBITDA', 'mult'],
  ['min_dscr', 'Covenant: min debt cover', 'mult'],
  ['periods_per_year', 'Periods a year (1 or 4)', 'year'],
]

export function LBOTab({ req, v }: { req: CaseRequest; v: ValueResponse }) {
  const [lbo, setLbo] = useState<Record<string, number>>({})
  const res = useCase<LBOResponse>(req, (r, s) => api.lbo({ ...r, lbo }, s), JSON.stringify(lbo))
  const d = res.data
  const cur = v.company.financial_currency
  const r = d?.result
  return (
    <div className="panel">
      <Section title="If a fund bought the whole company" sub="Same operating story as the DCF, financed with debt and sold at the end of the holding period.">
        {res.error && <p className="error">{res.error}</p>}
        {d && r && (
          <div className={res.busy ? 'busy' : undefined}>
            <div className="headline" style={{ marginTop: 0 }}>
              <div className="verdict">
                <div className="big">
                  {pct(r.irr, 1)}
                  <small>IRR</small>
                </div>
                <div className="vs">{num(r.moic, 2)}x the equity in {d.assumptions.years.value} years</div>
              </div>
              <div className="stat-line">
                {LBO_FIELDS.map(([k, label, kind]) => (
                  <label key={k + d.assumptions[k].value} style={{ display: 'grid', gap: 2 }}>
                    <span className="muted" style={{ fontSize: 12 }}>{label}</span>
                    <input
                      className={`cell${d.assumptions[k].source === 'user' ? ' user' : ''}`}
                      style={{ width: 96, textAlign: 'left', border: '1px solid var(--rule)' }}
                      defaultValue={kind === 'pct' ? (d.assumptions[k].value * 100).toFixed(2) : d.assumptions[k].value.toFixed(kind === 'year' ? 0 : 1)}
                      title={d.assumptions[k].note}
                      onBlur={(e) => {
                        const raw = Number(e.target.value.replace(/[x%\s]/g, ''))
                        if (!Number.isFinite(raw)) return
                        const val = kind === 'pct' ? raw / 100 : raw
                        if (Math.abs(val - d.assumptions[k].value) > 1e-9) setLbo((o) => ({ ...o, [k]: val }))
                      }}
                      onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
                    />
                  </label>
                ))}
              </div>
            </div>
            {r.checks.map((c) => (
              <p className="check" data-level="high" key={c} style={{ marginTop: 16 }}>
                {c}
              </p>
            ))}
          </div>
        )}
        {res.busy && !d && <p className="loading">Building the buyout…</p>}
      </Section>

      {d && r && (
        <>
          <div className="split">
            <Section title="Sources and uses" sub={`In ${cur}, on ${money(d.ltm_ebitda)} of EBITDA.`}>
              <table className="bridge">
                <tbody>
                  <tr><td>Purchase price (enterprise value)</td><td>{money(r.uses.enterprise_value)}</td></tr>
                  <tr><td>Fees</td><td>{money(r.uses.fees)}</td></tr>
                  <tr className="total"><td>Uses</td><td>{money(r.uses.enterprise_value + r.uses.fees + r.uses.minimum_cash)}</td></tr>
                  <tr><td>Senior debt</td><td>{money(r.sources.senior_debt)}</td></tr>
                  <tr><td>Subordinated debt</td><td>{money(r.sources.subordinated_debt)}</td></tr>
                  <tr><td>Sponsor equity</td><td>{money(r.sources.sponsor_equity)}</td></tr>
                </tbody>
              </table>
            </Section>
            <Section title="Where the return comes from" sub="The equity gain split into its drivers.">
              <table className="bridge">
                <tbody>
                  <tr><td>EBITDA growth</td><td>{money(r.exit.bridge_ebitda_growth)}</td></tr>
                  <tr><td>Change in multiple</td><td>{money(r.exit.bridge_multiple)}</td></tr>
                  <tr><td>Debt paid down</td><td>{money(r.exit.bridge_deleveraging)}</td></tr>
                  <tr><td>Fees and other</td><td>{money(r.exit.bridge_fees_and_other)}</td></tr>
                  <tr className="total"><td>Equity gain</td><td>{money(r.exit.equity - r.sources.sponsor_equity)}</td></tr>
                </tbody>
              </table>
            </Section>
          </div>

          <Section
            title="Year by year"
            sub={`Covenants tested ${r.covenants.tested}: net debt / EBITDA at most ${num(r.covenants.max_leverage, 2)}x, debt service coverage at least ${num(r.covenants.min_dscr, 2)}x. A year is red when any of its periods breaches.`}
          >
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th />
                    {r.years.revenue.map((_, i) => (
                      <th key={i}>Y{i + 1}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {(
                    [
                      ['EBITDA', 'ebitda'],
                      ['− Interest', 'senior_interest', 'sub_interest', 'revolver_interest'],
                      ['− Taxes', 'taxes'],
                      ['− Capex', 'capex'],
                      ['− Working capital', 'nwc_change'],
                      ['Free cash flow', 'fcf'],
                      ['Senior debt, end', 'senior_end'],
                      ['Subordinated debt, end', 'sub_end'],
                      ['Revolver drawn, end', 'revolver_end'],
                    ] as string[][]
                  ).map(([label, ...keys]) => (
                    <tr key={label} className={label === 'Free cash flow' ? 'total' : undefined}>
                      <td>{label}</td>
                      {r.years.revenue.map((_, i) => (
                        <td key={i}>{money(keys.reduce((s, k) => s + (r.years[k][i] ?? 0), 0))}</td>
                      ))}
                    </tr>
                  ))}
                  {(
                    [
                      ['Net debt / EBITDA', 'leverage', 'leverage'],
                      ['Debt service coverage', 'dscr', 'dscr'],
                    ] as const
                  ).map(([label, key, covenant]) => (
                    <tr key={key} className="muted">
                      <td>{label}</td>
                      {r.years[key].map((x, i) => {
                        const broken = r.covenants.breaches.some((b) => b.year === i + 1 && b.covenant === covenant)
                        return (
                          <td key={i} style={broken ? { color: 'var(--loss)', fontWeight: 600 } : undefined} title={broken ? 'Covenant breached' : undefined}>
                            {x == null ? '–' : `${num(x, 2)}x`}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>

          {d.stories && (
            <Section title="The same buyout on three stories" sub="Same price and debt; only the operating case moves, to the bear and bull edges of the valuation's three stories.">
              <div className="table-wrap" style={{ maxWidth: 720 }}>
                <table>
                  <thead>
                    <tr>
                      <th />
                      <th>Bear</th>
                      <th>Base</th>
                      <th>Bull</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(
                      [
                        ['Revenue growth, year 1', (s: LBOStory) => pct(s.drivers.growth_next_year, 1)],
                        ['Revenue growth, years 2-5', (s: LBOStory) => pct(s.drivers.growth_years_2_5, 1)],
                        ['Target operating margin', (s: LBOStory) => pct(s.drivers.target_margin, 1)],
                        ['IRR', (s: LBOStory) => pct(s.irr, 1)],
                        ['Multiple of money', (s: LBOStory) => (s.moic == null ? '–' : `${num(s.moic, 2)}x`)],
                        ['Peak revolver drawn', (s: LBOStory) => money(s.peak_revolver)],
                        ['Covenant breaches', (s: LBOStory) => (s.breaches ? `${s.breaches}, first ${s.first_breach}` : 'none')],
                      ] as [string, (s: LBOStory) => string][]
                    ).map(([label, f]) => (
                      <tr key={label} className={label === 'IRR' ? 'total' : undefined}>
                        <td>{label}</td>
                        {(['bear', 'base', 'bull'] as const).map((k) => (
                          <td key={k}>{f(d.stories[k])}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Section>
          )}

          <Section title="IRR by entry and exit multiple" sub="The outlined cell is the case above.">
            <div className="table-wrap" style={{ maxWidth: 620 }}>
              <table className="heat">
                <thead>
                  <tr>
                    <th>Entry \ exit</th>
                    {d.grid.exit.map((x) => (
                      <th key={x}>{num(x, 1)}x</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {d.grid.irr.map((row, i) => (
                    <tr key={i}>
                      <td>{num(d.grid.entry[i], 1)}x</td>
                      {row.map((c, j) => (
                        <td key={j} className={i === 2 && j === 2 ? 'base' : undefined} style={{ background: c == null ? undefined : heatColor(1 + c, 1.2) }}>
                          {pct(c, 1)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="sub" style={{ marginTop: 8 }}>Shaded against a 20 % hurdle: green clears it, red falls short.</p>
          </Section>
        </>
      )}
    </div>
  )
}
