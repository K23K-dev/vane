import os
from datetime import UTC, date, datetime, timedelta
from time import time

import httpx
import pytest

from backend.cache import DiskCache
from backend.health import market_feeds
from backend.market.indicators import (
    CAPE,
    CBOE_VIX_CSV,
    CBOE_VXN_CSV,
    FEAR_GREED,
    FEAR_GREED_CSV,
    INDICATORS,
    MARGIN_DEBT,
    NYFED_EFFR_CSV,
    PUT_CALL,
    SECTORS,
    SPX,
    Candle,
    MarketIndicator,
    MarketService,
    _equity,
    _fear_greed,
    _indicator,
    _sector,
    _sector_breadth,
    _volatility_closes,
    yahoo_closes,
)
from backend.market.put_call import with_archive
from backend.market.sessions import EASTERN, latest_close_check, previous_trading_day, trading_day


def test_cnn_history_keeps_exact_scores_and_source_ratings_and_omits_non_cnn_rating():
    payload = (
        "\ufeffDate,Fear Greed,Rating\n"
        "2021-01-29,21,extreme fear\n2021-02-01,0,extreme fear\n"
        "2026-12-11,80,extreme greed\n2026-12-04,24.9999,extreme fear\n"
        "2026-12-07,25,Fear\n2026-12-08,45,neutral\n2026-12-09,55,greed\n"
        "2026-12-10,75,extreme greed\n2026-12-11,100,extreme greed\n"
        "2026-12-11,NaN,neutral\n2026-12-11,101,extreme greed\n2026-12-11,-1,extreme fear\n"
        "2026-12-11,Infinity,greed\n2026-12-11,50,bad rating\n2026-12-11,50\n"
        "2026-12-06,50,neutral\n2026-12-14,55,greed\n2026-11-31,32,fear\n"
    )
    rows = _fear_greed(payload, date(2026, 12, 11))
    assert rows == [
        (date(2021, 2, 1), 0, "extreme fear"),
        (date(2026, 12, 4), 24.9999, "extreme fear"),
        (date(2026, 12, 7), 25, "fear"),
        (date(2026, 12, 8), 45, "neutral"),
        (date(2026, 12, 9), 55, "greed"),
        (date(2026, 12, 10), 75, "extreme greed"),
        (date(2026, 12, 11), 100, "extreme greed"),
    ]
    result = _indicator(FEAR_GREED, rows).model_dump(mode="json")
    assert result["rating"] == "extreme greed" and result["change"] == 25
    assert result["history"][1] == {"date": "2026-12-04", "value": 24.9999, "rating": "extreme fear"}
    ordinary = _indicator(_equity("QQQ", "QQQ"), [(date(2026, 12, 11), 500)]).model_dump(mode="json")
    assert "rating" not in ordinary and "rating" not in ordinary["history"][0]


def test_cnn_cache_keeps_latest_score_and_history_through_bad_or_partial_downloads(tmp_path):
    now = datetime(2026, 12, 11, 19, tzinfo=EASTERN)
    cache = DiskCache(tmp_path)
    header = "Date,Fear Greed,Rating\n"
    payload = header + "2026-12-09,54,neutral\n2026-12-10,26.85,fear\n"
    requests = []

    def response(request):
        assert str(request.url) == FEAR_GREED_CSV
        requests.append(request.url)
        return httpx.Response(200, text=payload)

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        def fetch():
            return MarketService(cache)._series(FEAR_GREED, client, now)

        initial, warning = fetch()
        assert warning is None and initial[-1] == (date(2026, 12, 10), 26.85, "fear")
        assert fetch() == (initial, None) and len(requests) == 1
        saved = next((tmp_path / "market").glob("*.cache"))
        aged = time() - 3600
        os.utime(saved, (aged, aged))
        original = saved.read_bytes()
        for invalid in ("<html>", header + "2026-12-11,nan,fear\n", header + "2026-12-09,54,neutral\n"):
            payload = invalid
            history, warning = fetch()
            assert history == initial and warning.startswith("CNN Fear & Greed: ")
            assert saved.read_bytes() == original
        payload = header + "2026-12-11,24.99,extreme fear\n"
        assert fetch() == ([*initial, (now.date(), 24.99, "extreme fear")], None)
        now += timedelta(days=8)
        history, warning = fetch()
        assert history == [] and "unavailable" in warning


@pytest.mark.parametrize("info,limit", [(FEAR_GREED, 7), (SPX, 7), (CAPE, 70), (MARGIN_DEBT, 70)])
def test_optional_backup_age_limits(info, limit):
    today = date(2026, 12, 11)
    assert info.can_fallback(today - timedelta(days=limit), today)
    assert not info.can_fallback(today - timedelta(days=limit + 1), today)
    assert not info.can_fallback(today + timedelta(days=1), today)
    assert not info.can_fallback(None, today)


@pytest.mark.parametrize("info,cutoff,prior,due", [
    (CAPE, date(2027, 1, 8), date(2026, 12, 1), date(2027, 1, 1)),
    (MARGIN_DEBT, date(2024, 3, 22), date(2024, 1, 31), date(2024, 2, 29)),
    (MARGIN_DEBT, date(2027, 1, 22), date(2026, 11, 30), date(2026, 12, 31)),
])
def test_monthly_publication_grace_uses_eastern_date(tmp_path, info, cutoff, prior, due):
    midnight = datetime.combine(cutoff, datetime.min.time(), EASTERN).astimezone(UTC)
    before = midnight - timedelta(minutes=1)
    readings = {info.id: prior}
    assert market_feeds(readings, before)[info.id] == {"as_of": prior, "expected": prior, "status": "ok"}
    assert market_feeds(readings, midnight)[info.id] == {"as_of": prior, "expected": due, "status": "stale"}
    assert market_feeds({info.id: due}, midnight)[info.id]["status"] == "ok"
    cache = DiskCache(tmp_path)
    cache.put_json("market", f"v1:{info.provider}:{info.symbol}", [(prior.isoformat(), 100)])
    service = MarketService(cache)
    assert service._series(info, None, before)[1] is None
    assert str(prior) in service._series(info, None, midnight)[1]


@pytest.mark.parametrize("age,visible", [(1, True), (7, True), (8, False)])
def test_lagging_sentiment_is_dated_or_omitted_without_blocking_equities(tmp_path, monkeypatch, age, visible):
    now = datetime(2026, 12, 11, 18, tzinfo=EASTERN)
    day = now.date() - timedelta(days=age)

    def download(info, *_):
        if info == FEAR_GREED:
            return [(day, 32.6, "fear")]
        return [(now.date(), 100.0)]

    service = MarketService(DiskCache(tmp_path))
    monkeypatch.setattr(service, "_download", download)
    snapshot = service.snapshot(now=now)
    by_id = {series.id: series for series in snapshot.indicators}
    assert by_id["spy"].as_of == now.date()
    assert any(w.startswith("CNN Fear & Greed: ") for w in snapshot.warnings)
    score = by_id["fear_greed"]
    assert score.source == "CNN via whit3rabbit" and score.unit == "index"
    if visible:
        assert (score.as_of, score.value, score.rating) == (day, 32.6, "fear")
    else:
        assert score.value is score.rating is score.as_of is None and not score.history


def test_official_sources_supply_precise_daily_closes_and_share_treasury_request(tmp_path):
    now = datetime(2026, 12, 10, 7, tzinfo=UTC)
    requests = []

    def response(request):
        requests.append(request.url)
        if str(request.url) == CBOE_VIX_CSV:
            body = ("DATE,OPEN,HIGH,LOW,CLOSE\n12/08/2026,22,23,21,21.83\n"
                    "12/09/2026,22,23,20,20.73\n12/10/2026,22,23,20,0\n")
        elif str(request.url) == CBOE_VXN_CSV:
            body = ("DATE,OPEN,HIGH,LOW,CLOSE\n12/08/2026,31,32,30,30.50\n"
                    "12/09/2026,30.74,32.11,28.56,28.87\n12/10/2026,1,2,3,NaN\n"
                    "12/11/2026,1,2,3,22\n12/01/2020,1,2,3,20\n")
        elif str(request.url).split("?")[0] == NYFED_EFFR_CSV:
            assert request.url.params["startDate"] == "2000-01-01"
            assert request.url.params["endDate"] == "2026-12-10"
            body = ("Effective Date,Rate Type,Rate (%),Target Rate From (%)\n"
                    "12/11/2026,EFFR,4.20,4.00\n12/10/2026,EFFR,4.14,4.00\n"
                    "12/09/2026,EFFR,3.89,3.75\n12/09/2026,OBFR,3.8,3.75\n"
                    "12/08/2026,EFFR,NaN,3.75\n12/07/2026,EFFR,,3.75\n"
                    "07/03/2000,EFFR,6.50,6.50\n")
        else:
            assert request.url.host == "home.treasury.gov" and request.url.params["type"] == "daily_treasury_yield_curve"
            body = ('Date,"2 Yr","10 Yr"\n12/09/2026,4.78,4.92\n12/08/2026,5.19,5.01\n'
                    '12/07/2026,N/A,4.89\n12/10/2026,3,NaN\n12/11/2026,3,4.44\n12/01/2020,2,3\n')
        return httpx.Response(200, text=body)

    service = MarketService(DiskCache(tmp_path))
    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        sources = [info for info in INDICATORS if info.provider == "fred"]
        series = {info.id: service._published_series(info, client, now) for info in sources}
        vxn, ten, spread = series["vxn"], series["treasury10y"], series["yield_curve"]
        vix, effr = series["vix"], series["effr"]
        assert vix[0].source_url.endswith("/dashboard/VIX/") and vix[2] is None
        assert [row[:2] for row in vix[1]] == [(date(2026, 12, 8), 21.83), (date(2026, 12, 9), 20.73)]
        vix_observations = _indicator(vix[0], vix[1]).model_dump(mode="json")["history"]
        assert vix_observations[-1] == {"date": "2026-12-09", "value": 20.73, "open": 22, "high": 23, "low": 20}
        assert effr[0].source == "Federal Reserve Bank of New York" and effr[2] is None
        assert effr[1] == [(date(2000, 7, 3), 6.5), (date(2026, 12, 9), 3.89), (date(2026, 12, 10), 4.14)]
        assert vxn[0].source_url.endswith("/dashboard/VXN/") and vxn[2] is None
        assert [row[:2] for row in vxn[1]] == [
            (date(2020, 12, 1), 20), (date(2026, 12, 8), 30.50), (date(2026, 12, 9), 28.87)
        ]
        vxn_observations = _indicator(vxn[0], vxn[1]).model_dump(mode="json")["history"]
        assert vxn_observations[0] == {"date": "2020-12-01", "value": 20}
        assert vxn_observations[-1] == {"date": "2026-12-09", "value": 28.87, "open": 30.74, "high": 32.11, "low": 28.56}
        assert ten[0].source == spread[0].source == "U.S. Treasury"
        assert ten[1] == [(date(2020, 12, 1), 3), (date(2026, 12, 7), 4.89),
                          (date(2026, 12, 8), 5.01), (date(2026, 12, 9), 4.92)]
        assert spread[1] == [(date(2020, 12, 1), 1), (date(2026, 12, 8), -0.18), (date(2026, 12, 9), 0.14)]
        assert spread[2] is None and ten[2] is None and len(requests) == 4
        # A restarted process preserves both data and provenance without upstream requests.
        another = MarketService(DiskCache(tmp_path))
        assert {info.id: another._published_series(info, client, now) for info in sources} == series
        assert len(requests) == 4


@pytest.mark.parametrize("symbol,value", [
    ("VIXCLS", 21.83), ("VXNCLS", 30.50), ("EFFR", 3.89), ("DGS10", 5.01), ("T10Y2Y", 0.18),
])
def test_failed_original_publisher_uses_and_labels_fred(tmp_path, symbol, value):
    now = datetime(2026, 12, 10, 7, tzinfo=UTC)
    service = MarketService(DiskCache(tmp_path))
    info = next(item for item in INDICATORS if item.symbol == symbol)

    def response(request):
        if request.url.host == "fred.stlouisfed.org":
            assert request.url.params["id"] == symbol
            assert "cosd" not in request.url.params
            return httpx.Response(200, text=f"observation_date,{symbol}\n2026-12-08,{value}\n")
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        source, history, warning = service._published_series(info, client, now)
    assert source.source_url == f"https://fred.stlouisfed.org/series/{symbol}"
    assert history == [(date(2026, 12, 8), value)] and warning is None
    assert _indicator(source, history).history[0].model_dump(mode="json") == {"date": "2026-12-08", "value": value}


def test_volatility_preserves_close_if_no_real_range_is_available():
    today = date(2026, 12, 10)
    payload = (
        "DATE,OPEN,HIGH,LOW,CLOSE\n"
        "12/01/2026,23,23,23,23\n12/02/2026,NaN,23,21,22\n12/03/2026,22,23,24,22\n"
        "12/04/2026,21,22,20,23\n12/07/2026,23,22,20,21\n12/08/2026,19,23,20,21\n"
        "12/09/2026,20,23,0,20\n12/10/2026,19,Inf,12,21\n12/11/2026,19,21,18,20\n"
    )
    rows = _volatility_closes(payload, today)
    assert rows == [(date(2026, 12, day), price) for day, price in zip(
        [1, 2, 3, 4, 7, 8, 9, 10], [23, 22, 22, 23, 21, 21, 20, 21], strict=True
    )]
    assert _volatility_closes("DATE,CLOSE\n12/10/2026,21\n", today) == [(today, 21)]


@pytest.mark.parametrize("symbol", ["vix", "vxn"])
def test_volatility_keeps_holiday_rows_but_compares_to_the_previous_session(symbol):
    info = next(item for item in INDICATORS if item.id == symbol)
    rows = [(date(2026, 11, 25), 20), (date(2026, 11, 26), 24), (date(2026, 11, 27), 25)]
    series = _indicator(info, rows)
    assert [(p.date, p.value) for p in series.history] == rows
    assert not series.has_prior_gap
    assert (series.change, series.change_pct) == (5, 25)
    # Correct an older snapshot's holiday baseline and suppress it if the real close is absent.
    legacy = series.model_dump()
    legacy.update(change=1, change_pct=4.16667)
    assert MarketIndicator.model_validate(legacy) == series
    legacy["history"].pop(0)
    missing = MarketIndicator.model_validate(legacy)
    assert missing.has_prior_gap and missing.change is missing.change_pct is None


def test_cboe_refreshes_candles_at_close_without_a_second_feed(tmp_path):
    info = next(item for item in INDICATORS if item.id == "vix")
    service = MarketService(DiskCache(tmp_path))
    now = datetime(2026, 12, 10, 16, 14, tzinfo=EASTERN)
    requests = []

    def response(request):
        assert str(request.url) == CBOE_VIX_CSV
        requests.append(request.url)
        return httpx.Response(200, text="DATE,OPEN,HIGH,LOW,CLOSE\n12/09/2026,19,20,18,19\n12/10/2026,20,22,18,21\n")

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        _, before, _ = service._published_series(info, client, now)
        assert [row[0] for row in before] == [date(2026, 12, 9)]
        _, after, _ = service._published_series(info, client, now + timedelta(minutes=1))
        assert after[-1] == (now.date(), 21, 20, 22, 18)
        assert len(requests) == 2


@pytest.mark.parametrize("info", [_equity("SPY", "SPY"), _equity("QQQ", "QQQ"), SPX], ids=lambda info: info.id)
def test_equity_change_requires_the_previous_session_even_in_saved_snapshots(info):
    rows = [(date(2026, 12, 21), 731.48), (date(2026, 12, 23), 734.44)]
    current = _indicator(info, rows)
    assert current.value == 734.44 and current.change is current.change_pct is None
    old = current.model_dump()
    old.update(change=2.96, change_pct=0.40466)
    restored = MarketIndicator.model_validate(old)
    assert restored.history == current.history and restored.change is restored.change_pct is None

    # Thursday was Thanksgiving, so Wednesday was the previous session.
    holiday = _indicator(info, [(date(2026, 11, 25), 100), (date(2026, 11, 27), 101)])
    assert holiday.change == holiday.change_pct == 1


@pytest.mark.parametrize("symbol,repair", [
    ("SPY", "match"), ("^GSPC", "match"), ("XLK", "match"),
    ("QQQ", "different_close"), ("SPY", "wrong_day"), ("SPY", "offline"),
    ("SPY", "malformed"), ("SPY", "holiday"), ("SPY", "stale"),
])
def test_yahoo_only_inserts_a_verified_missing_previous_session(tmp_path, symbol, repair):
    now = datetime(2026, 12, 23, 18, tzinfo=EASTERN)
    if repair == "holiday":
        now = datetime(2026, 11, 27, 18, tzinfo=EASTERN)
    last = now if repair != "stale" else now - timedelta(days=7)
    first, prior = last - timedelta(days=2), last - timedelta(days=1)
    requests = []

    def response(request):
        requests.append(request.url)
        start = int(request.url.params["period1"])
        assert request.url.params["interval"] == "1d"
        dates, closes = [first, last], [731.48, 734.44]
        if len(requests) == 2:
            assert first.timestamp() < start < prior.timestamp()
            if repair == "offline":
                raise httpx.ConnectError("offline")
            if repair == "malformed":
                return httpx.Response(200, json={"chart": {"result": [{"meta": None}]}})
            dates = [prior, last] if repair != "wrong_day" else [first, prior]
            closes = [728.68, 734.44 if repair != "different_close" else 735]
        quote = {"close": closes, "open": [730, 734], "high": [732, 736], "low": [727, 733]}
        return httpx.Response(200, json={"chart": {"result": [{
            "meta": {"symbol": symbol, "currency": "USD", "dataGranularity": "1d"},
            "timestamp": [day.replace(hour=9, minute=30).timestamp() for day in dates],
            "indicators": {"quote": [quote]},
        }]}})

    info = SPX if symbol == "^GSPC" else _equity(symbol, symbol)
    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        rows = MarketService(DiskCache(tmp_path))._download(info, client, now)
    assert len(requests) == (1 if repair in {"holiday", "stale"} else 2)
    assert rows[0][:2] == (first.date(), 731.48) and rows[-1][:2] == (last.date(), 734.44)
    if repair == "match":
        assert len(rows) == 3 and rows[1][:2] == (prior.date(), 728.68)
        if symbol == "XLK":
            assert _sector(info, rows).day_pct == 0.79047
        else:
            assert rows[1] == Candle(prior.date(), 728.68, 730, 732, 727)
            assert _indicator(info, rows).change_pct == 0.79047
    else:
        assert len(rows) == 2


@pytest.mark.parametrize("period", [None, {"regular": None}, {"regular": []}, "missing"])
def test_daily_quote_uses_exchange_calendar_with_incomplete_trading_period(tmp_path, period):
    service = MarketService(DiskCache(tmp_path))
    info = _equity("SPY", "SPY")
    now = datetime(2026, 11, 27, 13, 20, tzinfo=EASTERN)
    result = {
        "meta": {"currency": "USD", "symbol": "SPY", "currentTradingPeriod": period},
        "timestamp": [now.replace(hour=9, minute=30).timestamp()],
        "indicators": {"quote": [{"close": [501]}]},
    }
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"chart": {"result": [result]}}))
    with httpx.Client(transport=transport) as client:
        rows, warning = service._series(info, client, now)
        assert rows == [(now.date(), 501)] and warning is None
        result["meta"] = None
        cached, warning = service._series(info, client, now, recheck=True)
        assert cached == rows and "saved" in warning


@pytest.mark.parametrize("symbol", ["SPY", "QQQ"])
def test_equity_cache_keeps_prior_peaks_and_gaps_only_on_consistent_prices(tmp_path, monkeypatch, symbol):
    service = MarketService(DiskCache(tmp_path))
    now = datetime(2026, 12, 23, 18, tzinfo=EASTERN)
    info = _equity(symbol, symbol)
    first, peak, prior, latest = [date(2026, 12, d) for d in (18, 21, 22, 23)]
    saved = [(first, 700), Candle(peak, 800, 780, 801, 770), (prior, 730)]
    entries = iter([saved, [(prior, 730), (latest, 740)],
                    [(first, 700), (peak, 800), (latest, 740)], [(prior, 365), (latest, 370)],
                    [(latest + timedelta(days=1), 745)]])
    monkeypatch.setattr(service, "_download", lambda *_: next(entries))
    assert service._series(info, None, now, recheck=True) == (saved, None)
    expected = [*saved, (latest, 740)]
    for _ in range(2):
        assert service._series(info, None, now, recheck=True) == (expected, None)
    for _ in range(2):
        kept, warning = service._series(info, None, now, recheck=True)
        assert kept == expected and "unverified" in warning
    assert MarketService(service.cache)._series(info, None, now) == (expected, None)


def test_spx_keeps_pre_epoch_closes_and_real_daily_candles(tmp_path):
    now = datetime(2026, 12, 11, 18, tzinfo=EASTERN)
    first = datetime(1928, 1, 3, 9, 30, tzinfo=EASTERN)
    service = MarketService(DiskCache(tmp_path))

    def response(request):
        assert request.url.path.endswith("/^GSPC")
        assert int(request.url.params["period1"]) <= first.timestamp() < 0
        assert request.url.params["interval"] == "1d"
        return httpx.Response(200, json={"chart": {"result": [{
            "meta": {"symbol": "^GSPC", "currency": "USD", "dataGranularity": "1d"},
            "timestamp": [first.timestamp(), now.timestamp()],
            # Earlier sessions repeat the close when the true intraday range is unknown.
            "indicators": {"quote": [{
                "close": [17.76, 7066.17], "open": [17.76, 7040], "high": [17.76, 7100], "low": [17.76, 7020],
            }]},
        }]}})

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        series, warning = service._series(SPX, client, now)
        assert warning is None and series == [(first.date(), 17.76), (now.date(), 7066.17, 7040, 7100, 7020)]
        assert service._series(SPX, None, now) == (series, None)
        assert _indicator(SPX, series).unit == "index"


@pytest.mark.parametrize("symbol", ["SPY", "QQQ", "XLC"])
def test_daily_equity_history_uses_explicit_dates_and_rejects_monthly_bars(tmp_path, symbol):
    now = datetime(2026, 12, 11, 18, tzinfo=EASTERN)
    first = datetime(2018, 6, 19, 9, 30, tzinfo=EASTERN)
    info = _equity(symbol, symbol)
    service = MarketService(DiskCache(tmp_path))
    interval = "1d"

    def response(request):
        params = request.url.params
        assert params["interval"] == "1d" and "range" not in params
        assert int(params["period1"]) <= first.timestamp()
        if symbol in ("SPY", "QQQ"):
            assert params["period1"] == "0"
        assert int(params["period2"]) == int(now.timestamp())
        return httpx.Response(200, json={"chart": {"result": [{
            "meta": {"symbol": symbol, "currency": "USD", "dataGranularity": interval},
            "timestamp": [first.timestamp(), now.timestamp()],
            "indicators": {"quote": [{"close": [50, 100]}]},
        }]}})

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        assert service._download(info, client, now) == [(first.date(), 50), (now.date(), 100)]
        interval = "1mo"
        with pytest.raises(ValueError, match="interval"):
            service._download(info, client, now)


@pytest.mark.parametrize("symbol", ["SPY", "QQQ", "XLK"])
def test_yahoo_keeps_valid_ohlc_on_chart_etfs_only_and_reuses_warm_cache(tmp_path, symbol):
    now = datetime(2026, 12, 11, 18, tzinfo=EASTERN)
    info = _equity(symbol, symbol)
    cache = DiskCache(tmp_path)
    requests = []
    quote = {"close": [100.0, 122.0, 123.0], "open": [99.75, None, 124.5],
             "high": [102.0, 123.0, 124.0], "low": [95.5, 121.0, 122.0]}
    timestamps = [datetime(2026, 12, day, 9, 30, tzinfo=EASTERN).timestamp() for day in (9, 10, 11)]

    def response(request):
        requests.append(request.url)
        return httpx.Response(200, json={"chart": {"result": [{
            "meta": {"symbol": symbol, "currency": "USD", "dataGranularity": "1d"},
            "timestamp": timestamps, "indicators": {"quote": [quote]},
        }]}})

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        rows, warning = MarketService(cache)._series(info, client, now)
        assert warning is None
        assert MarketService(cache)._series(info, client, now) == (rows, None)
        assert len(requests) == 1
        indicator = _indicator(info, rows)
        assert indicator.change_pct == pytest.approx(0.81967)
        observations = indicator.model_dump(mode="json")["history"]
        first = {"date": "2026-12-09", "value": 100.0}
        if symbol in ("SPY", "QQQ"):
            first.update(open=99.75, high=102, low=95.5)
        assert observations == [first, {"date": "2026-12-10", "value": 122}, {"date": "2026-12-11", "value": 123}]
        # Unequal column lengths cannot safely be aligned by date.
        quote["high"].pop()
        assert all(len(row) == 2 for row in MarketService(cache)._download(info, client, now))


@pytest.mark.parametrize("info", [_equity("SPY", "SPY"), SPX], ids=lambda info: info.id)
def test_candle_upgrade_bypasses_close_only_cache_but_keeps_offline_fallback(tmp_path, monkeypatch, info):
    now = datetime(2026, 12, 11, 18, tzinfo=EASTERN)
    cache = DiskCache(tmp_path)
    cache.put_json("market", f"v2:yahoo:{info.symbol}", {
        "close_check": latest_close_check(now).isoformat(), "rows": [[now.date().isoformat(), 100.0]]
    })
    service = MarketService(cache)

    def offline(*_):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(service, "_download", offline)
    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        rows, warning = service._series(info, client, now)
        assert rows == [(now.date(), 100)] and "saved" in warning
        history = yahoo_closes({
            "meta": {"symbol": info.symbol}, "timestamp": [now.timestamp()],
            "indicators": {"quote": [{"close": [100], "open": [98], "high": [101], "low": [97]}]},
        }, now)
        monkeypatch.setattr(service, "_download", lambda *_: history)
        assert service._series(info, client, now) == ([(now.date(), 100, 98, 101, 97)], None)
        assert MarketService(cache)._series(info, client, now) == (history, None)


def test_spx_cache_keeps_matching_candles_on_a_close_only_refresh(tmp_path, monkeypatch):
    service = MarketService(DiskCache(tmp_path))
    now = datetime(2026, 12, 11, 18, tzinfo=EASTERN)
    first = Candle(date(2026, 12, 9), 103, 102, 104, 100)
    second = Candle(date(2026, 12, 10), 103, 102, 104, 100)
    monkeypatch.setattr(service, "_download", lambda *_: [first, second])
    assert service._series(SPX, None, now - timedelta(days=1))[0] == [first, second]
    monkeypatch.setattr(service, "_download", lambda *_: [first[:2], (second.day, 104), (now.date(), 105)])
    assert service._series(SPX, None, now)[0] == [first, (second.day, 104), (now.date(), 105)]


@pytest.mark.parametrize("overlap", [100, 50])
def test_backfill_preserves_newer_saved_close_and_requires_matching_price(tmp_path, monkeypatch, overlap):
    now = datetime(2026, 12, 11, 18, tzinfo=EASTERN)
    service = MarketService(DiskCache(tmp_path))
    info = _equity("SPY", "S&P 500")
    saved = [(date(2024, 12, 12), 100), (now.date(), 105)]
    service.cache.put_json("market", "v1:yahoo:SPY", {
        "close_check": latest_close_check(now).isoformat(),
        "rows": [(day.isoformat(), value) for day, value in saved],
    })
    earlier = (date(1993, 1, 29), 44)
    monkeypatch.setattr(service, "_download", lambda *_: [
        earlier, (saved[0][0], overlap), (date(2026, 12, 10), 103),
    ])
    rows, warning = service._series(info, None, now)
    assert rows == ([earlier] + saved if overlap == 100 else saved)
    assert "older session" in warning


def test_in_progress_candle_is_excluded_until_exchange_close_on_short_session():
    early_close = datetime(2026, 11, 27, 13, tzinfo=EASTERN)
    timestamps = [
        datetime(2026, 11, day, 9, 30, tzinfo=EASTERN).timestamp() for day in (25, 27)
    ]
    result = {
        "meta": {"symbol": "QQQ", "currentTradingPeriod": {"regular": {"end": early_close.timestamp()}}},
        "timestamp": timestamps,
        "indicators": {
            "quote": [{"close": [10, 11], "open": [None, 10], "high": [11, 12], "low": [9, 9]}],
            "adjclose": [{"adjclose": [9.8, 10.8]}],
        },
    }
    prior = [(date(2026, 11, 25), 10.0)]
    assert yahoo_closes(result, early_close - timedelta(hours=1)) == prior
    assert yahoo_closes(result, early_close + timedelta(minutes=16)) == [
        *prior,
        (date(2026, 11, 27), 11.0, 10, 12, 9),
    ]
    # Backtests share the cutoff, but adjusted prices must never inherit raw candles.
    assert yahoo_closes(result, early_close, adjusted=True) == [(date(2026, 11, 25), 9.8)]
    assert yahoo_closes(result, early_close + timedelta(minutes=16), adjusted=True) == [
        (date(2026, 11, 25), 9.8), (date(2026, 11, 27), 10.8),
    ]


def test_sector_does_not_label_a_multisession_move_as_one_day():
    info = _equity("XLK", "Technology")
    rows = [(date(2026, 12, 21), 168.59), (date(2026, 12, 23), 166.81)]
    gap = _sector(info, rows)
    assert gap.day_pct is gap.previous_session is None
    legacy = gap.model_dump(exclude={"previous_session"})
    legacy.update(day_pct=-1.05582, month_pct=2.4)
    restored = type(gap).model_validate(legacy)
    assert restored.day_pct is None and restored.month_pct == 2.4
    rows.insert(1, (date(2026, 12, 22), 164.74))
    verified = _sector(info, rows)
    assert verified.previous_session == rows[1][0] and round(verified.day_pct, 2) == 1.26
    assert type(verified).model_validate_json(verified.model_dump_json()) == verified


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


def test_breadth_counts_only_complete_50_session_windows_and_excludes_ties():
    days = [date(2026, 8, 1) + timedelta(days=i) for i in range(130)]
    days = [day for day in days if trading_day(day)]
    flat = [(day, 100.0) for day in days[:49]]
    histories = [
        flat + [(days[49], 101 if index < 5 else 100), (days[50], 102 if index < 7 else 99)]
        for index in range(len(SECTORS))
    ]
    assert _sector_breadth(histories) == [(days[49], 5), (days[50], 7)]
    assert _sector_breadth(histories[:-1]) == []
    histories[0].pop()
    assert _sector_breadth(histories) == [(days[49], 5)]
    # A skipped close in one ETF cannot silently shift its baseline back a day.
    histories[1].pop(30)
    assert _sector_breadth(histories) == []


def test_breadth_restarts_after_a_shared_gap_and_skips_holiday_prices():
    start = date(2026, 9, 28)
    days = [start + timedelta(days=i) for i in range(95)]
    sessions = [day for day in days if trading_day(day)]
    rows = [(day, 101 if day == sessions[53] else 100) for day in sessions[:54] if day != sessions[3]]
    rows.append((date(2026, 11, 26), 500))  # Thanksgiving falls inside the rebuilt window.
    assert _sector_breadth([sorted(rows) for _ in SECTORS]) == [(sessions[53], len(SECTORS))]


def test_first_snapshot_from_disk_needs_no_http_client(tmp_path, monkeypatch):
    now = datetime(2026, 12, 11, 18, tzinfo=EASTERN)
    cache = DiskCache(tmp_path)
    source = MarketService(cache)

    def download(info, *_):
        if info == FEAR_GREED:
            return [(now.date(), 40.0, "fear")]
        if info == PUT_CALL:
            return with_archive(now.date(), {})
        return [(now.date(), 100.0)]

    monkeypatch.setattr(httpx, "Client", lambda **_: pytest.fail("cache hit initialized HTTPX"))
    monkeypatch.setattr(source, "_download", download)
    expected = source.snapshot(now=now)
    fresh = MarketService(cache)
    assert fresh.snapshot(now=now) == expected
    assert fresh.snapshot(now=now + timedelta(minutes=10)).indicators == expected.indicators


def test_market_cache_supplies_breadth_without_refetching_sector_prices(tmp_path, monkeypatch):
    now = datetime(2026, 12, 11, 18, tzinfo=EASTERN)
    cache = DiskCache(tmp_path)
    days = [now.date() - timedelta(days=i) for i in reversed(range(90))]
    rows = [(day.isoformat(), 100.0) for day in days if day.weekday() < 5]
    for symbol in SECTORS:
        cache.put_json("market", f"v2:yahoo:{symbol}", {
            "close_check": latest_close_check(now).isoformat(),
            "rows": rows[:-1] if symbol == "XLK" else rows,
        })

    def download(info, *_):
        assert info.symbol not in SECTORS
        return [(now.date(), 1.0)]

    service = MarketService(cache)
    monkeypatch.setattr(service, "_download", download)
    result = service.snapshot(now=now)
    breadth = next(item for item in result.indicators if item.id == "sector_breadth")
    assert breadth.value == 0 and breadth.as_of == date(2026, 12, 10)
    assert any("Sector breadth" in w and "2026-12-10" in w for w in result.warnings)


def test_snapshot_isolates_failed_feed_and_uses_one_cached_snapshot(
    tmp_path, monkeypatch
):
    service = MarketService(DiskCache(tmp_path))
    now = datetime(2026, 12, 10, 18, tzinfo=EASTERN)
    today = now.date()
    days = [today]
    for _ in range(50):
        days.append(previous_trading_day(days[-1]))
    fetched = []

    def download(info, *_):
        fetched.append(info.id)
        if info.id == "cape":
            raise httpx.ConnectError("unavailable")
        return [(day, 10) for day in reversed(days[1:])] + [(today, 12)]

    monkeypatch.setattr(service, "_download", download)
    result = service.snapshot(now=now)
    assert len(result.indicators) == len(INDICATORS)
    readings = {indicator.id: indicator for indicator in result.indicators}
    assert readings["cape"].value is None
    assert readings["vxn"].change == 2
    assert readings["effr"].unit == "percent" and readings["vix"].unit == "index"
    breadth = readings["sector_breadth"]
    assert breadth.unit == "count" and breadth.value == len(SECTORS)
    assert breadth.change == 11 and breadth.change_pct is None
    assert [(p.date, p.value) for p in breadth.history] == [(today - timedelta(days=1), 0), (today, 11)]
    assert result.sectors[0].day_pct == 20.0
    assert len(result.warnings) == 1
    assert "Shiller" in result.warnings[0]
    assert service.snapshot(now=now) is result
    assert len(fetched) == len(INDICATORS) - 1 + len(SECTORS) and "sector_breadth" not in fetched


def test_bounded_stale_fallback_after_source_error(tmp_path, monkeypatch):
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
    history, warning = service._series(source, None, now)
    assert history == [(day, 24.3)]
    assert "saved" in warning
    expired = time() - 8 * 86400
    os.utime(saved, (expired, expired))
    history, warning = service._series(source, None, now)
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
    prior = previous_trading_day(close.date())
    marks = [
        datetime.combine(day, close.time(), tzinfo=EASTERN).timestamp()
        for day in (prior, close.date())
    ]

    # Give the real file cache the same time source as the simulated feed.
    monkeypatch.setattr("backend.cache.time.time", lambda: clock.timestamp())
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

    def download(info, _client, now, _known):
        if info.provider != "yahoo":
            return [(prior, 100.0)]
        if info.symbol == "XLE":
            upstream.append(now)
        quote_time = (
            close
            if now >= close + timedelta(minutes=20)
            else close - timedelta(hours=1)
        )
        return yahoo_closes({
            "meta": {
                "regularMarketTime": quote_time.timestamp(),
                "currentTradingPeriod": {"regular": {"end": close.timestamp()}},
            },
            "timestamp": marks,
            "indicators": {"quote": [{"close": [100.0, 103.0]}]},
        }, now)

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
    rows, warning = service._series(info, None, now)
    assert rows == [(latest, 90.0)]
    assert "older session" in warning
