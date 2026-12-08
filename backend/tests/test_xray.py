from datetime import UTC, datetime, timedelta

import httpx
import respx

from sol_cleanup import main
from sol_cleanup.models import CheckStatus, ExitQuote, Liquidity
from sol_cleanup.solana_rpc import TOKEN_2022_PROGRAM, TOKEN_PROGRAM
from sol_cleanup.xray import (
    contract_checks,
    exit_check,
    holder_checks,
    holders_change,
    market_checks,
    max_exit,
    score_checks,
)

from .conftest import MINT
from .test_api import CG, JUP, client, mock_upstreams  # noqa: F401

NOW = datetime(2026, 12, 8, tzinfo=UTC)
SAFE_INFO = {"mint_authority": "no", "freeze_authority": "no", "is_honeypot": "no"}


def by_label(checks):
    return {c.label: c for c in checks}


def test_live_authorities_are_bad():
    checks = by_label(contract_checks({"mint_authority": "yes", "freeze_authority": "yes"}, None))
    assert checks["Mint authority"].status == CheckStatus.BAD
    assert checks["Freeze authority"].penalty < 0
    assert "Honeypot" not in checks


def test_onchain_authorities_override_coingecko():
    mint = {"program": TOKEN_PROGRAM, "extensions": [], "mint_authority": True, "freeze_authority": None}
    checks = by_label(contract_checks(SAFE_INFO, mint))
    assert checks["Mint authority"].value == "Live"
    assert checks["Freeze authority"].value == "Renounced"
    assert checks["Token program"].status == CheckStatus.GOOD


def test_token_2022_extensions():
    mint = {
        "program": TOKEN_2022_PROGRAM,
        "extensions": [
            {"extension": "permanentDelegate", "state": {"delegate": "x"}},
            {"extension": "transferFeeConfig", "state": {"newerTransferFee": {"transferFeeBasisPoints": 1000}}},
            {"extension": "metadataPointer", "state": {}},
        ],
    }
    checks = by_label(contract_checks(SAFE_INFO, mint))
    assert checks["Permanent delegate"].status == CheckStatus.BAD
    assert checks["Transfer fee"].value == "10%"
    assert checks["Transfer fee"].status == CheckStatus.BAD


def test_holder_checks(settings):
    info = {
        "holders": {"count": 120, "distribution_percentage": {"top_10": "91"}},
        "developer_holding_percentage": "12",
    }
    checks = by_label(holder_checks(info, -25, settings))
    assert checks["Top 10 holders"].status == CheckStatus.BAD
    assert checks["Developer holds"].status == CheckStatus.BAD
    assert checks["Holders"].status == CheckStatus.WARN
    assert checks["Holders, 30 days"].detail == "Holders fell 25% in 30 days."


def test_market_checks(settings):
    created = (NOW - timedelta(hours=5)).isoformat()
    liq = Liquidity(pool_count=1, reserve_usd=500, volume_h24_usd=0, top_pool_created_at=created)
    checks = by_label(market_checks(liq, 20, -95, NOW, settings))
    assert {c.status for c in checks.values()} == {CheckStatus.BAD}
    assert checks["Main pool age"].value == "5 hours"


def test_exit_costs():
    exits = [
        ExitQuote(size_usd=100, received_usd=99.5, loss_pct=0.5),
        ExitQuote(size_usd=1_000, received_usd=820, loss_pct=18),
        ExitQuote(size_usd=10_000),
    ]
    assert max_exit(exits) == 100
    assert max_exit([ExitQuote(size_usd=100, received_usd=90, loss_pct=10)]) == 0
    assert max_exit([]) is None
    check = exit_check(exits)
    assert (check.status, check.value) == (CheckStatus.BAD, "-18.0%")
    assert exit_check([ExitQuote(size_usd=1_000)]).value == "No route"


def test_score_and_verdict(settings):
    checks = contract_checks({"mint_authority": "yes", "freeze_authority": "no", "is_honeypot": "yes"}, None)
    score, grade, verdict = score_checks(checks)
    assert (score, grade) == (15, "Extreme risk")
    assert verdict.startswith("Sells are blocked.")
    assert score_checks(contract_checks(SAFE_INFO, None)) == (100, "Low risk", "No major red flags found.")


def test_holders_change():
    assert holders_change([("a", 200), ("b", 150)]) == -25
    assert holders_change([("a", 1)]) is None


def mock_xray(router: respx.MockRouter) -> None:
    mock_upstreams(router)
    base = f"{CG}/onchain/networks/solana/tokens/{MINT}"
    router.get(base).respond(
        json={
            "data": {
                "attributes": {
                    "name": "Live",
                    "symbol": "LIVE",
                    "decimals": 6,
                    "price_usd": "1.0",
                    "market_cap_usd": "5000000",
                }
            }
        }
    )
    router.get(f"{base}/info").respond(
        json={
            "data": {
                "attributes": {
                    **SAFE_INFO,
                    "gt_score": 70,
                    "holders": {"count": 4000, "distribution_percentage": {"top_10": "35", "rest": "65"}},
                }
            }
        }
    )
    router.get(f"{base}/top_holders").respond(
        json={"data": {"attributes": {"holders": [{"address": "Holder1", "percentage": "12.5", "value": "100"}]}}}
    )
    router.get(f"{base}/holders_chart").respond(
        json={
            "data": {
                "attributes": {"token_holders_list": [["2026-11-08T00:00:00Z", 3900], ["2026-12-08T00:00:00Z", 4000]]}
            }
        }
    )

    def quote(request: httpx.Request) -> httpx.Response:
        amount = int(request.url.params["amount"])
        return httpx.Response(200, json={"outAmount": str(int(amount * (0.99 if amount < 5_000_000_000 else 0.9)))})

    router.get(f"{JUP}/quote").mock(side_effect=quote)


@respx.mock(assert_all_mocked=True, assert_all_called=False)
def test_xray_endpoint(client, respx_mock):  # noqa: F811
    mock_xray(respx_mock)
    body = client.get(f"/api/token/{MINT}/xray").json()
    assert (body["symbol"], body["holder_count"], body["distribution"]) == ("LIVE", 4000, {"top_10": 35, "rest": 65})
    assert [round(e["loss_pct"]) for e in body["exit"]] == [1, 1, 10, 10]
    assert body["max_exit_usd"] == 1_000
    assert body["top_holders"][0]["pct"] == 12.5
    assert round(body["holders_change_30d_pct"], 2) == 2.56
    assert 0 <= body["score"] <= 100 and body["grade"]

    img = client.get(f"/api/og/t/{MINT}.png")
    assert img.headers["content-type"] == "image/png" and img.content.startswith(b"\x89PNG")
    if main.FRONTEND_DIST.joinpath("index.html").is_file():
        html = client.get(f"/t/{MINT}").text
        assert f"/api/og/t/{MINT}.png" in html
        assert 'window.__XRAY__={"mint":"' + MINT in html


@respx.mock(assert_all_mocked=True, assert_all_called=False)
def test_xray_unknown_token(client, respx_mock):  # noqa: F811
    mock_upstreams(respx_mock)
    respx_mock.get(f"{CG}/onchain/networks/solana/tokens/{MINT}").respond(404)
    for path in ("top_holders", "holders_chart"):
        respx_mock.get(f"{CG}/onchain/networks/solana/tokens/{MINT}/{path}").respond(404)
    assert client.get(f"/api/token/{MINT}/xray").status_code == 400
    assert client.get("/api/token/not-a-mint/xray").status_code == 400
