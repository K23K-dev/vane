"""Regular US equity trading sessions. All boundaries are Eastern times."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from dateutil.easter import easter

EASTERN = ZoneInfo("America/New_York")
DAY = timedelta(days=1)
CLOSE_GRACE = timedelta(minutes=15)
OPEN = time(9, 30)

# Exceptional full-day NYSE closures since the start of the 1990 equity archive.
_EXCHANGE_CLOSURES = frozenset({
    date(1994, 4, 27),  # Nixon
    date(2001, 9, 11), date(2001, 9, 12), date(2001, 9, 13), date(2001, 9, 14),
    date(2004, 6, 11),  # Reagan
    date(2007, 1, 2),  # Ford
    date(2012, 10, 29), date(2012, 10, 30),  # Hurricane Sandy
    date(2018, 12, 5),  # Bush
    date(2025, 1, 9),  # Carter
})


def regular_close(day: date) -> datetime:
    """Regular close on a trading day, including recurring short sessions."""
    short = (day.month, day.day) in {(7, 3), (12, 24)} or (
        day.month == 11 and day.weekday() == 4 and 23 <= day.day <= 29
    )
    return datetime.combine(day, time(13 if short else 16), EASTERN)


def trading_day(day: date) -> bool:
    # Recurring NYSE closures. A Saturday New Year's Day is not observed on Friday.
    # https://www.nyse.com/markets/hours-calendars
    weekday = day.weekday()
    if weekday >= 5 or day in _EXCHANGE_CLOSURES:
        return False
    if weekday == 0 and (
        (day.month == 1 and day.year >= 1998 and 15 <= day.day <= 21)  # MLK Day
        or (day.month == 2 and 15 <= day.day <= 21)
        or (day.month == 5 and day.day >= 25) or (day.month == 9 and day.day <= 7)
    ):
        return False
    if day.month == 11 and weekday == 3 and 22 <= day.day <= 28:
        return False
    if day == easter(day.year) - 2 * DAY:
        return False
    for month, number in ((1, 1), (6, 19), (7, 4), (12, 25)):
        if month == 6 and day.year < 2022:  # Juneteenth
            continue
        holiday = date(day.year, month, number)
        if holiday.weekday() == 5 and month != 1:
            holiday -= DAY
        elif holiday.weekday() == 6:
            holiday += DAY
        if day == holiday:
            return False
    return True


def federal_session_on_or_before(day: date) -> date:
    """Last day common to equity and federal feeds, inclusive."""
    while True:
        # Federal holidays when equities can still trade.
        mlk = day.year >= 1986 and day.month == 1 and day.weekday() == 0 and 15 <= day.day <= 21
        first_juneteenth = day == date(2021, 6, 18)
        columbus = day.month == 10 and day.weekday() == 0 and 8 <= day.day <= 14
        veterans = date(day.year, 11, 11)
        observed = veterans + {5: -DAY, 6: DAY}.get(veterans.weekday(), timedelta())
        new_year_eve = (day.month, day.day, day.weekday()) == (12, 31, 4)
        if trading_day(day) and not (mlk or first_juneteenth or columbus or day == observed or new_year_eve):
            return day
        day -= DAY


def previous_trading_day(day: date) -> date:
    """The last equity session strictly before this date."""
    day -= DAY
    while not trading_day(day):
        day -= DAY
    return day


def session(now: datetime) -> tuple[datetime, datetime]:
    local = now.astimezone(EASTERN)
    day = local.date()
    if local.time() < OPEN or not trading_day(day):
        day = previous_trading_day(day)
    return datetime.combine(day, OPEN, EASTERN), regular_close(day)


def latest_close(now: datetime) -> datetime:
    """The most recent regular close at or before now."""
    opening, closing = session(now)
    return closing if closing <= now else session(opening - DAY)[1]


def latest_close_check(now: datetime) -> datetime:
    """Most recent regular or early close after allowing daily bars to settle."""
    return latest_close(now - CLOSE_GRACE) + CLOSE_GRACE


def _next_trading_day(day: date) -> date:
    while not trading_day(day):
        day += DAY
    return day


def next_open(now: datetime) -> datetime:
    """The next regular opening, including holiday and daylight-saving gaps."""
    local = now.astimezone(EASTERN)
    day = local.date() if local.time() < OPEN else local.date() + DAY
    return datetime.combine(_next_trading_day(day), OPEN, EASTERN)


def next_close(now: datetime) -> datetime:
    """The first regular close strictly after now."""
    local = now.astimezone(EASTERN)
    day = local.date()
    if regular_close(day) <= local:
        day += DAY
    return regular_close(_next_trading_day(day))
