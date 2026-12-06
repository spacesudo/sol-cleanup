import base64

from solders.pubkey import Pubkey
from solders.transaction import Transaction

from sol_cleanup.models import Action
from sol_cleanup.txbuilder import BURN_CHECKED, CLOSE_ACCOUNT, MAX_TX_BYTES, build_close_transactions

from .conftest import OWNER, make_account

BLOCKHASH = "EkSnNWid2cvwEVnVx9aBqawnmiCNiDgp3gUdkDPTKN1N"


def _accounts(n: int):
    return [make_account(pubkey=str(Pubkey.new_unique()), mint=str(Pubkey.new_unique())) for _ in range(n)]


def test_burn_close_instructions():
    acct = make_account(amount=1234)
    [(tx_b64, members)] = build_close_transactions(OWNER, [(acct, Action.BURN_CLOSE)], BLOCKHASH)
    tx = Transaction.from_bytes(base64.b64decode(tx_b64))
    burn, close = tx.message.instructions
    assert burn.data == bytes([BURN_CHECKED]) + (1234).to_bytes(8, "little") + bytes([6])
    assert close.data == bytes([CLOSE_ACCOUNT])
    keys = tx.message.account_keys
    assert keys[0] == Pubkey.from_string(OWNER)
    assert keys[close.accounts[1]] == Pubkey.from_string(OWNER)  # rent goes back to the owner
    assert members == [acct.pubkey]


def test_close_only_has_no_burn():
    [(tx_b64, _)] = build_close_transactions(OWNER, [(make_account(amount=0), Action.CLOSE)], BLOCKHASH)
    tx = Transaction.from_bytes(base64.b64decode(tx_b64))
    assert [ix.data for ix in tx.message.instructions] == [bytes([CLOSE_ACCOUNT])]


def test_packs_many_accounts_under_size_limit():
    accounts = _accounts(40)
    packed = build_close_transactions(OWNER, [(a, Action.BURN_CLOSE) for a in accounts], BLOCKHASH)
    assert len(packed) > 1
    assert all(len(base64.b64decode(tx)) <= MAX_TX_BYTES for tx, _ in packed)
    assert [pk for _, members in packed for pk in members] == [a.pubkey for a in accounts]
