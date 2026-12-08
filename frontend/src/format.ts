export const usd = (v: number | null | undefined) =>
  v == null ? '—' : v >= 1 ? `$${v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : `$${v.toPrecision(2)}`
export const signedUsd = (v: number) => `${v < 0 ? '-' : '+'}${usd(Math.abs(v))}`
export const short = (s: string) => `${s.slice(0, 4)}…${s.slice(-4)}`
export const compactUsd = (v: number | null | undefined) =>
  v == null ? '—' : `$${Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: v < 1000 ? 2 : 1 }).format(v)}`
export const compactNum = (v: number | null | undefined) =>
  v == null ? '—' : Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 }).format(v)
export const pct = (v: number | null | undefined, digits = 1) => (v == null ? '—' : `${v > 0 ? '+' : ''}${v.toFixed(digits)}%`)
export const age = (iso: string | null) => {
  if (!iso) return '—'
  const days = (Date.now() - new Date(iso).getTime()) / 86_400_000
  return days < 1 ? `${Math.max(1, Math.round(days * 24))}h` : days < 60 ? `${Math.round(days)}d` : days < 730 ? `${Math.round(days / 30)}mo` : `${(days / 365).toFixed(1)}y`
}
export const ago = (unix: number) => {
  const s = Date.now() / 1000 - unix
  return s < 3600 ? `${Math.max(1, Math.round(s / 60))}m ago` : s < 86_400 ? `${Math.round(s / 3600)}h ago` : s < 86_400 * 60 ? `${Math.round(s / 86_400)}d ago` : new Date(unix * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}
