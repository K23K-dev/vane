from datetime import date, datetime, timedelta

import httpx
import pytest

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.indicators import PUT_CALL, MarketService, _indicator
from backend.market.put_call import DAILY_OPTIONS, _total_ratio
from backend.market.sessions import EASTERN


def report(value):
    return httpx.Response(200, json={"ratios": [
        {"name": "EQUITY PUT/CALL RATIO", "value": "0.44"},
        {"name": "TOTAL PUT/CALL RATIO", "value": value},
    ]})


def test_total_volume_uses_completed_sessions_and_reuses_prior_reports(tmp_path):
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


def test_cold_worker_resumes_backfill_from_previous_publication(tmp_path, monkeypatch):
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


def test_missing_reports_never_create_a_multiday_change_or_an_unbounded_fallback(tmp_path):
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
