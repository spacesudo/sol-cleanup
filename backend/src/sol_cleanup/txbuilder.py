import base64

from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.message import Message
from solders.pubkey import Pubkey
from solders.transaction import Transaction

from .models import Action, TokenAccount

MAX_TX_BYTES = 1232
BURN_CHECKED = 15
CLOSE_ACCOUNT = 9


def burn_checked_ix(account: TokenAccount, owner: Pubkey) -> Instruction:
    data = bytes([BURN_CHECKED]) + account.amount_raw.to_bytes(8, "little") + bytes([account.decimals])
    return Instruction(
        Pubkey.from_string(account.program_id),
        data,
        [
            AccountMeta(Pubkey.from_string(account.pubkey), is_signer=False, is_writable=True),
            AccountMeta(Pubkey.from_string(account.mint), is_signer=False, is_writable=True),
            AccountMeta(owner, is_signer=True, is_writable=False),
        ],
    )


def close_account_ix(account: TokenAccount, owner: Pubkey) -> Instruction:
    return Instruction(
        Pubkey.from_string(account.program_id),
        bytes([CLOSE_ACCOUNT]),
        [
            AccountMeta(Pubkey.from_string(account.pubkey), is_signer=False, is_writable=True),
            AccountMeta(owner, is_signer=False, is_writable=True),
            AccountMeta(owner, is_signer=True, is_writable=False),
        ],
    )


def instructions_for(account: TokenAccount, action: Action, owner: Pubkey) -> list[Instruction]:
    ixs = []
    if action == Action.BURN_CLOSE and account.amount_raw > 0:
        ixs.append(burn_checked_ix(account, owner))
    ixs.append(close_account_ix(account, owner))
    return ixs


def _tx(ixs: list[Instruction], owner: Pubkey, blockhash: Hash) -> Transaction:
    return Transaction.new_unsigned(Message.new_with_blockhash(ixs, owner, blockhash))


def build_close_transactions(
    owner: str, items: list[tuple[TokenAccount, Action]], blockhash: str
) -> list[tuple[str, list[str]]]:
    """Pack burn/close instructions into as few legacy transactions as fit the size limit.

    Returns (base64 unsigned transaction, account pubkeys it closes) pairs.
    """
    owner_pk = Pubkey.from_string(owner)
    bh = Hash.from_string(blockhash)
    out: list[tuple[str, list[str]]] = []
    ixs: list[Instruction] = []
    members: list[str] = []

    def flush() -> None:
        if ixs:
            out.append((base64.b64encode(bytes(_tx(ixs, owner_pk, bh))).decode(), list(members)))

    for account, action in items:
        new = instructions_for(account, action, owner_pk)
        if ixs and len(bytes(_tx(ixs + new, owner_pk, bh))) > MAX_TX_BYTES:
            flush()
            ixs, members = [], []
        ixs.extend(new)
        members.append(account.pubkey)
    flush()
    return out
