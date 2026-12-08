import base64

from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.message import Message
from solders.pubkey import Pubkey
from solders.system_program import TransferParams, transfer
from solders.transaction import Transaction

from .classify import WSOL_MINT, rent_lamports
from .models import Action, TokenAccount

MAX_TX_BYTES = 1232
BURN_CHECKED = 15
CLOSE_ACCOUNT = 9

TOKEN_ACCOUNT_RENT = 2_039_280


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


def rent_fee(accounts: list[TokenAccount], fee_bps: int) -> int:
    # Cap wrapped SOL at the rent deposit so unsynced SOL in the account isn't charged as rent.
    rent = sum(min(rent_lamports(a), TOKEN_ACCOUNT_RENT) if a.mint == WSOL_MINT else rent_lamports(a) for a in accounts)
    return rent * fee_bps // 10_000


def _tx(ixs: list[Instruction], owner: Pubkey, blockhash: Hash) -> Transaction:
    return Transaction.new_unsigned(Message.new_with_blockhash(ixs, owner, blockhash))


def build_close_transactions(
    owner: str,
    items: list[tuple[TokenAccount, Action]],
    blockhash: str,
    fee_wallet: str = "",
    fee_bps: int = 0,
) -> list[tuple[str, list[str]]]:
    """Pack burn/close instructions into as few legacy transactions as fit the size limit.

    With a fee, each transaction ends with a transfer of `fee_bps` of the rent it recovers to `fee_wallet`.
    Returns (base64 unsigned transaction, account pubkeys it closes) pairs.
    """
    owner_pk = Pubkey.from_string(owner)
    fee_pk = Pubkey.from_string(fee_wallet) if fee_wallet and fee_bps else None
    bh = Hash.from_string(blockhash)
    out: list[tuple[str, list[str]]] = []
    ixs: list[Instruction] = []
    members: list[TokenAccount] = []

    def with_fee(ixs: list[Instruction], members: list[TokenAccount]) -> list[Instruction]:
        lamports = rent_fee(members, fee_bps) if fee_pk else 0
        if not lamports:
            return ixs
        return [*ixs, transfer(TransferParams(from_pubkey=owner_pk, to_pubkey=fee_pk, lamports=lamports))]

    def flush() -> None:
        if ixs:
            tx = _tx(with_fee(ixs, members), owner_pk, bh)
            out.append((base64.b64encode(bytes(tx)).decode(), [a.pubkey for a in members]))

    for account, action in items:
        new = instructions_for(account, action, owner_pk)
        if ixs and len(bytes(_tx(with_fee(ixs + new, [*members, account]), owner_pk, bh))) > MAX_TX_BYTES:
            flush()
            ixs, members = [], []
        ixs.extend(new)
        members.append(account)
    flush()
    return out
