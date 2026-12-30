"""Public dashboard API with a separately authenticated scheduled refresh."""

from __future__ import annotations

import hmac
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from backend.backtest.public import public_backtest_router
from backend.cache import DiskCache
from backend.calendars.backup import supplement_bls
from backend.calendars.earnings import EarningsCalendar, earnings_calendar
from backend.calendars.economic import EconomicCalendar, economic_calendar
from backend.hosted import crypto, snapshots
from backend.hosted.quotes import QuoteCache
from backend.hosted.screener import router as screener_router
from backend.market.api import MarketSummary, market_service, market_snapshot, market_summary
from backend.market.api import router as market_router
from backend.market.indicators import PUT_CALL, MarketSnapshot, _indicator
from backend.market.intraday import YahooFeed
from backend.market.put_call import archived_ratios, with_archive
from backend.settings import Settings


def _with_put_call(saved: MarketSnapshot) -> MarketSnapshot:
    """Older immutable publications can have a short ratio series or no row at all."""
    ratio = next((s for s in saved.indicators if s.id == PUT_CALL.id), None)
    if ratio is None:
        try:
            extra = market_service().snapshot(only={PUT_CALL.id})
        except OSError:
            # A failed local cache write must not take the saved dashboard offline.
            return saved
    else:
        if not ratio.as_of or not ratio.history_matches_latest:
            return saved
        archive = archived_ratios()
        start = ratio.history[0].date
        if isinstance(saved, MarketSummary):
            start = saved.history_start.get(PUT_CALL.id, start)
        if not archive or start <= archive[0][0]:
            return saved
        rows = with_archive(ratio.as_of, {p.date: p.value for p in ratio.history})
        extra = MarketSnapshot(as_of=saved.as_of, indicators=[_indicator(PUT_CALL, rows)], sectors=[], warnings=[])
    if not extra.indicators or extra.indicators[0].value is None:
        return saved
    updates = {"warnings": saved.warnings + extra.warnings}
    if isinstance(saved, MarketSummary):
        extra = market_summary(extra)
        updates["partial_history"] = list(dict.fromkeys(saved.partial_history + extra.partial_history))
        updates["history_start"] = saved.history_start | extra.history_start
    # Preserve the publication timestamp used by every other cached chart.
    updates["indicators"] = (saved.indicators + extra.indicators if ratio is None else
                             [extra.indicators[0] if s is ratio else s for s in saved.indicators])
    return saved.model_copy(update=updates)


def create_hosted_app(dashboard: FastAPI) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async with dashboard.router.lifespan_context(dashboard):
            yield

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None,
                  exception_handlers=dashboard.exception_handlers)
    # Compress the overview as well as the much larger daily histories.
    app.add_middleware(GZipMiddleware, minimum_size=8 * 1024, compresslevel=4)

    @app.middleware("http")
    async def response_policy(request: Request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("sec-fetch-site") == "cross-site":
            response = JSONResponse({"detail": "Cross-site changes are unavailable."}, status_code=403)
        else:
            response = await call_next(request)
        cacheable = request.method == "GET" and not request.url.query and response.status_code == 200
        if cacheable and request.url.path == "/api/market/history/vxo":
            # Only this 1986–89 archive is fixed. Other charts must match the
            # current summary, especially across a daily publication.
            response.headers["Cache-Control"] = "public, max-age=86400"
            response.headers["Vercel-CDN-Cache-Control"] = "public, s-maxage=604800"
        elif cacheable and (request.url.path == "/api/market/history/fedfunds" or request.url.path.startswith("/api/backtest/")):
            # Public monthly Fed funds rates, fixed-list fund histories and Treasury rates.
            response.headers["Cache-Control"] = "public, max-age=300"
            response.headers["Vercel-CDN-Cache-Control"] = "public, s-maxage=900, stale-while-revalidate=60"
        else:
            response.headers["Cache-Control"] = "private, no-store"
            response.headers["Vercel-CDN-Cache-Control"] = "no-store"
        return response

    @app.get("/api/sign-in", include_in_schema=False)
    def sign_in(view: str = "market") -> RedirectResponse:
        target = {
            "puts": "/?view=puts",
            "earnings": "/?view=calendar",
            "calendar": "/?view=calendar",
            "crypto": "/?asset=btc",
        }.get(view, "/")
        return RedirectResponse(target, status_code=303)

    def require_bearer(request: Request, *, health: bool = False) -> JSONResponse | None:
        secrets = [os.environ.get("CRON_SECRET")]
        if health:
            secrets.append(os.environ.get("VANE_HEALTH_TOKEN"))
        if not any(secrets):
            return JSONResponse({"detail": "Authorization is not configured."}, status_code=503)
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not any(
            hmac.compare_digest(value.encode(), secret.encode()) for secret in secrets if secret
        ):
            return JSONResponse({"detail": "Authorization required."}, status_code=401)
        return None

    @app.get("/api/health/data", include_in_schema=False)
    def data_health(request: Request):
        # Detailed checks read private storage. Keep ordinary liveness probes free.
        if denied := require_bearer(request, health=True):
            return denied
        from backend.hosted.health import data_health as inspect_data
        return inspect_data()

    @app.get("/api/cron/bonds", include_in_schema=False)
    def bond_refresh(request: Request) -> JSONResponse:
        if denied := require_bearer(request):
            return denied
        from backend.hosted.bonds import refresh_bonds
        result = refresh_bonds()
        return JSONResponse(result, status_code=200 if result["status"] == "complete" else 503)

    @app.get("/api/cron/settle", include_in_schema=False)
    @app.get("/api/cron/refresh", include_in_schema=False)
    def cron_refresh(request: Request) -> JSONResponse:
        if denied := require_bearer(request):
            return denied
        if request.url.path.endswith("/settle"):
            result = snapshots.refresh_snapshots(settle=True)
        else:
            result = snapshots.refresh_snapshots()
        code = {"complete": 200, "busy": 409}.get(result.get("status"), 503)
        return JSONResponse(jsonable_encoder(result), status_code=code)

    def hosted_market(request: Request, background: BackgroundTasks) -> MarketSnapshot:
        summary = request.url.path.endswith("/api/market/summary")
        if summary:
            brief = snapshots.read_snapshot("summary")
            if isinstance(brief, MarketSummary):
                return _with_put_call(snapshots.current_market(brief, background))
        ticker = request.path_params.get("indicator_id")
        saved = snapshots.read_snapshot(ticker) if ticker in snapshots.CHARTS else None
        if saved is None:
            saved = snapshots.read_snapshot("market")
        if not isinstance(saved, MarketSnapshot):
            return market_service().snapshot()
        saved = snapshots.current_market(saved, background if summary else None)
        if ticker is None or ticker == PUT_CALL.id:
            saved = _with_put_call(saved)
        # Keep the summary and unrelated charts independent of Yahoo.
        if ticker == "spx" or request.url.path.endswith("/api/market"):
            indicators = [market_service().restore_spx(s) if s.id == "spx" else s for s in saved.indicators]
            return saved.model_copy(update={"indicators": indicators})
        return saved

    app.state.intraday = YahooFeed(QuoteCache() if os.getenv("VERCEL") == "1" else None)
    app.state.crypto_fallback = crypto.fallback
    app.dependency_overrides[market_snapshot] = hosted_market
    app.include_router(market_router)
    app.include_router(screener_router)
    app.include_router(public_backtest_router(DiskCache(Settings.from_env().cache_dir)))

    @app.get("/api/calendar", response_model=EconomicCalendar)
    def calendar():
        saved = snapshots.read_snapshot("calendar")
        schedule = saved if isinstance(saved, EconomicCalendar) else economic_calendar()
        return supplement_bls(schedule, datetime.now(UTC))

    @app.get("/api/earnings", response_model=EarningsCalendar)
    def earnings(wait: bool = False):
        saved = snapshots.read_snapshot("earnings")
        return saved if isinstance(saved, EarningsCalendar) else earnings_calendar(wait=wait)

    app.mount("/", dashboard)
    return app
