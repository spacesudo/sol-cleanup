import asyncio

import httpx
from solders.pubkey import Pubkey

from .classify import classify, holding_value_usd, rent_lamports
from .coingecko import CoinGecko
from .config import Settings
from .jupiter import USDC_DECIMALS, Jupiter, usdc_account
from .models import (
    Action,
    BuildResponse,
    Category,
    MarketData,
    ReportSummary,
    SkippedAccount,
    TokenReport,
    WalletReport,
)
from .solana_rpc import SolanaRPC
from .txbuilder import build_close_transactions, rent_fee


def validate_pubkey(value: str) -> str:
    try:
        Pubkey.from_string(value)
    except ValueError as exc:
        raise ValueError(f"Not a valid Solana address: {value}") from exc
    return value


class CleanupService:
    def __init__(self, rpc: SolanaRPC, cg: CoinGecko, jup: Jupiter, settings: Settings):
        self.rpc = rpc
        self.cg = cg
        self.jup = jup
        self.s = settings
        self._swap_sem = asyncio.Semaphore(2)

    async def report(self, owner: str) -> WalletReport:
        validate_pubkey(owner)
        accounts = await self.rpc.token_accounts(owner)
        mints = sorted({a.mint for a in accounts if a.amount_raw > 0})
        if len(mints) > self.s.max_tokens:
            raise ValueError(f"Wallet holds {len(mints)} different tokens; the limit is {self.s.max_tokens}.")
        market = await self.cg.market_data(owner, mints) if mints else {}

        tokens: list[TokenReport] = []
        for acct in accounts:
            m = market.get(acct.mint) or MarketData()
            category, action, reasons = classify(acct, m, self.s)
            if m.value_usd is None:
                m.value_usd = holding_value_usd(acct, m)
            rent = rent_lamports(acct) if action in (Action.CLOSE, Action.BURN_CLOSE) else 0
            tokens.append(
                TokenReport(
                    account=acct, market=m, category=category, action=action, reasons=reasons, rent_lamports=rent
                )
            )

        order = list(Category)
        tokens.sort(key=lambda t: (order.index(t.category), -(t.market.value_usd or 0)))
        summary = ReportSummary(
            token_accounts=len(tokens),
            counts={c: sum(t.category == c for t in tokens) for c in Category},
            reclaimable_rent_lamports=sum(t.rent_lamports for t in tokens)
            + sum(rent_lamports(t.account) for t in tokens if t.action == Action.SWAP),
            sellable_value_usd=sum(t.market.value_usd or 0 for t in tokens if t.action == Action.SWAP),
            spent_on_dead_usd=sum(t.market.total_buy_usd or 0 for t in tokens if t.category == Category.DEAD),
            rent_fee_bps=self.s.active_rent_fee_bps,
            swap_fee_bps=self.s.active_swap_fee_bps,
        )
        return WalletReport(owner=owner, tokens=tokens, summary=summary)

    async def _swap_fee_account(self) -> str:
        """Fee wallet's USDC account, or "" (no swap fee) if fees are off or it doesn't exist yet."""
        if not self.s.active_swap_fee_bps:
            return ""
        account = usdc_account(self.s.fee_wallet)
        return account if await self.rpc.is_token_account(account) else ""

    async def _swap(self, owner: str, t: TokenReport, fee_account: str) -> tuple[str, float] | SkippedAccount:
        acct = t.account
        async with self._swap_sem:
            fee_bps = self.s.active_swap_fee_bps if fee_account else 0
            quote = await self.jup.quote(acct.mint, acct.amount_raw, self.s.swap_slippage_bps, fee_bps)
            if not quote:
                return SkippedAccount(account=acct.pubkey, reason="No swap route to USDC on Jupiter.")
            quoted_usd = int(quote["outAmount"]) / 10**USDC_DECIMALS
            expected_usd = holding_value_usd(acct, t.market) or 0
            gap = (expected_usd - quoted_usd) / expected_usd * 100 if expected_usd else 100
            if gap > self.s.max_quote_gap_pct:
                return SkippedAccount(
                    account=acct.pubkey,
                    reason=(
                        f"Jupiter quote ${quoted_usd:,.2f} is {gap:.1f}% below the Coingecko price "
                        f"(${expected_usd:,.2f}); limit is {self.s.max_quote_gap_pct:g}%."
                    ),
                )
            try:
                tx = await self.jup.swap_transaction(owner, quote, fee_account)
            except httpx.HTTPError as exc:
                return SkippedAccount(account=acct.pubkey, reason=f"Jupiter couldn't build the swap: {exc}")
        return tx, quoted_usd

    async def build(self, owner: str, selected: list[str]) -> BuildResponse:
        report = await self.report(owner)
        by_pubkey = {t.account.pubkey: t for t in report.tokens}
        skipped: list[SkippedAccount] = []
        swaps: list[TokenReport] = []
        closes: list[TokenReport] = []
        for pk in dict.fromkeys(selected):
            t = by_pubkey.get(pk)
            if t is None:
                skipped.append(SkippedAccount(account=pk, reason="Not a token account owned by this wallet."))
            elif t.action == Action.SWAP:
                swaps.append(t)
            elif t.action in (Action.CLOSE, Action.BURN_CLOSE):
                closes.append(t)
            else:
                skipped.append(SkippedAccount(account=pk, reason=f"{t.category.value}: {' '.join(t.reasons)}"))

        fee_account = await self._swap_fee_account() if swaps else ""
        swap_results = await asyncio.gather(*(self._swap(owner, t, fee_account) for t in swaps))
        swap_txs, swap_accounts, expected_usdc = [], [], 0.0
        for t, result in zip(swaps, swap_results, strict=True):
            if isinstance(result, SkippedAccount):
                skipped.append(result)
            else:
                swap_txs.append(result[0])
                swap_accounts.append(t.account.pubkey)
                expected_usdc += result[1]

        close_txs: list[str] = []
        fee_lamports = 0
        if closes:
            blockhash = await self.rpc.latest_blockhash()
            packed = build_close_transactions(
                owner,
                [(t.account, t.action) for t in closes],
                blockhash,
                self.s.fee_wallet,
                self.s.active_rent_fee_bps,
            )
            close_txs = [tx for tx, _ in packed]
            accounts = {t.account.pubkey: t.account for t in closes}
            fee_bps = self.s.active_rent_fee_bps
            fee_lamports = sum(rent_fee([accounts[pk] for pk in members], fee_bps) for _, members in packed)

        return BuildResponse(
            swap_transactions=swap_txs,
            close_transactions=close_txs,
            swap_accounts=swap_accounts,
            close_accounts=[t.account.pubkey for t in closes],
            skipped=skipped,
            expected_usdc=round(expected_usdc, 6),
            rent_lamports=sum(t.rent_lamports for t in closes) - fee_lamports,
            fee_lamports=fee_lamports,
        )
