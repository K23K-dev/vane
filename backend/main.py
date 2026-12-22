from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.responses import Response
from starlette.types import Scope

from backend import __version__
from backend.cache import DiskCache
from backend.calendars.earnings import router as earnings_router
from backend.calendars.economic import router as calendar_router
from backend.errors import SecurityNotFoundError, UpstreamDataError
from backend.feed_http import close_feed_clients
from backend.health import observe, report
from backend.market.api import router as market_router
from backend.options.api import router as options_router
from backend.prices.models import ChartRange, ChartResponse, SearchResponse
from backend.prices.service import ChartService
from backend.prices.yahoo import YahooPriceProvider
from backend.settings import PROJECT_ROOT, Settings, is_hosted, is_serverless


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "vane-api"
    version: str
    time: datetime


class DashboardFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in {200, 304}:
            # Vite includes a content hash in each generated asset filename.
            asset = Path(path).parts[:1] == ("assets",)
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if asset else "no-cache"
        return response


def create_app(
    *,
    service: ChartService | None = None,
    settings: Settings | None = None,
    web_dist: Path | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    cache = DiskCache(settings.cache_dir)
    if service is None:
        service = ChartService(YahooPriceProvider(cache, cache_seconds=settings.price_cache_seconds))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        refresh_task = None
        stop = asyncio.Event()
        if is_hosted() and not is_serverless():
            from backend.daily_refresh import maintain_hosted_cache
            refresh_task = asyncio.create_task(maintain_hosted_cache(settings.cache_dir, stop))
        try:
            yield
        finally:
            try:
                if refresh_task is not None:
                    stop.set()
                    await refresh_task
            finally:
                close_feed_clients()

    application = FastAPI(
        title="Vane API",
        version=__version__,
        description="Market indicators, earnings calendars, cash-secured puts and covered calls.",
        lifespan=lifespan,
    )
    if not is_hosted():
        from backend.market.intraday import TiingoFeed

        application.state.intraday = TiingoFeed()
    application.include_router(calendar_router)
    application.include_router(earnings_router)
    application.include_router(market_router)
    application.include_router(options_router)
    if not is_serverless():
        from backend.backtest.api import backtest_router

        application.include_router(backtest_router(cache))
    application.add_middleware(GZipMiddleware, minimum_size=32 * 1024, compresslevel=4)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:8765",
            "http://localhost:8765",
        ],
        allow_methods=["GET"],
        allow_headers=["Accept", "Content-Type"],
        expose_headers=["X-Market-Snapshot"],
    )

    @application.exception_handler(SecurityNotFoundError)
    async def security_not_found(_, exc: SecurityNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @application.exception_handler(UpstreamDataError)
    async def upstream_failure(_, exc: UpstreamDataError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @application.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(version=__version__, time=datetime.now(UTC))

    @application.get("/api/health/data")
    def data_health() -> dict:
        return report(datetime.now(UTC))

    @application.get("/api/search", response_model=SearchResponse)
    def search(q: Annotated[str, Query(min_length=1, max_length=100)]) -> SearchResponse:
        return service.search(q)

    @application.get("/api/chart/{ticker}", response_model=ChartResponse)
    def chart(ticker: str, range: ChartRange = "5y") -> ChartResponse:
        result = service.chart(ticker, range)
        observe("technicals", result.as_of)
        return result

    distribution = web_dist or PROJECT_ROOT / "web" / "dist"
    if distribution.is_dir() and (distribution / "index.html").is_file():
        application.mount(
            "/", DashboardFiles(directory=distribution, html=True), name="web"
        )
    else:

        @application.get("/", include_in_schema=False)
        def backend_only() -> dict[str, str]:
            return {
                "service": application.title,
                "status": "ok",
                "ui": "Build web/dist to serve the chart interface.",
            }

    return application


def _entrypoint() -> FastAPI:
    if not is_serverless():
        return create_app()
    from backend.hosted.api import create_hosted_app

    return create_hosted_app(create_app())


app = _entrypoint()
