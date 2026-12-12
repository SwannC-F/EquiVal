export type Kind = 'pct' | 'ratio' | 'money' | 'count' | 'year' | 'flag' | 'price' | 'mult'

const nf = (d: number) => new Intl.NumberFormat('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })

export function pct(x: number | null | undefined, d = 1): string {
  if (x == null || !Number.isFinite(x)) return '–'
  return `${nf(d).format(x * 100)} %`
}

/** Large amounts in billions or millions, the way an analyst reads them. */
export function money(x: number | null | undefined, unit?: 'bn' | 'm'): string {
  if (x == null || !Number.isFinite(x)) return '–'
  const u = unit ?? (Math.abs(x) >= 1e9 ? 'bn' : 'm')
  const v = u === 'bn' ? x / 1e9 : x / 1e6
  const s = nf(Math.abs(v) >= 100 ? 0 : 1).format(Math.abs(v))
  return `${x < 0 ? '−' : ''}${s} ${u}`
}

export function num(x: number | null | undefined, d = 2): string {
  if (x == null || !Number.isFinite(x)) return '–'
  // A private company's "per share" value is its whole equity: show millions, not 84,279,104.09.
  if (Math.abs(x) >= 1e6) return money(x)
  const s = nf(d).format(Math.abs(x))
  return x < 0 ? `−${s}` : s
}

export function signedPct(x: number | null | undefined, d = 0): string {
  if (x == null || !Number.isFinite(x)) return '–'
  return `${x >= 0 ? '+' : '−'}${nf(d).format(Math.abs(x) * 100)} %`
}

export function show(x: number | null | undefined, kind: Kind): string {
  switch (kind) {
    case 'pct':
      return pct(x, 2)
    case 'ratio':
    case 'price':
      return num(x, 2)
    case 'mult':
      return x == null ? '–' : `${num(x, 1)}x`
    case 'money':
      return money(x)
    case 'count':
      return x == null ? '–' : `${num(x / 1e6, 0)} m`
    case 'year':
      return x == null ? '–' : `year ${num(x, 0)}`
    case 'flag':
      return x ? 'yes' : 'no'
  }
}

/** What the user types, in the unit they see, back into the model's unit. */
export function parse(text: string, kind: Kind): number | null {
  const t = text.replace(/[\s,%x]/g, '').replace('−', '-').toLowerCase()
  if (t === '') return null
  if (kind === 'flag') return ['1', 'yes', 'y', 'true', 'oui'].includes(t) ? 1 : 0
  let mult = 1
  let body = t
  if (kind === 'money' || kind === 'count') {
    if (body.endsWith('bn') || body.endsWith('b')) {
      mult = 1e9
      body = body.replace(/bn?$/, '')
    } else if (body.endsWith('m')) {
      mult = 1e6
      body = body.slice(0, -1)
    } else mult = kind === 'count' ? 1e6 : 1e9
  }
  const v = Number(body)
  if (!Number.isFinite(v)) return null
  if (kind === 'pct') return v / 100
  return v * mult
}

/** The value as it appears in the input box when editing starts. */
export function editable(x: number, kind: Kind): string {
  switch (kind) {
    case 'pct':
      return (x * 100).toFixed(2)
    case 'money':
      return (Math.abs(x) >= 1e9 ? `${(x / 1e9).toFixed(2)}bn` : `${(x / 1e6).toFixed(1)}m`)
    case 'count':
      return `${(x / 1e6).toFixed(1)}m`
    case 'flag':
      return x ? 'yes' : 'no'
    default:
      return String(Math.round(x * 100) / 100)
  }
}

export const SOURCE_LABEL: Record<string, string> = {
  reported: 'Reported',
  market: 'Market',
  derived: 'Derived',
  reference: 'Reference data',
  default: 'Convention',
  user: 'You',
}

/** The words that change for a private company: its value is for the whole equity, its price is the seller's. */
export function terms(isPrivate: boolean) {
  return isPrivate
    ? { perShare: 'Equity value', price: 'the asking price', todays: 'the asking price', priceShort: 'asked' }
    : { perShare: 'Value per share', price: "today's price", todays: "today's price", priceShort: 'price' }
}
