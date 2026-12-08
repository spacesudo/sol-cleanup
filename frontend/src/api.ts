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
  wins: TokenAutopsy[]
  balance: { sol: number; sol_usd: number | null; tokens_usd: number; token_count: number; total_usd: number } | null
  transactions: { signature: string; block_time: number | null; ok: boolean }[]
  attribution: string
}

export type CheckStatus = 'good' | 'warn' | 'bad' | 'unknown'

export interface Check {
  group: string
  label: string
  value: string
  status: CheckStatus
  detail: string | null
  penalty: number
}

export interface TokenXray {
  mint: string
  name: string | null
  symbol: string | null
  image_url: string | null
  price_usd: number | null
  market_cap_usd: number | null
  fdv_usd: number | null
  price_change_h24_pct: number | null
  peak_price_usd: number | null
  from_peak_pct: number | null
  liquidity_usd: number
  volume_h24_usd: number
  holder_count: number | null
  holders_change_30d_pct: number | null
  distribution: Record<string, number>
  buys_h24: number
  sells_h24: number
  buyers_h24: number
  sellers_h24: number
  score: number
  grade: string
  verdict: string
  checks: Check[]
  exit: { size_usd: number; received_usd: number | null; loss_pct: number | null }[]
  max_exit_usd: number | null
  top_holders: { address: string; label: string | null; pct: number; value_usd: number | null }[]
  holders_chart: [string, number][]
  pools: { address: string; name: string | null; dex: string | null; reserve_usd: number; volume_h24_usd: number; created_at: string | null }[]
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

export const fetchXray = (mint: string) => request<TokenXray>(`/api/token/${mint}/xray`)

export const buildCleanup = (owner: string, accounts: string[]) =>
  request<BuildResponse>('/api/cleanup/build', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ owner, accounts }),
  })
