import { fetchAutopsy, fetchReport, fetchXray, type TokenXray, type WalletAutopsy, type WalletReport } from './api'

declare global {
  interface Window {
    __AUTOPSY__?: WalletAutopsy
    __XRAY__?: TokenXray
  }
}

const TTL_MS = 5 * 60_000
// Reports describe live token balances, so they go stale much sooner than PnL.
const REPORT_TTL_MS = 60_000
const inflight = new Map<string, Promise<unknown>>()

function peek<T>(key: string): T | null {
  try {
    const hit = JSON.parse(sessionStorage.getItem(key) ?? 'null') as { at: number; data: T } | null
    const ttl = key.startsWith('report:') ? REPORT_TTL_MS : TTL_MS
    return hit && Date.now() - hit.at < ttl ? hit.data : null
  } catch {
    return null
  }
}

function store(key: string, data: unknown) {
  try {
    sessionStorage.setItem(key, JSON.stringify({ at: Date.now(), data }))
  } catch {
    // storage full or disabled: just skip caching
  }
}

function cached<T>(key: string, load: () => Promise<T>): Promise<T> {
  const hit = peek<T>(key)
  if (hit) return Promise.resolve(hit)
  let p = inflight.get(key) as Promise<T> | undefined
  if (!p) {
    p = load()
      .then((data) => {
        store(key, data)
        return data
      })
      .finally(() => inflight.delete(key))
    inflight.set(key, p)
  }
  return p
}

if (window.__AUTOPSY__) store(`autopsy:${window.__AUTOPSY__.owner}`, window.__AUTOPSY__)
if (window.__XRAY__) store(`xray:${window.__XRAY__.mint}`, window.__XRAY__)

export const peekReport = (owner: string) => peek<WalletReport>(`report:${owner}`)
export const peekAutopsy = (owner: string) => peek<WalletAutopsy>(`autopsy:${owner}`)
export const peekXray = (mint: string) => peek<TokenXray>(`xray:${mint}`)
export const getXray = (mint: string) => cached(`xray:${mint}`, () => fetchXray(mint))
export const getReport = (owner: string) => cached(`report:${owner}`, () => fetchReport(owner))
export const getAutopsy = (owner: string) => cached(`autopsy:${owner}`, () => fetchAutopsy(owner))
export const forgetReport = (owner: string) => {
  try {
    sessionStorage.removeItem(`report:${owner}`)
  } catch {
    // storage disabled: nothing cached to forget
  }
}
/** Warm the cache in the background so the next page opens instantly. */
export const prefetch = (p: Promise<unknown>) => void p.catch(() => {})
