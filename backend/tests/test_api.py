import json

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from sol_cleanup import main
from sol_cleanup.config import Settings
from sol_cleanup.jupiter import usdc_account
from sol_cleanup.solana_rpc import TOKEN_2022_PROGRAM, TOKEN_PROGRAM

from .conftest import MINT, OWNER

CG = "https://pro-api.coingecko.com/api/v3"
RPC = "https://rpc.test"
JUP = "https://jup.test"
DEAD_MINT = "8J69rbLTzWWgUJziFY8jeu5tDwEPBwUz4pKBMr5rpump"


def token_account(pubkey: str, mint: str, amount: int) -> dict:
    return {
        "pubkey": pubkey,
        "account": {
            "lamports": 2_039_280,
            "data": {
                "parsed": {
                    "info": {
                        "mint": mint,
                        "state": "initialized",
                        "tokenAmount": {"amount": str(amount), "decimals": 6},
                    }
                }
            },
        },
    }


ACCOUNTS = [
    token_account("15ayAdh4NbuUd2esBCHNuM8XUrTZBKkxY3YzRFRjKat", MINT, 2_000_000),
    token_account("1FVw93L21bKpMXNe8Ue5a7m8inuYVMpup6zXJtYTjdu", DEAD_MINT, 5_000_000),
]


def rpc_handler(request: httpx.Request) -> httpx.Response:
    body = request.read().decode()
    if "getAccountInfo" in body:
        return httpx.Response(200, json={"result": {"value": {"lamports": 2_039_280, "owner": TOKEN_PROGRAM}}})
    if "getBalance" in body:
        return httpx.Response(200, json={"result": {"value": 2_500_000_000}})
    if "getSignaturesForAddress" in body:
        return httpx.Response(200, json={"result": [{"signature": "sig1", "blockTime": 1796700000, "err": None}]})
    if "getLatestBlockhash" in body:
        return httpx.Response(
            200, json={"result": {"value": {"blockhash": "EkSnNWid2cvwEVnVx9aBqawnmiCNiDgp3gUdkDPTKN1N"}}}
        )
    value = ACCOUNTS if TOKEN_PROGRAM in body else []
    assert TOKEN_PROGRAM in body or TOKEN_2022_PROGRAM in body
    return httpx.Response(200, json={"result": {"value": value}})


def mock_upstreams(router: respx.MockRouter, quote_out: int = 1_990_000) -> None:
    router.post(RPC).mock(side_effect=rpc_handler)
    router.get(f"{CG}/onchain/wallets/{OWNER}/balances").respond(
        json={
            "data": {
                "attributes": {
                    "balances": [
                        {
                            "address": MINT,
                            "symbol": "LIVE",
                            "price_usd": "1.0",
                            "value_usd": "2.0",
                            "total_reserve_in_usd": "90000",
                        },
                        {"address": DEAD_MINT, "symbol": "DEAD", "price_usd": None, "value_usd": None},
                    ]
                }
            }
        }
    )
    router.get(f"{CG}/onchain/wallets/{OWNER}/pnl").respond(
        json={"data": {"attributes": {"token_stats": [{"address": DEAD_MINT, "total_buy_usd": "120.5"}]}}}
    )
    router.get(f"{CG}/onchain/networks/solana/tokens/{MINT}/info").respond(
        json={"data": {"attributes": {"mint_authority": "no", "freeze_authority": "no", "is_honeypot": "no"}}}
    )
    router.get(f"{CG}/onchain/networks/solana/tokens/{DEAD_MINT}/info").respond(404)
    router.get(f"{CG}/onchain/networks/solana/tokens/{MINT}/pools").respond(
        json={"data": [{"attributes": {"reserve_in_usd": "90000", "volume_usd": {"h24": "5000"}}}]}
    )
    router.get(f"{CG}/onchain/networks/solana/tokens/{DEAD_MINT}/pools").respond(json={"data": []})
    router.get(url__startswith=f"{CG}/onchain/simple/networks/solana/token_price/").respond(
        json={"data": {"attributes": {"token_prices": {}}}}
    )
    router.get(f"{JUP}/quote").respond(json={"outAmount": str(quote_out), "inAmount": "2000000"})
    router.post(f"{JUP}/swap").respond(json={"swapTransaction": "c3dhcA=="})


@pytest.fixture
def client(monkeypatch):
    s = Settings(_env_file=None, coingecko_api_key="k", solana_rpc_url=RPC, jupiter_base_url=JUP)
    monkeypatch.setattr(main, "get_settings", lambda: s)
    with TestClient(main.app) as c:
        yield c


@respx.mock(assert_all_mocked=True, assert_all_called=False)
def test_report(client, respx_mock):
    mock_upstreams(respx_mock)
    resp = client.get(f"/api/wallet/{OWNER}/report")
    assert resp.status_code == 200
    body = resp.json()
    cats = {t["market"]["symbol"]: (t["category"], t["action"]) for t in body["tokens"]}
    assert cats == {"LIVE": ("sellable", "swap"), "DEAD": ("dead", "burn_close")}
    assert body["summary"]["spent_on_dead_usd"] == 120.5
    assert body["summary"]["reclaimable_rent_lamports"] == 2 * 2_039_280
    assert "CoinGecko" in body["attribution"]


@respx.mock(assert_all_mocked=True, assert_all_called=False)
def test_build_swaps_and_closes(client, respx_mock):
    mock_upstreams(respx_mock)
    resp = client.post(
        "/api/cleanup/build",
        json={"owner": OWNER, "accounts": [a["pubkey"] for a in ACCOUNTS] + ["NotMine111"]},
    )
    body = resp.json()
    assert body["swap_transactions"] == ["c3dhcA=="]
    assert len(body["close_transactions"]) == 1
    assert body["close_accounts"] == [ACCOUNTS[1]["pubkey"]]
    assert body["expected_usdc"] == 1.99
    assert [s["account"] for s in body["skipped"]] == ["NotMine111"]


@respx.mock(assert_all_mocked=True, assert_all_called=False)
def test_build_skips_swap_when_quote_is_far_below_coingecko(client, respx_mock):
    mock_upstreams(respx_mock, quote_out=1_500_000)  # $1.50 vs $2.00 expected
    body = client.post("/api/cleanup/build", json={"owner": OWNER, "accounts": [ACCOUNTS[0]["pubkey"]]}).json()
    assert body["swap_transactions"] == []
    assert "below the Coingecko price" in body["skipped"][0]["reason"]


def test_invalid_address(client):
    assert client.get("/api/wallet/not-an-address/report").status_code == 400


@respx.mock(assert_all_mocked=True)
def test_rpc_proxy_forwards_allowed_methods(client, respx_mock):
    respx_mock.post(RPC).respond(json={"jsonrpc": "2.0", "id": 1, "result": "sig"})
    body = {"jsonrpc": "2.0", "id": 1, "method": "sendTransaction", "params": ["AQ=="]}
    resp = client.post("/api/rpc", json=body)
    assert resp.status_code == 200
    assert resp.json()["result"] == "sig"


def test_rpc_proxy_rejects_other_methods(client):
    body = {"jsonrpc": "2.0", "id": 1, "method": "getProgramAccounts", "params": []}
    assert client.post("/api/rpc", json=body).status_code == 403
    assert client.post("/api/rpc", json=[body]).status_code == 403


def test_rpc_proxy_caps_batch_size(client):
    body = {"jsonrpc": "2.0", "id": 1, "method": "getBalance", "params": []}
    assert client.post("/api/rpc", json=[body] * 21).status_code == 400


@respx.mock(assert_all_mocked=True)
def test_rpc_proxy_surfaces_error_reason(client, respx_mock):
    data = {"err": "BlockhashNotFound", "logs": []}
    error = {"code": -32002, "message": "Transaction simulation failed", "data": data}
    respx_mock.post(RPC).respond(json={"jsonrpc": "2.0", "id": 1, "error": error})
    body = {"jsonrpc": "2.0", "id": 1, "method": "sendTransaction", "params": ["AQ=="]}
    resp = client.post("/api/rpc", json=body)
    assert resp.json()["error"]["message"] == "Transaction simulation failed: BlockhashNotFound"


@respx.mock(assert_all_mocked=True, assert_all_called=False)
def test_build_charges_fees_when_fee_wallet_set(client, respx_mock, monkeypatch):
    fee_wallet = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
    monkeypatch.setattr(main.get_settings(), "fee_wallet", fee_wallet)
    mock_upstreams(respx_mock)
    body = client.post("/api/cleanup/build", json={"owner": OWNER, "accounts": [a["pubkey"] for a in ACCOUNTS]}).json()
    assert body["fee_lamports"] == 2_039_280 * 1500 // 10_000
    assert body["rent_lamports"] == 2_039_280 - body["fee_lamports"]
    quote_req = next(c.request for c in respx_mock.calls if c.request.url.path.endswith("/quote"))
    assert quote_req.url.params["platformFeeBps"] == "50"
    swap_req = next(c.request for c in respx_mock.calls if c.request.url.path.endswith("/swap"))
    assert json.loads(swap_req.content)["feeAccount"] == usdc_account(fee_wallet)
    report = client.get(f"/api/wallet/{OWNER}/report").json()
    assert (report["summary"]["rent_fee_bps"], report["summary"]["swap_fee_bps"]) == (1500, 50)


def mock_autopsy(router: respx.MockRouter) -> None:
    mock_upstreams(router)
    router.get(f"{CG}/onchain/wallets/{OWNER}/pnl").respond(
        json={
            "data": {
                "attributes": {
                    "total_realized_pnl_usd": "-30",
                    "total_unrealized_pnl_usd": "-90",
                    "token_stats": [
                        {"address": DEAD_MINT, "symbol": "DEAD", "realized_pnl_usd": "0", "unrealized_pnl_usd": "-90"},
                        {"address": MINT, "symbol": "LIVE", "realized_pnl_usd": "-40", "unrealized_pnl_usd": None},
                        {"address": "So11111111111111111111111111111111111111112", "realized_pnl_usd": "10"},
                    ],
                }
            }
        }
    )


@respx.mock(assert_all_mocked=True, assert_all_called=False)
def test_autopsy(client, respx_mock):
    mock_autopsy(respx_mock)
    body = client.get(f"/api/wallet/{OWNER}/autopsy").json()
    assert [(t["symbol"], t["cause"]) for t in body["tokens"]] == [("DEAD", "rugged"), ("LIVE", "sold_at_loss")]
    assert body["balance"] == {"sol": 2.5, "sol_usd": None, "tokens_usd": 2.0, "token_count": 2, "total_usd": 2.0}
    assert body["transactions"] == [{"signature": "sig1", "block_time": 1796700000, "ok": True}]
    assert body["wins"] == []
    assert body["summary"] == {
        "realized_pnl_usd": -30,
        "unrealized_pnl_usd": -90,
        "tokens_traded": 2,
        "winners": 0,
        "losers": 2,
        "dead": 1,
        "lost_to_dead_usd": 90,
    }


@respx.mock(assert_all_mocked=True, assert_all_called=False)
def test_og_image_and_share_page(client, respx_mock):
    mock_autopsy(respx_mock)
    img = client.get(f"/api/og/{OWNER}.png")
    assert img.headers["content-type"] == "image/png"
    assert img.content.startswith(b"\x89PNG")
    if main.FRONTEND_DIST.joinpath("index.html").is_file():
        html = client.get(f"/w/{OWNER}").text
        assert f"/api/og/{OWNER}.png" in html
        assert 'id="root"' in html
        assert 'window.__AUTOPSY__={"owner":"' + OWNER in html
