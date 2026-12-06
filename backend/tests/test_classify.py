from sol_cleanup.classify import WSOL_MINT, classify, rent_lamports
from sol_cleanup.jupiter import USDC_MINT
from sol_cleanup.models import Action, Category

from .conftest import make_account, make_market


def test_empty_account_is_closed(settings):
    assert classify(make_account(amount=0), make_market(), settings)[:2] == (Category.EMPTY, Action.CLOSE)


def test_frozen_account_is_blocked(settings):
    assert classify(make_account(frozen=True), make_market(), settings)[:2] == (Category.BLOCKED, Action.NONE)


def test_withheld_fees_block_closing(settings):
    assert classify(make_account(withheld_fees=5), make_market(), settings)[0] == Category.BLOCKED


def test_no_price_is_dead(settings):
    assert classify(make_account(), make_market(price=None), settings)[:2] == (Category.DEAD, Action.BURN_CLOSE)


def test_thin_liquidity_is_dead(settings):
    assert classify(make_account(), make_market(reserve=50), settings)[0] == Category.DEAD


def test_honeypot_is_dead(settings):
    assert classify(make_account(), make_market(is_honeypot=True), settings)[0] == Category.DEAD


def test_value_below_swap_fee_is_dead(settings):
    # 0.01 tokens at $1
    assert classify(make_account(amount=10_000), make_market(), settings)[:2] == (Category.DEAD, Action.BURN_CLOSE)


def test_valuable_holding_is_kept(settings):
    # 100 tokens at $1
    assert classify(make_account(amount=100_000_000), make_market(), settings)[:2] == (Category.KEEP, Action.NONE)


def test_liquid_dust_is_sellable(settings):
    assert classify(make_account(), make_market(), settings)[:2] == (Category.SELLABLE, Action.SWAP)


def test_live_mint_authority_is_risky_but_sellable(settings):
    category, action, reasons = classify(make_account(), make_market(mint_authority=True), settings)
    assert (category, action) == (Category.RISKY, Action.SWAP)
    assert any("Mint authority" in r for r in reasons)


def test_usdc_is_never_sold(settings):
    assert classify(make_account(mint=USDC_MINT), make_market(), settings)[1] == Action.NONE


def test_wsol_rent_excludes_wrapped_balance(settings):
    acct = make_account(mint=WSOL_MINT, amount=1_000_000_000, lamports=1_002_039_280)
    assert classify(acct, make_market(), settings)[:2] == (Category.EMPTY, Action.CLOSE)
    assert rent_lamports(acct) == 2_039_280
