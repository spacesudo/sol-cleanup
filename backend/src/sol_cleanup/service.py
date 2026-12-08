import asyncio

import httpx
from solders.pubkey import Pubkey

from .autopsy import DEAD_CAUSES, _f, diagnose
from .classify import WSOL_MINT, classify, holding_value_usd, rent_lamports
from .coingecko import CoinGecko, parse_pools
from .config import Settings
from .jupiter import USDC_DECIMALS, USDC_MINT, Jupiter, usdc_account
from .models import (
    Action,
    AutopsySummary,
    BuildResponse,
    Category,
    ExitQuote,
    Holder,
    Liquidity,
    MarketData,
    PoolInfo,
    ReportSummary,
    SkippedAccount,
    TokenReport,
    TokenXray,
    WalletAutopsy,
    WalletBalance,
    WalletReport,
    WalletTx,
)
from .solana_rpc import SolanaRPC
from .txbuilder import build_close_transactions, rent_fee
from .xray import (
    EXIT_SIZES_USD,
    contract_checks,
    exit_check,
    holder_checks,
    holders_change,
    market_checks,
    max_exit,
    now_utc,
    score_checks,
)

# SOL and stablecoins aren't junk; their PnL stays in the wallet totals but not in the token list.
AUTOPSY_SKIP_MINTS = {WSOL_MINT, USDC_MINT, "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"}


def _pnl(stat: dict) -> float:
    return (_f(stat.get("realized_pnl_usd")) or 0) + (_f(stat.get("unrealized_pnl_usd")) or 0)


async def _none() -> None:
    return None


def _sol_value(balance: WalletBalance, sol_price: float | None) -> dict:
    if sol_price is None:
        return {}
    return {"sol_usd": balance.sol * sol_price, "total_usd": balance.tokens_usd + balance.sol * sol_price}


async def _safe(coro, default=None):
    """Optional data: a failing upstream drops that section instead of the whole X-ray."""
    try:
        return await coro
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError):
        return default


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

    async def autopsy(self, owner: str) -> WalletAutopsy:
        validate_pubkey(owner)
        key = f"autopsy:{owner}"
        if hit := await self.cg.cache.get(key):
            return WalletAutopsy(**hit)
        totals, stats = await self.cg.wallet_pnl_pages(owner)
        stats = [x for x in stats if x.get("address") not in AUTOPSY_SKIP_MINTS]
        worst = [x for x in sorted(stats, key=_pnl)[: self.s.autopsy_max_tokens] if _pnl(x) < 0]
        best = [x for x in sorted(stats, key=_pnl, reverse=True)[: self.s.autopsy_max_wins] if _pnl(x) > 0]
        mints = [x["address"] for x in worst]
        prices, infos, pools, balance, transactions = await asyncio.gather(
            self.cg.token_prices([*mints, *(x["address"] for x in best), WSOL_MINT]),
            asyncio.gather(*(self.cg.token_info(m) for m in mints)),
            asyncio.gather(*(self.cg.token_pools(m) for m in mints)),
            _safe(self._balance(owner)),
            _safe(self._transactions(owner), []),
        )
        peaks = await asyncio.gather(
            *(
                self.cg.peak_price(p.top_pool_address, m) if p.top_pool_address else _none()
                for m, p in zip(mints, pools, strict=True)
            )
        )
        tokens = [
            diagnose(stat, info, liq, prices.get(stat["address"]), peak, self.s)
            for stat, info, liq, peak in zip(worst, infos, pools, peaks, strict=True)
        ]
        dead = [t for t in tokens if t.cause in DEAD_CAUSES]
        result = WalletAutopsy(
            owner=owner,
            summary=AutopsySummary(
                realized_pnl_usd=_f(totals.get("total_realized_pnl_usd")) or 0,
                unrealized_pnl_usd=_f(totals.get("total_unrealized_pnl_usd")) or 0,
                tokens_traded=len(stats),
                winners=sum(_pnl(x) > 0 for x in stats),
                losers=sum(_pnl(x) < 0 for x in stats),
                dead=len(dead),
                lost_to_dead_usd=-sum(t.pnl_usd for t in dead),
            ),
            tokens=tokens,
            wins=[
                diagnose(stat, None, Liquidity(), prices.get(stat["address"]), None, self.s).model_copy(
                    update={"red_flags": []}
                )
                for stat in best
            ],
            balance=balance.model_copy(update=_sol_value(balance, prices.get(WSOL_MINT))) if balance else None,
            transactions=transactions,
        )
        await self.cg.cache.set(key, result.model_dump(mode="json"))
        return result

    async def _balance(self, owner: str) -> WalletBalance:
        sol, balances = await asyncio.gather(self.rpc.sol_balance(owner), self.cg.wallet_balances(owner))
        values = [v for b in balances.values() if (v := _f(b.get("value_usd")))]
        return WalletBalance(sol=sol, tokens_usd=sum(values), token_count=len(balances), total_usd=sum(values))

    async def _transactions(self, owner: str) -> list[WalletTx]:
        return [
            WalletTx(signature=t["signature"], block_time=t.get("blockTime"), ok=t.get("err") is None)
            for t in await self.rpc.signatures(owner)
        ]

    async def xray(self, mint: str) -> TokenXray:
        validate_pubkey(mint)
        key = f"xray:{mint}"
        if hit := await self.cg.cache.get(key):
            return TokenXray(**hit)
        token, info, pools_raw, holders, chart, mint_info = await asyncio.gather(
            self.cg.token_data(mint),
            self.cg.token_info_raw(mint),
            self.cg.token_pools_raw(mint),
            _safe(self.cg.top_holders(mint), []),
            _safe(self.cg.holders_chart(mint), []),
            _safe(self.rpc.mint_info(mint)),
        )
        if not token:
            raise ValueError("Coingecko has no data for this token.")
        info = info or {}
        liq = parse_pools(pools_raw)
        price = _f(token.get("price_usd"))
        peak, exits = await asyncio.gather(
            _safe(self.cg.peak_price(liq.top_pool_address, mint)) if liq.top_pool_address else _none(),
            self._exit_quotes(mint, price, int(token.get("decimals") or 0)),
        )
        from_peak = min(0.0, (price / peak - 1) * 100) if price and peak else None
        change = holders_change(chart)
        checks = [
            *contract_checks(info, mint_info),
            *holder_checks(info, change, self.s),
            *market_checks(liq, _f(info.get("gt_score")), from_peak, now_utc(), self.s),
        ]
        if check := exit_check(exits):
            checks.append(check)
        score, grade, verdict = score_checks(checks)

        attrs = [p.get("attributes") or {} for p in pools_raw]
        top = max(attrs, key=lambda a: _f(a.get("reserve_in_usd")) or 0, default={})
        tx = [(a.get("transactions") or {}).get("h24") or {} for a in attrs]
        dist = (info.get("holders") or {}).get("distribution_percentage") or {}
        result = TokenXray(
            mint=mint,
            name=token.get("name"),
            symbol=token.get("symbol"),
            image_url=token.get("image_url") if token.get("image_url") != "missing.png" else None,
            price_usd=price,
            market_cap_usd=_f(token.get("market_cap_usd")),
            fdv_usd=_f(token.get("fdv_usd")),
            price_change_h24_pct=_f((top.get("price_change_percentage") or {}).get("h24")),
            peak_price_usd=peak,
            from_peak_pct=from_peak,
            liquidity_usd=liq.reserve_usd,
            volume_h24_usd=liq.volume_h24_usd,
            holder_count=(info.get("holders") or {}).get("count"),
            holders_change_30d_pct=change,
            distribution={k: v for k, raw in dist.items() if (v := _f(raw)) is not None},
            buys_h24=sum(t.get("buys") or 0 for t in tx),
            sells_h24=sum(t.get("sells") or 0 for t in tx),
            buyers_h24=sum(t.get("buyers") or 0 for t in tx),
            sellers_h24=sum(t.get("sellers") or 0 for t in tx),
            score=score,
            grade=grade,
            verdict=verdict,
            checks=checks,
            exit=exits,
            max_exit_usd=max_exit(exits),
            top_holders=[
                Holder(
                    address=h["address"],
                    label=h.get("label"),
                    pct=_f(h.get("percentage")) or 0,
                    value_usd=_f(h.get("value")),
                )
                for h in holders
                if h.get("address")
            ],
            holders_chart=chart,
            pools=[
                PoolInfo(
                    address=a.get("address") or "",
                    name=a.get("name"),
                    dex=(((p.get("relationships") or {}).get("dex") or {}).get("data") or {}).get("id"),
                    reserve_usd=_f(a.get("reserve_in_usd")) or 0,
                    volume_h24_usd=_f((a.get("volume_usd") or {}).get("h24")) or 0,
                    created_at=a.get("pool_created_at"),
                )
                for p, a in zip(pools_raw, attrs, strict=True)
            ][:5],
        )
        await self.cg.cache.set(key, result.model_dump(mode="json"))
        return result

    async def _exit_quotes(self, mint: str, price: float | None, decimals: int) -> list[ExitQuote]:
        """Live Jupiter quotes for selling fixed USD sizes into USDC: the real cost of getting out."""
        if not price or mint == USDC_MINT:
            return []

        async def one(size: float) -> ExitQuote:
            amount = int(size / price * 10**decimals)
            q = await _safe(self.jup.quote(mint, amount, self.s.swap_slippage_bps)) if amount else None
            if not q:
                return ExitQuote(size_usd=size)
            got = int(q["outAmount"]) / 10**USDC_DECIMALS
            return ExitQuote(size_usd=size, received_usd=got, loss_pct=max(0.0, (1 - got / size) * 100))

        return list(await asyncio.gather(*(one(s) for s in EXIT_SIZES_USD)))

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
