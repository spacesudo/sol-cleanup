import asyncio
from typing import Any

import httpx

from .models import TokenAccount

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"


class SolanaRPC:
    def __init__(self, http: httpx.AsyncClient, url: str):
        self.http = http
        self.url = url

    async def forward(self, payload: Any) -> httpx.Response:
        return await self.http.post(self.url, json=payload)

    async def _call(self, method: str, params: list[Any]) -> Any:
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        for delay in (1, 2, 4, None):
            resp = await self.http.post(self.url, json=payload)
            if resp.status_code != 429 or delay is None:
                break
            await asyncio.sleep(delay)
        resp.raise_for_status()
        body = resp.json()
        if "error" in body:
            raise RuntimeError(f"RPC {method} failed: {body['error']}")
        return body["result"]

    async def token_accounts(self, owner: str) -> list[TokenAccount]:
        accounts: list[TokenAccount] = []
        for program in (TOKEN_PROGRAM, TOKEN_2022_PROGRAM):
            result = await self._call(
                "getTokenAccountsByOwner", [owner, {"programId": program}, {"encoding": "jsonParsed"}]
            )
            for item in result["value"]:
                accounts.append(parse_token_account(item, program))
        return accounts

    async def is_token_account(self, pubkey: str) -> bool:
        opts = {"encoding": "base64", "dataSlice": {"offset": 0, "length": 0}}
        value = (await self._call("getAccountInfo", [pubkey, opts]))["value"]
        return value is not None and value["owner"] == TOKEN_PROGRAM

    async def mint_info(self, mint: str) -> dict[str, Any] | None:
        """Owning token program and Token-2022 extensions of a mint."""
        value = (await self._call("getAccountInfo", [mint, {"encoding": "jsonParsed"}]))["value"]
        if not value:
            return None
        data = value.get("data")
        info = data.get("parsed", {}).get("info", {}) if isinstance(data, dict) else {}
        return {
            "program": value["owner"],
            "extensions": info.get("extensions") or [],
            "mint_authority": bool(info.get("mintAuthority")) if "mintAuthority" in info else None,
            "freeze_authority": bool(info.get("freezeAuthority")) if "freezeAuthority" in info else None,
        }

    async def sol_balance(self, owner: str) -> float:
        return (await self._call("getBalance", [owner]))["value"] / 1e9

    async def signatures(self, owner: str, limit: int = 15) -> list[dict[str, Any]]:
        """Most recent transaction signatures that touch the address, newest first."""
        return await self._call("getSignaturesForAddress", [owner, {"limit": limit}])

    async def latest_blockhash(self) -> str:
        result = await self._call("getLatestBlockhash", [{"commitment": "confirmed"}])
        return result["value"]["blockhash"]


def parse_token_account(item: dict[str, Any], program: str) -> TokenAccount:
    info = item["account"]["data"]["parsed"]["info"]
    withheld = 0
    for ext in info.get("extensions") or []:
        if ext.get("extension") == "transferFeeAmount":
            withheld = int(ext.get("state", {}).get("withheldAmount", 0))
    return TokenAccount(
        pubkey=item["pubkey"],
        mint=info["mint"],
        program_id=program,
        amount_raw=int(info["tokenAmount"]["amount"]),
        decimals=info["tokenAmount"]["decimals"],
        lamports=item["account"]["lamports"],
        frozen=info.get("state") == "frozen",
        withheld_fees=withheld,
    )
