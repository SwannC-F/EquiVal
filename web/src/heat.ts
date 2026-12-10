import { num, pct } from './format'

/** Diverging cell colour around the price: green above, red below, white at the price. */
export function heatColor(v: number | null, price: number | null): string {
  if (v == null || price == null || price <= 0) return 'transparent'
  const r = Math.max(-1, Math.min(1, v / price - 1))
  const a = Math.min(0.55, Math.abs(r) * 0.9)
  return r >= 0 ? `rgba(15,122,85,${a})` : `rgba(180,35,57,${a})`
}

export const axisText = (name: string, v: number) => (name.includes('sales_to_capital') ? num(v, 2) : pct(v, 1))
