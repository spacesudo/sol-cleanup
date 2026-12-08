import asyncio
from typing import Any

import httpx

from .cache import Cache
from .models import Liquidity, MarketData, Security

NETWORK = "solana"
OHLCV_PAGE_DAYS = 180
PRICE_BATCH = 100


def _f(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _yes_no(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value in ("yes", "true"):
        return True
    if value in ("no", "false"):
        return False
    return None


def parse_security(attrs: dict[str, Any]) -> Security:
    holders = attrs.get("holders") or {}
    dist = holders.get("distribution_percentage") or {}
    return Security(
        mint_authority=_yes_no(attrs.get("mint_authority")),
        freeze_authority=_yes_no(attrs.get("freeze_authority")),
        is_honeypot=_yes_no(attrs.get("is_honeypot")),
        gt_score=_f(attrs.get("gt_score")),
        top10_holder_pct=_f(dist.get("top_10")),
        holder_count=holders.get("count"),
        developer_holding_pct=_f(attrs.get("developer_holding_percentage")),
    )


def parse_pools(pools: list[dict[str, Any]]) -> Liquidity:
    if not pools:
        return Liquidity()
    attrs = [p.get("attributes", {}) for p in pools]
    top = max(attrs, key=lambda a: _f(a.get("reserve_in_usd")) or 0)
    return Liquidity(
        pool_count=len(pools),
        reserve_usd=sum(_f(a.get("reserve_in_usd")) or 0 for a in attrs),
        volume_h24_usd=sum(_f((a.get("volume_usd") or {}).get("h24")) or 0 for a in attrs),
        top_pool_address=top.get("address"),
        top_pool_created_at=top.get("pool_created_at"),
    )


class CoinGecko:
    def __init__(self, http: httpx.AsyncClient, cache: Cache, base_url: str, api_key: str, concurrency: int = 8):
        self.http = http
        self.cache = cache
        self.base_url = base_url.rstrip("/")
        self.headers = {"x-cg-pro-api-key": api_key, "accept": "application/json"}
        self._sem = asyncio.Semaphore(concurrency)

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        async with self._sem:
            resp = await self.http.get(f"{self.base_url}{path}", params=params, headers=self.headers)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()

    async def _cached(self, key: str, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        hit = await self.cache.get(key)
        if hit is not None:
            return hit or None
        data = await self._get(path, params)
        await self.cache.set(key, data or {})
        return data

    async def wallet_balances(self, owner: str, max_pages: int = 5) -> dict[str, dict[str, Any]]:
        """Token balances keyed by mint, from /onchain/wallets/{address}/balances."""
        out: dict[str, dict[str, Any]] = {}
        for page in range(1, max_pages + 1):
            data = await self._get(
                f"/onchain/wallets/{owner}/balances",
                {"networks": NETWORK, "token_type": "non_native", "per_page": 100, "page": page},
            )
            balances = ((data or {}).get("data") or {}).get("attributes", {}).get("balances") or []
            for b in balances:
                out[b["address"]] = b
            if len(balances) < 100:
                break
        return out

    async def wallet_pnl(self, owner: str) -> dict[str, dict[str, Any]]:
        """Per-token PnL keyed by mint, from /onchain/wallets/{address}/pnl."""
        data = await self._get(f"/onchain/wallets/{owner}/pnl", {"networks": NETWORK, "per_page": 300})
        stats = ((data or {}).get("data") or {}).get("attributes", {}).get("token_stats") or []
        return {s["address"]: s for s in stats}

    async def wallet_pnl_pages(self, owner: str, max_pages: int = 3) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Wallet PnL totals and every token's stats from /onchain/wallets/{address}/pnl."""
        totals: dict[str, Any] = {}
        stats: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            data = await self._get(
                f"/onchain/wallets/{owner}/pnl", {"networks": NETWORK, "per_page": 300, "page": page}
            )
            attrs = ((data or {}).get("data") or {}).get("attributes") or {}
            totals = totals or attrs
            batch = attrs.get("token_stats") or []
            stats.extend(batch)
            if len(batch) < 300:
                break
        return totals, stats

    async def peak_price(self, pool: str, mint: str, max_pages: int = 4) -> float | None:
        """Highest daily price of `mint` in `pool`, from /onchain/networks/solana/pools/{pool}/ohlcv/day.

        Each request covers at most ~6 months, so older candles are paged in with `before_timestamp`."""
        highs: list[float] = []
        before: int | None = None
        for _ in range(max_pages):
            params: dict[str, Any] = {"limit": 1000, "currency": "usd", "token": mint}
            if before:
                params["before_timestamp"] = before
            data = await self._cached(
                f"cg:peak:{pool}:{mint}:{before or 0}", f"/onchain/networks/{NETWORK}/pools/{pool}/ohlcv/day", params
            )
            candles = ((data or {}).get("data") or {}).get("attributes", {}).get("ohlcv_list") or []
            highs += [h for c in candles if len(c) > 2 and (h := _f(c[2])) is not None]
            if len(candles) < OHLCV_PAGE_DAYS:
                break
            before = int(min(c[0] for c in candles))
        return max(highs) if highs else None

    async def token_data(self, mint: str) -> dict[str, Any] | None:
        """Price, supply, market cap and FDV from /onchain/networks/solana/tokens/{address}."""
        data = await self._cached(f"cg:token:{mint}", f"/onchain/networks/{NETWORK}/tokens/{mint}")
        return ((data or {}).get("data") or {}).get("attributes")

    async def token_info_raw(self, mint: str) -> dict[str, Any] | None:
        data = await self._cached(f"cg:info:{mint}", f"/onchain/networks/{NETWORK}/tokens/{mint}/info")
        return ((data or {}).get("data") or {}).get("attributes")

    async def token_info(self, mint: str) -> Security | None:
        attrs = await self.token_info_raw(mint)
        return parse_security(attrs) if attrs else None

    async def token_pools_raw(self, mint: str) -> list[dict[str, Any]]:
        data = await self._cached(f"cg:pools:{mint}", f"/onchain/networks/{NETWORK}/tokens/{mint}/pools")
        return (data or {}).get("data") or []

    async def token_pools(self, mint: str) -> Liquidity:
        return parse_pools(await self.token_pools_raw(mint))

    async def top_holders(self, mint: str, count: int = 10) -> list[dict[str, Any]]:
        """Largest holders from /onchain/networks/solana/tokens/{address}/top_holders."""
        data = await self._cached(
            f"cg:holders:{mint}", f"/onchain/networks/{NETWORK}/tokens/{mint}/top_holders", {"holders": count}
        )
        return ((data or {}).get("data") or {}).get("attributes", {}).get("holders") or []

    async def holders_chart(self, mint: str, days: int = 30) -> list[tuple[str, int]]:
        """Daily holder counts from /onchain/networks/solana/tokens/{address}/holders_chart."""
        data = await self._cached(
            f"cg:holders_chart:{mint}", f"/onchain/networks/{NETWORK}/tokens/{mint}/holders_chart", {"days": days}
        )
        rows = ((data or {}).get("data") or {}).get("attributes", {}).get("token_holders_list") or []
        return [(r[0], int(r[1])) for r in rows if len(r) > 1 and r[1] is not None]

    async def token_prices(self, mints: list[str]) -> dict[str, float]:
        """Current USD prices from /onchain/simple/networks/solana/token_price/{addresses}."""
        prices: dict[str, float] = {}
        for i in range(0, len(mints), PRICE_BATCH):
            batch = mints[i : i + PRICE_BATCH]
            data = await self._get(f"/onchain/simple/networks/{NETWORK}/token_price/{','.join(batch)}")
            raw = ((data or {}).get("data") or {}).get("attributes", {}).get("token_prices") or {}
            for mint, price in raw.items():
                if (p := _f(price)) is not None:
                    prices[mint] = p
        return prices

    async def market_data(self, owner: str, mints: list[str]) -> dict[str, MarketData]:
        balances, pnl = await asyncio.gather(self.wallet_balances(owner), self.wallet_pnl(owner))
        infos = await asyncio.gather(*(self.token_info(m) for m in mints))
        pools = await asyncio.gather(*(self.token_pools(m) for m in mints))
        missing = [m for m in mints if _f(balances.get(m, {}).get("price_usd")) is None]
        fallback_prices = await self.token_prices(missing) if missing else {}

        out: dict[str, MarketData] = {}
        for mint, security, liquidity in zip(mints, infos, pools, strict=True):
            b = balances.get(mint, {})
            p = pnl.get(mint, {})
            out[mint] = MarketData(
                name=b.get("name") or p.get("name"),
                symbol=b.get("symbol") or p.get("symbol"),
                price_usd=_f(b.get("price_usd")) if b.get("price_usd") is not None else fallback_prices.get(mint),
                value_usd=_f(b.get("value_usd")),
                total_reserve_usd=_f(b.get("total_reserve_in_usd")),
                security=security,
                liquidity=liquidity,
                realized_pnl_usd=_f(p.get("realized_pnl_usd")),
                unrealized_pnl_usd=_f(p.get("unrealized_pnl_usd")),
                total_buy_usd=_f(p.get("total_buy_usd")),
            )
        return out
