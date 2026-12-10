import os
from datetime import UTC, date, datetime, timedelta
from time import time

import httpx

from quantdesk.cache import DiskCache
from quantdesk.calendar_api import (
    BLS,
    FED,
    FRED_RELEASES,
    NY_FED_CALENDARS,
    CalendarService,
    _bls_schedule,
    _fed_schedule,
    _fred_release,
    _ny_fed_month,
)


def event(summary, stamp, status="CONFIRMED"):
    return (
        f"BEGIN:VEVENT\r\nSUMMARY:{summary}\r\nDTSTART{stamp}\r\n"
        f"STATUS:{status}\r\nEND:VEVENT\r\n"
    )


def meeting(month, days, extra=""):
    return f"""<div class="row fomc-meeting">
      <div class="fomc-meeting__month"><strong>{month}</strong></div>
      <div class="fomc-meeting__date">{days}</div>
      <div class="fomc-meeting__minutes">{extra}</div></div>"""


def panel(year, rows):
    return f'<div class="panel"><div class="panel-heading">{year} FOMC Meetings</div>{rows}</div>'


def fred_page(rid, title, day, clock="7:30 am", zone="All times are US Central Time."):
    return f"""<table><tbody><tr><td colspan="2"><span>{day}</span></td></tr>
    <tr><td>{clock}</td><td><a href="/release?rid={rid}">{title}</a></td></tr>
    </tbody></table><p>{zone}</p>"""


def test_blocked_bls_uses_published_fred_dates_and_links(tmp_path, monkeypatch):
    monkeypatch.setattr("quantdesk.calendar_api.sleep", lambda _: None)
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    calls = []
    def fetch(req):
        calls.append(req.url)
        if str(req.url) == BLS:
            return httpx.Response(403)
        if str(req.url) == FED:
            return httpx.Response(200, text=panel(2027, meeting("January", "26-27")))
        rid = req.url.params["rid"]
        assert str(req.url).startswith(FRED_RELEASES)
        title = "Consumer Price Index" if rid == "10" else "Employment Situation"
        day = "Thursday December 10, 2026" if rid == "10" else "Friday December 04, 2026"
        return httpx.Response(200, text=fred_page(rid, title, day))
    service = CalendarService(DiskCache(tmp_path))
    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        result = service.upcoming(client, now)
        assert result == service.upcoming(client, now)
        assert len(calls) == 4
    cpi = result.events[0]
    assert (cpi.title, cpi.time_et, cpi.date) == ("Consumer Price Index", "08:30", now.date())
    assert cpi.source_url.startswith(FRED_RELEASES) and "rid=10" in cpi.source_url
    assert any("FRED currently lists" in w for w in result.warnings)
    assert not any("unavailable" in w for w in result.warnings)


def test_fred_time_zone_and_release_identity():
    title = "Employment Situation"
    html = fred_page(50, title, "Friday July 10, 2026", "11:30 pm")
    [event] = _fred_release(html, title, 50, FRED_RELEASES)
    assert (event.date, event.time_et) == (date(2026, 7, 11), "00:30")
    assert _fred_release(html, "Consumer Price Index", 10, FRED_RELEASES) == []
    [untimed] = _fred_release(html.replace("All times are US Central Time.", ""), title, 50, FRED_RELEASES)
    assert untimed.date == date(2026, 7, 10) and untimed.time_et is None


def nyfed_month(title, day, content):
    return f"""<p>All Eastern Time.</p><table><tr><td class="ts-data-table-head">
      <div>{title}</div></td></tr></table><table class="research-table-1col"><tr><td>
      <div>{day}<br/><span class="ts-accordion-content">{content}</span></div></td></tr></table>"""


def test_nyfed_independent_fallback_keeps_published_month_on_next_month_error(tmp_path):
    report = nyfed_month("December 2026", "10", '<a>Consumer Price Index</a><br/>(08:30)<br/>')
    def fetch(req):
        url = str(req.url)
        if url == FED:
            return httpx.Response(200, text=panel(2027, meeting("January", "26-27")))
        if url == NY_FED_CALENDARS + "i-dec26.html":
            return httpx.Response(200, text=report)
        if url == NY_FED_CALENDARS + "i-jan27.html":
            return httpx.Response(200, text="<title>Page not found</title>")
        return httpx.Response(403)
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        result = CalendarService(DiskCache(tmp_path)).upcoming(client, now)
    assert [(e.title, e.date, e.time_et) for e in result.events] == [
        ("Consumer Price Index", date(2026, 12, 10), "08:30"),
        ("FOMC policy decision", date(2027, 1, 27), None),
    ]
    assert result.events[0].source_url.endswith("/i-dec26.html")
    assert any("New York Fed" in w for w in result.warnings)
    assert not any("unavailable" in w for w in result.warnings)


def test_nyfed_rejects_wrong_month_and_never_borrows_another_reports_time():
    day = date(2026, 12, 1)
    html = nyfed_month("December 2026", "04",
                       '<a>Employment Situation</a><br/><br/><a>Initial Claims</a><br/>(10:00)')
    assert _ny_fed_month(html, day, NY_FED_CALENDARS)[0].time_et is None
    assert _ny_fed_month(html, date(2027, 1, 1), NY_FED_CALENDARS) == []


def test_bls_uses_published_times_and_only_requested_releases():
    text = "\r\n".join(
        [
            event("Consumer Price In\r\n dex", ";TZID=US-Eastern:20261210T083000"),
            event("Employment Situation", ":20261204T133000Z"),
            event(
                "Employment Situation", ";TZID=US-Eastern:20261211T083000", "CANCELLED"
            ),
            event("Producer Price Index", ";TZID=US-Eastern:20261212T083000"),
            event("Consumer Price Index", ";TZID=Unidentified:20261210T083000"),
        ]
    )
    result = _bls_schedule(text)
    assert [(e.date, e.title, e.time_et) for e in result] == [
        (date(2026, 12, 10), "Consumer Price Index", "08:30"),
        (date(2026, 12, 4), "Employment Situation", "08:30"),
    ]


def test_fed_uses_end_of_meeting_and_ignores_minutes_and_strategy_meetings():
    html = panel(
        2027,
        meeting("Jan/Feb", "31–1*", "Minutes released February 22, 2027")
        + meeting("August", "3", "Conference call")
        + meeting("October", "26-27", "Monetary Policy Strategy Meeting"),
    )
    assert [(e.date, e.time_et) for e in _fed_schedule(html)] == [
        (date(2027, 2, 1), None)
    ]


def test_calendar_sources_are_cached_and_upcoming_filter_uses_eastern_time(tmp_path):
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    bls = event("Consumer Price Index", ";TZID=US-Eastern:20261210T083000")
    fed = panel(2027, meeting("January", "26-27") + meeting("August", "16-17"))
    calls = []

    def source(request):
        calls.append(str(request.url))
        return httpx.Response(200, text=bls if str(request.url) == BLS else fed)

    service = CalendarService(DiskCache(tmp_path))
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        before = service.upcoming(client, now)
        after = service.upcoming(client, now + timedelta(hours=2))
    assert sorted(calls) == sorted([BLS, FED])
    assert [e.title for e in before.events] == [
        "Consumer Price Index",
        "FOMC policy decision",
    ]
    assert [e.title for e in after.events] == ["FOMC policy decision"]
    assert after.fetched_at == before.fetched_at == now
    assert "December 2026" in after.warnings[0]


def test_failed_sources_keep_bounded_cache_while_other_source_can_update(tmp_path):
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    service = CalendarService(DiskCache(tmp_path))
    failed = False

    def source(request):
        if str(request.url) == FED:
            return httpx.Response(
                503 if failed else 200, text=panel(2027, meeting("January", "26-27"))
            )
        return httpx.Response(502)

    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        first = service.upcoming(client, now)
        assert [e.date for e in first.events] == [date(2027, 1, 27)]
        assert any("BLS calendar is currently unavailable" in w for w in first.warnings)
        saved = next((tmp_path / "economic-calendar").iterdir())
        failed = True
        expired = time() - 86400
        os.utime(saved, (expired, expired))
        stale = service.upcoming(client, now + timedelta(days=1))
        assert [e.date for e in stale.events] == [date(2027, 1, 27)]
        assert any("schedule saved on" in w for w in stale.warnings)
        expired = time() - 8 * 86400
        os.utime(saved, (expired, expired))
        assert service.upcoming(client, now + timedelta(days=8)).events == []
