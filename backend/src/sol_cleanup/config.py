from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    coingecko_api_key: str = ""
    coingecko_base_url: str = "https://pro-api.coingecko.com/api/v3"
    solana_rpc_url: str = "https://api.mainnet-beta.solana.com"
    jupiter_base_url: str = "https://lite-api.jup.ag/swap/v1"
    redis_url: str = ""
    cache_ttl_seconds: int = 900
    max_tokens: int = 150
    cors_origins: list[str] = ["http://localhost:5173"]

    # Classification thresholds (USD unless noted)
    min_liquidity_usd: float = 1_000
    min_sell_value_usd: float = 0.10
    keep_value_usd: float = 25
    max_top10_holder_pct: float = 70
    max_quote_gap_pct: float = 5
    swap_slippage_bps: int = 100

    # Wallet autopsy: tokens analysed in depth (worst losses first) and thresholds
    autopsy_max_tokens: int = 20
    autopsy_max_wins: int = 10
    # Where /w/{address} fetches index.html from when the built frontend isn't bundled with the API
    public_url: str = "https://sol-cleanup.vercel.app"
    autopsy_min_volume_usd: float = 100
    autopsy_dumped_pct: float = 80
    autopsy_min_gt_score: float = 30

    # Fees go to FEE_WALLET; disabled when it's empty.
    fee_wallet: str = ""
    rent_fee_bps: int = Field(1500, ge=0, le=10_000)
    swap_fee_bps: int = Field(50, ge=0, le=10_000)

    @property
    def active_rent_fee_bps(self) -> int:
        return self.rent_fee_bps if self.fee_wallet else 0

    @property
    def active_swap_fee_bps(self) -> int:
        return self.swap_fee_bps if self.fee_wallet else 0


@lru_cache
def get_settings() -> Settings:
    return Settings()
