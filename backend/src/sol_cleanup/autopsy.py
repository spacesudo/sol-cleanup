from html import unescape
from typing import Any

from .config import Settings
from .models import Cause, Liquidity, Security, TokenAutopsy

DEAD_CAUSES = {Cause.RUGGED, Cause.ABANDONED}


def _f(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _usd(v: float) -> str:
    return f"${v:,.2f}" if v >= 0.01 else f"${v:.2g}"


def red_flags(sec: Security | None, s: Settings) -> list[str]:
    if sec is None:
        return ["Coingecko has no security info for this token."]
    flags = []
    if sec.is_honeypot:
        flags.append("Flagged as a honeypot.")
    if sec.mint_authority:
        flags.append("Mint authority is live.")
    if sec.freeze_authority:
        flags.append("Freeze authority is live.")
    if sec.top10_holder_pct is not None and sec.top10_holder_pct > s.max_top10_holder_pct:
        flags.append(f"Top 10 holders own {sec.top10_holder_pct:.0f}%.")
    if sec.gt_score is not None and sec.gt_score < s.autopsy_min_gt_score:
        flags.append(f"GeckoTerminal trust score {sec.gt_score:.0f}/100.")
    return flags


def diagnose(
    stat: dict[str, Any],
    sec: Security | None,
    liq: Liquidity,
    price: float | None,
    peak: float | None,
    s: Settings,
) -> TokenAutopsy:
    realized = _f(stat.get("realized_pnl_usd")) or 0
    unrealized = _f(stat.get("unrealized_pnl_usd"))
    pnl = realized + (unrealized or 0)
    avg_buy = _f(stat.get("average_buy_price_usd"))
    avg_sell = _f(stat.get("average_sell_price_usd"))
    from_peak = (price / peak - 1) * 100 if price is not None and peak else None

    if pnl >= 0:
        cause = Cause.WIN
        if not _f(stat.get("total_buy_usd")):
            verdict = "Never bought: it arrived as an airdrop or transfer."
        elif avg_buy and avg_sell:
            verdict = f"Bought at {_usd(avg_buy)} on average, sold at {_usd(avg_sell)}."
        elif avg_buy and price is not None:
            verdict = f"Bought at {_usd(avg_buy)} on average, now {_usd(price)}."
        else:
            verdict = f"Up {_usd(pnl)}."
    elif unrealized is None:
        cause = Cause.SOLD_AT_LOSS
        verdict = (
            f"Sold at {_usd(avg_sell)} on average after buying at {_usd(avg_buy)}."
            if avg_sell and avg_buy
            else "Sold for less than you paid."
        )
    elif not liq.pool_count:
        cause, verdict = Cause.RUGGED, "No pools left to sell into."
    elif liq.reserve_usd < s.min_liquidity_usd:
        cause, verdict = Cause.RUGGED, f"Liquidity is gone: {_usd(liq.reserve_usd)} left in pools."
    elif liq.volume_h24_usd < s.autopsy_min_volume_usd:
        cause, verdict = Cause.ABANDONED, f"Nobody trades it: {_usd(liq.volume_h24_usd)} of volume in 24h."
    elif from_peak is not None and -from_peak >= s.autopsy_dumped_pct:
        cause, verdict = Cause.DUMPED, f"Down {-from_peak:.0f}% from its peak."
    elif price is not None and avg_buy and price >= avg_buy:
        cause, verdict = Cause.SOLD_AT_LOSS, f"Lost {_usd(-realized)} on sells; what you still hold is up."
    else:
        cause, verdict = Cause.UNDERWATER, "Still trading, below your average buy."

    return TokenAutopsy(
        mint=stat["address"],
        name=unescape(stat["name"]) if stat.get("name") else None,
        symbol=unescape(stat["symbol"]) if stat.get("symbol") else None,
        spent_usd=_f(stat.get("total_buy_usd")) or 0,
        returned_usd=_f(stat.get("total_sell_usd")) or 0,
        pnl_usd=pnl,
        avg_buy_price_usd=avg_buy,
        price_usd=price,
        peak_price_usd=peak,
        from_peak_pct=from_peak,
        cause=cause,
        verdict=verdict,
        red_flags=red_flags(sec, s),
    )
