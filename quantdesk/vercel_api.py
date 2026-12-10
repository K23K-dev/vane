"""Private serverless API wrapping the normal on-demand dashboard handlers."""

from __future__ import annotations

import base64
import binascii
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


def _authorize(request: Request) -> JSONResponse | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if request.url.path == "/api/cron/refresh":
        secret = os.environ.get("CRON_SECRET")
        if not secret:
            return JSONResponse({"detail": "Scheduled refresh is not configured."}, status_code=503)
        if scheme.lower() != "bearer" or not hmac.compare_digest(value.encode(), secret.encode()):
            return JSONResponse({"detail": "Cron authorization required."}, status_code=401)
        return None

    username, password = os.environ.get("DISCLOSED_USERNAME"), os.environ.get("DISCLOSED_PASSWORD")
    if not username or not password or ":" in username:
        return JSONResponse({"detail": "Hosted sign-in is not configured."}, status_code=503)
    if scheme.lower() == "basic":
        try:
            supplied = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error):
            supplied = b""
        if hmac.compare_digest(supplied, f"{username}:{password}".encode()):
            return None
    if request.url.path == "/api/sign-in":
        headers = {"WWW-Authenticate": 'Basic realm="Disclosed", charset="UTF-8"'}
    else:
        headers = {"X-Disclosed-Login": "required"}
    return JSONResponse({"detail": "Sign in to Disclosed."}, status_code=401, headers=headers)


def create_hosted_app(dashboard: FastAPI) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async with dashboard.router.lifespan_context(dashboard):
            yield

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None,
                  exception_handlers=dashboard.exception_handlers)

    @app.middleware("http")
    async def private_api(request: Request, call_next):
        response = _authorize(request)
        if response is None and request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("sec-fetch-site") == "cross-site":
            response = JSONResponse({"detail": "Cross-site changes are unavailable."}, status_code=403)
        if response is None:
            response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vercel-CDN-Cache-Control"] = "no-store"
        return response

    @app.get("/api/sign-in", include_in_schema=False)
    def sign_in(view: str = "market") -> RedirectResponse:
        target = f"/?view={view}" if view in {"puts", "earnings", "discover"} else "/"
        return RedirectResponse(target, status_code=303)

    @app.get("/api/cron/refresh", include_in_schema=False)
    def cron_refresh() -> JSONResponse:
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
