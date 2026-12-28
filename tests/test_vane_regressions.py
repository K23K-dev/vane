"""Offline regressions for partial market feeds and corrected earnings times."""

from datetime import date, datetime
from unittest.mock import Mock

import pytest

from backend import health
from backend.cache import DiskCache
from backend.calendars import earnings
from backend.market.indicators import INDICATORS, SECTORS, _indicator, _sector_breadth
from backend.market.sessions import EASTERN, previous_trading_day, regular_close


def test_breadth_requires_the_actual_last_50_sessions():
    days = [date(2026, 12, 23)]
    for _ in range(50):
        days.append(previous_trading_day(days[-1]))
    days.reverse()
    # The first price lies just outside the correct 50-session window.
    complete = list(zip(days, [500.0] + [100.0] * 49 + [101.0], strict=True))
    assert _sector_breadth([complete for _ in SECTORS])[-1] == (days[-1], 11)
    incomplete = complete[:20] + complete[21:]
    assert _sector_breadth([incomplete for _ in SECTORS]) == []


@pytest.mark.parametrize("symbol", ["vix", "vxn"])
def test_missing_tuesday_is_not_a_one_session_volatility_change(symbol):
    info = next(item for item in INDICATORS if item.id == symbol)
    series = _indicator(info, [(date(2026, 12, 21), 20.0), (date(2026, 12, 23), 25.0)])
    assert series.value == 25
    assert (series.change, series.change_pct) == (None, None)


def test_verified_earnings_after_an_early_close_stay_visible_at_noon(monkeypatch):
    day = date(2026, 11, 27)
    noon = datetime(2026, 11, 27, 12, 0, tzinfo=EASTERN)
    report = noon.replace(hour=13, minute=5)
    assert noon < regular_close(day) < report
    stamp = report.timestamp()
    quote = {
        "market": "us_market", "quoteType": "EQUITY", "isEarningsDateEstimate": False,
        "earningsTimestampStart": stamp, "earningsTimestampEnd": stamp, "earningsTimestamp": stamp,
    }
    monkeypatch.setattr(earnings, "_fetch_quotes", Mock(return_value=({"XYZ": quote}, False)))
    event = earnings.EarningsEvent(
        symbol="XYZ", company="Example", date=day, source_url="https://example.com",
        session="Before open", status="Estimated",
    )
    rows, _ = earnings._verify([event], day, day)
    calendar = earnings.EarningsCalendar(fetched_at=noon, end_date=day, events=rows)
    assert rows[0].status == "Confirmed"
    assert (rows[0].session, len(calendar.visible(noon).events)) == ("After close", 1)


def test_local_observation_reports_earnings_outage_without_a_saved_calendar(monkeypatch, tmp_path):
    now = datetime(2026, 12, 23, 12, tzinfo=EASTERN)
    service = earnings.EarningsService(DiskCache(tmp_path))
    outage = service._fallback(None, now, "The earnings calendar is temporarily unavailable.")
    monkeypatch.setattr(service, "upcoming", Mock(return_value=outage))
    monkeypatch.setattr(earnings, "earnings_service", lambda: service)
    monkeypatch.setattr(health, "_observed", {})
    assert not earnings.earnings_calendar().events
    observed = health.report(now, feeds={})["observed"]["earnings"]
    assert observed["status"] == "missing"
