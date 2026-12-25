from datetime import date, datetime, timedelta

import httpx
import pytest

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market import put_call
from backend.market.indicators import PUT_CALL, MarketService, _indicator
from backend.market.put_call import DAILY_OPTIONS, _total_ratio
from backend.market.sessions import EASTERN, latest_close_check


@pytest.fixture
def no_archive(monkeypatch, tmp_path):
    # Exercise daily downloads and outages independently of the fixed history.
    monkeypatch.setattr(put_call, "ARCHIVE", tmp_path / "missing.csv")
    put_call.archived_ratios.cache_clear()
    yield
    put_call.archived_ratios.cache_clear()


def report(value):
    return httpx.Response(200, json={"ratios": [
        {"name": "EQUITY PUT/CALL RATIO", "value": "0.44"},
        {"name": "TOTAL PUT/CALL RATIO", "value": value},
    ]})


def test_total_volume_uses_completed_sessions_and_reuses_prior_reports(tmp_path, no_archive):
    requests = []

    def respond(request):
        requests.append(str(request.url))
        return report("0.61" if "2026-12-24" in request.url.path else "0.72")

    cache = DiskCache(tmp_path)
    early_close = datetime(2026, 12, 24, 13, tzinfo=EASTERN)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        service = MarketService(cache)
        prior, _ = service._series(PUT_CALL, client, early_close)
        assert set(requests) == {f"{DAILY_OPTIONS}/2026-12-{day}_daily_options" for day in (18, 21, 22, 23)}
        assert prior[-1] == (date(2026, 12, 23), .72)
        holiday = early_close + timedelta(days=1)
        rows, warning = service._series(PUT_CALL, client, holiday)
        assert warning is None
        assert len(requests) == len(set(requests)) == 8
        assert MarketService(cache)._series(PUT_CALL, client, holiday) == (rows, None)
        assert len(requests) == 8
        ratio = _indicator(PUT_CALL, rows)
        assert ratio.unit == "ratio" and ratio.source == "Cboe"
        assert (ratio.as_of, ratio.value, ratio.change, ratio.change_pct) == (early_close.date(), .61, -.11, None)


def test_cold_worker_resumes_backfill_from_previous_publication(tmp_path, monkeypatch, no_archive):
    now = datetime(2026, 12, 24, 18, tzinfo=EASTERN)
    requests = []

    def respond(request):
        requests.append(str(request.url))
        return report("0.80")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(market_client, "get", lambda: client)
        first = MarketService(DiskCache(tmp_path / "first")).snapshot(now=now, only={PUT_CALL.id})
        second = MarketService(DiskCache(tmp_path / "second")).snapshot(
            now=now + timedelta(days=4), only={PUT_CALL.id}, previous=first,
        )
    assert len(set(requests)) == len(requests) == 8
    assert [p.date.day for p in second.indicators[0].history] == [16, 17, 18, 21, 22, 23, 24, 28]


@pytest.mark.parametrize("invalid", [True, None, "-1", "nan", "Infinity", "n/a"])
def test_rejects_invalid_totals_instead_of_substituting_equity_ratio(invalid):
    with httpx.Client(transport=httpx.MockTransport(lambda _: report(invalid))) as client:
        assert _total_ratio(client, date(2026, 12, 24)) is None


def test_missing_reports_never_create_a_multiday_change_or_an_unbounded_fallback(tmp_path, no_archive):
    now = datetime(2026, 12, 24, 18, tzinfo=EASTERN)
    available = {"2026-12-22": "0.89"}

    def respond(request):
        day = request.url.path.split("/")[-1][:10]
        return report(available[day]) if day in available else httpx.Response(403)

    service = MarketService(DiskCache(tmp_path))
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        rows, warning = service._series(PUT_CALL, client, now)
        assert rows == [(date(2026, 12, 22), .89)] and "2026-12-22" in warning
        available.clear()
        available["2026-12-24"] = "0.61"
        rows, warning = service._series(PUT_CALL, client, now, recheck=True)
        assert not warning and len(rows) == 2
        assert _indicator(PUT_CALL, rows).change is None
        available.clear()
        assert service._series(PUT_CALL, client, now + timedelta(days=7))[0] == rows
        expired, warning = service._series(PUT_CALL, client, now + timedelta(days=8))
        assert expired == [] and "unavailable" in warning


def test_full_archive_is_available_on_first_visit_and_with_a_short_legacy_cache(tmp_path):
    def offline(request):
        pytest.fail(f"An archived session triggered a network request: {request.url}")

    now = datetime(2026, 12, 24, 18, tzinfo=EASTERN)
    cache = DiskCache(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        history, warning = MarketService(cache)._series(PUT_CALL, client, now)
        assert not warning and len(history) >= 7800
        assert history[0] == (date(1995, 9, 27), .79)
        assert history[-1] == (date(2026, 12, 24), .61)
        assert history == sorted(dict(history).items()) and all(v > 0 for _, v in history)
        values = dict(history)
        assert values[date(2019, 10, 4)] == values[date(2019, 10, 7)] == 1.05
        assert values[date(2020, 6, 19)] == .91 and values[date(2021, 6, 18)] == .90
        assert date(2002, 3, 28) not in values
        assert MarketService(cache)._series(PUT_CALL, client, now) == (history, None)
        cache.put_json("market", "v2:cboe:TOTALPC", {
            "close_check": latest_close_check(now).isoformat(),
            "rows": [(day.isoformat(), value) for day, value in history[-4:]],
        })
        assert MarketService(cache)._series(PUT_CALL, client, now) == (history, None)
        # An archive update must never leak future sessions into an earlier snapshot.
        early = now.replace(hour=13)
        assert MarketService(cache)._series(PUT_CALL, client, early) == (history[:-1], None)


def test_new_daily_reports_extend_the_archive_across_workers_without_redownloading(tmp_path, monkeypatch):
    calls = []

    def respond(request):
        calls.append(str(request.url))
        return report("0.82")

    now = datetime(2026, 12, 28, 18, tzinfo=EASTERN)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(market_client, "get", lambda: client)
        first = MarketService(DiskCache(tmp_path / "a")).snapshot(now=now, only={PUT_CALL.id})
        second = MarketService(DiskCache(tmp_path / "b")).snapshot(
            now=now + timedelta(days=1), only={PUT_CALL.id}, previous=first,
        )
    assert calls == [f"{DAILY_OPTIONS}/2026-12-{day}_daily_options" for day in (28, 29)]
    assert first.indicators[0].change == .21
    history = second.indicators[0].history
    assert history[0].date == date(1995, 9, 27)
    assert history[:-1] == first.indicators[0].history
    assert history[-1].date == date(2026, 12, 29)
