from datetime import date, datetime, timedelta

import pytest

from backend.market.indicators import PUT_CALL, _indicator
from backend.market.put_call import archived_ratios
from backend.market.sessions import (
    EASTERN,
    federal_session_on_or_before,
    latest_close,
    latest_close_check,
    previous_trading_day,
    trading_day,
)


@pytest.mark.parametrize("now, previous, following", [
    ("2024-03-29T20:15Z", "2024-03-28T20:00Z", "2024-04-01T20:00Z"),  # Good Friday
    ("2026-03-09T19:59:59Z", "2026-03-06T21:00Z", "2026-03-09T20:00Z"),  # DST
    ("2026-07-03T15:00Z", "2026-07-02T20:00Z", "2026-07-06T20:00Z"),  # July 4 observed
    ("2026-11-27T17:59Z", "2026-11-25T21:00Z", "2026-11-27T18:00Z"),  # Thanksgiving
    ("2026-11-27T18:00Z", "2026-11-27T18:00Z", "2026-11-30T21:00Z"),  # exact early close
    ("2026-12-28T14:15Z", "2026-12-24T18:00Z", "2026-12-28T21:00Z"),  # Monday premarket
    ("2026-12-28T21:00Z", "2026-12-28T21:00Z", "2026-12-29T21:00Z"),  # exact regular close
])
def test_session_boundaries_follow_exchange_calendar(now, previous, following):
    before = latest_close(datetime.fromisoformat(now))
    assert before.tzinfo == EASTERN
    assert before == datetime.fromisoformat(previous)
    boundary = datetime.fromisoformat(following)
    assert latest_close(boundary - timedelta(seconds=1)) == before
    assert latest_close(boundary) == boundary
    # Daily feeds must wait for the full settlement interval, including on early closes.
    cutoff = boundary + timedelta(minutes=15)
    assert latest_close_check(cutoff - timedelta(seconds=1)) == before + timedelta(minutes=15)
    assert latest_close_check(cutoff) == cutoff


def test_equity_calendar_matches_put_call_archive_except_known_missing_reports():
    days = {day for day, _ in archived_ratios()}
    start, end = min(days), max(days)
    dates = (start + timedelta(days=i) for i in range((end - start).days + 1))
    # These four Cboe reports are missing even though equities traded.
    gaps = {date(1996, 12, 16), date(1998, 6, 11), date(2000, 10, 18), date(2002, 3, 28)}
    assert {day for day in dates if trading_day(day)} == days | gaps


@pytest.mark.parametrize("day, prior", [
    ("1994-04-28", "1994-04-26"),  # National day of mourning
    ("1997-01-21", "1997-01-20"),  # MLK Day before and after NYSE adoption
    ("1998-01-20", "1998-01-16"),
    ("2001-09-17", "2001-09-10"),
    ("2012-10-31", "2012-10-26"),
    ("2021-06-21", "2021-06-18"),  # Juneteenth before and after NYSE adoption
    ("2022-06-21", "2022-06-17"),
])
def test_previous_session_across_historical_closures(day, prior):
    assert previous_trading_day(date.fromisoformat(day)) == date.fromisoformat(prior)


def test_federal_holidays_can_precede_exchange_observance():
    assert federal_session_on_or_before(date(1997, 1, 20)) == date(1997, 1, 17)
    assert federal_session_on_or_before(date(2021, 6, 18)) == date(2021, 6, 17)
    assert federal_session_on_or_before(date(2020, 6, 19)) == date(2020, 6, 19)


def test_put_call_change_across_first_federal_juneteenth():
    history = [(date(2021, 6, 18), .90), (date(2021, 6, 21), .80)]
    assert _indicator(PUT_CALL, history).change == -.10
