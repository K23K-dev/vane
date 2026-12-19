from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.cache import DiskCache
from backend.hosted.api import create_hosted_app
from backend.market import api as market_api
from backend.market import macro
from backend.settings import PAGES_URL
from scripts import build_pages

NOW = datetime(2026, 12, 16, tzinfo=UTC)


def _archive(start=0):
    monthly = ["observation_date,CPIAUCNS,CPILFENS,UNRATE,PAYEMS,FEDFUNDS,GS10,GS2,M2SL,INDPRO,SAHMCURRENT,USREC"]
    quarterly = ["observation_date,GDPC1"]
    for i in range(start, 157):  # Jan 2014 through Jan 2027, including a future row.
        day = date(2014 + i // 12, 1 + i % 12, 1)
        if day == date(2025, 10, 1):
            continue
        two_year = "." if day == date(2026, 11, 1) else "4.1"
        monthly.append(f"{day},{100+i},{200+i},4,{10000+2*i},4,3.5,{two_year},{300+i},{400+i},0.2,0")
        if day.month in (1, 4, 7, 10):
            quarterly.append(f"{day},{500+i}")
    payload = BytesIO()
    with ZipFile(payload, "w") as archive:
        archive.writestr("monthly.csv", "\n".join(monthly))
        archive.writestr("quarterly.csv", "\n".join(quarterly))
    return payload.getvalue()


def test_macro_uses_exact_calendar_periods_even_with_missing_observations():
    series = macro._parse_archive(_archive(), NOW.date())
    for name in ("cpi", "core", "m2_growth", "production", "gdp"):
        assert date(2026, 10, 1) not in dict(series[name])
    assert date(2025, 11, 1) not in dict(series["payrolls"])
    assert date(2026, 11, 1) not in dict(series["spread"])
    assert series["gdp"][-1] == (date(2026, 7, 1), pytest.approx(1200 / 638))
    december = date(2026, 12, 1)
    assert series["cpi"][-1] == (december, pytest.approx(1200 / 243))
    assert series["m2"][-1] == (december, 455)
    assert series["m2_growth"][-1] == (december, pytest.approx(1200 / 443))
    assert series["payrolls"][-1] == (december, 2)
    assert series["spread"][-1] == (december, -0.6)


def test_macro_refresh_preserves_complete_history_only_until_expiry(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    responses = iter([
        httpx.Response(200, content=_archive()),
        httpx.Response(200, content=_archive(start=1)),
        httpx.Response(200, content=b"broken archive"),
        httpx.Response(503), httpx.Response(503),
        httpx.Response(200, content=_archive()),
    ])
    with httpx.Client(transport=httpx.MockTransport(lambda request: next(responses))) as client:
        monkeypatch.setattr(macro.market_client, "get", lambda: client)
        first = macro.macro_snapshot(cache, now=NOW)
        assert first and not first.stale
        assert macro.macro_snapshot(cache, now=NOW + timedelta(hours=5)) == first
        for age in (timedelta(hours=6), timedelta(days=1), timedelta(days=7, seconds=-1)):
            stale = macro.macro_snapshot(cache, now=NOW + age)
            assert stale == first.model_copy(update={"stale": True})
        expiry = NOW + timedelta(days=7)
        assert macro.macro_snapshot(cache, now=expiry) is None
        restored = macro.macro_snapshot(cache, now=expiry)
        assert restored and restored.as_of == expiry and not restored.stale


def test_actions_keeps_last_complete_macro_readings_and_original_timestamp():
    saved = macro.MacroSnapshot(as_of=NOW, series=macro._parse_archive(_archive(), NOW.date()))
    responses = iter([_archive(start=1), b"broken upstream", _archive()])

    def serve(request):
        if str(request.url) == f"{PAGES_URL}/fred-macro.json":
            return httpx.Response(200, content=saved.model_dump_json())
        assert request.url.host == "fred.stlouisfed.org"
        return httpx.Response(200, content=next(responses))

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        for day in (1, 2):
            result = build_pages.build_macro(client, NOW + timedelta(days=day))
            assert result == saved.model_copy(update={"stale": True})
        refreshed = build_pages.build_macro(client, NOW + timedelta(days=3))
        assert not refreshed.stale and refreshed.as_of == NOW + timedelta(days=3)


def test_actions_fails_before_publish_if_macro_is_unavailable():
    offline = httpx.MockTransport(lambda _: httpx.Response(503))
    with httpx.Client(transport=offline) as client, pytest.raises(RuntimeError, match="No validated macro history"):
        build_pages.build_macro(client, NOW)


def test_vercel_reads_only_pages_and_honors_original_macro_expiry(tmp_path, monkeypatch):
    saved = macro.MacroSnapshot(as_of=NOW, series=macro._parse_archive(_archive(), NOW.date()))
    replies = iter([saved, saved, saved.model_copy(update={"as_of": NOW + timedelta(days=10)}), saved])

    def serve(request):
        assert str(request.url) == f"{PAGES_URL}/fred-macro.json"
        return httpx.Response(200, content=next(replies).model_dump_json())

    cache = DiskCache(tmp_path)
    monkeypatch.setenv("VANE_SERVERLESS", "1")
    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        monkeypatch.setattr(macro.market_client, "get", lambda: client)
        assert macro.macro_snapshot(cache, now=NOW) == saved
        for days in (3, 5):
            assert macro.macro_snapshot(cache, now=NOW + timedelta(days=days)) == saved.model_copy(update={"stale": True})
        assert macro.macro_snapshot(cache, now=NOW + timedelta(days=7)) is None


@pytest.mark.parametrize("hosted", [False, True])
def test_macro_endpoint_is_independent_and_only_caches_fixed_successes(monkeypatch, hosted):
    app = FastAPI()
    if hosted:
        app = create_hosted_app(app)
    else:
        app.include_router(market_api.router)
    app.dependency_overrides[market_api.market_snapshot] = lambda: pytest.fail("equity snapshot read")
    snapshot = macro.MacroSnapshot(as_of=NOW, series=macro._parse_archive(_archive(), NOW.date()))
    monkeypatch.setattr(market_api, "macro_snapshot", lambda cache: snapshot)
    with TestClient(app) as client:
        response = client.get("/api/macro")
        assert response.status_code == 200
        assert response.json() == snapshot.model_dump(mode="json")
        if hosted:
            assert response.headers["Cache-Control"] == "public, max-age=300"
            assert response.headers["Vercel-CDN-Cache-Control"] == "public, s-maxage=900, stale-while-revalidate=60"
            query = client.get("/api/macro?refresh=1")
        monkeypatch.setattr(market_api, "macro_snapshot", lambda cache: None)
        failed = client.get("/api/macro")
        assert failed.status_code == 503 and failed.headers["Retry-After"] == "300"
        if hosted:
            for result in (query, failed):
                assert result.headers["Cache-Control"] == "private, no-store"
                assert result.headers["Vercel-CDN-Cache-Control"] == "no-store"
