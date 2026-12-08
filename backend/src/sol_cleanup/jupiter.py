import asyncio
from typing import Any

import httpx
from solders.pubkey import Pubkey

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDC_DECIMALS = 6
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
ATA_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"


def usdc_account(owner: str) -> str:
    """Associated USDC token account of `owner`."""
    seeds = [bytes(Pubkey.from_string(s)) for s in (owner, TOKEN_PROGRAM, USDC_MINT)]
    return str(Pubkey.find_program_address(seeds, Pubkey.from_string(ATA_PROGRAM))[0])


class Jupiter:
    def __init__(self, http: httpx.AsyncClient, base_url: str, retries: int = 4):
        self.http = http
        self.base_url = base_url.rstrip("/")
        self.retries = retries

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        """Send a request, backing off on 429 rate limits from the free Jupiter API."""
        for attempt in range(self.retries):
            resp = await self.http.request(method, f"{self.base_url}{path}", **kwargs)
            if resp.status_code != 429 or attempt == self.retries - 1:
                return resp
            await asyncio.sleep(2**attempt)
        raise AssertionError("unreachable")

    async def quote(
        self, input_mint: str, amount_raw: int, slippage_bps: int, platform_fee_bps: int = 0
    ) -> dict[str, Any] | None:
        params: dict[str, Any] = {
            "inputMint": input_mint,
            "outputMint": USDC_MINT,
            "amount": amount_raw,
            "slippageBps": slippage_bps,
        }
        if platform_fee_bps:
            params["platformFeeBps"] = platform_fee_bps
        resp = await self._request("GET", "/quote", params=params)
        if resp.status_code >= 400:
            return None
        return resp.json()

    async def swap_transaction(self, owner: str, quote: dict[str, Any], fee_account: str = "") -> str:
        body: dict[str, Any] = {
            "userPublicKey": owner,
            "quoteResponse": quote,
            "dynamicComputeUnitLimit": True,
            "wrapAndUnwrapSol": True,
        }
        if fee_account:
            body["feeAccount"] = fee_account
        resp = await self._request("POST", "/swap", json=body)
        resp.raise_for_status()
        return resp.json()["swapTransaction"]
