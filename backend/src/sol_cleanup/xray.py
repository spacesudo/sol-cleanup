"""Token X-ray: turn Coingecko security, holder and pool data plus live exit quotes into a 0-100 safety score."""

from datetime import UTC, datetime
from typing import Any

from .autopsy import _f, _usd
from .config import Settings
from .models import Check, CheckStatus, ExitQuote, Liquidity
from .solana_rpc import TOKEN_2022_PROGRAM

GOOD, WARN, BAD, UNKNOWN = CheckStatus.GOOD, CheckStatus.WARN, CheckStatus.BAD, CheckStatus.UNKNOWN
EXIT_SIZES_USD = (100, 1_000, 10_000, 100_000)
MAX_EXIT_LOSS_PCT = 2


def _authority(name: str, raw: Any, risk: str, penalty: int) -> Check:
    if raw in ("yes", True):
        return Check(
            group="Contract", label=f"{name} authority", value="Live", status=BAD, detail=risk, penalty=penalty
        )
    if raw in ("no", False):
        return Check(group="Contract", label=f"{name} authority", value="Renounced", status=GOOD)
    return Check(group="Contract", label=f"{name} authority", value="Unknown", status=UNKNOWN)


def contract_checks(info: dict[str, Any], mint: dict[str, Any] | None) -> list[Check]:
    """Authorities come from the mint account on-chain when we have it, else from Coingecko."""
    onchain = mint or {}
    checks = []
    if info.get("is_honeypot") in ("yes", True):
        checks.append(
            Check(group="Contract", label="Honeypot", value="Yes", status=BAD, detail="Sells are blocked.", penalty=-60)
        )
    elif info.get("is_honeypot") in ("no", False):
        checks.append(Check(group="Contract", label="Honeypot", value="No", status=GOOD))
    for name, key, risk, penalty in (
        ("Mint", "mint_authority", "The team can print more supply.", -25),
        ("Freeze", "freeze_authority", "The team can freeze your tokens.", -20),
    ):
        raw = onchain.get(key)
        checks.append(_authority(name, info.get(key) if raw is None else raw, risk, penalty))
    if mint is None:
        return checks
    if mint["program"] != TOKEN_2022_PROGRAM:
        return [*checks, Check(group="Contract", label="Token program", value="SPL Token", status=GOOD)]
    risky = []
    for ext in mint["extensions"]:
        kind, state = ext.get("extension"), ext.get("state") or {}
        if kind == "permanentDelegate" and state.get("delegate"):
            risky.append(
                Check(
                    group="Contract",
                    label="Permanent delegate",
                    value="Set",
                    status=BAD,
                    detail="A delegate can move or burn anyone's tokens.",
                    penalty=-40,
                )
            )
        elif kind == "nonTransferable":
            risky.append(
                Check(
                    group="Contract",
                    label="Transfers",
                    value="Disabled",
                    status=BAD,
                    detail="The token can't be transferred or sold.",
                    penalty=-50,
                )
            )
        elif kind == "defaultAccountState" and state.get("accountState") == "frozen":
            risky.append(
                Check(
                    group="Contract",
                    label="New accounts",
                    value="Frozen",
                    status=BAD,
                    detail="New holders start frozen until the team unfreezes them.",
                    penalty=-30,
                )
            )
        elif kind == "transferHook" and state.get("programId"):
            risky.append(
                Check(
                    group="Contract",
                    label="Transfer hook",
                    value="Set",
                    status=WARN,
                    detail="Custom code runs on every transfer.",
                    penalty=-10,
                )
            )
        elif kind == "transferFeeConfig":
            bps = max(
                (state.get(k) or {}).get("transferFeeBasisPoints", 0) for k in ("newerTransferFee", "olderTransferFee")
            )
            if bps:
                bad = bps > 500
                risky.append(
                    Check(
                        group="Contract",
                        label="Transfer fee",
                        value=f"{bps / 100:g}%",
                        status=BAD if bad else WARN,
                        detail=f"{bps / 100:g}% is taken on every transfer.",
                        penalty=-25 if bad else -10,
                    )
                )
    return [
        *checks,
        *(risky or [Check(group="Contract", label="Token-2022 extensions", value="None risky", status=GOOD)]),
    ]


def holder_checks(info: dict[str, Any], change_30d: float | None, s: Settings) -> list[Check]:
    holders = info.get("holders") or {}
    top10 = _f((holders.get("distribution_percentage") or {}).get("top_10"))
    dev = _f(info.get("developer_holding_percentage"))
    count = holders.get("count")
    checks = []
    if top10 is None:
        checks.append(Check(group="Holders", label="Top 10 holders", value="Unknown", status=UNKNOWN))
    elif top10 > s.max_top10_holder_pct:
        checks.append(
            Check(
                group="Holders",
                label="Top 10 holders",
                value=f"{top10:.0f}%",
                status=BAD,
                detail=f"The top 10 wallets own {top10:.0f}% of supply.",
                penalty=-15,
            )
        )
    else:
        checks.append(
            Check(
                group="Holders",
                label="Top 10 holders",
                value=f"{top10:.0f}%",
                status=WARN if top10 > 50 else GOOD,
                penalty=-8 if top10 > 50 else 0,
            )
        )
    if dev is not None:
        status, penalty = (BAD, -10) if dev > 10 else (WARN, -4) if dev > 3 else (GOOD, 0)
        checks.append(
            Check(
                group="Holders",
                label="Developer holds",
                value=f"{dev:.1f}%",
                status=status,
                penalty=penalty,
                detail=f"The developer wallet still holds {dev:.1f}%." if penalty else None,
            )
        )
    if count is not None:
        few = count < 500
        checks.append(
            Check(
                group="Holders",
                label="Holders",
                value=f"{count:,}",
                status=WARN if few else GOOD,
                detail="Very few holders." if few else None,
                penalty=-5 if few else 0,
            )
        )
    if change_30d is not None:
        falling = change_30d < -10
        checks.append(
            Check(
                group="Holders",
                label="Holders, 30 days",
                value=f"{change_30d:+.1f}%",
                status=WARN if falling else GOOD,
                penalty=-5 if falling else 0,
                detail=f"Holders fell {-change_30d:.0f}% in 30 days." if falling else None,
            )
        )
    return checks


def market_checks(
    liq: Liquidity, gt_score: float | None, from_peak: float | None, now: datetime, s: Settings
) -> list[Check]:
    r = liq.reserve_usd
    status, penalty = (
        (BAD, -30)
        if r < s.min_liquidity_usd
        else (WARN, -15)
        if r < 10_000
        else (WARN, -5)
        if r < 50_000
        else (GOOD, 0)
    )
    checks = [
        Check(
            group="Market",
            label="Liquidity",
            value=_usd(r),
            status=status,
            penalty=penalty,
            detail=f"Only {_usd(r)} of liquidity across {liq.pool_count} pools." if penalty else None,
        )
    ]
    v = liq.volume_h24_usd
    status, penalty = (BAD, -10) if v < s.autopsy_min_volume_usd else (WARN, -3) if v < 1_000 else (GOOD, 0)
    checks.append(
        Check(
            group="Market",
            label="24h volume",
            value=_usd(v),
            status=status,
            penalty=penalty,
            detail="Almost nobody trades it." if status == BAD else None,
        )
    )
    if liq.top_pool_created_at:
        created = datetime.fromisoformat(liq.top_pool_created_at.replace("Z", "+00:00"))
        days = (now - created).total_seconds() / 86_400
        status, penalty = (BAD, -15) if days < 1 else (WARN, -8) if days < 7 else (GOOD, 0)
        age = f"{days * 24:.0f} hours" if days < 1 else f"{days:.0f} days"
        checks.append(
            Check(
                group="Market",
                label="Main pool age",
                value=age,
                status=status,
                penalty=penalty,
                detail=f"The main pool is only {age} old." if penalty else None,
            )
        )
    if from_peak is not None:
        status, penalty = (BAD, -10) if from_peak <= -90 else (WARN, -5) if from_peak <= -70 else (GOOD, 0)
        checks.append(
            Check(
                group="Market",
                label="From peak",
                value=f"{from_peak:.0f}%",
                status=status,
                penalty=penalty,
                detail=f"Down {-from_peak:.0f}% from its peak." if penalty else None,
            )
        )
    if gt_score is not None:
        status, penalty = (BAD, -10) if gt_score < 30 else (WARN, -5) if gt_score < 50 else (GOOD, 0)
        checks.append(
            Check(
                group="Market",
                label="GeckoTerminal score",
                value=f"{gt_score:.0f}/100",
                status=status,
                penalty=penalty,
                detail=f"Low GeckoTerminal trust score ({gt_score:.0f}/100)." if penalty else None,
            )
        )
    return checks


def exit_check(exits: list[ExitQuote]) -> Check | None:
    q = next((e for e in exits if e.size_usd == 1_000), None)
    if q is None:
        return None
    if q.loss_pct is None:
        return Check(
            group="Exit",
            label="Selling $1k",
            value="No route",
            status=BAD,
            detail="Jupiter can't find a route to sell $1k.",
            penalty=-25,
        )
    loss = q.loss_pct
    status, penalty = (BAD, -15) if loss > 10 else (WARN, -5) if loss > 3 else (GOOD, 0)
    return Check(
        group="Exit",
        label="Selling $1k",
        value=f"-{loss:.1f}%" if loss >= 0.05 else "0%",
        status=status,
        penalty=penalty,
        detail=f"Selling $1k loses {loss:.1f}% to slippage." if penalty else None,
    )


def max_exit(exits: list[ExitQuote]) -> float | None:
    if not exits:
        return None
    ok = [e.size_usd for e in exits if e.loss_pct is not None and e.loss_pct < MAX_EXIT_LOSS_PCT]
    return max(ok) if ok else 0


def grade(score: int) -> str:
    return (
        "Low risk"
        if score >= 80
        else "Moderate risk"
        if score >= 60
        else "High risk"
        if score >= 40
        else "Extreme risk"
    )


def score_checks(checks: list[Check]) -> tuple[int, str, str]:
    score = max(0, min(100, 100 + sum(c.penalty for c in checks)))
    worst = [c.detail for c in sorted(checks, key=lambda c: c.penalty) if c.penalty and c.detail][:3]
    return score, grade(score), " ".join(worst) or "No major red flags found."


def holders_change(chart: list[tuple[str, int]]) -> float | None:
    if len(chart) < 2 or not chart[0][1]:
        return None
    return (chart[-1][1] / chart[0][1] - 1) * 100


def now_utc() -> datetime:
    return datetime.now(UTC)
