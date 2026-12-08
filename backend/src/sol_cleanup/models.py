from enum import StrEnum

from pydantic import BaseModel


class Category(StrEnum):
    EMPTY = "empty"
    SELLABLE = "sellable"
    RISKY = "risky"
    DEAD = "dead"
    KEEP = "keep"
    BLOCKED = "blocked"


class Action(StrEnum):
    CLOSE = "close"
    SWAP = "swap"
    BURN_CLOSE = "burn_close"
    NONE = "none"


class TokenAccount(BaseModel):
    pubkey: str
    mint: str
    program_id: str
    amount_raw: int
    decimals: int
    lamports: int
    frozen: bool = False
    withheld_fees: int = 0


class Security(BaseModel):
    mint_authority: bool | None = None
    freeze_authority: bool | None = None
    is_honeypot: bool | None = None
    gt_score: float | None = None
    top10_holder_pct: float | None = None
    holder_count: int | None = None
    developer_holding_pct: float | None = None


class Liquidity(BaseModel):
    pool_count: int = 0
    reserve_usd: float = 0
    volume_h24_usd: float = 0
    top_pool_address: str | None = None
    top_pool_created_at: str | None = None


class MarketData(BaseModel):
    name: str | None = None
    symbol: str | None = None
    image_url: str | None = None
    price_usd: float | None = None
    value_usd: float | None = None
    total_reserve_usd: float | None = None
    security: Security | None = None
    liquidity: Liquidity | None = None
    realized_pnl_usd: float | None = None
    unrealized_pnl_usd: float | None = None
    total_buy_usd: float | None = None


class TokenReport(BaseModel):
    account: TokenAccount
    market: MarketData
    category: Category
    action: Action
    reasons: list[str]
    rent_lamports: int


class ReportSummary(BaseModel):
    token_accounts: int
    counts: dict[Category, int]
    reclaimable_rent_lamports: int
    sellable_value_usd: float
    spent_on_dead_usd: float
    rent_fee_bps: int = 0
    swap_fee_bps: int = 0


class WalletReport(BaseModel):
    owner: str
    tokens: list[TokenReport]
    summary: ReportSummary
    attribution: str = "Market data by CoinGecko (https://www.coingecko.com/en/api)"


class Cause(StrEnum):
    RUGGED = "rugged"
    ABANDONED = "abandoned"
    DUMPED = "dumped"
    SOLD_AT_LOSS = "sold_at_loss"
    UNDERWATER = "underwater"
    WIN = "win"


class TokenAutopsy(BaseModel):
    mint: str
    name: str | None = None
    symbol: str | None = None
    spent_usd: float
    returned_usd: float
    pnl_usd: float
    avg_buy_price_usd: float | None = None
    price_usd: float | None = None
    peak_price_usd: float | None = None
    from_peak_pct: float | None = None
    cause: Cause
    verdict: str
    red_flags: list[str]


class AutopsySummary(BaseModel):
    realized_pnl_usd: float
    unrealized_pnl_usd: float
    tokens_traded: int
    winners: int
    losers: int
    dead: int
    lost_to_dead_usd: float


class WalletBalance(BaseModel):
    sol: float
    sol_usd: float | None = None
    tokens_usd: float
    token_count: int
    total_usd: float


class WalletTx(BaseModel):
    signature: str
    block_time: int | None = None
    ok: bool


class WalletAutopsy(BaseModel):
    owner: str
    summary: AutopsySummary
    tokens: list[TokenAutopsy]
    wins: list[TokenAutopsy] = []
    balance: WalletBalance | None = None
    transactions: list[WalletTx] = []
    attribution: str = "Market data by CoinGecko (https://www.coingecko.com/en/api)"


class CheckStatus(StrEnum):
    GOOD = "good"
    WARN = "warn"
    BAD = "bad"
    UNKNOWN = "unknown"


class Check(BaseModel):
    group: str
    label: str
    value: str
    status: CheckStatus
    detail: str | None = None
    penalty: int = 0


class ExitQuote(BaseModel):
    size_usd: float
    received_usd: float | None = None
    loss_pct: float | None = None


class Holder(BaseModel):
    address: str
    label: str | None = None
    pct: float
    value_usd: float | None = None


class PoolInfo(BaseModel):
    address: str
    name: str | None = None
    dex: str | None = None
    reserve_usd: float = 0
    volume_h24_usd: float = 0
    created_at: str | None = None


class TokenXray(BaseModel):
    mint: str
    name: str | None = None
    symbol: str | None = None
    image_url: str | None = None
    price_usd: float | None = None
    market_cap_usd: float | None = None
    fdv_usd: float | None = None
    price_change_h24_pct: float | None = None
    peak_price_usd: float | None = None
    from_peak_pct: float | None = None
    liquidity_usd: float = 0
    volume_h24_usd: float = 0
    holder_count: int | None = None
    holders_change_30d_pct: float | None = None
    distribution: dict[str, float] = {}
    buys_h24: int = 0
    sells_h24: int = 0
    buyers_h24: int = 0
    sellers_h24: int = 0
    score: int
    grade: str
    verdict: str
    checks: list[Check]
    exit: list[ExitQuote]
    max_exit_usd: float | None = None
    top_holders: list[Holder] = []
    holders_chart: list[tuple[str, int]] = []
    pools: list[PoolInfo] = []
    attribution: str = "Market data by CoinGecko (https://www.coingecko.com/en/api)"


class BuildRequest(BaseModel):
    owner: str
    accounts: list[str]


class SkippedAccount(BaseModel):
    account: str
    reason: str


class BuildResponse(BaseModel):
    swap_transactions: list[str]
    close_transactions: list[str]
    swap_accounts: list[str]
    close_accounts: list[str]
    skipped: list[SkippedAccount]
    expected_usdc: float
    rent_lamports: int  # net of fee_lamports
    fee_lamports: int = 0
