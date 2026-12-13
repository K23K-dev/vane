from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

from quantdesk import __version__
from quantdesk.cache import DiskCache
from quantdesk.calendar_api import router as calendar_router
from quantdesk.earnings_api import router as earnings_router
from quantdesk.errors import SecurityNotFoundError, UpstreamDataError
from quantdesk.feed_http import close_feed_clients
from quantdesk.market_api import router as market_router
from quantdesk.put_api import router as put_router
from quantdesk.models import (
    ChartResponse,
    HealthResponse,
    SearchResponse,
)
from quantdesk.prices.yahoo import YahooPriceProvider
from quantdesk.service import ChartService
from quantdesk.settings import Settings, is_hosted, is_serverless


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
    resolved_settings = settings or Settings.from_env()
    if service is None:
        prices = YahooPriceProvider(DiskCache(resolved_settings.cache_dir), cache_seconds=resolved_settings.price_cache_seconds)
        service = ChartService(prices)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        refresh_task = None
        stop = asyncio.Event()
        if is_hosted() and not is_serverless():
            from quantdesk.daily_refresh import maintain_hosted_cache
            refresh_task = asyncio.create_task(maintain_hosted_cache(resolved_settings.cache_dir, stop))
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
    application.state.service = service
    application.include_router(calendar_router)
    application.include_router(earnings_router)
    application.include_router(market_router)
    application.include_router(put_router)
    if not is_serverless():
        from quantdesk.backtest_api import backtest_router
        from quantdesk.screener.api import screener_router
        cache = DiskCache(resolved_settings.cache_dir)
        application.include_router(backtest_router(cache))
        application.include_router(screener_router(cache))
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
    )

    @application.exception_handler(SecurityNotFoundError)
    async def security_not_found(_, exc: SecurityNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @application.exception_handler(UpstreamDataError)
    async def upstream_failure(_, exc: UpstreamDataError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @application.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(version=__version__, time=datetime.now(timezone.utc))

    @application.get("/api/search", response_model=SearchResponse)
    def search(
        q: str = Query(min_length=1, max_length=100),
    ) -> SearchResponse:
        return application.state.service.search(q)

    @application.get("/api/chart/{ticker}", response_model=ChartResponse)
    def chart(
        ticker: str,
        range: Literal["1y", "3y", "5y", "max"] = Query(default="5y"),
    ) -> ChartResponse:
        return application.state.service.chart(ticker, range)

    distribution = web_dist or Path(__file__).resolve().parents[1] / "web" / "dist"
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


app = create_app()
