import sys
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest

from backend.calendars import backup as calendar_backup
from scripts import build_bls_calendar as builder

NOW = datetime(2026, 12, 16, 14, tzinfo=UTC)


def table(request):
    title = next(key for key, url in builder.RELEASE_PAGES.items() if url == str(request.url))
    dates = ["Dec. 16, 2026", "Mar. 10, 2027", "Feb. 11, 2027", "Jan. 13, 2027", "Dec. 10, 2027"]
    rows = "".join(f"<tr><td>Reference period</td><td>{day}</td><td>08:30 AM</td></tr>" for day in dates)
    return httpx.Response(200, text=f'<h2>{title}</h2><table class="release-list"><tbody>{rows}</tbody></table>')


def test_cli_writes_sorted_future_rows_including_beyond_dashboard_horizon(tmp_path, monkeypatch):
    output = tmp_path / "bls-calendar.json"
    monkeypatch.setattr(sys, "argv", ["build", "--output", str(output)])
    monkeypatch.setattr(builder, "datetime", Mock(now=lambda tz: NOW))
    with httpx.Client(transport=httpx.MockTransport(table)) as client:
        monkeypatch.setattr(builder.calendar_client, "get", lambda: client)
        builder.main()
    result = builder.Schedule.model_validate_json(output.read_bytes())
    assert output.read_bytes() == (result.model_dump_json(indent=2) + "\n").encode()
    assert result.fetched_at == NOW
    assert result.events == sorted(result.events, key=builder.CalendarEvent.sort_key)
    for title in builder.RELEASE_PAGES:
        assert [e.date.month for e in result.events if e.title == title] == [1, 2, 3, 12]


@pytest.mark.parametrize("mirror", ["newer", "older", "invalid", "unavailable"])
def test_failed_refresh_preserves_newest_verified_schedule(tmp_path, monkeypatch, caplog, mirror):
    with httpx.Client(transport=httpx.MockTransport(table)) as client:
        bundle = builder.build(client, NOW - timedelta(days=5))
    path = tmp_path / "bls-calendar.json"
    path.write_text(bundle.model_dump_json())
    monkeypatch.setattr(calendar_backup, "BUNDLE", path)
    stamp = NOW - timedelta(days=8 if mirror == "older" else 2)
    saved = bundle.model_copy(update={"fetched_at": stamp})
    if mirror == "invalid":
        saved.events = saved.events[:1]

    def respond(request):
        if str(request.url) == calendar_backup.BLS_MIRROR:
            return httpx.Response(404 if mirror == "unavailable" else 200, text=saved.model_dump_json())
        if mirror == "newer":
            return httpx.Response(200, text="<html>Missing table</html>")
        return httpx.Response(403)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = builder.build(client, NOW)
    assert result == (saved if mirror == "newer" else bundle)
    assert "BLS refresh failed" in caplog.text and str(result.fetched_at.date()) in caplog.text


def test_no_valid_data_leaves_existing_output_untouched(tmp_path, monkeypatch):
    monkeypatch.setattr(calendar_backup, "BUNDLE", tmp_path / "missing.json")
    output = tmp_path / "current.json"
    output.write_text("previous")
    monkeypatch.setattr(sys, "argv", ["build", "--output", str(output)])
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(502))) as client:
        monkeypatch.setattr(builder.calendar_client, "get", lambda: client)
        builder.main()
    assert output.read_text() == "previous"
