"""Public dashboard API with a separately authenticated scheduled refresh."""

from __future__ import annotations

import hmac
import os
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, RedirectResponse

from quantdesk import cloud_snapshots
from quantdesk.calendar_api import EconomicCalendar, economic_calendar
from quantdesk.earnings_api import EarningsCalendar, earnings_calendar
from quantdesk.market import MarketSnapshot
from quantdesk.market_api import market_service
from quantdesk.models import DiscoverResponse


def create_hosted_app(dashboard: FastAPI) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async with dashboard.router.lifespan_context(dashboard):
            yield

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None,
                  exception_handlers=dashboard.exception_handlers)

    @app.middleware("http")
    async def response_policy(request: Request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("sec-fetch-site") == "cross-site":
            response = JSONResponse({"detail": "Cross-site changes are unavailable."}, status_code=403)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vercel-CDN-Cache-Control"] = "no-store"
        return response

    @app.get("/api/sign-in", include_in_schema=False)
    def sign_in(view: str = "market") -> RedirectResponse:
        target = f"/?view={view}" if view in {"puts", "earnings", "discover"} else "/"
        return RedirectResponse(target, status_code=303)

    @app.get("/api/cron/refresh", include_in_schema=False)
    def cron_refresh(request: Request) -> JSONResponse:
        secret = os.environ.get("CRON_SECRET")
        if not secret:
            return JSONResponse({"detail": "Scheduled refresh is not configured."}, status_code=503)
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(value.encode(), secret.encode()):
            return JSONResponse({"detail": "Cron authorization required."}, status_code=401)
        result = cloud_snapshots.refresh_snapshots(dashboard.state.service)
        code = {"complete": 200, "busy": 409}.get(result.get("status"), 503)
        return JSONResponse(jsonable_encoder(result), status_code=code)

    @app.get("/api/market", response_model=MarketSnapshot)
    def market():
        saved = cloud_snapshots.read_snapshot("market")
        return saved if saved is not None else market_service().snapshot()

    @app.get("/api/calendar", response_model=EconomicCalendar)
    def calendar():
        saved = cloud_snapshots.read_snapshot("calendar")
        return saved if saved is not None else economic_calendar()

    @app.get("/api/earnings", response_model=EarningsCalendar)
    def earnings(wait: bool = False):
        saved = cloud_snapshots.read_snapshot("earnings")
        return saved if saved is not None else earnings_calendar(wait=wait)

    @app.get("/api/discover", response_model=DiscoverResponse)
    def discover(side: Literal["both", "purchase", "sale"] = "both", sort: Literal["latest"] = "latest",
                 limit: int = Query(default=20, ge=1, le=50)):
        saved = cloud_snapshots.read_snapshot("discover", side=side, limit=limit)
        return saved if saved is not None else dashboard.state.service.discover(side=side, limit=limit)

    app.mount("/", dashboard)
    return app
