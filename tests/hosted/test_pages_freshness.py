import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from backend.calendars.economic import Schedule
from backend.hosted import health
from backend.market.fred_daily import DailyPublication
from backend.market.macro import MacroSnapshot
from scripts import build_pages as pages
from scripts import check_freshness


@pytest.mark.parametrize(("now", "expected"), [
    ("2026-12-18T21:23:00Z", "2026-12-17"),  # Evening publication still pending.
    ("2026-12-19T04:23:00Z", "2026-12-18"),
    ("2026-12-20T12:00:00Z", "2026-12-18"),
    ("2026-07-04T04:23:00Z", "2026-07-02"),  # Independence Day observed.
    ("2026-10-13T04:23:00Z", "2026-10-09"),  # Equities traded on Columbus Day.
    ("2026-11-12T04:23:00Z", "2026-11-10"),
    ("2028-11-11T04:23:00Z", "2028-11-09"),  # Veterans Day observed on Friday.
    ("2029-11-13T04:23:00Z", "2029-11-09"),  # Veterans Day observed on Monday.
    ("2028-01-01T04:23:00Z", "2027-12-30"),  # Federal New Year's observance.
])
def test_late_releases_avoid_weekend_and_federal_holiday_alerts(now, expected):
    assert pages._expected_close(datetime.fromisoformat(now)) == date.fromisoformat(expected)


def test_pages_records_original_periods_and_warns_only_for_affected_feeds(tmp_path, monkeypatch, capsys):
    now = datetime(2026, 12, 19, 4, 23, tzinfo=UTC)
    bls = Schedule(fetched_at=now - timedelta(days=6), events=[])
    current = MacroSnapshot.model_construct(as_of=now, stale=False, series={
        "cpi": [(date(2026, 9, 1), 2.0)], "gdp": [(date(2026, 7, 1), 2.2)],
    })
    daily = DailyPublication({"VIXCLS": date(2026, 12, 16), "EFFR": date(2026, 12, 17)}, False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(pages, "sleep", lambda _: None)
    monkeypatch.setattr(pages, "load_backup", lambda *_: bls)
    monkeypatch.setattr(pages, "build_macro", lambda *_: current)
    monkeypatch.setattr(pages.vxo, "download_vxo", lambda *_, **kwargs: [(date(1989, 12, 29), 15)])
    monkeypatch.setattr(pages, "build_daily", lambda *_: daily)
    monkeypatch.setattr(pages, "build_claims_schedule", lambda *_: None)
    monkeypatch.setattr(pages, "build_backtest", lambda *_: {
        "tsp": pages.reading(date(2026, 12, 18)), "treasury": pages.reading(date(2026, 12, 18), fallback=True),
    })
    output = tmp_path / "site"
    pages.build(output, now, refresh_bls=False)
    report = json.loads((output / "freshness.json").read_bytes())
    assert report["checked_at"] == now.isoformat()
    feeds = report["feeds"]
    assert feeds["bls"] == {"status": "ok", "as_of": bls.fetched_at.isoformat()}
    assert feeds["vxo"] == {"status": "fixed", "as_of": "1989-12-29"}
    assert feeds["macro"]["lagging"] == ["cpi"]
    assert feeds["macro"]["observations"]["gdp"] == "2026-07-01"
    assert feeds["fred_daily"]["lagging"] == ["VIXCLS"]
    assert feeds["fred_daily"]["expected"] == "2026-12-17"
    assert feeds["claims"] == {"status": "missing", "as_of": None}
    warnings = [line for line in capsys.readouterr().out.splitlines() if line.startswith("::warning")]
    assert len(warnings) == 4
    for name in ("macro", "fred_daily", "claims", "treasury"):
        assert any(f"Vane {name} refresh" in line for line in warnings)

    # Read the actual published format, including the longer weekend gap.
    def load(request):
        assert request.url.path.endswith("/freshness.json")
        return httpx.Response(200, json=report)

    with httpx.Client(transport=httpx.MockTransport(load)) as reader:
        monkeypatch.setattr(health.market_client, "get", lambda: reader)
        checked = health._pages(now + timedelta(hours=50))
        assert checked["pages"]["status"] == "ok"
        assert checked["pages.fred_daily"]["lagging"] == ["VIXCLS"]
        assert checked["pages.treasury"]["status"] == "fallback"
        assert checked["pages.vxo"]["status"] == "fixed"
        assert health._pages(now + timedelta(hours=60))["pages"]["status"] == "stale"
        report["feeds"]["bls"]["status"] = "invalid"
        assert health._pages(now) == {"pages": {"status": "missing", "as_of": None}}


def test_monitor_distinguishes_late_primary_feeds_from_verified_backups(capsys):
    now = datetime(2026, 12, 22, 15, 23, tzinfo=UTC)
    feeds = {name: {"status": "ok", "as_of": "2026-12-21"} for name in check_freshness.REQUIRED}
    report = {"checked_at": now.isoformat(), "status": "ok", "feeds": feeds}
    assert check_freshness.inspect_report(report, now)
    assert "::" not in capsys.readouterr().out
    report["status"] = "degraded"
    feeds["pages.fred_daily"] = {"status": "missing"}
    feeds["calendar"]["status"] = "fallback"
    assert check_freshness.inspect_report(report, now)
    assert capsys.readouterr().out.count("::warning") == 2
    feeds["margin_debt"] = {"status": "stale", "as_of": "2026-10-31", "expected": "2026-11-30"}
    feeds["qqq"] = {"status": "missing"}
    assert not check_freshness.inspect_report(report, now)
    log = capsys.readouterr().out
    assert log.count("::error") == 2 and "margin_debt" in log and "2026-11-30" in log
    with pytest.raises(ValueError):
        check_freshness.inspect_report(report, now + timedelta(days=1))
    del feeds["spy"]
    with pytest.raises(ValueError):
        check_freshness.inspect_report(report, now)


def test_monitor_never_follows_redirect_or_prints_authorization(monkeypatch, capsys):
    class Redirect:
        status = 302

        def request(self, method, path, headers):
            assert (method, path) == ("GET", "/api/health/data")
            assert headers == {"Authorization": "Bearer monitor-only"}

        def getresponse(self):
            return self

        def close(self):
            pass

    monkeypatch.setattr(check_freshness, "HTTPSConnection", lambda *args, **kw: Redirect())
    monkeypatch.setenv("VANE_HEALTH_TOKEN", "monitor-only")
    assert check_freshness.main() == 1
    message = capsys.readouterr().out
    assert "302" in message and "monitor-only" not in message
