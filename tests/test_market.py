from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from quantdesk.cache import DiskCache
from quantdesk.market import (
    CBOE_VXN_CSV,
    EASTERN,
    INDICATORS,
    MarketService,
    _equity,
    _read_csv,
    _sector,
    _yahoo_closes,
)


def test_official_sources_supply_precise_daily_closes_and_share_treasury_request(tmp_path):
    now = datetime(2026, 12, 10, 7, tzinfo=UTC)
    requests = []

    def response(request):
        requests.append(request.url)
        if str(request.url) == CBOE_VXN_CSV:
            body = ("DATE,OPEN,HIGH,LOW,CLOSE\n12/08/2026,31,32,30,30.50\n"
                    "12/09/2026,30.74,32.11,28.56,28.87\n12/10/2026,1,2,3,NaN\n"
                    "12/11/2026,1,2,3,22\n12/01/2020,1,2,3,20\n")
        else:
            assert request.url.host == "home.treasury.gov" and request.url.params["type"] == "daily_treasury_yield_curve"
            body = ('Date,"2 Yr","10 Yr"\n12/09/2026,4.78,4.92\n12/08/2026,5.19,5.01\n'
                    '12/07/2026,N/A,4.89\n12/10/2026,3,NaN\n12/11/2026,3,4.44\n12/01/2020,2,3\n')
        return httpx.Response(200, text=body)

    service = MarketService(DiskCache(tmp_path))
    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        vxn, ten, spread = [service._published_series(info, client, now) for info in INDICATORS if info.provider == "fred"]
        assert vxn[0].source_url.endswith("/dashboard/VXN/") and vxn[2] is None
        assert vxn[1] == [(date(2026, 12, 8), 30.50), (date(2026, 12, 9), 28.87)]
        assert ten[0].source == spread[0].source == "U.S. Treasury"
        assert ten[1] == [(date(2026, 12, 7), 4.89), (date(2026, 12, 8), 5.01), (date(2026, 12, 9), 4.92)]
        assert spread[1] == [(date(2026, 12, 8), -0.18), (date(2026, 12, 9), 0.14)]
        assert spread[2] is None and ten[2] is None and len(requests) == 2
        # A restarted process preserves both data and provenance without upstream requests.
        another = MarketService(DiskCache(tmp_path))
        assert [another._published_series(info, client, now) for info in INDICATORS if info.provider == "fred"] == [vxn, ten, spread]
        assert len(requests) == 2


@pytest.mark.parametrize("symbol,value", [("VXNCLS", 30.50), ("DGS10", 5.01), ("T10Y2Y", 0.18)])
def test_failed_original_publisher_uses_and_labels_fred(tmp_path, symbol, value):
    now = datetime(2026, 12, 10, 7, tzinfo=UTC)
    service = MarketService(DiskCache(tmp_path))
    info = next(item for item in INDICATORS if item.symbol == symbol)

    def response(request):
        if request.url.host == "fred.stlouisfed.org":
            assert request.url.params["id"] == symbol
            return httpx.Response(200, text=f"observation_date,{symbol}\n2026-12-08,{value}\n")
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        source, history, warning = service._published_series(info, client, now)
    assert source.source_url == f"https://fred.stlouisfed.org/series/{symbol}"
    assert history == [(date(2026, 12, 8), value)] and warning is None


def test_series_dates_missing_values_and_cape_history():
    csv = (
        "Date,PE10\n1871-01-01,\n2026-10-01,NaN\n2026-11-01,38.37\n"
        "2026-12-01,38.33\n2027-01-01,40\n"
    )
    assert _read_csv(csv, "Date", "PE10", date(2026, 12, 9)) == [
        (date(2026, 11, 1), 38.37),
        (date(2026, 12, 1), 38.33),
    ]
    csv = "observation_date,T10Y2Y\n2026-12-01,-0.4\n2026-12-02,.\n2026-12-03,0\n"
    assert _read_csv(csv, "observation_date", "T10Y2Y", date(2026, 12, 3)) == [
        (date(2026, 12, 1), -0.4),
        (date(2026, 12, 3), 0),
    ]


def test_in_progress_candle_is_excluded_until_exchange_close_on_short_session():
    early_close = datetime(2026, 11, 27, 13, tzinfo=EASTERN)
    timestamps = [
        datetime(2026, 11, day, 9, 30, tzinfo=EASTERN).timestamp() for day in (25, 27)
    ]
    payload = {
        "chart": {
            "result": [
                {
                    "meta": {
                        "currentTradingPeriod": {
                            "regular": {"end": early_close.timestamp()}
                        }
                    },
                    "timestamp": timestamps,
                    "indicators": {"quote": [{"close": [10, 11]}]},
                }
            ]
        }
    }
    prior = [(date(2026, 11, 25), 10.0)]
    assert _yahoo_closes(payload, early_close - timedelta(hours=1)) == prior
    assert _yahoo_closes(payload, early_close + timedelta(minutes=16)) == [
        *prior,
        (date(2026, 11, 27), 11.0),
    ]


def test_sector_uses_trading_close_before_month_and_year_boundaries():
    prices = [
        (date(2025, 12, 31), 80),
        (date(2026, 1, 30), 96),
        (date(2026, 2, 27), 100),
        (date(2026, 3, 30), 104),
        (date(2026, 3, 31), 110),
    ]
    series = _equity("XLE", "Energy")
    sector = _sector(series, prices)
    assert sector.day_pct == 5.76923
    assert sector.month_pct == 10.0
    assert sector.ytd_pct == 37.5
    sparse = _sector(series, [prices[1], prices[-1]])
    assert sparse.day_pct is None
    assert sparse.month_pct is None
    assert sparse.ytd_pct is None


def test_snapshot_isolates_failed_feed_and_uses_one_cached_snapshot(
    tmp_path, monkeypatch
):
    service = MarketService(DiskCache(tmp_path))
    today = datetime.now(EASTERN).date()
    fetched = []

    def download(info, *_):
        fetched.append(info.id)
        if info.id == "cape":
            raise httpx.ConnectError("unavailable")
        return [(today - timedelta(days=1), 10), (today, 12)]

    monkeypatch.setattr(service, "_download", download)
    result = service.snapshot()
    assert len(result.indicators) == len(INDICATORS)
    readings = {indicator.id: indicator for indicator in result.indicators}
    assert readings["cape"].value is None
    assert readings["vxn"].change == 2
    assert result.sectors[0].day_pct == 20.0
    assert len(result.warnings) == 1
    assert "Shiller" in result.warnings[0]
    assert service.snapshot() is result
    assert len(fetched) == 17


def test_bounded_stale_fallback_after_source_error(tmp_path, monkeypatch):
    import os
    from time import time

    store = DiskCache(tmp_path)
    service = MarketService(store)
    now = datetime.now(UTC)
    day = now.astimezone(EASTERN).date() - timedelta(days=1)
    store.put_json("market", "v1:fred:VXNCLS", [(day.isoformat(), 24.3)])
    saved = next((tmp_path / "market").iterdir())
    old = time() - 86400
    os.utime(saved, (old, old))

    def offline(*_):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(service, "_download", offline)
    source = next(info for info in INDICATORS if info.id == "vxn")
    with httpx.Client() as client:
        history, warning = service._series(source, client, now)
        assert history == [(day, 24.3)]
        assert "saved" in warning
        expired = time() - 8 * 86400
        os.utime(saved, (expired, expired))
        history, warning = service._series(source, client, now)
        assert history == []
        assert "unavailable" in warning


@pytest.mark.parametrize(
    "close",
    [
        datetime(2026, 12, 10, 16, tzinfo=EASTERN),
        datetime(2026, 11, 27, 13, tzinfo=EASTERN),
    ],
)
def test_daily_sector_refresh_crosses_regular_and_early_closes(
    tmp_path, monkeypatch, close
):
    clock = close + timedelta(minutes=14, seconds=59)
    store = DiskCache(tmp_path)
    service = MarketService(store)
    upstream = []
    prior = close.date() - timedelta(days=2)
    marks = [
        datetime.combine(day, close.time(), tzinfo=EASTERN).timestamp()
        for day in (prior, close.date())
    ]

    # Give the real file cache the same time source as the simulated feed.
    import os

    monkeypatch.setattr("quantdesk.cache.time.time", lambda: clock.timestamp())
    put = store.put_json

    def save(namespace, key, value):
        put(namespace, key, value)
        # A pre-cutoff fetch can write its file after the cutoff.
        write_time = (
            clock + timedelta(seconds=2)
            if clock < close + timedelta(minutes=15)
            else clock
        )
        os.utime(
            store._path(namespace, key),
            (write_time.timestamp(), write_time.timestamp()),
        )

    monkeypatch.setattr(store, "put_json", save)

    def download(info, _client, now):
        if info.provider != "yahoo":
            return [(prior, 100.0)]
        if info.symbol == "XLE":
            upstream.append(now)
        quote_time = (
            close
            if now >= close + timedelta(minutes=20)
            else close - timedelta(hours=1)
        )
        payload = {
            "chart": {
                "result": [
                    {
                        "meta": {
                            "regularMarketTime": quote_time.timestamp(),
                            "currentTradingPeriod": {
                                "regular": {"end": close.timestamp()}
                            },
                        },
                        "timestamp": marks,
                        "indicators": {"quote": [{"close": [100.0, 103.0]}]},
                    }
                ]
            }
        }
        return _yahoo_closes(payload, now)

    monkeypatch.setattr(MarketService, "_download", staticmethod(download))

    def energy(service):
        return next(
            row for row in service.snapshot(now=clock).sectors if row.ticker == "XLE"
        )

    assert energy(service).as_of == prior
    clock = close + timedelta(minutes=15, seconds=1)
    assert energy(service).as_of == prior  # Provider still carries an intraday quote.
    assert len(upstream) == 2  # Both pre-close cache layers expired at the boundary.
    clock = close + timedelta(minutes=18)
    assert energy(MarketService(store)).as_of == prior
    assert len(upstream) == 2  # A second process reuses the post-close cache.
    clock = close + timedelta(minutes=20, seconds=2)
    updated = energy(service)
    assert (updated.as_of, updated.day_pct) == (close.date(), 3.0)
    assert len(upstream) == 3
    clock = close + timedelta(days=1, minutes=30)
    assert (
        energy(service).as_of == close.date()
    )  # Never label an old session as a new one.


def test_equity_feed_cannot_replace_newer_verified_close_with_older_day(
    tmp_path, monkeypatch
):
    import os
    from time import time

    now = datetime.now(UTC)
    service = MarketService(DiskCache(tmp_path))
    info = _equity("XLE", "Energy")
    latest = now.astimezone(EASTERN).date() - timedelta(days=1)
    service.cache.put_json("market", "v1:yahoo:XLE", [[latest.isoformat(), 90.0]])
    saved = next((tmp_path / "market").iterdir())
    expired = time() - 7200
    os.utime(saved, (expired, expired))
    monkeypatch.setattr(
        service, "_download", lambda *_: [(latest - timedelta(days=1), 85.0)]
    )
    with httpx.Client() as client:
        rows, warning = service._series(info, client, now)
    assert rows == [(latest, 90.0)]
    assert "older session" in warning
