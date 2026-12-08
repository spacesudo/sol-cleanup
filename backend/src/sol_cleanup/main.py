from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .cache import Cache
from .coingecko import CoinGecko
from .config import get_settings
from .jupiter import Jupiter
from .models import BuildRequest, BuildResponse, WalletReport
from .service import CleanupService
from .solana_rpc import SolanaRPC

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


@app.post("/api/cleanup/build")
async def build_cleanup(req: BuildRequest) -> BuildResponse:
    return await _run(_service().build(req.owner, req.accounts))


if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
