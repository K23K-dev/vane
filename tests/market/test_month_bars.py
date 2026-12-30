from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.hosted.api import create_hosted_app
from backend.market import month_bars
from backend.market.api import router
from backend.market.sessions import EASTERN

URL = "/api/market/month-bars/"


@pytest.fixture
def upstream(monkeypatch):
    class Clock(datetime):
        instant = datetime(2026, 12, 29, 10, 10, tzinfo=EASTERN)

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz)

    requests = []
    payload = {}

    def handle(request):
        requests.append(request)
        assert "authorization" not in request.headers
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(month_bars, "datetime", Clock)
    monkeypatch.setattr(month_bars, "_cache", {})
    with httpx.Client(transport=httpx.MockTransport(handle)) as mock:
        monkeypatch.setattr(month_bars.market_client, "get", lambda: mock)
        yield payload, requests, Clock


def etf_day(day, count):
    opening = datetime(2026, 12, day, 9, 30, tzinfo=EASTERN)
    return [(int((opening + timedelta(minutes=15 * i)).timestamp()), 100 + i, 102 + i, 99 + i, 101 + i)
            for i in range(count)]


def chart(symbol, rows):
    columns = dict(zip(("timestamp", "open", "high", "low", "close"), zip(*rows, strict=True), strict=True))
    return {"chart": {"result": [{
        "meta": {"symbol": symbol, "currency": "USD", "dataGranularity": "15m"},
        "timestamp": columns.pop("timestamp"), "indicators": {"quote": [columns]},
    }]}}


@pytest.mark.parametrize("hosted,symbol", [(False, "spy"), (True, "qqq")])
def test_month_etf_regular_hours_include_short_sessions_and_current_bar(upstream, hosted, symbol):
    payload, requests, _ = upstream
    # Includes short and regular closing prints, a holiday, and a future quote.
    rows = etf_day(24, 15) + etf_day(25, 26) + etf_day(28, 27) + etf_day(29, 4)
    payload.update(chart(symbol.upper(), reversed(rows)))
    app = FastAPI()
    app.include_router(router)
    with TestClient(create_hosted_app(app) if hosted else app) as client:
        for unknown in ("SPY", "eth", "vxn"):
            assert client.get(URL + unknown).status_code == 404
        response = client.get(URL + symbol)
        assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
        bars = response.json()["bars"]
        assert client.get(URL + symbol).json()["bars"] == bars
    assert len(requests) == 1
    assert requests[0].url.path.endswith("/" + symbol.upper())
    assert requests[0].url.params["interval"] == "15m"
    assert requests[0].url.params["includePrePost"] == "false"
    assert len(bars) == 4 + 7 + 1
    assert bars[0] == dict(date="2026-12-24", start="09:30", open=100, high=105, low=99, value=104)
    assert bars[3] == dict(date="2026-12-24", start="12:30", open=112, high=115, low=111, value=114)
    assert bars[10] == dict(date="2026-12-28", start="15:30", open=124, high=127, low=123, value=126)
    assert bars[-1] == dict(date="2026-12-29", start="09:30", open=100, high=104, low=99, value=103)


def test_bad_session_omitted_and_unavailable_response_only_cached_one_minute(upstream):
    payload, requests, clock = upstream
    payload.update(chart("QQQ", etf_day(24, 14)))
    assert month_bars.month_bars("spy") == []
    incomplete = etf_day(28, 26)
    incomplete[4] = (incomplete[4][0], 100, 120, 90, 130)
    payload.update(chart("SPY", etf_day(24, 14) + incomplete + etf_day(29, 2)))
    assert month_bars.month_bars("spy") == []
    assert len(requests) == 1
    clock.instant += timedelta(minutes=1)
    bars = month_bars.month_bars("spy")
    assert len(requests) == 2 and len(bars) == 4
    assert all(bar.date == date(2026, 12, 24) for bar in bars)


def test_kraken_keeps_complete_weekend_and_current_utc_candle(upstream):
    payload, requests, clock = upstream
    clock.instant = datetime(2026, 12, 28, 1, 15, tzinfo=UTC)
    midnight = datetime(2026, 12, 26, tzinfo=UTC)
    rows = [[int((midnight + timedelta(hours=4 * i)).timestamp()), "100", "120", "99", "110"]
            for i in range(14) if i != 1]
    payload.update(error=[], result={"XXBTZUSD": rows})
    bars = month_bars.month_bars("btc")
    assert requests[0].url.params["pair"] == "XBTUSD" and requests[0].url.params["interval"] == "240"
    assert len(bars) == 7 and bars[0].date == date(2026, 12, 27)
    assert bars[5].start == "20:00"
    assert bars[-1].model_dump(mode="json") == dict(date="2026-12-28", start="00:00", open=100, high=120,
                                                    low=99, value=110)
