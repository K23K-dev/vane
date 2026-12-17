import os
from datetime import UTC, date, datetime, timedelta
from time import time

import httpx
import pytest

from backend.cache import DiskCache
from backend.calendars import economic as calendar_api
from backend.calendars.economic import (
    BEA,
    BEA_ICS,
    BLS,
    CLAIMS,
    CLAIMS_MIRROR,
    CLAIMS_REPORT,
    FED,
    FRED_RELEASES,
    NY_FED_CALENDARS,
    RELEASE_PAGES,
    RETAIL,
    CalendarService,
    _bea_schedule,
    _bls_page,
    _bls_schedule,
    _fed_clock,
    _fed_schedule,
    _fred_release,
    _ny_fed_month,
    _retail_schedule,
    build_claims_schedule,
)


@pytest.fixture(autouse=True)
def skip_crawl_delay(monkeypatch):
    monkeypatch.setattr("backend.calendars.economic.sleep", lambda _: None)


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


def bls_page(title, day, clock="08:30 AM"):
    return f"""<h2>Schedule of Releases for the {title}</h2>
        <table class="release-list"><tbody><tr><td>December 2026</td>
        <td>{day}</td><td>{clock}</td></tr></tbody></table>"""


def retail_page(day):
    return f"""<h2><strong>Advance Monthly Retail Trade Report</strong></h2>
    <table><tbody><tr><td>Data Month</td><td>Release Date at 8:30 am</td></tr>
    <tr><td>December 2026</td><td>{day}</td></tr>
    <tr><td>January 2027</td><td>To be announced at a later date</td></tr></tbody></table>"""


def published(request):
    url = str(request.url)
    if url == FED:
        return httpx.Response(200, text=panel(2027, meeting("January", "26-27") + meeting("August", "16-17")))
    if url == BEA_ICS:
        return httpx.Response(200, text=event("GDP (Advance Estimate)", ":20270128T133000Z")
                              + event("Personal Income and Outlays, December 2026", ":20270128T133000Z"))
    if url == RETAIL:
        return httpx.Response(200, text=retail_page("January 15, 2027"))
    if url.startswith(FRED_RELEASES) and request.url.params["rid"] == "180":
        return httpx.Response(200, text=fred_page(180, CLAIMS_REPORT, "Thursday January 28, 2027"))
    for title, day in zip(RELEASE_PAGES, ("Jan. 13, 2027", "Jan. 08, 2027", "Jan. 14, 2027"), strict=True):
        if url == RELEASE_PAGES[title]:
            return httpx.Response(200, text=bls_page(title, day))
    return httpx.Response(404)


def test_blocked_bls_uses_published_fred_dates_and_links(tmp_path):
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    calls = []
    def fetch(req):
        calls.append(req.url)
        if str(req.url) == BLS or str(req.url) in RELEASE_PAGES.values():
            return httpx.Response(403)
        if not str(req.url).startswith(FRED_RELEASES) or req.url.params["rid"] == "180":
            return published(req)
        rid = req.url.params["rid"]
        title = {"10": "Consumer Price Index", "50": "Employment Situation", "46": "Producer Price Index"}[rid]
        day = "Thursday December 10, 2026" if rid == "10" else "Friday January 08, 2027"
        return httpx.Response(200, text=fred_page(rid, title, day))
    service = CalendarService(DiskCache(tmp_path))
    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        result = service.upcoming(client, now)
        count = len(calls)
        assert result == service.upcoming(client, now)
        assert len(calls) == count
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


def test_evening_refresh_ignores_elapsed_and_out_of_window_reports(tmp_path):
    now = datetime(2026, 12, 15, 23, 31, tzinfo=UTC)
    title = "Producer Price Index"

    def source(request):
        url = str(request.url)
        if url == RELEASE_PAGES[title]:
            return httpx.Response(200, text=bls_page(title, "Dec. 15, 2026"))
        if url == BLS:
            return httpx.Response(200, text=event(title, ":20270817T123000Z"))
        if url.startswith(FRED_RELEASES) and request.url.params["rid"] == "46":
            return httpx.Response(200, text=fred_page(46, title, "Thursday January 14, 2027"))
        return published(request)

    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        schedule = CalendarService(DiskCache(tmp_path)).upcoming(client, now)
    [ppi] = [row for row in schedule.events if row.title == title]
    assert ppi.date == date(2027, 1, 14)
    assert ppi.source_url.startswith(FRED_RELEASES)


def nyfed_month(title, day, content):
    return f"""<p>All Eastern Time.</p><table><tr><td class="ts-data-table-head">
      <div>{title}</div></td></tr></table><table class="research-table-1col"><tr><td>
      <div>{day}<br/><span class="ts-accordion-content">{content}</span></div></td></tr></table>"""


def test_nyfed_independent_fallback_keeps_published_month_on_next_month_error(tmp_path):
    report = nyfed_month("December 2026", "10", '<a>Consumer Price Index</a><br/>(08:30)<br/>')
    def fetch(req):
        url = str(req.url)
        if url == RELEASE_PAGES["Consumer Price Index"] or url == BLS:
            return httpx.Response(403)
        if url == NY_FED_CALENDARS + "i-dec26.html":
            return httpx.Response(200, text=report)
        if url == NY_FED_CALENDARS + "i-jan27.html":
            return httpx.Response(200, text="<title>Page not found</title>")
        return published(req)
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        result = CalendarService(DiskCache(tmp_path)).upcoming(client, now)
    assert [(e.title, e.date, e.time_et) for e in result.events if e.date.month == 12] == [
        ("Consumer Price Index", date(2026, 12, 10), "08:30")]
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
            event("Import Price Index", ";TZID=US-Eastern:20261212T083000"),
            event("Consumer Price Index", ";TZID=Unidentified:20261210T083000"),
        ]
    )
    result = _bls_schedule(text)
    assert [(e.date, e.title, e.time_et) for e in result] == [
        (date(2026, 12, 10), "Consumer Price Index", "08:30"),
        (date(2026, 12, 4), "Employment Situation", "08:30"),
        (date(2026, 12, 12), "Producer Price Index", "08:30"),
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


def test_calendar_route_reads_disk_without_initializing_httpx(tmp_path, monkeypatch):
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    cache = DiskCache(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(published)) as client:
        expected = CalendarService(cache).upcoming(client, now)

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return now.astimezone(tz)

    monkeypatch.setattr(calendar_api, "datetime", Clock)
    monkeypatch.setattr(calendar_api, "calendar_service", lambda: CalendarService(cache))
    monkeypatch.setattr(httpx, "Client", lambda **_: pytest.fail("cache hit initialized HTTPX"))
    assert calendar_api.economic_calendar() == expected


def test_feed_clients_reused_until_lifespan_shutdown(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import __version__
    from backend.main import create_app
    from backend.feed_http import close_feed_clients
    from backend.market.indicators import MarketService

    close_feed_clients()
    created = []
    original = httpx.Client

    def factory(**kwargs):
        assert kwargs.get("verify", True) is True
        assert kwargs["timeout"] == 6 and kwargs["follow_redirects"]
        client = original(transport=httpx.MockTransport(published), **kwargs)
        created.append(client)
        return client

    monkeypatch.setattr("backend.main.is_hosted", lambda: False)
    app = create_app()
    monkeypatch.setattr(httpx, "Client", factory)
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    calendar = CalendarService(DiskCache(tmp_path))
    with TestClient(app):
        assert not created
        for hour in (0, 5):
            stamp = now + timedelta(hours=hour)
            assert MarketService(DiskCache(tmp_path)).snapshot(now=stamp).warnings
            assert calendar.upcoming(None, stamp).events
        assert [c.headers["User-Agent"] for c in created] == [
            f"Vane/{__version__} market overview", f"Vane/{__version__} local research calendar",
        ]
        assert all(not c.is_closed for c in created)
    assert all(c.is_closed for c in created)
    with TestClient(app):
        assert calendar.upcoming(None, now + timedelta(hours=10)).events
        assert len(created) == 3 and not created[-1].is_closed
    assert created[-1].is_closed


def test_calendar_sources_are_cached_and_upcoming_filter_uses_eastern_time(tmp_path):
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    bls = event("Consumer Price Index", ";TZID=US-Eastern:20261210T083000")
    calls = []

    def source(request):
        calls.append(str(request.url))
        if str(request.url) == RELEASE_PAGES["Consumer Price Index"]:
            return httpx.Response(403)
        if str(request.url) == BLS:
            return httpx.Response(200, text=bls)
        return published(request)

    service = CalendarService(DiskCache(tmp_path))
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        before = service.upcoming(client, now)
        after = service.upcoming(client, now + timedelta(hours=2))
    assert len(calls) == len(set(calls)) == 8
    assert before.events[0].title == "Consumer Price Index"
    assert after.events == before.events[1:]
    assert [e.date for e in before.events if e.title == "FOMC policy decision"] == [date(2027, 1, 27)]
    assert after.fetched_at == before.fetched_at == now
    assert any("Dec 10, 2026" in warning for warning in after.warnings)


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


def test_bls_tables_supersede_historical_ical_and_reject_wrong_series(tmp_path):
    now = datetime(2026, 12, 11, 22, tzinfo=UTC)
    old = event("Consumer Price Index", ":20261210T133000Z")
    assert not _bls_page(bls_page("Producer Price Index", "Jan. 14, 2027"), "Consumer Price Index")

    def source(request):
        if str(request.url) == BLS:
            return httpx.Response(200, text=old)
        return published(request)

    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        result = CalendarService(DiskCache(tmp_path)).upcoming(client, now)
    assert [(row.title, row.date.day) for row in result.events if row.title in RELEASE_PAGES] == [
        ("Employment Situation", 8), ("Consumer Price Index", 13), ("Producer Price Index", 14)]
    assert len(result.events) == 8
    assert all(row.time_et == "08:30" for row in result.events if row.title != "FOMC policy decision")
    assert not result.unavailable_sources


def test_history_only_ical_does_not_prevent_fallback_when_table_is_down(tmp_path):
    def source(request):
        url = str(request.url)
        if url == RELEASE_PAGES["Consumer Price Index"]:
            return httpx.Response(503)
        if url == BLS:
            return httpx.Response(200, text=event("Consumer Price Index", ":20261210T133000Z"))
        if url.startswith(FRED_RELEASES) and request.url.params["rid"] == "10":
            return httpx.Response(200, text=fred_page(10, "Consumer Price Index", "Wednesday January 13, 2027"))
        return published(request)

    now = datetime(2026, 12, 11, 22, tzinfo=UTC)
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        result = CalendarService(DiskCache(tmp_path)).upcoming(client, now)
    [cpi] = [row for row in result.events if row.title == "Consumer Price Index"]
    assert cpi.date == date(2027, 1, 13) and cpi.source_url.startswith(FRED_RELEASES)


def test_bea_matches_national_estimates_and_converts_winter_and_summer_utc():
    data = (
        event("GDP by County and Personal Income by County, 2026", ":20271201T133000Z")
        + event("GDP (Second Estimate) and Corporate Profits, 1st Quarter 2027", ":20270527T123000Z")
        + event(r"Personal Income and Outlays\, December 2026", ":20270128T133000Z")
        + event("Gross Domestic Product, 4th Quarter and Year 2026 (Third Estimate)", ":20270331T123000Z")
        + event("GDP (Third Estimate)", ":20270330T123000Z", "CANCELLED")
    )
    rows = _bea_schedule(data, 2026)
    assert [(row.title, row.date.month, row.time_et) for row in rows] == [
        ("GDP", 5, "08:30"), ("PCE inflation", 1, "08:30"), ("GDP", 3, "08:30")]
    assert all(row.source_url == BEA + "/next-year" for row in rows)


def test_census_uses_advance_release_date_and_published_clock():
    advance = retail_page("January 15, 2027").replace("8:30 am", "10:15 am")
    other = retail_page("March 01, 2027").replace("Advance Monthly", "Monthly")
    [release] = _retail_schedule(other + advance)
    assert (release.date, release.time_et, release.source_url) == (date(2027, 1, 15), "10:15", RETAIL)
    assert not _retail_schedule(other)


def test_claims_extend_fred_with_published_dates_only(tmp_path):
    def source(request):
        url = str(request.url)
        if url.startswith(FRED_RELEASES):
            return httpx.Response(200, text=fred_page(180, CLAIMS_REPORT, "Wednesday November 25, 2026"))
        if url == NY_FED_CALENDARS + "i-dec26.html":
            return httpx.Response(200, text=nyfed_month("December 2026", "3", "<a>Initial Claims</a><br/>(08:30)"))
        return published(request)

    now = datetime(2026, 11, 20, 22, tzinfo=UTC)
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        result = CalendarService(DiskCache(tmp_path)).upcoming(client, now)
    claims = [row for row in result.events if row.title == CLAIMS]
    assert [(row.date, row.time_et) for row in claims] == [(date(2026, 11, 25), "08:30"), (date(2026, 12, 3), "08:30")]
    assert claims[0].source_url.startswith(FRED_RELEASES)
    assert claims[1].source_url.startswith(NY_FED_CALENDARS)


def test_serverless_calendar_reuses_verified_claims_without_contacting_fred(tmp_path, monkeypatch):
    stamp = datetime(2026, 12, 10, 12, tzinfo=UTC)
    now = stamp + timedelta(days=2)
    with httpx.Client(transport=httpx.MockTransport(published)) as client:
        saved = build_claims_schedule(client, stamp)
    assert saved and saved.events[0].date == date(2027, 1, 28)

    def offline(request):
        if str(request.url) == CLAIMS_MIRROR:
            return httpx.Response(200, text=saved.model_dump_json())
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        assert build_claims_schedule(client, now) == saved
        assert build_claims_schedule(client, stamp + timedelta(days=7)) is None

    def hosted(request):
        assert not str(request.url).startswith(FRED_RELEASES)
        return offline(request)  # BLS failures must not trigger live FRED requests either.

    monkeypatch.setenv("VANE_SERVERLESS", "1")
    with httpx.Client(transport=httpx.MockTransport(hosted)) as client:
        calendar = CalendarService(DiskCache(tmp_path)).upcoming(client, now)
    assert calendar.events == saved.events
    assert calendar.release_fetched_at[CLAIMS] == stamp


def test_serverless_calendar_rejects_bad_claims_mirror_and_uses_ny_fed(tmp_path, monkeypatch):
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    with httpx.Client(transport=httpx.MockTransport(published)) as client:
        saved = build_claims_schedule(client, now)
    saved.events[0].source_url = "https://example.com/"

    def hosted(request):
        url = str(request.url)
        assert not url.startswith(FRED_RELEASES)
        if url == CLAIMS_MIRROR:
            return httpx.Response(200, text=saved.model_dump_json())
        if url == NY_FED_CALENDARS + "i-dec26.html":
            return httpx.Response(200, text=nyfed_month("December 2026", "17", "<a>Initial Claims</a><br/>(08:30)"))
        return published(request)

    monkeypatch.setenv("VANE_SERVERLESS", "1")
    with httpx.Client(transport=httpx.MockTransport(hosted)) as client:
        calendar = CalendarService(DiskCache(tmp_path)).upcoming(client, now)
    [claim] = [row for row in calendar.events if row.title == CLAIMS]
    assert claim.date == date(2026, 12, 17) and claim.source_url.startswith(NY_FED_CALENDARS)


def test_partial_bea_outage_preserves_pce_and_updates_gdp_independently(tmp_path):
    now = datetime(2026, 12, 11, 22, tzinfo=UTC)
    service = CalendarService(DiskCache(tmp_path))

    def partial(request):
        if str(request.url) == BEA_ICS:
            return httpx.Response(200, text=event("GDP (Advance Estimate)", ":20270129T133000Z"))
        return published(request)

    with httpx.Client(transport=httpx.MockTransport(published)) as client:
        service.upcoming(client, now)
    with httpx.Client(transport=httpx.MockTransport(partial)) as client:
        result = service.upcoming(client, now + timedelta(hours=5))
        later = service.upcoming(client, now + timedelta(days=8))
    assert result.unavailable_sources == ["BEA"]
    assert result.source_fetched_at["BEA"] == now
    assert [(e.title, e.date.day) for e in result.events if e.title in {"GDP", "PCE inflation"}] == [
        ("PCE inflation", 28), ("GDP", 29)]
    assert all(e.title != "PCE inflation" for e in later.events)


def test_fed_clock_requires_matching_meeting_month_day_and_event():
    day = date(2027, 1, 27)
    html = """<div class="row-title"><h4>January 2027</h4></div>
    <div class="row"><div class="col-xs-2"><p>2:00 p.m.</p></div>
    <div class="col-xs-7"><p>FOMC Meeting</p></div><div class="col-xs-3"><p>27</p></div></div>"""
    assert _fed_clock(html, day) == "14:00"
    assert _fed_clock(html, date(2027, 1, 26)) is None
    assert _fed_clock(html, date(2027, 3, 27)) is None
    assert _fed_clock(html.replace("FOMC Meeting", "FOMC Press Conference"), day) is None
