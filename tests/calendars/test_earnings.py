from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from threading import Event

import httpx
import pytest

from backend import health
from backend.cache import DiskCache
from backend.calendars import earnings

NOW = datetime(2026, 12, 10, 7, tzinfo=UTC)
START = NOW.date()
END = START + timedelta(days=29)


@pytest.fixture(autouse=True)
def no_external_index_requests(monkeypatch):
    # These mocks count only calendar downloads. The index feeds have their own tests.
    monkeypatch.setattr(earnings, "_constituents", lambda client, url, count: None)


def row(symbol="ORCL", day="2026-12-10", **changes):
    return {"symbol": symbol, "company": f"{symbol} Corp", "reportDate": day, "status": "upcoming",
            "reportTime": "AMC", "webUrl": f"https://earningsnxt.ai/ticker/{symbol}/earnings/Q2-2027", **changes}


def calendar(rows, start=START, end=END):
    return {"from": start.isoformat(), "to": end.isoformat(), "count": len(rows), "events": rows}


def quote(ts="2026-12-14T21:00:00+00:00", **fields):
    t = datetime.fromisoformat(ts).timestamp()
    return {"quoteType": "EQUITY", "market": "us_market", "isEarningsDateEstimate": False,
            "earningsTimestamp": t, "earningsTimestampStart": t, "earningsTimestampEnd": t, **fields}


def test_fields_and_source_links():
    items = earnings._events(calendar([row(), row("MU", webUrl="https://other.test/report"),
                             row("ADV", reportTime="TBD"), row("OLD", status="reported")]), START, END)
    assert len(items) == 3 and items[0].status == "Estimated" and items[0].session == "After close"
    assert items[1].source_url == "https://earningsnxt.ai/ticker/MU"
    assert items[2].session is None


def test_sources_and_date_refresh_next_quarter_and_midnight_et(monkeypatch):
    items = earnings._events(calendar([row(), row("LULU"), row("EVENING"), row("FAR"), row("BAD")]), START, END)
    records = {"ORCL": quote(), "LULU": quote("2027-03-16T20:00:00+00:00",
               isEarningsDateEstimate=True, earningsTimestamp=datetime(2026, 12, 8, 21, tzinfo=UTC).timestamp()),
               "EVENING": quote("2026-12-15T01:00:00+00:00"), "FAR": quote(market="gb_market"),
               "BAD": quote(isEarningsDateEstimate=None)}
    monkeypatch.setattr(earnings, "_quotes", lambda names: records)
    verified, incomplete = earnings._verify(items, START, END)
    assert not incomplete and [r.symbol for r in verified] == ["ORCL", "EVENING", "BAD"]
    assert verified[0].date == verified[1].date == date(2026, 12, 14)
    assert verified[0].status == "Confirmed" and verified[1].session == "After close"
    assert verified[0].source_url == "https://finance.yahoo.com/quote/ORCL/"
    assert verified[2].date == START and verified[2].status == "Estimated"


@pytest.mark.parametrize(("hour", "session"), [(9, "Before open"), (13, None), (16, "After close")])
def test_confirmed_time_overrides_an_inconsistent_estimate_on_a_regular_day(monkeypatch, hour, session):
    item = earnings._events(calendar([row(reportTime="BMO")]), START, END)[0]
    actual = datetime(2026, 12, 10, hour, tzinfo=earnings.EASTERN)
    monkeypatch.setattr(earnings, "_quotes", lambda names: {"ORCL": quote(actual.isoformat())})
    verified, _ = earnings._verify([item], START, END)
    assert verified[0].status == "Confirmed" and verified[0].session == session
    assert item.session == "Before open"


def test_window_estimates_use_only_an_independently_reported_date(monkeypatch):
    items = earnings._events(calendar([row("IN", day="2026-12-15"), row("OUT")]), START, END)
    metadata = quote(isEarningsDateEstimate=True, earningsTimestampEnd=datetime(2026, 12, 16, 21, tzinfo=UTC).timestamp())
    monkeypatch.setattr(earnings, "_quotes", lambda names: dict.fromkeys(names, metadata))
    verified, _ = earnings._verify(items, START, END)
    assert [(v.symbol, v.date, v.status) for v in verified] == [("IN", date(2026, 12, 15), "Estimated")]


def test_share_classes_use_yahoo_alias_without_changing_the_display_symbol(monkeypatch):
    events = earnings._events(calendar([row("BRK.B"), row("MISSING")]), START, END)
    yahoo = quote(symbol="BRK-B", marketCap=10**10, currency="USD")

    def fetch(path, section, **params):
        if section == "quoteResponse":
            assert params["symbols"] == "BRK-B,MISSING"
            return [yahoo]
        assert path == "v10/finance/quoteSummary/BRK-B"
        return [{"calendarEvents": {"earnings": {
            "earningsDate": [yahoo["earningsTimestamp"]], "earningsAverage": 4.5,
        }}}]

    monkeypatch.setattr(earnings, "_yahoo_results", fetch)
    (event, missing), incomplete = earnings._verify(events, START, END)
    assert incomplete and missing.status == "Estimated"
    assert event.symbol == "BRK.B" and event.market_cap == 10**10
    assert event.status == "Confirmed" and event.date == date(2026, 12, 14)
    assert event.source_url == "https://finance.yahoo.com/quote/BRK-B/"
    assert earnings._expected_eps(event, earnings.monotonic() + 2) == 4.5


def test_partial_quote_batch_keeps_unverified_dates_and_original_events(monkeypatch):
    batches = []
    def fetch(symbols):
        batches.append(symbols)
        return {} if len(symbols) == 1 else dict.fromkeys(symbols, quote())
    monkeypatch.setattr(earnings, "_quotes", fetch)
    items = earnings._events(calendar([row(f"T{i:03}") for i in range(101)]), START, END)
    checked, incomplete = earnings._verify(items, START, END)
    assert incomplete and sorted(map(len, batches)) == [1, 100]
    assert checked[0].status == "Confirmed" and checked[0].date == date(2026, 12, 14)
    assert checked[-1].status == "Estimated" and checked[-1].date == START
    assert all(e.date == START and e.status == "Estimated" for e in items)


def test_daily_cache_then_stale_after_upstream_failure(tmp_path, monkeypatch):
    requests = []
    def fetch(request):
        requests.append(request)
        if len(requests) > 1:
            return httpx.Response(503)
        return httpx.Response(200, json=calendar([row("ORCL"), row("ABC", reportTime="BMO")]))
    monkeypatch.setattr(earnings, "_quotes", lambda names: {
        "ORCL": quote(), "ABC": quote("2026-12-10T13:30:00+00:00")})
    service = earnings.EarningsService(DiskCache(tmp_path))
    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        first = service.upcoming(client, NOW)
        assert first.events[0].symbol == "ABC" and not first.warnings
        later = earnings.EarningsService(DiskCache(tmp_path)).upcoming(client, NOW + timedelta(hours=12))
        assert [i.symbol for i in later.events] == ["ORCL"] and later.fetched_at == NOW and len(requests) == 1
        next_day = service.upcoming(client, NOW + timedelta(days=1))
        assert [i.symbol for i in next_day.events] == ["ORCL"] and "unavailable" in next_day.warnings[0]
        assert next_day.fetched_at == NOW and next_day.end_date == END
        assert service.upcoming(client, NOW + timedelta(days=1, minutes=1)).warnings and len(requests) == 2
        empty = service.upcoming(client, NOW + timedelta(days=8))
        assert not empty.events and empty.warnings


def test_fresh_estimates_on_unavailable_crosscheck_retry_within_day(tmp_path, monkeypatch):
    calls = []
    def yahoo(names):
        calls.append(names)
        return {} if len(calls) == 1 else {"ORCL": quote()}
    monkeypatch.setattr(earnings, "_quotes", yahoo)
    service = earnings.EarningsService(DiskCache(tmp_path))
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=calendar([row()])))) as client:
        first = service.upcoming(client, NOW)
        assert first.events[0].status == "Estimated" and first.warnings
        assert service.upcoming(client, NOW + timedelta(minutes=2)).warnings and len(calls) == 1
        second = service.upcoming(client, NOW + timedelta(minutes=6))
        assert second.events[0].status == "Confirmed" and not second.warnings and len(calls) == 2


def test_adaptive_calendar_window_and_overflow(tmp_path, monkeypatch):
    monkeypatch.setattr(earnings, "PAGE_LIMIT", 2)
    monkeypatch.setattr(earnings, "_quotes", lambda names: {s: quote() for s in names})
    seen = []
    def handle(request):
        start = date.fromisoformat(request.url.params["from"])
        end = date.fromisoformat(request.url.params["to"])
        seen.append((start, end))
        rows = [row("A", day=str(start)), row("B", day=str(start))] if start == START else []
        return httpx.Response(200, json=calendar(rows, start, end))
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = earnings.EarningsService(DiskCache(tmp_path)).upcoming(client, NOW)
    assert len(seen) == 3 and seen[1][1] + timedelta(days=1) == seen[2][0]
    assert result.warnings and len(result.events) == 2


def test_rejects_mismatched_range_instead_of_overwriting():
    with pytest.raises(ValueError, match="Invalid"):
        earnings._events(calendar([row()], end=START), START, END)


@pytest.mark.parametrize(("metadata", "expected"), [
    ({"exchange": "NYQ"}, "NYSE"),
    ({"exchange": "NMS"}, "NASDAQ"),
    ({"exchange": "NGM"}, "NASDAQ"),
    ({"exchange": "NCM"}, "NASDAQ"),
    ({"exchange": "ASE"}, "AMEX"),
    ({"exchange": "BTS"}, "CBOE"),
    ({"fullExchangeName": "Cboe US"}, "CBOE"),
    ({"fullExchangeName": "NasdaqGM"}, "NASDAQ"),
    ({"fullExchangeName": "NYSE American"}, "AMEX"),
    ({"exchange": "PNK", "fullExchangeName": "OTC Markets"}, None),
    ({}, None),
])
def test_exchange_survives_missing_earnings_metadata(metadata, expected, monkeypatch):
    item = earnings._events(calendar([row()]), START, END)[0]
    monkeypatch.setattr(earnings, "_quotes", lambda names: {
        "ORCL": {"market": "us_market", "quoteType": "EQUITY", **metadata}})
    result, _ = earnings._verify([item], START, END)
    assert result[0].exchange == expected
    assert result[0].source_url == item.source_url and result[0].status == "Estimated"


def test_serves_yesterdays_calendar_during_outage_then_retries(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    old = earnings.EarningsCalendar(
        events=earnings._events(calendar([row()]), START, END), fetched_at=NOW - timedelta(days=1), end_date=END,
    )
    cache.put_json("earnings-calendar", earnings.CACHE_KEY, old.model_dump(mode="json"))
    service = earnings.EarningsService(cache)
    calls = []
    def fetch(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json=calendar([row(day="2026-12-14", estimates={"consensusEps": 1.88})]))
    monkeypatch.setattr(earnings, "_quotes", lambda names: {
        "ORCL": quote(exchange="NYQ", marketCap=500_000_000_000, currency="USD")})
    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        stale = service.upcoming(client, NOW + timedelta(minutes=1))
        assert len(calls) == 1 and stale.warnings and stale.events[0].exchange is None
        assert stale.events[0].market_cap is None and stale.events[0].expected_eps is None
        assert stale.events[0].source_url == old.events[0].source_url and stale.fetched_at == old.fetched_at
        current = service.upcoming(client, NOW + timedelta(minutes=7))
        assert not current.warnings and current.events[0].exchange == "NYSE"
        assert current.events[0].market_cap == 500_000_000_000 and current.events[0].expected_eps == 1.88
        assert current.events[0].source_url == "https://finance.yahoo.com/quote/ORCL/"
        assert earnings.EarningsService(cache).upcoming(client, NOW + timedelta(minutes=10)) == current
        assert len(calls) == 2


def test_earnings_health_distinguishes_saved_fallback_from_valid_empty_response(tmp_path, monkeypatch):
    service = earnings.EarningsService(DiskCache(tmp_path))
    saved = earnings.EarningsCalendar(fetched_at=NOW, end_date=END)
    failed = service._fallback(saved, NOW + timedelta(days=1), "Source unavailable.")
    monkeypatch.setattr(health, "_observed", {})
    monkeypatch.setattr(earnings, "earnings_service", lambda: service)
    for response, status in [(failed, "fallback"), (saved.visible(NOW, refreshing=True), "fallback"), (saved, "ok")]:
        monkeypatch.setattr(service, "upcoming", lambda *args, **kwargs: response.visible(NOW, refreshing=response.refreshing))
        assert "fallback" not in earnings.earnings_calendar().model_dump()
        observation = health.report(NOW, feeds={})["observed"]["earnings"]
        assert observation["status"] == status and observation["as_of"] == NOW


def test_warm_route_reads_saved_calendar_without_http_client(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    now = datetime.now(UTC)
    saved = earnings.EarningsCalendar(fetched_at=now, end_date=now.astimezone(earnings.EASTERN).date())
    cache.put_json("earnings-calendar", earnings.CACHE_KEY, saved.model_dump(mode="json"))
    monkeypatch.setattr(earnings, "earnings_service", lambda: earnings.EarningsService(cache))
    monkeypatch.setattr(earnings.httpx, "Client", lambda **kw: pytest.fail("HTTP client created on cache hit"))
    assert earnings.earnings_calendar() == saved


@pytest.mark.parametrize("status", [200, 503])
def test_stale_reads_return_immediately_and_waiters_join_one_refresh(tmp_path, monkeypatch, status):
    cache = DiskCache(tmp_path)
    yesterday = NOW - timedelta(days=1)
    old_events = earnings._events(calendar([row("OLD", day="2026-12-11"),
                                           row("EARLY", reportTime="BMO")]), START, END)
    saved = earnings.EarningsCalendar(events=old_events, fetched_at=yesterday, end_date=END)
    cache.put_json("earnings-calendar", earnings.CACHE_KEY, saved.model_dump(mode="json"))
    entered, release = Event(), Event()
    calls = []
    def fetch(request):
        calls.append(request)
        entered.set()
        assert release.wait(3)
        return httpx.Response(status, json=calendar([row("ORCL")]))
    monkeypatch.setattr(earnings, "_quotes", lambda names: {"ORCL": quote()})
    service = earnings.EarningsService(cache)
    now = NOW.replace(hour=18)
    with httpx.Client(transport=httpx.MockTransport(fetch)) as client, ThreadPoolExecutor(max_workers=2) as workers:
        try:
            first = workers.submit(service.upcoming, client, now, wait=False).result(timeout=2)
            assert entered.wait(2) and first.refreshing and first.fetched_at == yesterday
            assert [i.symbol for i in first.events] == ["OLD"]
            repeat = service.upcoming(client, now, wait=False)
            assert repeat == first
            waiter = workers.submit(service.upcoming, client, now, wait=True)
        finally:
            release.set()
        final = waiter.result(timeout=2)
        assert not final.refreshing and len(calls) == 1
        if status == 200:
            assert [e.symbol for e in final.events] == ["ORCL"] and not final.warnings
        else:
            assert final.events == first.events and final.warnings and final.fetched_at == yesterday
        assert service.upcoming(client, now, wait=False) == final
        assert len(calls) == 1


def test_scheduler_and_web_share_upstream_refresh_across_service_instances(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    web = earnings.EarningsService(cache)
    scheduler = earnings.EarningsService(DiskCache(tmp_path))
    calls = []
    entered, release = Event(), Event()
    def handle(request):
        calls.append(request)
        entered.set()
        assert release.wait(3)
        return httpx.Response(200, json=calendar([row()]))
    monkeypatch.setattr(earnings, "_quotes", lambda names: {"ORCL": quote(exchange="NYQ")})
    with httpx.Client(transport=httpx.MockTransport(handle)) as client, ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(web.upcoming, client, NOW, wait=True)
        try:
            assert entered.wait(2)
            second = workers.submit(scheduler.upcoming, client, NOW, wait=True)
        finally:
            release.set()
        assert first.result(timeout=2) == second.result(timeout=2)
        assert len(calls) == 1
