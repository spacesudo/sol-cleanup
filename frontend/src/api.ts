export type Category = 'empty' | 'sellable' | 'risky' | 'dead' | 'keep' | 'blocked'
export type Action = 'close' | 'swap' | 'burn_close' | 'none'

export interface TokenReport {
  account: { pubkey: string; mint: string; amount_raw: number; decimals: number; lamports: number }
  market: {
    name: string | null
    symbol: string | null
    image_url: string | null
    price_usd: number | null
    value_usd: number | null
    liquidity: { reserve_usd: number; pool_count: number } | null
    total_buy_usd: number | null
  }
  category: Category
  action: Action
  reasons: string[]
  rent_lamports: number
}

export interface WalletReport {
  owner: string
  tokens: TokenReport[]
  summary: {
    token_accounts: number
    counts: Record<Category, number>
    reclaimable_rent_lamports: number
    sellable_value_usd: number
    spent_on_dead_usd: number
    rent_fee_bps: number
    swap_fee_bps: number
  }
  attribution: string
}

export interface BuildResponse {
  swap_transactions: string[]
  close_transactions: string[]
  swap_accounts: string[]
  close_accounts: string[]
  skipped: { account: string; reason: string }[]
  expected_usdc: number
  rent_lamports: number
  fee_lamports: number
}

export type Cause = 'rugged' | 'abandoned' | 'dumped' | 'sold_at_loss' | 'underwater' | 'win'

export interface TokenAutopsy {
  mint: string
  name: string | null
  symbol: string | null
  spent_usd: number
  returned_usd: number
  pnl_usd: number
  avg_buy_price_usd: number | null
  price_usd: number | null
  peak_price_usd: number | null
  from_peak_pct: number | null
  cause: Cause
  verdict: string
  red_flags: string[]
}

export interface WalletAutopsy {
  owner: string
  summary: {
    realized_pnl_usd: number
    unrealized_pnl_usd: number
    tokens_traded: number
    winners: number
    losers: number
    dead: number
    lost_to_dead_usd: number
  }
  tokens: TokenAutopsy[]
  attribution: string
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, init)
  const body = await resp.json()
  if (!resp.ok) throw new Error(body.detail ?? `Request failed (${resp.status})`)
  return body as T
}

export const fetchReport = (owner: string) => request<WalletReport>(`/api/wallet/${owner}/report`)

export const fetchAutopsy = (owner: string) => request<WalletAutopsy>(`/api/wallet/${owner}/autopsy`)

export const buildCleanup = (owner: string, accounts: string[]) =>
  request<BuildResponse>('/api/cleanup/build', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ owner, accounts }),
  })
