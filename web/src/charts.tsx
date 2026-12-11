import { useId } from 'react'
import { num } from './format'

function niceTicks(lo: number, hi: number, count = 5): number[] {
  const span = hi - lo || 1
  const raw = span / count
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= count) ?? raw
  const out: number[] = []
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Number(v.toFixed(10)))
  return out
}

/** The one strong element: price, value and the spread of outcomes on a single scale. */
export function PriceRuler({
  value,
  price,
  band,
  currency,
}: {
  value: number
  price: number | null
  band?: { p5: number; p25: number; p50: number; p75: number; p95: number } | null
  currency: string
}) {
  const W = 900
  const pts = [value, price ?? value, ...(band ? [band.p5, band.p95] : [])].filter(Number.isFinite)
  const min = Math.min(...pts)
  const max = Math.max(...pts)
  const pad = (max - min) * 0.12 || Math.abs(max) * 0.1 || 1
  const lo = min >= 0 ? Math.max(0, min - pad) : min - pad
  const hi = max + pad
  const x = (v: number) => ((v - lo) / (hi - lo)) * W
  const ticks = niceTicks(lo, hi, 6)
  const up = price != null && value >= price
  return (
    <svg className="ruler" viewBox={`0 -30 ${W} 112`} role="img" aria-label={`Value ${num(value)} against price ${num(price)}`}>
      {band && (
        <g>
          <rect x={x(band.p5)} y={14} width={Math.max(1, x(band.p95) - x(band.p5))} height={16} fill="var(--band)" rx={2} />
          <rect x={x(band.p25)} y={14} width={Math.max(1, x(band.p75) - x(band.p25))} height={16} fill="var(--band-2)" rx={2} />
          <text x={x(band.p5)} y={46} textAnchor="start">
            5 % of outcomes below {num(band.p5, 0)}
          </text>
          <text x={x(band.p95)} y={46} textAnchor="end">
            {num(band.p95, 0)}: 95 % below
          </text>
        </g>
      )}
      <line x1={0} x2={W} y1={22} y2={22} stroke="var(--rule)" />
      {ticks.map((t) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={56} y2={61} stroke="var(--ink-3)" />
          <text x={x(t)} y={76} textAnchor="middle">
            {num(t, 0)}
          </text>
        </g>
      ))}
      <line x1={0} x2={W} y1={56} y2={56} stroke="var(--rule)" />
      {(() => {
        // Keep the two labels apart when value and price sit close together.
        const near = price != null && Math.abs(x(value) - x(price)) < 150
        const valueLeft = price != null && value < price
        const anchor = (pos: number, side: 'start' | 'end' | 'middle') =>
          pos < 90 ? 'start' : pos > W - 90 ? 'end' : side
        return (
          <>
            {price != null && (
              <g>
                <line x1={x(price)} x2={x(price)} y1={-4} y2={56} stroke="var(--ink)" strokeWidth={1.5} strokeDasharray="3 3" />
                <text
                  className="lab"
                  x={x(price) + (near ? (valueLeft ? 6 : -6) : 0)}
                  y={-12}
                  textAnchor={anchor(x(price), near ? (valueLeft ? 'start' : 'end') : 'middle')}
                >
                  Price {num(price)}
                </text>
              </g>
            )}
            <line x1={x(value)} x2={x(value)} y1={-4} y2={56} stroke={up ? 'var(--gain)' : 'var(--loss)'} strokeWidth={3} />
            <text
              className="lab"
              x={x(value) + (near ? (valueLeft ? -6 : 6) : 0)}
              y={-12}
              textAnchor={anchor(x(value), near ? (valueLeft ? 'end' : 'start') : 'middle')}
              style={{ fill: up ? 'var(--gain)' : 'var(--loss)' }}
            >
              Value {num(value)} {currency}
            </text>
          </>
        )
      })()}
    </svg>
  )
}

/** Reported revenue, then projected revenue as bars; projected free cash flow as a line. */
export function ProjectionChart({
  revenue,
  fcff,
  labels,
  actual = 0,
}: {
  revenue: number[]
  fcff: (number | null)[]
  labels: string[]
  actual?: number
}) {
  const W = 760
  const H = 220
  const L = 56
  const B = 24
  const all = [...revenue, ...fcff.filter((f): f is number => f != null), 0]
  const hi = Math.max(...all)
  const lo = Math.min(...all)
  const ticks = niceTicks(lo, hi, 4)
  const top = Math.max(hi, ticks[ticks.length - 1])
  const bottom = Math.min(lo, ticks[0])
  const y = (v: number) => 8 + (1 - (v - bottom) / (top - bottom || 1)) * (H - B - 8)
  const step = (W - L) / revenue.length
  const unit = Math.abs(hi) >= 1e9 ? 1e9 : 1e6
  const cx = (i: number) => L + i * step + step / 2
  const line = fcff.map((f, i) => (f == null ? null : `${cx(i)},${y(f)}`)).filter(Boolean)
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Reported and projected revenue, projected free cash flow">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={L} x2={W} y1={y(t)} y2={y(t)} stroke={t === 0 ? 'var(--ink-3)' : 'var(--rule-2)'} />
          <text x={L - 8} y={y(t) + 4} textAnchor="end">
            {num(t / unit, 0)}
          </text>
        </g>
      ))}
      {actual > 0 && (
        <line x1={L + actual * step} x2={L + actual * step} y1={4} y2={H - B} stroke="var(--ink-3)" strokeDasharray="2 3" />
      )}
      {revenue.map((r, i) => (
        <rect
          key={i}
          x={L + i * step + step * 0.18}
          width={step * 0.64}
          y={y(Math.max(r, 0))}
          height={Math.abs(y(r) - y(0))}
          fill={i < actual ? 'var(--ink-3)' : 'var(--band-2)'}
          opacity={i < actual ? 0.55 : 1}
        />
      ))}
      <polyline fill="none" stroke="var(--ink)" strokeWidth={2} points={line.join(' ')} />
      {fcff.map((f, i) => (f == null ? null : <circle key={i} cx={cx(i)} cy={y(f)} r={3} fill={f < 0 ? 'var(--loss)' : 'var(--ink)'} />))}
      {labels.map((l, i) => (
        <text key={l} x={cx(i)} y={H - 6} textAnchor="middle">
          {l}
        </text>
      ))}
      <text x={L} y={10} textAnchor="start" style={{ fill: 'var(--ink-2)' }}>
        {unit === 1e9 ? 'billions' : 'millions'}: dark bars reported revenue, light bars projected, line free cash flow
      </text>
    </svg>
  )
}

export function Tornado({
  rows,
  base,
  price,
  label,
}: {
  rows: { name: string; lowText: string; highText: string; low: number; high: number }[]
  base: number
  price: number | null
  label: (n: string) => string
}) {
  const W = 760
  const rowH = 30
  const L = 200
  const R = 70
  const H = rows.length * rowH + 30
  const vals = rows.flatMap((r) => [r.low, r.high]).concat(base, price ?? base)
  const lo = Math.min(...vals)
  const hi = Math.max(...vals)
  const x = (v: number) => L + ((v - lo) / (hi - lo || 1)) * (W - L - R)
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="What moves the value most">
      {rows.map((r, i) => {
        const yy = i * rowH + 6
        const a = Math.min(r.low, r.high)
        const b = Math.max(r.low, r.high)
        return (
          <g key={r.name}>
            <text x={0} y={yy + 15} style={{ fill: 'var(--ink-2)', fontSize: 12.5 }}>
              {label(r.name)}
            </text>
            <rect x={x(a)} y={yy + 3} width={Math.max(1, x(b) - x(a))} height={18} fill="var(--band-2)" rx={2} />
            <text x={x(r.low) + (r.low < r.high ? -6 : 6)} y={yy + 16} textAnchor={r.low < r.high ? 'end' : 'start'}>
              {r.lowText}
            </text>
            <text x={x(r.high) + (r.high > r.low ? 6 : -6)} y={yy + 16} textAnchor={r.high > r.low ? 'start' : 'end'}>
              {r.highText}
            </text>
          </g>
        )
      })}
      <line x1={x(base)} x2={x(base)} y1={0} y2={H - 26} stroke="var(--ink)" strokeWidth={1.5} />
      <text x={x(base)} y={H - 10} textAnchor="middle" style={{ fill: 'var(--ink)' }}>
        base {num(base)}
      </text>
      {price != null && (
        <>
          <line x1={x(price)} x2={x(price)} y1={0} y2={H - 26} stroke="var(--ink)" strokeDasharray="3 3" />
          <text x={x(price)} y={H - 10} textAnchor="middle">
            price {num(price)}
          </text>
        </>
      )}
    </svg>
  )
}

export function Histogram({ edges, counts, price, value }: { edges: number[]; counts: number[]; price: number | null; value: number }) {
  const W = 760
  const H = 200
  const B = 26
  const lo = edges[0]
  const hi = edges[edges.length - 1]
  const x = (v: number) => ((v - lo) / (hi - lo || 1)) * W
  const max = Math.max(...counts)
  const ticks = niceTicks(lo, hi, 6)
  const clip = useId()
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Distribution of value per share">
      <defs>
        <clipPath id={clip}>
          <rect x={0} y={0} width={W} height={H} />
        </clipPath>
      </defs>
      <g clipPath={`url(#${clip})`}>
        {counts.map((c, i) => {
          const mid = (edges[i] + edges[i + 1]) / 2
          return (
            <rect
              key={i}
              x={x(edges[i]) + 0.5}
              width={Math.max(0, x(edges[i + 1]) - x(edges[i]) - 1)}
              y={H - B - (c / max) * (H - B - 12)}
              height={(c / max) * (H - B - 12)}
              fill={price != null && mid < price ? 'var(--band)' : 'var(--band-2)'}
            />
          )
        })}
      </g>
      <line x1={0} x2={W} y1={H - B} y2={H - B} className="axis" />
      {ticks.map((t) => (
        <text key={t} x={x(t)} y={H - 8} textAnchor="middle">
          {num(t, 0)}
        </text>
      ))}
      {price != null && price >= lo && price <= hi && (
        <g>
          <line x1={x(price)} x2={x(price)} y1={0} y2={H - B} stroke="var(--ink)" strokeDasharray="3 3" />
          <text x={x(price) + 4} y={12} style={{ fill: 'var(--ink)' }}>
            price
          </text>
        </g>
      )}
      {value >= lo && value <= hi && <line x1={x(value)} x2={x(value)} y1={0} y2={H - B} stroke="var(--ink)" strokeWidth={2} />}
    </svg>
  )
}
