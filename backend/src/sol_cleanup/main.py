import json
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from .cache import Cache
from .coingecko import CoinGecko
from .config import get_settings
from .jupiter import Jupiter
from .models import BuildRequest, BuildResponse, WalletAutopsy, WalletReport
from .og import render_card
from .service import CleanupService, validate_pubkey
from .solana_rpc import SolanaRPC

# Methods the browser needs to send and confirm signed transactions.
RPC_PROXY_METHODS = {
    "getAccountInfo",
    "getBalance",
    "getBlockHeight",
    "getFeeForMessage",
    "getLatestBlockhash",
    "getMinimumBalanceForRentExemption",
    "getSignatureStatuses",
    "isBlockhashValid",
    "sendTransaction",
    "simulateTransaction",
}
RPC_PROXY_MAX_BATCH = 20

FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"


def _make_service() -> tuple[CleanupService, httpx.AsyncClient, Cache]:
    s = get_settings()
    http = httpx.AsyncClient(timeout=30)
    cache = Cache(s.redis_url, s.cache_ttl_seconds)
    service = CleanupService(
        SolanaRPC(http, s.solana_rpc_url),
        CoinGecko(http, cache, s.coingecko_base_url, s.coingecko_api_key),
        Jupiter(http, s.jupiter_base_url),
        s,
    )
    return service, http, cache


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.service, http, cache = _make_service()
    yield
    await http.aclose()
    await cache.close()


app = FastAPI(title="Sol Cleanup", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins, allow_methods=["*"], allow_headers=["*"])


def _service() -> CleanupService:
    # Serverless runtimes (Vercel) may not run lifespan events.
    if getattr(app.state, "service", None) is None:
        app.state.service = _make_service()[0]
    return app.state.service


async def _run(coro):
    try:
        return await coro
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"Upstream error from {exc.request.url.host}: {exc.response.status_code}") from exc


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/wallet/{owner}/report")
async def wallet_report(owner: str) -> WalletReport:
    return await _run(_service().report(owner))


@app.get("/api/wallet/{owner}/autopsy")
async def wallet_autopsy(owner: str) -> WalletAutopsy:
    return await _run(_service().autopsy(owner))


@app.get("/api/og/{owner}.png")
async def og_image(owner: str) -> Response:
    autopsy = await _run(_service().autopsy(owner))
    return Response(render_card(autopsy), media_type="image/png", headers={"cache-control": "public, max-age=600"})


def _origin(request: Request) -> str:
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    proto = request.headers.get("x-forwarded-proto") or ("http" if host.startswith(("localhost", "127.")) else "https")
    return f"{proto}://{host}"


async def _index_html() -> str:
    local = FRONTEND_DIST / "index.html"
    if local.is_file():
        return local.read_text()
    async with httpx.AsyncClient(timeout=10) as http:
        return (await http.get(f"{get_settings().public_url}/index.html")).text


@app.get("/w/{owner:path}", response_class=HTMLResponse)
async def share_page(owner: str, request: Request) -> HTMLResponse:
    """The SPA's index.html with Open Graph tags (so shared links unfurl with the card) and the autopsy
    already embedded as `window.__AUTOPSY__`, so the page renders without a loading step."""
    origin = _origin(request)
    html = await _index_html()
    try:
        validate_pubkey(owner)
    except ValueError:
        return HTMLResponse(html)
    title = escape(f"Wallet autopsy: {owner[:4]}…{owner[-4:]}")
    desc = "Where the money went: dead tokens, rugs and red flags. Data by CoinGecko."
    image = escape(f"{origin}/api/og/{owner}.png")
    meta = (
        f'<meta property="og:title" content="{title}" /><meta property="og:description" content="{desc}" />'
        f'<meta property="og:image" content="{image}" /><meta name="twitter:card" content="summary_large_image" />'
        f'<meta name="twitter:image" content="{image}" />'
    )
    try:
        autopsy = await _service().autopsy(owner)
        data = autopsy.model_dump_json().replace("<", "\\u003c")
        meta += f"<script>window.__AUTOPSY__={data}</script>"
    except (ValueError, httpx.HTTPError):
        pass  # the page falls back to fetching /api/wallet/{owner}/autopsy itself
    return HTMLResponse(html.replace("</head>", f"{meta}</head>", 1))


@app.post("/api/cleanup/build")
async def build_cleanup(req: BuildRequest) -> BuildResponse:
    return await _run(_service().build(req.owner, req.accounts))


@app.post("/api/rpc")
async def rpc_proxy(request: Request) -> Response:
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(400, "Invalid JSON-RPC body") from exc
    calls = payload if isinstance(payload, list) else [payload]
    if not calls or len(calls) > RPC_PROXY_MAX_BATCH:
        raise HTTPException(400, f"Send 1-{RPC_PROXY_MAX_BATCH} RPC calls per request")
    if any(not isinstance(c, dict) or c.get("method") not in RPC_PROXY_METHODS for c in calls):
        raise HTTPException(403, "RPC method not allowed")
    resp = await _service().rpc.forward(payload)
    try:
        body = resp.json()
    except ValueError:
        return Response(resp.content, status_code=resp.status_code, media_type="application/json")
    for item in body if isinstance(body, list) else [body]:
        _explain_rpc_error(item)
    return Response(json.dumps(body), status_code=resp.status_code, media_type="application/json")


def _explain_rpc_error(item: object) -> None:
    # web3.js only surfaces `error.message`; the reason (e.g. BlockhashNotFound) is in `error.data.err`.
    err = item.get("error") if isinstance(item, dict) else None
    data = err.get("data") if isinstance(err, dict) else None
    reason = data.get("err") if isinstance(data, dict) else None
    if reason:
        reason = reason if isinstance(reason, str) else json.dumps(reason)
        err["message"] = f"{err.get('message', 'RPC error')}: {reason}"


if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
