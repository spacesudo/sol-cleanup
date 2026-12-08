from sol_cleanup.autopsy import diagnose, red_flags
from sol_cleanup.models import Cause, Liquidity, Security

from .conftest import MINT

LIVE = Liquidity(pool_count=1, reserve_usd=50_000, volume_h24_usd=5_000)


def stat(realized="-10", unrealized="-40", **kw):
    return {
        "address": MINT,
        "symbol": "TEST",
        "realized_pnl_usd": realized,
        "unrealized_pnl_usd": unrealized,
        "average_buy_price_usd": "0.01",
        "average_sell_price_usd": "0.004",
        "total_buy_usd": "100",
        "total_sell_usd": "50",
        **kw,
    }


def test_rugged_when_no_pools(settings):
    t = diagnose(stat(), Security(), Liquidity(), None, None, settings)
    assert (t.cause, t.pnl_usd, t.spent_usd) == (Cause.RUGGED, -50, 100)


def test_rugged_when_liquidity_drained(settings):
    t = diagnose(stat(), Security(), Liquidity(pool_count=2, reserve_usd=120), 0.001, 0.01, settings)
    assert t.cause == Cause.RUGGED
    assert "$120.00" in t.verdict


def test_abandoned_when_no_volume(settings):
    liq = Liquidity(pool_count=1, reserve_usd=50_000, volume_h24_usd=3)
    assert diagnose(stat(), Security(), liq, 0.005, 0.01, settings).cause == Cause.ABANDONED


def test_dumped_from_peak(settings):
    t = diagnose(stat(), Security(), LIVE, 0.001, 0.02, settings)
    assert t.cause == Cause.DUMPED
    assert round(t.from_peak_pct) == -95


def test_underwater_when_still_trading(settings):
    assert diagnose(stat(), Security(), LIVE, 0.008, 0.012, settings).cause == Cause.UNDERWATER


def test_sold_at_loss_when_nothing_held(settings):
    t = diagnose(stat(unrealized=None), Security(), Liquidity(), None, None, settings)
    assert t.cause == Cause.SOLD_AT_LOSS
    assert "$0.004" in t.verdict and "$0.01" in t.verdict


def test_unescapes_names(settings):
    assert diagnose(stat(symbol="F&amp;P500"), Security(), LIVE, 1, 1, settings).symbol == "F&P500"


def test_win(settings):
    assert diagnose(stat(realized="80", unrealized="5"), Security(), LIVE, 1, 1, settings).cause == Cause.WIN


def test_red_flags(settings):
    sec = Security(mint_authority=True, freeze_authority=False, top10_holder_pct=95, gt_score=10)
    assert red_flags(sec, settings) == [
        "Mint authority is live.",
        "Top 10 holders own 95%.",
        "GeckoTerminal trust score 10/100.",
    ]
    assert red_flags(None, settings) == ["Coingecko has no security info for this token."]
