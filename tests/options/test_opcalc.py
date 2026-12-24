from contextvars import ContextVar
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from unittest.mock import Mock

import httpx
import pytest

from backend.cache import DiskCache
from backend.options import monitor
from backend.options import opcalc as provider
from backend.options.chain import MAX_ROWS

NOW = datetime(2026, 12, 10, 18, tzinfo=UTC)
EXPIRY = date(2027, 1, 8)
TOKEN = "test-only"
KEY = sha256(TOKEN.encode()).hexdigest()
PARAMS = {"symbol": "QQQ", "expiry": EXPIRY.isoformat()}
LISTING = {"symbol": "QQQ", "expirations": [
    {"expiry": "2026-12-09"}, {"expiry": "2026-12-10"}, {"expiry": "2027-01-08"},
    {"expiry": "2027-01-15"},
]}


def row(strike, **changes):
    # Official /api/data/chain schema: IV is whole percent, last has no trade time.
    return {"strike": strike, "bid": 9.8, "ask": 10, "last": 9.9, "mid": 9.9,
            "volume": 2210, "openInterest": 12930, "iv": 29.9, **changes}


def chain(*puts):
    return {"symbol": "QQQ", "expiry": EXPIRY.isoformat(), "underlyingPrice": 650, "daysToExpiry": 29,
            "interestRate": 4.16, "calls": [row(650)], "puts": list(puts)}


@pytest.fixture(autouse=True)
def reset_rate_limit(monkeypatch):
    provider._recent_requests.clear()
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setattr(provider.time, "sleep", lambda _: None)
    yield
    provider._recent_requests.clear()


@pytest.fixture
def shared(monkeypatch):
    entries = {}
    runtime = Mock()
    runtime.get.side_effect = entries.get
    runtime.set.side_effect = lambda key, data, options: entries.update({key: data})
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("VERCEL_ENV", "production")
    monkeypatch.setattr("backend.hosted.quotes._runtime", lambda *_: runtime)
    return runtime


def test_hosted_workers_share_both_sides_without_extending_freshness(shared, tmp_path, monkeypatch):
    seen = []
    request = ContextVar("request", default=None)

    def runtime(feed, environment):
        seen.append((feed, environment, request.get()))
        return shared

    monkeypatch.setattr("backend.hosted.quotes._runtime", runtime)
    monkeypatch.setattr(monitor, "option_quote_token", lambda: TOKEN)
    clock = Mock()
    clock.now.return_value = NOW
    monkeypatch.setattr(monitor, "datetime", clock)
    monkeypatch.setattr(monitor, "load_yahoo_puts", lambda *_: pytest.fail("unexpected fallback"))
    monkeypatch.setattr(monitor, "load_yahoo_calls", lambda *_: pytest.fail("unexpected fallback"))
    get = Mock(side_effect=[httpx.Response(200, json={"success": True, "data": data})
                            for data in (LISTING, chain(row(645)), chain(row(640)))])
    monkeypatch.setattr(provider.httpx, "get", get)
    request.set("first")
    puts = monitor.PutMonitor(DiskCache(tmp_path / "a")).snapshot()
    other = DiskCache(tmp_path / "b")
    request.set("second")
    clock.now.return_value = NOW + timedelta(minutes=29)
    call_monitor = monitor.CallMonitor(other)
    calls = call_monitor.snapshot(EXPIRY)
    assert puts.fetched_at == calls.fetched_at == NOW and puts.puts and calls.calls
    assert get.call_count == 2 and TOKEN not in str(shared.mock_calls)
    assert seen == [("opcalc", "production", "first")] * 4 + [("opcalc", "production", "second")] * 2
    assert [call.args[-1]["ttl"] for call in shared.set.call_args_list] == [86400, 1800]
    day = datetime.now(provider.EASTERN).date()
    assert other.get_json(provider.NAMESPACE, f"{KEY}:usage:{day:%Y-%m}", max_age_seconds=None) is None
    # A warm worker serves both sides locally and rejects stale shared data at the original cutoff.
    assert provider.load_opcalc_puts(None, clock.now(), TOKEN, other).puts == puts.puts
    assert shared.get.call_count == 4
    clock.now.return_value = NOW + timedelta(minutes=30)
    latest = call_monitor.snapshot(EXPIRY)
    assert latest.fetched_at == clock.now() and get.call_count == 3


def test_shared_cache_is_opt_in_and_separates_credentials(shared, tmp_path, monkeypatch):
    get = Mock(side_effect=[httpx.Response(200, json={"success": True, "data": data})
                            for data in (LISTING, chain(row(645))) * 3])
    monkeypatch.setattr(provider.httpx, "get", get)
    for token in (TOKEN, "other"):
        assert provider.load_opcalc_puts(None, NOW, token, DiskCache(tmp_path / token)).puts
    assert shared.get.call_count == shared.set.call_count == get.call_count == 4
    monkeypatch.delenv("VERCEL")
    assert provider.load_opcalc_puts(None, NOW, TOKEN, DiskCache(tmp_path / "local")).puts
    assert get.call_count == 6 and shared.get.call_count == shared.set.call_count == 4


@pytest.mark.parametrize("cached", [
    ConnectionError(), {"data": chain(row(645)), "fetched_at": (NOW + timedelta(seconds=1)).isoformat()},
    {"data": {**chain(row(645)), "symbol": "SPY"}, "fetched_at": NOW.isoformat()},
    {"data": {**chain(row(645)), "expiry": "2027-01-15"}, "fetched_at": NOW.isoformat()},
    {"data": chain(row(645, bid=11)), "fetched_at": NOW.isoformat()},
])
def test_unusable_shared_chain_falls_back_to_budgeted_requests(shared, tmp_path, monkeypatch, cached):
    shared.get.side_effect = [LISTING, cached]
    shared.set.side_effect = ConnectionError()
    get = Mock(return_value=httpx.Response(200, json={"success": True, "data": chain(row(640))}))
    monkeypatch.setattr(provider.httpx, "get", get)
    cache = DiskCache(tmp_path)
    assert provider.load_opcalc_puts(None, NOW, TOKEN, cache).puts[0].strike == 640
    assert get.call_count == 1
    day = datetime.now(provider.EASTERN).date()
    assert cache.get_json(provider.NAMESPACE, f"{KEY}:usage:{day:%Y-%m}", max_age_seconds=None)["daily"] == 1


def test_oversize_chains_stay_local(shared, tmp_path, monkeypatch):
    data = {**chain(row(645)), "extra": "x" * (512 * 1024)}
    get = Mock(side_effect=[httpx.Response(200, json={"success": True, "data": d}) for d in (LISTING, data)])
    monkeypatch.setattr(provider.httpx, "get", get)
    cache = DiskCache(tmp_path)
    assert provider.load_opcalc_puts(None, NOW, TOKEN, cache).puts
    assert provider.load_opcalc_calls(None, NOW, TOKEN, cache).calls
    assert get.call_count == 2 and shared.set.call_count == 1
    assert shared.set.call_args.args[1] == LISTING


def test_delayed_refresh_covers_final_print_then_waits_for_open():
    assert provider._refresh_after(NOW, EXPIRY, "QQQ") == NOW + timedelta(minutes=30)
    friday = datetime(2026, 12, 11, 21, 20, tzinfo=UTC)
    final = provider._refresh_after(friday, EXPIRY, "QQQ")
    assert final == friday + timedelta(minutes=30)
    monday_open = datetime(2026, 12, 14, 14, 30, tzinfo=UTC)
    assert provider._refresh_after(final, EXPIRY, "QQQ") == monday_open
    assert provider._refresh_after(monday_open - timedelta(minutes=5), EXPIRY, "QQQ") == monday_open
    # Do not hold an expiring chain past its own cutoff, even on a short day.
    short_day = datetime(2026, 12, 24, 17, 50, tzinfo=UTC)
    assert provider._refresh_after(short_day, short_day.date(), "AAPL") == short_day + timedelta(minutes=10)


def test_requests_only_one_expiry_and_preserves_bid_offer_and_market_iv(tmp_path, monkeypatch):
    requests = []
    def get(url, *, params, headers, timeout, follow_redirects):
        assert headers["Authorization"] == "Bearer " + TOKEN
        assert TOKEN not in url and timeout <= 5 and not follow_redirects
        requests.append((url.rsplit("/", 1)[1], params.copy()))
        data = LISTING if url.endswith("/expirations") else chain(row(645), row(650))
        return httpx.Response(200, json={"success": True, "data": data})
    monkeypatch.setattr(provider.httpx, "get", get)
    cache = DiskCache(tmp_path)
    result = provider.load_opcalc_puts(None, NOW, TOKEN, cache)
    assert result.ticker == "QQQ"
    assert result.source == "Options Profit Calculator" and result.quote_kind == "delayed"
    assert result.expiry == EXPIRY and result.spot == 650 and result.dte == 29
    assert result.quote_as_of is result.quote_date is result.spot_as_of is None
    assert result.puts[0].symbol == "QQQ270108P00645000"
    assert result.puts[0].bid == 9.8 and result.puts[0].ask == 10
    assert result.puts[0].iv == pytest.approx(0.299) and result.puts[0].last_trade_at is None
    assert result.puts[0].volume == 2210 and result.puts[0].open_interest == 12930
    again = provider.load_opcalc_puts(EXPIRY, NOW + timedelta(minutes=5), TOKEN, cache)
    assert again.fetched_at == NOW
    assert requests == [("expirations", {"symbol": "QQQ"}), ("chain", PARAMS)]
    later = provider.load_opcalc_puts(EXPIRY, NOW + timedelta(minutes=31), TOKEN, cache)
    assert later.fetched_at > NOW and requests[-1] == ("chain", PARAMS) and len(requests) == 3


def test_symbols_have_separate_quote_caches_and_share_one_budget(tmp_path, monkeypatch):
    requests = []

    def get(url, *, params, **kwargs):
        ticker = params["symbol"]
        requests.append((url.rsplit("/", 1)[1], ticker))
        data = LISTING if url.endswith("/expirations") else chain(row(645))
        return httpx.Response(200, json={"success": True, "data": {**data, "symbol": ticker}})

    monkeypatch.setattr(provider.httpx, "get", get)
    cache = DiskCache(tmp_path)
    for ticker, root in [("QQQ", "QQQ"), ("AAPL", "AAPL"), ("BRK-B", "BRKB")] * 2:
        result = provider.load_opcalc_puts(EXPIRY, NOW, TOKEN, cache, ticker)
        assert result.ticker == ticker
        assert result.puts[0].symbol == f"{root}270108P00645000"
    unavailable = provider.load_opcalc_puts(date(2027, 1, 9), NOW, TOKEN, cache, ticker="AAPL")
    assert unavailable.ticker == "AAPL" and "AAPL" in unavailable.warnings[0]
    assert requests == [(endpoint, ticker) for ticker in ("QQQ", "AAPL", "BRK-B")
                        for endpoint in ("expirations", "chain")]
    day = datetime.now(provider.EASTERN).date()
    usage = cache.get_json(provider.NAMESPACE, f"{KEY}:usage:{day:%Y-%m}", max_age_seconds=None)
    assert usage["daily"] == usage["monthly"] == 6


@pytest.mark.parametrize("call_first", [True, False])
def test_calls_and_puts_use_one_expiry_request_and_quota(tmp_path, monkeypatch, call_first):
    requests = []

    def get(url, *, params, **kwargs):
        requests.append((url.rsplit("/", 1)[1], params))
        data = LISTING if url.endswith("/expirations") else {
            **chain(row(645)), "calls": [row(700, bid=1.23, ask=1.27, iv=19.5)],
        }
        return httpx.Response(200, json={"success": True, "data": {**data, "symbol": "BRK-B"}})

    monkeypatch.setattr(provider.httpx, "get", get)
    cache = DiskCache(tmp_path)
    loaders = [provider.load_opcalc_calls, provider.load_opcalc_puts]
    if not call_first:
        loaders.reverse()
    first = loaders[0](None, NOW, TOKEN, cache, "BRK-B")
    second = loaders[1](EXPIRY, NOW + timedelta(minutes=5), TOKEN, cache, "BRK-B")
    calls, puts = (first, second) if call_first else (second, first)
    assert first.fetched_at == second.fetched_at == NOW
    assert calls.has_quotes() and calls.expiry == puts.expiry == EXPIRY
    assert calls.quote_kind == "delayed" and calls.spot == puts.spot == 650
    assert calls.analytics == puts.analytics and calls.analytics.move is None
    put, call = calls.analytics.strikes
    assert put.strike == 645 and put.call_iv is put.call_oi is put.call_volume is None
    assert call.strike == 700 and call.put_iv is call.put_oi is call.put_volume is None
    assert "puts" not in calls.model_dump() and "calls" not in puts.model_dump()
    assert puts.puts[0].symbol == "BRKB270108P00645000"
    call, = calls.calls
    assert call.symbol == "BRKB270108C00700000"
    assert (call.bid, call.ask, call.iv) == pytest.approx((1.23, 1.27, .195))
    assert requests == [("expirations", {"symbol": "BRK-B"}), ("chain", {**PARAMS, "symbol": "BRK-B"})]
    day = datetime.now(provider.EASTERN).date()
    usage = cache.get_json(provider.NAMESPACE, f"{KEY}:usage:{day:%Y-%m}", max_age_seconds=None)
    assert usage["daily"] == usage["monthly"] == 2


def test_analytics_use_same_strike_mids_and_preserve_zero_and_missing_counts():
    data = chain(row(650, bid=7, ask=7.5, iv=25, volume=0, openInterest=None))
    data["underlyingPrice"] = 651
    data["calls"] = [row(650, bid=8, ask=8.2, iv=23, volume=24, openInterest=0)]
    snapshot = provider._parse_chain(data, EXPIRY, NOW, [EXPIRY])
    assert snapshot.model_dump(mode="json")["analytics"] == {
        "move": {"strike": 650, "premium": 15.35, "lower": 634.65, "upper": 665.35},
        "strikes": [{"strike": 650, "call_iv": 0.23, "put_iv": 0.25, "call_volume": 24,
                     "put_volume": 0, "call_oi": 0, "put_oi": None}],
    }
    data["underlyingPrice"] = None
    assert "analytics" not in provider._parse_chain(data, EXPIRY, NOW, [EXPIRY]).model_dump()


def test_sampling_keeps_the_only_two_sided_quote():
    # Even sampling would omit exactly the middle strike of these 121 rows.
    records = [row(i, bid=1 if i == 610 else 0, ask=2) for i in range(550, 671)]
    result = provider._parse_chain(chain(*records), EXPIRY, NOW, [EXPIRY])
    strikes = [quote.strike for quote in result.puts]
    assert len(strikes) == MAX_ROWS and strikes == sorted(set(strikes))
    assert (strikes[0], strikes[-1]) == (550, 670)
    assert result.has_quotes() and 610 in strikes


def test_analytics_cover_both_ranges_without_table_sampling():
    records = [row(i) for i in range(790, 500, -1)]
    data = {**chain(*records), "calls": records}
    puts = provider._parse_chain(data, EXPIRY, NOW, [EXPIRY])
    calls = provider._parse_chain(data, EXPIRY, NOW, [EXPIRY], snapshot_type=provider.CallSnapshot)
    assert len(puts.puts) == len(calls.calls) == MAX_ROWS
    assert puts.analytics == calls.analytics
    assert [point.strike for point in puts.analytics.strikes] == list(range(520, 781))
    assert all(point.call_oi == point.put_oi == 12930 for point in puts.analytics.strikes)
    assert puts.analytics.move.strike == 650


@pytest.mark.parametrize("bad_calls", [
    [], [row(650, bid=0)], [row(650, ask=None)], [row(650, bid=11)], [row(650), row(650)],
    [row(650, expiry="2027-01-15")], [row(650, underlyingSymbol="SPY")], [row(650, type="P")],
])
def test_invalid_atm_leg_does_not_shift_the_move_to_another_strike(bad_calls):
    data = {**chain(row(650), row(655)), "calls": [*bad_calls, row(655)]}
    analytics = provider._parse_chain(data, EXPIRY, NOW, [EXPIRY]).analytics
    assert analytics.move is None
    assert analytics.strikes[0].call_iv is None


def test_far_strike_and_invalid_metrics_do_not_produce_estimates():
    data = {**chain(row(600, bid=0, ask=None, openInterest=0), row(610, iv="nan", volume=-1, openInterest=1.5)),
            "calls": [row(610, volume=False, openInterest="inf", iv=True)]}
    analytics = provider._parse_chain(data, EXPIRY, NOW, [EXPIRY]).analytics
    assert analytics.move is None
    first, second = analytics.strikes
    assert first.put_iv is None and first.put_oi == 0
    assert second.call_iv is second.put_iv is second.call_volume is second.put_volume is None
    assert second.call_oi is second.put_oi is None


def test_old_session_is_rebuilt_from_raw_cached_chain_without_a_request(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    puts = monitor.PutMonitor(cache)
    feed = monitor._feed_key(TOKEN)
    old_key = f"v7:{feed}:{NOW.date()}:regular:default"
    old = provider._parse_chain(chain(row(650)), EXPIRY, NOW, [EXPIRY])
    cache.put_json(puts.quote_namespace, old_key, old.model_dump(mode="json", exclude={"analytics"}))
    cache.put_json(provider.NAMESPACE, f"{KEY}:expirations:{NOW.date()}", LISTING)
    cache.put_json(provider.NAMESPACE, f"{KEY}:chain:{EXPIRY}", {
        "data": chain(row(650)), "fetched_at": NOW.isoformat(),
    })
    monkeypatch.setattr(provider.httpx, "get", lambda *a, **k: pytest.fail("unexpected HTTP call"))
    key = puts._session_key(NOW, feed, None)
    assert puts._cached(key, 180, None) is None
    result = puts._load(key, feed, TOKEN, None, NOW)
    assert result.analytics.move.strike == 650
    assert puts._cached(key, 180, None).analytics == result.analytics


def test_calls_filter_adjusted_crossed_ambiguous_and_mismatched_rows():
    data = chain(row(650))
    data["calls"] = [
        row(600), row(630, contractSize="MINI"), row(640, multiplier=10), row(645, bid=11),
        row(650, contractSymbol="QQQ270108P00650000"), row(655, contractSymbol="SPY270108C00655000"),
        row(660, contractSymbol="QQQ270115C00660000"), row(665, contractSymbol="QQQ270108C00666000"),
        row(670, currency="CAD"), row(675, optionType="PUT"), row(680), row(680), row(690, type="p"),
        row(700, contractSymbol="QQQ270108C00700000", type="C"), row(700.125), row(700.1251), row(805),
    ]
    result = provider._parse_chain(data, EXPIRY, NOW, [EXPIRY], snapshot_type=provider.CallSnapshot)
    assert [r.symbol for r in result.calls] == ["QQQ270108C00700000", "QQQ270108C00700125"]


@pytest.mark.parametrize("calls", [None, [], [row(650, bid=0)], [row(650, contractSymbol="QQQ270108P00650000")]])
def test_missing_calls_never_return_puts_or_repeat_the_request(tmp_path, monkeypatch, calls):
    requests = []
    payload = chain(row(650))
    if calls is None:
        payload.pop("calls")
    else:
        payload["calls"] = calls

    def get(url, **kwargs):
        requests.append(url.rsplit("/", 1)[1])
        data = LISTING if url.endswith("/expirations") else payload
        return httpx.Response(200, json={"success": True, "data": data})

    monkeypatch.setattr(provider.httpx, "get", get)
    cache = DiskCache(tmp_path)
    for _ in range(2):
        with pytest.raises(provider.OpCalcError, match="QQQ call"):
            provider.load_opcalc_calls(EXPIRY, NOW, TOKEN, cache)
    assert provider.load_opcalc_puts(EXPIRY, NOW, TOKEN, cache).puts[0].symbol == "QQQ270108P00650000"
    assert requests == ["expirations", "chain"]


def test_rejects_response_and_contracts_for_other_tickers(tmp_path, monkeypatch):
    monkeypatch.setattr(provider.httpx, "get", lambda *a, **k: httpx.Response(200, json={"success": True, "data": LISTING}))
    with pytest.raises(provider.OpCalcError, match="AAPL"):
        provider.load_opcalc_puts(None, NOW, TOKEN, DiskCache(tmp_path), "AAPL")
    assert provider._parse_dates(LISTING, NOW, "AAPL") == []
    with pytest.raises(provider.OpCalcError, match="AAPL"):
        provider._parse_chain(chain(row(645)), EXPIRY, NOW, [EXPIRY], "AAPL")
    data = chain(row(645, contractSymbol="QQQ270108P00645000"))
    data["symbol"] = "AAPL"
    with pytest.raises(provider.OpCalcError, match="AAPL"):
        provider._parse_chain(data, EXPIRY, NOW, [EXPIRY], "AAPL")


def test_stock_expirations_end_before_late_trading_funds():
    now = NOW.replace(hour=21, minute=5)
    assert NOW.date() not in provider._parse_dates({**LISTING, "symbol": "AAPL"}, now, "AAPL")
    assert NOW.date() in provider._parse_dates({**LISTING, "symbol": "SPY"}, now, "SPY")


def test_expired_duplicate_adjusted_and_crossed_contracts():
    data = chain(row(500), row(620), row(620), row(630, bid=11), row(640, multiplier=10),
                 row(645, contractSymbol="QQQ1270108P00645000"), row(646, iv=None),
                 row(650, volume=0), row(655, bid=0, iv=None))
    result = provider._parse_chain(data, EXPIRY, NOW, [EXPIRY])
    assert [(r.strike, r.iv) for r in result.puts] == [(646, None), (650, pytest.approx(0.299)), (655, None)]
    assert result.puts[1].volume == 0 and result.puts[-1].bid == 0
    assert date(2026, 12, 10) in provider._parse_dates(LISTING, NOW)
    assert date(2026, 12, 10) not in provider._parse_dates(LISTING, NOW.replace(hour=23))


@pytest.mark.parametrize("payload", [
    {"symbol": "SPY", "expiry": EXPIRY.isoformat(), "puts": [row(645)]},
    {"symbol": "QQQ", "expiry": "2027-01-15", "puts": [row(645)]},
    chain(), chain(row(645, bid=12, ask=10)),
])
def test_rejects_incomplete_or_unrelated_chain(payload):
    with pytest.raises(provider.OpCalcError):
        provider._parse_chain(payload, EXPIRY, NOW, [EXPIRY])


def test_invalid_expiry_does_not_make_chain_request(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    cache.put_json(provider.NAMESPACE, f"{KEY}:expirations:{NOW.date()}", LISTING)
    monkeypatch.setattr(provider.httpx, "get", lambda *a, **k: pytest.fail("unexpected HTTP call"))
    result = provider.load_opcalc_puts(date(2027, 1, 9), NOW, TOKEN, cache)
    assert result.expiry is None and EXPIRY in result.expirations and result.warnings
    result = provider.load_opcalc_calls(date(2027, 1, 9), NOW, TOKEN, cache)
    assert result.expiry is None and EXPIRY in result.expirations and not result.calls and result.warnings


@pytest.mark.parametrize("status,fragment", [(401, "key"), (429, "limit"), (503, "could not")])
def test_suppresses_raw_error_and_credentials(tmp_path, monkeypatch, status, fragment):
    cache = DiskCache(tmp_path)
    monkeypatch.setattr(provider.httpx, "get", lambda *a, **k: httpx.Response(status, text=TOKEN))
    with pytest.raises(provider.OpCalcError, match=fragment) as error:
        provider.load_opcalc_puts(None, NOW, TOKEN, cache)
    assert TOKEN not in str(error.value)


def test_free_quota_guard_prevents_network_call(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    day = datetime.now(provider.EASTERN).date()
    cache.put_json(provider.NAMESPACE, f"{KEY}:usage:{day:%Y-%m}",
                   {"daily": 33, "monthly": 33, "date": day.isoformat()})
    monkeypatch.setattr(provider.httpx, "get", lambda *a, **k: pytest.fail("unexpected HTTP call"))
    with pytest.raises(provider.OpCalcError, match="allowance"):
        provider.load_opcalc_puts(None, NOW, TOKEN, cache)
    with pytest.raises(provider.OpCalcError, match="allowance"):
        provider.load_opcalc_puts(None, NOW, TOKEN, cache, "AAPL")
    with pytest.raises(provider.OpCalcError, match="allowance"):
        provider.load_opcalc_calls(None, NOW, TOKEN, cache, "AAPL")
