import pytest

from sol_cleanup.config import Settings
from sol_cleanup.models import Liquidity, MarketData, Security, TokenAccount
from sol_cleanup.solana_rpc import TOKEN_PROGRAM

OWNER = "CMivUnnbDHxLq9ChV1bSuiQE5ycZf6JVvFFDePMHhHYK"
MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, coingecko_api_key="test")


def make_account(amount: int = 1_000_000, mint: str = MINT, **kw) -> TokenAccount:
    defaults = dict(
        pubkey="15ayAdh4NbuUd2esBCHNuM8XUrTZBKkxY3YzRFRjKat",
        mint=mint,
        program_id=TOKEN_PROGRAM,
        amount_raw=amount,
        decimals=6,
        lamports=2_039_280,
    )
    return TokenAccount(**{**defaults, **kw})


def make_market(price: float | None = 1.0, reserve: float = 50_000, **security) -> MarketData:
    return MarketData(
        symbol="TEST",
        price_usd=price,
        security=Security(**{"mint_authority": False, "freeze_authority": False, "top10_holder_pct": 20, **security}),
        liquidity=Liquidity(pool_count=1, reserve_usd=reserve),
    )
