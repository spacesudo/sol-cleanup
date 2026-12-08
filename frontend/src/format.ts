export const usd = (v: number | null | undefined) =>
  v == null ? '—' : v >= 1 ? `$${v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : `$${v.toPrecision(2)}`
export const signedUsd = (v: number) => `${v < 0 ? '-' : '+'}${usd(Math.abs(v))}`
export const short = (s: string) => `${s.slice(0, 4)}…${s.slice(-4)}`
