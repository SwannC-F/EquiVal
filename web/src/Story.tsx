import { useRef, useState } from 'react'
import type { Reference, Sourced } from './api'
import { editable, parse, show, SOURCE_LABEL } from './format'
import { GROUPS, type Field } from './model'

export interface TipState {
  x: number
  y: number
  title: string
  body: string
}

export type ShowTip = (t: TipState | null) => void

export function Mark({ s, onTip }: { s: Sourced; onTip: ShowTip; label: string }) {
  const open = (e: React.MouseEvent | React.FocusEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
    onTip({ x: r.right + 10, y: r.top - 6, title: SOURCE_LABEL[s.source], body: s.note })
  }
  return (
    <span
      className="mark"
      data-s={s.source}
      tabIndex={0}
      role="img"
      aria-label={`${SOURCE_LABEL[s.source]}: ${s.note}`}
      onMouseEnter={open}
      onFocus={open}
      onMouseLeave={() => onTip(null)}
      onBlur={() => onTip(null)}
    />
  )
}

function Cell({
  field,
  s,
  onSet,
  onReset,
  onTip,
}: {
  field: Field
  s: Sourced
  onSet: (v: number) => void
  onReset: () => void
  onTip: ShowTip
}) {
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
    const v = parse(draft, field.kind)
    setDraft(null)
    if (v != null && Math.abs(v - s.value) > 1e-12) onSet(v)
  }
  const id = `in-${field.key}`
  return (
    <>
      <div className="row">
        <Mark s={s} onTip={onTip} label={field.label} />
        <label htmlFor={id}>
          {field.label}
          {s.source === 'user' && (
            <>
              {' '}
              <button className="reset" onClick={onReset} title="Back to the default">
                reset
              </button>
            </>
          )}
        </label>
        <input
          id={id}
          className={`cell${s.source === 'user' ? ' user' : ''}`}
          value={draft ?? show(s.value, field.kind)}
          onFocus={(e) => {
            shown.current = editable(s.value, field.kind)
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
      </div>
      {field.hint && <p className="hint">{field.hint}</p>}
    </>
  )
}

export function Story({
  assumptions,
  industry,
  industryMatch,
  yahooIndustry,
  reference,
  onSet,
  onReset,
  onIndustry,
  onTip,
  onHome,
  overrideCount,
  onResetAll,
}: {
  assumptions: Record<string, Sourced>
  industry: string
  industryMatch: string
  yahooIndustry: string
  reference: Reference | null
  onSet: (key: string, v: number) => void
  onReset: (key: string) => void
  onIndustry: (name: string) => void
  onTip: ShowTip
  onHome: () => void
  overrideCount: number
  onResetAll: () => void
}) {
  return (
    <aside className="story" aria-label="Assumptions">
      <div className="story-head">
        <button className="wordmark" onClick={onHome}>
          EquiVal
        </button>
        {overrideCount > 0 && (
          <button className="reset" onClick={onResetAll}>
            Reset {overrideCount} change{overrideCount > 1 ? 's' : ''}
          </button>
        )}
      </div>
      <div className="legend" aria-label="Where each number comes from">
        {(['reported', 'market', 'derived', 'reference', 'default', 'user'] as const).map((k) => (
          <span key={k}>
            <span className="mark" data-s={k} aria-hidden /> {SOURCE_LABEL[k]}
          </span>
        ))}
        <p className="credit">
          Reference data:{' '}
          <a href="https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datacurrent.html" target="_blank" rel="noreferrer">
            Aswath Damodaran's public datasets
          </a>{' '}
          (NYU Stern){reference ? `, ${new Date(reference.updated).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })}` : ''}.
        </p>
      </div>

      <div className="group">
        <h2>Industry</h2>
        <p className="question">
          Sets the beta and the fallback margin and reinvestment.{' '}
          {industryMatch.startsWith('entered') ? 'Entered in the company sheet.' : `Yahoo says “${yahooIndustry}”, ${industryMatch}.`}
        </p>
        <select
          className="industry-select"
          value={industry}
          onChange={(e) => onIndustry(e.target.value)}
          aria-label="Damodaran industry group"
        >
          {Object.keys(reference?.industries ?? { [industry]: null }).map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
      </div>

      {GROUPS.map((g) => (
        <section className="group" key={g.title}>
          <h2>{g.title}</h2>
          <p className="question">{g.question}</p>
          {g.fields.map((f) =>
            assumptions[f.key] ? (
              <Cell
                key={f.key}
                field={f}
                s={assumptions[f.key]}
                onSet={(v) => onSet(f.key, v)}
                onReset={() => onReset(f.key)}
                onTip={onTip}
              />
            ) : null,
          )}
        </section>
      ))}
    </aside>
  )
}
