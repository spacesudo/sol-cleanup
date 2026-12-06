from .config import Settings
from .jupiter import USDC_MINT
from .models import Action, Category, MarketData, TokenAccount

WSOL_MINT = "So11111111111111111111111111111111111111112"


def holding_value_usd(account: TokenAccount, market: MarketData) -> float | None:
    if market.value_usd is not None:
        return market.value_usd
    if market.price_usd is None:
        return None
    return account.amount_raw / 10**account.decimals * market.price_usd


def rent_lamports(account: TokenAccount) -> int:
    if account.mint == WSOL_MINT:
        return max(account.lamports - account.amount_raw, 0)
    return account.lamports


def classify(account: TokenAccount, market: MarketData, s: Settings) -> tuple[Category, Action, list[str]]:
    if account.frozen:
        return Category.BLOCKED, Action.NONE, ["Account is frozen by the token issuer, so it can't be closed."]
    if account.withheld_fees:
        return Category.BLOCKED, Action.NONE, ["Account holds withheld transfer fees, so it can't be closed yet."]
    if account.mint == WSOL_MINT:
        sol = account.amount_raw / 1e9
        return Category.EMPTY, Action.CLOSE, [f"Wrapped SOL: closing unwraps {sol:g} SOL back to your wallet."]
    if account.amount_raw == 0:
        return Category.EMPTY, Action.CLOSE, ["Empty account still holding rent."]
    if account.mint == USDC_MINT:
        return Category.KEEP, Action.NONE, ["USDC is what cleanup sells into."]

    sec = market.security
    reasons: list[str] = []
    if sec is None:
        reasons.append("Coingecko has no token info for this mint.")
    if sec and sec.is_honeypot:
        return Category.DEAD, Action.BURN_CLOSE, ["Flagged as a honeypot: it can't be sold."]

    liquidity = max(market.liquidity.reserve_usd if market.liquidity else 0, market.total_reserve_usd or 0)
    if market.price_usd is None:
        return Category.DEAD, Action.BURN_CLOSE, [*reasons, "No market price: no active pools."]
    if liquidity < s.min_liquidity_usd:
        return Category.DEAD, Action.BURN_CLOSE, [*reasons, f"Only ${liquidity:,.0f} of liquidity across all pools."]

    value = holding_value_usd(account, market) or 0
    if value >= s.keep_value_usd:
        return Category.KEEP, Action.NONE, [f"Worth ${value:,.2f}: not dust, left alone."]
    if value < s.min_sell_value_usd:
        return Category.DEAD, Action.BURN_CLOSE, [f"Worth ${value:,.4f}, less than a swap fee."]

    if sec:
        if sec.mint_authority:
            reasons.append("Mint authority is live: supply can be inflated.")
        if sec.freeze_authority:
            reasons.append("Freeze authority is live: the issuer can freeze your tokens.")
        if sec.top10_holder_pct is not None and sec.top10_holder_pct > s.max_top10_holder_pct:
            reasons.append(f"Top 10 holders own {sec.top10_holder_pct:.0f}% of supply.")
    flagged = any("authority" in r or "Top 10" in r for r in reasons)
    reasons.append(f"Sellable: ${value:,.2f} with ${liquidity:,.0f} of liquidity.")
    return (Category.RISKY if flagged else Category.SELLABLE), Action.SWAP, reasons
