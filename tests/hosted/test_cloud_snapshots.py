import asyncio
import gzip
import json
import threading
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks, FastAPI
from fastapi.testclient import TestClient

from backend.cache import DiskCache
from backend.health import market_dates, market_feeds
from backend.hosted import api as hosted_api
from backend.hosted import crypto
from backend.hosted import snapshots as cloud
from backend.market import api as market_api
from backend.market.indicators import (
    CAPE,
    INDICATORS,
    MARGIN_DEBT,
    PUT_CALL,
    SPX,
    Candle,
    MarketService,
    _indicator,
)
from backend.market.sessions import previous_trading_day


class PrivateStore:
    def __init__(self):
        self.files = {}
        self.reads = []
        self.listings = []
        self.deletes = []

    def get(self, path):
        self.reads.append(path)
        return self.files.get(path)

    def exists(self, path):
        return path in self.files

    def put(self, path, body):
        if path in self.files:
            raise FileExistsError(path)
        self.files[path] = body

    def list(self, section, limit):
        self.listings.append(section)
        return sorted(p for p in self.files if p.startswith(cloud._prefix(section)))[:limit]

    def delete(self, paths):
        self.deletes.append(paths)
        for path in paths:
            del self.files[path]


def payloads(now):
    day = now.date().isoformat()
    timestamp = now.isoformat()
    market = {
        "as_of": timestamp, "indicators": [{"id": "spy", "label": "S&P 500", "unit": "usd",
            "value": 550, "as_of": day, "change": 1, "change_pct": .2, "history": [{"date": day, "value": 550}],
            "source": "Test feed", "source_url": "https://example.com/market", "note": None}],
        "sectors": [{"ticker": "XLK", "name": "Technology", "as_of": day, "day_pct": .5,
                     "previous_session": previous_trading_day(now.date()).isoformat(),
                     "month_pct": 2, "ytd_pct": 1, "source_url": "https://example.com/sector"}], "warnings": [],
    }
    earnings = {"fetched_at": timestamp, "end_date": (now.date() + timedelta(days=30)).isoformat(), "warnings": [],
                "events": [{"date": day, "symbol": "ABC", "company": "Issuer", "session": "Before open",
                            "source_url": "https://example.com/stock"}]}
    calendar = {"fetched_at": timestamp, "warnings": ["BLS currently lists releases through December."],
                "events": [{"date": day, "time_et": "08:30", "title": "Consumer Price Index", "source_url": "https://example.com/cpi"},
                           {"date": day, "time_et": None, "title": "FOMC policy decision", "source_url": "https://example.com/fomc"}]}
    return {"market": market, "calendar": calendar, "earnings": earnings}


@pytest.fixture
def deployed(monkeypatch):
    clock = SimpleNamespace(now=datetime(2026, 12, 10, 7, tzinfo=UTC))

    class Clock(datetime):
        @classmethod
        def now(cls, tz=UTC):
            return clock.now.astimezone(tz)

    store = PrivateStore()
    data = payloads(clock.now)
    monkeypatch.setattr(cloud, "datetime", Clock)
    monkeypatch.setattr(market_api, "datetime", Clock)
    monkeypatch.setattr(cloud, "_repair", None)
    monkeypatch.setattr(cloud, "_blobs", store)
    monkeypatch.setattr(cloud, "_fetch", lambda section, previous: data[section])
    # The fixture's small legacy publications have no put/call row. Stay offline
    # unless a test supplies a specific response from the supplementary feed.
    def offline(*, only):
        assert only == {PUT_CALL.id}
        return cloud.MarketSnapshot(as_of=clock.now, indicators=[_indicator(PUT_CALL, [])], sectors=[], warnings=[])

    monkeypatch.setattr(hosted_api, "market_service", lambda: SimpleNamespace(snapshot=offline))
    monkeypatch.setenv("BLOB_STORE_ID", "store_test")
    monkeypatch.setattr(cloud, "_memory", {})
    return clock, store, data


def snapshot_data(section):
    snapshot = cloud.read_snapshot(section)
    assert snapshot is not None
    return snapshot.model_dump(mode="json")


@pytest.mark.parametrize("compact", [True, False])
def test_legacy_publication_serves_put_call_on_first_request_without_rewriting_other_charts(
    deployed, monkeypatch, compact,
):
    clock, store, data = deployed
    clock.now = datetime(2026, 12, 24, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    assert cloud.refresh_snapshots()["status"] == "complete"
    if not compact:
        store.files.pop(cloud._key("summary", clock.now.date()))
    original = store.files.copy()
    cloud._memory.clear()
    days = [clock.now.date()]
    for _ in range(69):
        days.append(previous_trading_day(days[-1]))
    ratio = _indicator(PUT_CALL, [(day, .72) for day in reversed(days[1:])] + [(days[0], .61)])
    calls = []

    def supplement(*, only):
        calls.append(only)
        return cloud.MarketSnapshot(as_of=clock.now + timedelta(hours=3), indicators=[ratio], sectors=[], warnings=[])

    monkeypatch.setattr(hosted_api, "market_service", lambda: SimpleNamespace(snapshot=supplement))
    with TestClient(hosted_api.create_hosted_app(FastAPI())) as client:
        assert client.get("/api/market/history/spy").status_code == 200 and not calls
        brief = client.get("/api/market/summary").json()
        assert brief["partial_history"] == ["put_call"]
        assert brief["history_start"]["put_call"] == days[-1].isoformat()
        row = brief["indicators"][-1]
        assert (row["id"], row["value"], row["change"]) == ("put_call", .61, -.11)
        assert len(row["history"]) == 28
        full = client.get("/api/market/history/put_call")
        assert full.status_code == 200 and full.headers["x-market-snapshot"] == brief["as_of"]
        assert full.json() == ratio.model_dump(mode="json")
        assert client.get("/api/market").json()["indicators"][-1] == full.json()
        assert calls == [{"put_call"}] * 3
    assert store.files == original
    assert [s.id for s in cloud.read_snapshot("market").indicators] == ["spy"]


@pytest.mark.parametrize("size", [4, 70])
def test_existing_short_ratio_is_extended_without_rewriting_the_published_close(deployed, size):
    clock, store, data = deployed
    clock.now = datetime(2026, 12, 24, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    days = [clock.now.date()]
    for _ in range(size - 1):
        days.append(previous_trading_day(days[-1]))
    ratio = _indicator(PUT_CALL, [(d, .72) for d in reversed(days[1:])] + [(days[0], .65)])
    data["market"]["indicators"].append(ratio.model_dump(mode="json"))
    assert cloud.refresh_snapshots()["status"] == "complete"
    original = store.files.copy()
    cloud._memory.clear()
    with TestClient(hosted_api.create_hosted_app(FastAPI())) as client:
        brief = client.get("/api/market/summary").json()
        assert brief["partial_history"] == ["put_call"]
        assert brief["history_start"]["put_call"] == "1995-09-27"
        full = client.get("/api/market/history/put_call")
        assert full.headers["x-market-snapshot"] == brief["as_of"]
        chart = full.json()
        assert chart["history"][0] == {"date": "1995-09-27", "value": .79}
        assert chart["history"][-size:] == ratio.model_dump(mode="json")["history"]
        assert brief["indicators"][-1]["history"] == chart["history"][-28:]
        assert (chart["value"], chart["change"]) == (.65, -.07)
        assert client.get("/api/market").json()["indicators"][-1] == chart
    assert store.files == original


def test_put_call_keeps_published_history_across_cold_workers_and_late_reports(deployed, monkeypatch):
    clock, _, data = deployed
    today = clock.now.date()
    old = cloud.MarketSnapshot.model_validate(data["market"])
    old.indicators.append(_indicator(PUT_CALL, [(today - timedelta(days=2), .85)]))
    fresh = cloud.MarketSnapshot.model_validate(data["market"])
    fresh.indicators.append(_indicator(PUT_CALL, [(today, .88)]))
    combined = cloud._with_saved_indicators(fresh, old, today)
    ratio = combined.indicators[-1]
    assert len(ratio.history) == 2 and ratio.change is None
    assert cloud.pending_closes(combined, today, settle=True) == {"put_call"}

    fresh.indicators[-1] = _indicator(PUT_CALL, [(today - timedelta(days=1), .76), (today, .88)])
    monkeypatch.setattr(cloud, "market_service", lambda: SimpleNamespace(snapshot=lambda **_: fresh))
    repaired = cloud._update_closes(combined, clock.now, today, {"put_call"})
    ratio = repaired.indicators[-1]
    assert [p.value for p in ratio.history] == [.85, .76, .88]
    assert ratio.change == .12 and ratio.change_pct is None
    fresh.indicators[-1] = _indicator(PUT_CALL, [])
    fresh.warnings = ["Put/call ratio: data unavailable from Cboe."]
    assert cloud._market_usable(fresh, repaired)
    assert cloud._with_saved_indicators(fresh, repaired, today).indicators[-1] == ratio


def test_missing_sector_baseline_keeps_the_snapshot_and_repairs_only_the_missing_day(deployed, monkeypatch):
    clock, _, _ = deployed
    clock.now = datetime(2026, 12, 23, 23, tzinfo=UTC)
    day = clock.now.date()
    market = payloads(clock.now)["market"]
    technology = market["sectors"][0]
    energy = {**technology, "ticker": "XLE", "name": "Energy"}
    market["sectors"].append(energy)
    technology.pop("previous_session")  # Legacy snapshot with an unverified return.
    saved = cloud.MarketSnapshot.model_validate(market)
    assert saved.sectors[0].day_pct is None and saved.sectors[0].month_pct == 2
    assert cloud._market_usable(saved, None)
    assert not cloud.pending_closes(saved, day)
    pending = cloud.pending_closes(saved, day, settle=True)
    assert pending == {"sector_breadth"}

    technology.update(previous_session="2026-12-22", day_pct=1.26)
    energy.update(day_pct=9)
    fresh = cloud.MarketSnapshot.model_validate(market)
    monkeypatch.setattr(cloud, "market_service", lambda: SimpleNamespace(snapshot=lambda **_: fresh))
    updated = cloud._update_closes(saved, clock.now, day, pending)
    assert [row.day_pct for row in updated.sectors] == [1.26, .5]
    assert not cloud.pending_closes(updated, day, settle=True)
    assert cloud._market_usable(updated, saved)


def test_preclose_seed_and_postclose_publication_are_separate_and_idempotent(deployed):
    clock, store, data = deployed
    assert cloud.refresh_snapshots()["status"] == "complete"
    assert cloud._key("market", date(2026, 12, 9)) in store.files
    assert len(store.files) == 5
    assert set(cloud.refresh_snapshots()["sections"].values()) == {"already_saved"}
    assert snapshot_data("earnings")["events"][0]["symbol"] == "ABC"
    prior_reads = len(store.reads)
    assert snapshot_data("earnings")["refreshing"] is False
    assert len(store.reads) == prior_reads
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    data["market"]["indicators"][0]["value"] = 555
    data["market"]["indicators"][0]["history"][0]["value"] = 555
    assert cloud.refresh_snapshots()["status"] == "complete"
    assert len(store.files) == 10
    assert snapshot_data("market")["indicators"][0]["value"] == 555
    assert snapshot_data("earnings")["events"] == []
    assert [event["title"] for event in snapshot_data("calendar")["events"]] == ["FOMC policy decision"]
    for hour in (0, 22):
        assert cloud._slot(datetime(2026, 12, 14, hour, tzinfo=UTC)) == date(2026, 12, 11)
    assert cloud._slot(datetime(2026, 12, 12, 23, tzinfo=UTC)) == date(2026, 12, 11)


def test_overlay_advances_at_early_close_and_preserves_prices_during_outage(deployed, monkeypatch, tmp_path):
    clock, _, data = deployed
    clock.now = datetime(2026, 11, 25, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    assert cloud.refresh_snapshots()["status"] == "complete"
    service = MarketService(DiskCache(tmp_path))
    monkeypatch.setattr(cloud, "market_service", lambda: service)
    requests = []

    def download(info, *_):
        requests.append(info.symbol)
        if info.id != "spy" or requests.count("SPY") == 1:
            return []
        return [(date(2026, 11, 25), 550), (date(2026, 11, 27), 555)]

    monkeypatch.setattr(service, "_download", download)
    with TestClient(hosted_api.create_hosted_app(FastAPI())) as client:
        clock.now = datetime(2026, 11, 27, 18, 14, tzinfo=UTC)
        before = client.get("/api/market/summary").json()
        assert before["expected_session"] == "2026-11-27"
        assert before["indicators"][0]["as_of"] == "2026-11-25" and not requests
        clock.now += timedelta(minutes=1)
        assert client.get("/api/market/summary").json()["as_of"] == before["as_of"]
        assert client.get("/api/market/history/spy").json()["value"] == 550
        assert requests.count("SPY") == 1
        clock.now += timedelta(minutes=5)
        updated = client.get("/api/market/summary").json()
        assert updated["indicators"][0]["value"] == 555
        assert updated["sectors"] == before["sectors"]
        assert updated["as_of"] != before["as_of"]
        history = client.get("/api/market/history/spy")
        assert history.headers["x-market-snapshot"] == updated["as_of"]
        assert history.json()["history"][-1]["date"] == "2026-11-27"
        assert requests.count("SPY") == 2
        assert cloud.read_snapshot("market").indicators[0].value == 550


def test_daily_update_keeps_equity_highs_and_fills_an_interior_gap(deployed):
    clock, _, data = deployed
    clock.now = datetime(2026, 12, 22, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    prices = [(clock.now.date(), 730)]
    for i in range(1, 285):
        prices.append((previous_trading_day(prices[-1][0]), 730 + i))
    prices.reverse()
    quotes = [info for info in INDICATORS if info.id in {"spy", "qqq", "spx"}]
    data["market"]["indicators"] = [_indicator(info, prices) for info in quotes]
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"

    clock.now += timedelta(days=1)
    data.update(payloads(clock.now))
    # A shortened response also skips yesterday. A verified overlap lets us recover both.
    data["market"]["indicators"] = [
        _indicator(info, [prices[-2], (clock.now.date(), 740)]) for info in quotes
    ]
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    cloud._memory.clear()
    brief = snapshot_data("summary")
    for info in quotes:
        series = cloud.read_snapshot(info.id).indicators[0]
        assert [(p.date, p.value) for p in series.history] == [*prices, (clock.now.date(), 740)]
        assert series.change == 10
        assert brief["prior_highs"][info.id]["value"] == prices[0][1]


def test_incompatible_short_update_keeps_saved_equity_without_blocking_other_feeds(deployed):
    clock, _, data = deployed
    clock.now = datetime(2026, 12, 22, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    spy = data["market"]["indicators"][0]
    spy["history"].insert(0, {"date": "2026-12-21", "value": 580})
    data["market"]["indicators"].append({**spy, "id": "spx", "label": "SPX"})
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    clock.now += timedelta(days=1)
    data.update(payloads(clock.now))
    fresh = data["market"]["indicators"][0]
    fresh["history"].insert(0, {"date": spy["as_of"], "value": 275})
    data["market"]["indicators"].append({**fresh, "id": "spx", "label": "SPX"})
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    saved = snapshot_data("market")
    assert [s["history"] for s in saved["indicators"]] == [spy["history"], spy["history"]]
    assert saved["sectors"][0]["as_of"] == "2026-12-23"
    assert any(spy["as_of"] in note for note in saved["warnings"])


@pytest.mark.parametrize("name", ["spy", "qqq", "spx", "vix", "vxn"])
def test_settlement_recovers_prior_session_only_when_saved_close_matches(deployed, monkeypatch, name):
    clock, store, data = deployed
    clock.now = datetime(2026, 12, 23, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    info = next(info for info in INDICATORS if info.id == name)
    rows = [(date(2026, 12, 21), 731), (date(2026, 12, 23), 734)]
    series = _indicator(info, rows)
    if name == "spx":
        data["market"]["indicators"].append(series)
    else:
        data["market"]["indicators"] = [series]
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    saved = cloud.read_snapshot("market")
    original = store.files.copy()
    missing = date(2026, 12, 22)
    calls = []

    def snapshot(*, only, now, previous):
        calls.append(only)
        close = 735 if len(calls) == 1 else 734
        retry = _indicator(info, [(missing, 728), (rows[-1][0], close)])
        return cloud.MarketSnapshot(as_of=now, indicators=[retry], sectors=[], warnings=[])

    monkeypatch.setattr(cloud, "market_service", lambda: SimpleNamespace(snapshot=snapshot))
    monkeypatch.setattr(crypto, "refresh_crypto", lambda: "saved")
    assert cloud.current_market(saved) is saved and not calls
    clock.now = datetime(2026, 12, 24, 4, 15, tzinfo=UTC)
    assert cloud.refresh_snapshots(settle=True)["sections"]["market"] == "upstream_partial"
    assert store.files == original
    assert market_feeds(market_dates(saved), clock.now)[name + ".previous"] == {
        "as_of": rows[0][0], "status": "stale", "expected": missing,
    }
    assert cloud.refresh_snapshots(settle=True)["sections"]["market"] == "saved"
    assert calls == [{name}, {name}]
    assert all(store.files[path] == body for path, body in original.items())
    sections = ["market", "summary"]
    if name in cloud.CHARTS:
        sections.append(name)
    for section in sections:
        cloud._memory.clear()
        result = cloud.read_snapshot(section)
        recovered = next(s for s in result.indicators if s.id == name)
        assert [p.date.day for p in recovered.history] == [21, 22, 23]
        assert recovered.change == 6 and recovered.change_pct == round(100 * 6 / 728, 5)
        assert name + ".previous" not in market_feeds(market_dates(result), clock.now)


def test_overnight_job_updates_only_late_feeds_and_survives_cold_start(deployed, monkeypatch, tmp_path):
    clock, store, data = deployed
    clock.now = datetime(2026, 12, 18, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    market = data["market"]
    market["indicators"].extend([sentiment("2026-12-17"),
                                 {**market["indicators"][0], "id": "effr", "as_of": "2026-12-17"}])
    market["warnings"] = ["CNN Fear & Greed: latest source observation is dated 2026-12-17."]
    assert cloud.refresh_snapshots()["status"] == "complete"
    original = store.files.copy()
    service = MarketService(DiskCache(tmp_path))
    monkeypatch.setattr(cloud, "market_service", lambda: service)
    monkeypatch.setattr(crypto, "refresh_crypto", lambda: "saved")
    calls = []

    def download(info, *_):
        calls.append(info.id)
        return [(date(2026, 12, 17), 20, "extreme fear"), (date(2026, 12, 18), 36, "fear")]

    monkeypatch.setattr(service, "_download", download)
    clock.now = datetime(2026, 12, 19, 4, 15, tzinfo=UTC)
    result = cloud.refresh_snapshots(settle=True)
    assert result["status"] == "complete" and result["sections"]["market"] == "saved"
    assert cloud.refresh_snapshots(settle=True)["sections"]["market"] == "already_saved"
    assert all(store.files[key] == value for key, value in original.items())
    cloud._memory.clear()
    with TestClient(hosted_api.create_hosted_app(FastAPI())) as client:
        summary = client.get("/api/market/summary").json()
        assert summary["indicators"][1]["as_of"] == "2026-12-18"
        assert summary["indicators"][2]["as_of"] == "2026-12-17"
        assert not summary["warnings"]
        assert client.get("/api/market/history/fear_greed").json()["value"] == 36
    assert calls == ["fear_greed"]

    # A daily settlement must survive a later outage even without pending monthly releases.
    cloud._memory.clear()
    clock.now = datetime(2026, 12, 21, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    data["market"]["indicators"].extend([sentiment(), market["indicators"][2]])
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    saved = snapshot_data("market")["indicators"][1]
    assert (saved["as_of"], saved["value"]) == ("2026-12-18", 36)


@pytest.mark.parametrize("info,prior,latest", [
    (CAPE, date(2026, 11, 1), date(2026, 12, 1)),
    (MARGIN_DEBT, date(2026, 10, 31), date(2026, 11, 30)),
])
def test_overnight_monthly_release_reaches_dashboard_health_and_next_backup(
    deployed, monkeypatch, tmp_path, info, prior, latest
):
    from backend.hosted import health

    clock, store, data = deployed
    clock.now = datetime(2026, 12, 22, 23, 45, tzinfo=UTC)
    data.update(payloads(clock.now))
    market = data["market"]
    market["indicators"].append(_indicator(info, [(prior, 100)]).model_dump(mode="json"))
    market["warnings"] = [f"{info.label}: latest source observation is dated {prior}."]
    assert cloud.refresh_snapshots()["status"] == "complete"
    originals = store.files.copy()
    cache = DiskCache(tmp_path)
    cache.put_json("market", f"v1:{info.provider}:{info.symbol}", [(prior.isoformat(), 100)])
    service = MarketService(cache)
    monkeypatch.setattr(cloud, "market_service", lambda: service)
    monkeypatch.setattr(crypto, "refresh_crypto", lambda: "saved")
    monkeypatch.setattr(crypto, "_recent", lambda *_: None)
    calls = []

    def download(requested, *_):
        calls.append(requested.id)
        return [(latest, 110)]

    monkeypatch.setattr(service, "_download", download)
    with TestClient(hosted_api.create_hosted_app(FastAPI())) as client:
        before = client.get("/api/market/summary").json()
        assert before["stale_monthly"] == [info.id] and not calls
        assert before["refresh_at"] == "2026-12-23T00:05:00Z"
        clock.now = datetime(2026, 12, 23, 4, 5, tzinfo=UTC)
        assert cloud.refresh_snapshots(settle=True)["sections"]["market"] == "saved"
        assert cloud.refresh_snapshots(settle=True)["sections"]["market"] == "already_saved"
        assert store.files.keys() - originals.keys() == {cloud._key("settlement", date(2026, 12, 22))}
        assert all(store.files[k] == body for k, body in originals.items())
        for _ in range(2):
            after = client.get("/api/market/summary").json()
            assert "stale_monthly" not in after and not after["warnings"]
            assert after["indicators"][1]["value"] == 110
            assert after["as_of"] != before["as_of"]
            history = client.get("/api/market/history/" + info.id)
            assert history.headers["x-market-snapshot"] == after["as_of"]
            assert history.json()["change"] == 10
            assert health._publication(clock.now)[info.id]["status"] == "ok"
            cloud._memory.clear()
            monkeypatch.setattr(cloud, "_repair", None)
    assert calls == [info.id]

    # A cold worker with a provider outage must keep last night's recovery.
    clock.now = datetime(2026, 12, 23, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    data["market"]["indicators"].append(_indicator(info, []).model_dump(mode="json"))
    data["market"]["warnings"] = [f"{info.label}: data unavailable from {info.source}."]
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    assert snapshot_data("market")["indicators"][1]["as_of"] == str(latest)


def test_missing_cape_without_backup_keeps_prices_available_and_recovers_overnight(deployed, monkeypatch, tmp_path):
    clock, _, data = deployed
    clock.now = datetime(2026, 12, 25, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    market = data["market"]
    # The Christmas publication still has Thursday's final equity prices.
    spy = market["indicators"][0]
    spy["as_of"] = spy["history"][0]["date"] = market["sectors"][0]["as_of"] = "2026-12-24"
    market["sectors"][0]["previous_session"] = "2026-12-23"
    market["indicators"].append(_indicator(CAPE, []).model_dump(mode="json"))
    market["warnings"] = ["Shiller P/E: data unavailable from Robert Shiller via DataHub."]
    assert cloud.refresh_snapshots()["status"] == "complete"
    assert snapshot_data("summary")["indicators"][0]["value"] == 550
    service = MarketService(DiskCache(tmp_path))
    monkeypatch.setattr(cloud, "market_service", lambda: service)
    monkeypatch.setattr(crypto, "refresh_crypto", lambda: "saved")

    def download(info, *_):
        assert info == CAPE
        return [(date(2026, 12, 1), 38.33)]

    monkeypatch.setattr(service, "_download", download)
    clock.now = datetime(2026, 12, 26, 4, 20, tzinfo=UTC)
    assert cloud.refresh_snapshots(settle=True)["sections"]["market"] == "saved"
    cloud._memory.clear()
    summary = snapshot_data("summary")
    assert summary["indicators"][1]["value"] == 38.33
    assert not summary["warnings"]


def test_overnight_monthly_check_does_not_publish_an_unchanged_release(deployed, monkeypatch, tmp_path):
    clock, store, data = deployed
    clock.now = datetime(2026, 12, 4, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    market = data["market"]
    market["indicators"].append(_indicator(CAPE, [(date(2026, 12, 1), 38)]).model_dump(mode="json"))
    market["indicators"].append(_indicator(MARGIN_DEBT, [(date(2026, 10, 31), 100)]).model_dump(mode="json"))
    assert cloud.refresh_snapshots()["status"] == "complete"
    before = store.files.copy()
    clock.now = datetime(2026, 12, 5, 4, 15, tzinfo=UTC)
    monkeypatch.setattr(crypto, "refresh_crypto", lambda: "saved")
    service = MarketService(DiskCache(tmp_path))
    monkeypatch.setattr(cloud, "market_service", lambda: service)
    calls = []

    def download(info, *_):
        calls.append(info.id)
        return [(date(2026, 10, 31), 100)]

    monkeypatch.setattr(service, "_download", download)
    assert cloud.refresh_snapshots(settle=True)["status"] == "complete"
    assert store.files == before
    with TestClient(hosted_api.create_hosted_app(FastAPI())) as client:
        assert "stale_monthly" not in client.get("/api/market/summary").json()
        assert client.get("/api/market/history/margin_debt").json()["value"] == 100
    assert calls == ["margin_debt"]


@pytest.mark.parametrize("late_price", [False, True])
def test_secondary_feeds_finish_after_opening_prices_and_share_one_repair(deployed, monkeypatch, late_price):
    clock, store, data = deployed
    clock.now = datetime(2026, 12, 18, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    market = data["market"]
    spy = market["indicators"][0]
    if late_price:
        spy["as_of"] = spy["history"][0]["date"] = "2026-12-17"
    market["indicators"].append(sentiment("2026-12-17"))
    assert cloud.refresh_snapshots()["status"] == "complete"
    cloud._memory.clear()
    store.reads.clear()
    calls = []

    def refresh(*, only, now, previous):
        calls.append(only)
        updated = payloads(clock.now)["market"]
        latest = updated["indicators"][0] if only == {"spy"} else sentiment("2026-12-18")
        # Overlap the saved close so the two histories can be safely joined.
        latest["history"].insert(0, {**latest["history"][0], "date": "2026-12-17"})
        updated["indicators"] = [latest]
        updated["as_of"] = now
        return cloud.MarketSnapshot.model_validate(updated)

    monkeypatch.setattr(cloud, "market_service", lambda: SimpleNamespace(snapshot=refresh))
    brief = cloud.read_snapshot("summary")
    tasks = BackgroundTasks()
    first = cloud.current_market(brief, tasks)
    assert first.indicators[0].as_of == clock.now.date()
    assert first.indicators[1].as_of == date(2026, 12, 17)
    assert calls == ([{"spy"}] if late_price else [])
    if not late_price:
        assert store.reads == [cloud._key("summary", clock.now.date())]
    assert len(tasks.tasks) == 1
    concurrent = BackgroundTasks()
    cloud.current_market(brief, concurrent)
    asyncio.run(tasks())
    asyncio.run(concurrent())
    assert cloud.current_market(brief, BackgroundTasks()).indicators[1].as_of == clock.now.date()
    assert calls.count({"fear_greed"}) == 1
    assert cloud.read_snapshot("market").indicators[1].as_of == date(2026, 12, 17)


def test_inconsistent_chart_does_not_replace_verified_close(deployed):
    clock, store, data = deployed
    assert cloud.refresh_snapshots()["status"] == "complete"
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    data["market"]["indicators"][0]["value"] = 555
    assert cloud.refresh_snapshots()["sections"]["market"] == "upstream_partial"
    assert cloud._key("market", clock.now.date()) not in store.files
    assert cloud.read_snapshot("market").indicators[0].value == 550


def test_data_health_uses_published_dates_without_live_market_calls(deployed, monkeypatch):
    from backend.hosted import health

    clock, store, data = deployed
    clock.now = datetime(2026, 12, 18, 23, tzinfo=UTC)
    data.update(payloads(clock.now))
    data["market"]["indicators"].append(sentiment("2026-12-17"))
    assert cloud.refresh_snapshots()["status"] == "complete"
    store.files.pop(cloud._key("spy", clock.now.date()))
    clock.now += timedelta(hours=7)
    monkeypatch.setattr(health, "datetime", cloud.datetime)
    monkeypatch.setattr(crypto, "_recent", lambda *_: None)
    monkeypatch.setattr(health, "_pages", lambda _: {"pages": {"status": "ok"}})
    monkeypatch.setattr(cloud, "market_service", lambda: pytest.fail("Fetched live prices"))
    monkeypatch.setenv("CRON_SECRET", "health-test")
    with TestClient(hosted_api.create_hosted_app(FastAPI())) as client:
        before = store.reads.copy()
        assert client.get("/api/health/data").status_code == 401
        assert store.reads == before
        result = client.get("/api/health/data", headers={"Authorization": "Bearer health-test"})
    assert result.status_code == 200 and result.headers["cache-control"] == "private, no-store"
    report = result.json()
    assert report["status"] == "degraded"
    assert {"fear_greed", "file.spy", "btc", "qqq"} <= set(report["issues"])
    assert report["feeds"]["spy"] == {"as_of": "2026-12-18", "expected": "2026-12-18", "status": "ok"}
    assert report["feeds"]["fear_greed"]["status"] == "stale"
    assert report["feeds"]["XLK"]["status"] == "ok"
    assert "history" not in result.text and "health-test" not in result.text


def test_market_reuses_validated_histories_until_slot_changes_and_retries_missing_days(deployed, monkeypatch):
    clock, store, data = deployed
    monkeypatch.setattr(cloud, "time", SimpleNamespace(monotonic=lambda: clock.now.timestamp()))
    day = cloud._slot(clock.now)
    store.put(cloud._key("market", day), gzip.compress(json.dumps(data["market"]).encode()))
    first = cloud.read_snapshot("market")
    history = first.indicators[0].history
    first.warnings.append("Request only")
    first.indicators.clear()
    first.sectors.clear()
    clock.now += timedelta(hours=1)
    warm = cloud.read_snapshot("market")
    assert warm.indicators[0].history is history
    assert warm.warnings == [] and len(warm.sectors) == 1
    assert len(store.reads) == 1

    # The new slot is temporarily missing. The fallback warning belongs to
    # each response and must not accumulate on the saved model.
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    fallback = cloud.read_snapshot("market")
    assert fallback.warnings == [f"Showing the dashboard snapshot from {day}."]
    fallback.warnings.clear()
    assert cloud.read_snapshot("market").warnings == [f"Showing the dashboard snapshot from {day}."]
    data["market"]["indicators"][0]["value"] = 555
    store.put(cloud._key("market", cloud._slot(clock.now)), gzip.compress(json.dumps(data["market"]).encode()))
    clock.now += timedelta(minutes=6)
    current = cloud.read_snapshot("market")
    assert not current.warnings and current.indicators[0].value == 555


def test_cold_summary_reads_only_the_compact_snapshot_and_matches_history(deployed):
    clock, store, data = deployed
    market = data["market"]
    market["warnings"] = ["Note " + "x" * 8200]
    market["indicators"][0]["history"] = [
        {"date": (clock.now.date() - timedelta(days=i)).isoformat(), "value": 550 + i}
        for i in reversed(range(70))
    ]
    assert cloud.refresh_snapshots()["status"] == "complete"
    day = cloud._slot(clock.now)
    path = cloud._key("summary", day)
    published = json.loads(gzip.decompress(store.files[path]))
    assert "intraday_enabled" not in published and "refresh_at" not in published
    store.reads.clear()
    # A worker that already has today's histories needs no second download.
    warm = cloud.read_snapshot("summary")
    warm.prior_highs.clear()
    warm.partial_history.clear()
    assert cloud.read_snapshot("summary").model_dump(mode="json") == published
    assert store.reads == []
    cloud._memory.clear()
    with TestClient(hosted_api.create_hosted_app(FastAPI())) as client:
        response = client.get("/api/market/summary", headers={"Accept-Encoding": "gzip"})
        assert response.headers["content-encoding"] == "gzip"
        assert response.headers["cache-control"] == "private, no-store"
        brief = response.json()
        assert brief == {**published, "intraday_enabled": True, "expected_session": "2026-12-09",
                         "refresh_at": "2026-12-10T09:30:00-05:00"}
        assert brief["warnings"] == market["warnings"]
        assert brief["partial_history"] == ["spy"]
        assert brief["prior_highs"]["spy"] == market["indicators"][0]["history"][0]
        assert len(brief["indicators"][0]["history"]) == 63
        assert client.get("/api/market/summary").json() == brief
        assert not cloud.read_snapshot("summary").intraday_enabled
        assert store.reads == [path]
        full = client.get("/api/market/history/spy")
        assert full.headers["x-market-snapshot"] == brief["as_of"]
        assert len(full.json()["history"]) == 70
        assert store.reads == [path, cloud._key("spy", day)]


def test_only_major_charts_get_private_files_and_spx_still_repairs_on_demand(deployed, monkeypatch, tmp_path):
    clock, store, data = deployed
    spy = data["market"]["indicators"][0]
    data["market"]["indicators"].extend({**spy, "id": name} for name in ("qqq", "spx", "vix"))
    data["market"]["warnings"] = ["Source note"]
    assert cloud.refresh_snapshots()["status"] == "complete"
    day = cloud._slot(clock.now)
    charts = [cloud._key(name, day) for name in ("spy", "qqq", "spx")]
    assert {p for p in store.files if p.startswith(cloud._prefix("charts"))} == set(charts)
    assert store.listings.count("charts") == 1
    store.reads.clear()
    assert cloud.read_snapshot("qqq").indicators[0] is cloud.read_snapshot("market").indicators[1]
    assert store.reads == []
    cloud._memory.clear()
    service = MarketService(DiskCache(tmp_path))
    bar = Candle(clock.now.date(), 550, 546, 552, 544)
    monkeypatch.setattr(service, "_series", lambda *_: ([bar], None))
    monkeypatch.setattr(hosted_api, "market_service", lambda: service)
    with TestClient(hosted_api.create_hosted_app(FastAPI())) as client:
        for ticker in ("spy", "qqq", "spx"):
            response = client.get(f"/api/market/history/{ticker}")
            assert response.headers["x-market-snapshot"] == "2026-12-10T07:00:00Z"
            assert response.json()["id"] == ticker
            assert response.headers["cache-control"] == "private, no-store"
            assert cloud.read_snapshot(ticker).warnings == ["Source note"]
        assert response.json()["history"][0]["open"] == 546
        assert cloud.read_snapshot("spx").indicators[0].history[0].open is None
        assert store.reads == charts
        assert client.get("/api/market/history/vix").status_code == 200
        for unknown in ("unknown", "spx1", "SPY"):
            assert client.get(f"/api/market/history/{unknown}").status_code == 404
        assert store.reads == [*charts, cloud._key("market", day)]
        assert set(cloud._memory) == {"spy", "qqq", "spx", "market"}
        clock.now += timedelta(days=1)
        fallback = client.get("/api/market/history/spy")
        assert fallback.headers["x-market-snapshot"] == "2026-12-10T07:00:00Z"
        assert cloud.read_snapshot("market").warnings[-1] == f"Showing the dashboard snapshot from {day}."


@pytest.mark.parametrize("issue", ["missing", "corrupt", "slot", "ticker", "timestamp", "close"])
def test_invalid_chart_falls_back_to_full_publication(deployed, issue):
    clock, store, _ = deployed
    assert cloud.refresh_snapshots()["status"] == "complete"
    day = cloud._slot(clock.now)
    key = cloud._key("spy", day)
    body = json.loads(gzip.decompress(store.files.pop(key)))
    if issue == "corrupt":
        store.put(key, b"invalid")
    elif issue != "missing":
        if issue == "slot":
            body["slot"] = "2026-12-08"
        elif issue == "timestamp":
            body["as_of"] = "2026-12-10T06:59:00Z"
        elif issue == "ticker":
            body["indicators"][0]["id"] = "qqq"
        else:
            body["indicators"][0]["history"][0]["value"] = 10
        store.put(key, gzip.compress(json.dumps(body).encode()))
    cloud._memory.clear()
    store.reads.clear()
    with TestClient(hosted_api.create_hosted_app(FastAPI())) as client:
        brief = client.get("/api/market/summary").json()
        for _ in range(2):
            res = client.get("/api/market/history/spy")
            assert res.headers["x-market-snapshot"] == brief["as_of"]
            assert res.json() == brief["indicators"][0]
    assert store.reads == [cloud._key("summary", day), key, cloud._key("market", day)]


@pytest.mark.parametrize("failure", ["missing", "corrupt", "offline"])
def test_summary_failure_uses_current_full_market_instead_of_older_summary(deployed, monkeypatch, failure):
    clock, store, data = deployed
    monkeypatch.setattr(cloud, "_update_closes", lambda saved, *_: saved)
    assert cloud.refresh_snapshots()["status"] == "complete"
    cloud._memory.clear()
    assert cloud.read_snapshot("summary").indicators[0].value == 550
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    day = cloud._slot(clock.now)
    data["market"]["indicators"][0]["value"] = 555
    store.put(cloud._key("market", day), gzip.compress(json.dumps(data["market"]).encode()))
    path = cloud._key("summary", day)
    if failure == "corrupt":
        store.put(path, gzip.compress(b"{}"))
    elif failure == "offline":
        get = store.get

        def offline(key):
            if key == path:
                raise ConnectionError()
            return get(key)

        monkeypatch.setattr(store, "get", offline)
    with TestClient(hosted_api.create_hosted_app(FastAPI())) as client:
        brief = client.get("/api/market/summary").json()
        assert brief["indicators"][0]["value"] == 555 and not brief["warnings"]
        clock.now += timedelta(days=1)
        stale = client.get("/api/market/summary").json()
        assert stale["warnings"] == [f"Showing the dashboard snapshot from {day}."]


@pytest.mark.parametrize("failed", ["summary", "spy"])
def test_failed_view_write_preserves_other_views_and_full_publication(deployed, monkeypatch, failed):
    clock, store, _ = deployed
    day = cloud._slot(clock.now)
    put = store.put

    def fail_view(path, body):
        if path == cloud._key(failed, day):
            raise ConnectionError()
        put(path, body)

    monkeypatch.setattr(store, "put", fail_view)
    result = cloud.refresh_snapshots()
    assert result["status"] == "partial" and result["sections"]["market"] == "views_partial"
    for section in ("market", "summary", "spy"):
        assert (cloud._key(section, day) in store.files) == (section != failed)
    # A new worker can restore just the missing view without refetching any source.
    cloud._memory.clear()
    before = store.files.copy()
    monkeypatch.setattr(store, "put", put)
    monkeypatch.setattr(cloud, "_fetch", lambda *_: pytest.fail("Refetched an immutable snapshot"))
    monkeypatch.setattr(crypto, "refresh_crypto", lambda: "already_saved")
    assert cloud.refresh_snapshots(settle=True)["status"] == "complete"
    assert store.files.keys() - before.keys() == {cloud._key(failed, day)}
    assert all(store.files[k] == body for k, body in before.items())
    assert cloud.refresh_snapshots(settle=True)["status"] == "complete"
    assert cloud.read_snapshot(failed).as_of == clock.now


def test_market_upgrade_rebuilds_only_market_and_keeps_original_blobs(deployed):
    clock, store, data = deployed
    day = cloud._slot(clock.now)
    for section, body in data.items():
        version = "v3" if section == "market" else "v1"
        key = f"disclosed-dashboard/{version}/{section}/{date.max.toordinal() - day.toordinal():07}.json.gz"
        store.put(key, gzip.compress(json.dumps(body).encode()))
    originals = store.files.copy()
    assert cloud.read_snapshot("market") is None
    data["market"]["indicators"][0]["history"][0].update(open=546, high=552, low=544)
    assert cloud.refresh_snapshots()["sections"] == {
        "market": "saved", "calendar": "already_saved", "earnings": "already_saved",
    }
    assert all(store.files[path] == body for path, body in originals.items())
    cloud._memory.clear()
    assert snapshot_data("market")["indicators"][0]["history"][0]["open"] == 546


def test_partial_results_keep_last_good_slots(deployed):
    clock, store, data = deployed
    assert cloud.refresh_snapshots()["status"] == "complete"
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    data["market"]["sectors"][0]["as_of"] = "2026-11-01"
    data["earnings"]["warnings"] = ["Yahoo Finance could not verify report dates."]
    data["calendar"]["warnings"] = ["BLS calendar unavailable.", "Federal Reserve calendar is currently unavailable."]
    assert set(cloud.refresh_snapshots()["sections"].values()) == {"upstream_partial"}
    assert len(store.files) == 5
    assert snapshot_data("market")["sectors"][0]["as_of"] == "2026-12-10"
    assert any("snapshot from" in message for message in snapshot_data("earnings")["warnings"])
    assert cloud.read_snapshot("puts") is None
    assert all("puts" not in path for path in store.files)


def test_informational_warnings_are_usable(deployed):
    _, _, data = deployed
    data["market"]["warnings"] = ["Latest published Shiller observation is dated last month."]
    data["earnings"]["warnings"] = ["EarningsNxt reached its calendar limit. Some reports may be missing."]
    assert cloud.refresh_snapshots()["status"] == "complete"


def test_new_slot_rejects_older_market_and_shorter_earnings_coverage(deployed):
    clock, _, data = deployed
    assert cloud.refresh_snapshots()["status"] == "complete"
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    data["market"]["as_of"] = "2026-12-10T06:59:59Z"
    data["earnings"].update(fetched_at=clock.now.isoformat(), end_date="2027-01-08")
    sections = cloud.refresh_snapshots()["sections"]
    assert sections["market"] == sections["earnings"] == "upstream_partial"
    assert snapshot_data("earnings")["end_date"] == "2027-01-09"


@pytest.mark.parametrize("bad", [b"invalid", gzip.compress(b"truncated")[:-5], gzip.compress(b'{"events":[]}')])
@pytest.mark.parametrize("section", ["market", "calendar", "earnings"])
def test_corrupt_snapshot_does_not_mask_previous_verified_day(deployed, section, bad):
    clock, store, _ = deployed
    assert cloud.refresh_snapshots()["status"] == "complete"
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    store.put(cloud._key(section, clock.now.date()), bad)
    cloud._memory.clear()
    previous = snapshot_data(section)
    assert any("snapshot from 2026-12-09" in w for w in previous["warnings"])


def test_elapsed_row_with_new_stamp_does_not_erase_previous_future_schedule(deployed):
    clock, _, data = deployed
    title = "Producer Price Index"
    saved_at = clock.now
    ppi = {**data["calendar"]["events"][0], "title": title, "date": "2027-01-14"}
    gdp = {**ppi, "title": "GDP", "date": "2027-01-28"}
    data["calendar"].update(events=[ppi, gdp], warnings=[])
    assert cloud.refresh_snapshots()["sections"]["calendar"] == "saved"
    clock.now = datetime(2026, 12, 15, 23, tzinfo=UTC)
    changed = {**gdp, "date": "2027-01-29"}
    data["calendar"].update(events=[{**ppi, "date": "2026-12-15"}, changed],
                            fetched_at=clock.now.isoformat(), release_fetched_at={title: clock.now.isoformat()})
    assert cloud.refresh_snapshots()["sections"]["calendar"] == "saved"
    result = snapshot_data("calendar")
    assert result["events"] == [ppi, changed]
    assert datetime.fromisoformat(result["release_fetched_at"][title]) == saved_at
    assert title in result["unavailable_releases"]


def sentiment(day=None):
    score = 20 if day else None
    rating = "extreme fear" if day else None
    return {"id": "fear_greed", "label": "CNN Fear & Greed", "unit": "index",
            "value": score, "as_of": day, "rating": rating, "change": None, "change_pct": None,
            "history": [{"date": day, "value": score, "rating": rating}] if day else [],
            "source": "CNN", "source_url": "https://www.cnn.com/markets/fear-and-greed", "note": None}


@pytest.mark.parametrize("incoming", [None, "2026-12-08"])
def test_market_keeps_new_closes_and_recent_sentiment_during_a_cnn_outage(deployed, incoming):
    clock, _, data = deployed
    market = data["market"]
    market["indicators"].append(sentiment("2026-12-09"))
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    warning = "CNN Fear & Greed: " + ("source returned an older session." if incoming else "data unavailable.")
    market["warnings"] = [warning]
    market["indicators"][0]["value"] = 555
    market["indicators"][0]["history"][-1]["value"] = 555
    market["indicators"][1] = sentiment(incoming)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    cloud._memory.clear()
    updated = snapshot_data("market")
    spy, saved = updated["indicators"]
    assert spy["value"] == 555 and saved["as_of"] == "2026-12-09"
    assert saved["value"] == 20 and saved["rating"] == "extreme fear"
    assert saved["history"] == sentiment("2026-12-09")["history"]
    assert warning in updated["warnings"] and any("2026-12-09" in w for w in updated["warnings"])

    # Republishing a prior reading must not reset its seven-day lifetime.
    clock.now = datetime(2026, 12, 16, 23, tzinfo=UTC)
    market["indicators"][1] = sentiment()
    market["warnings"] = ["CNN Fear & Greed: data unavailable."]
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    assert snapshot_data("market")["indicators"][1]["as_of"] == "2026-12-09"
    clock.now += timedelta(days=1)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    assert snapshot_data("market")["indicators"][1]["value"] is None
    clock.now += timedelta(days=1)
    market["indicators"][1] = sentiment("2026-12-18")
    market["warnings"].clear()
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    recovered = snapshot_data("market")
    assert recovered["indicators"][1]["as_of"] == "2026-12-18" and not recovered["warnings"]


def test_daily_refresh_keeps_spx_ranges_only_on_identical_closes(deployed):
    clock, _, data = deployed
    market = data["market"]
    first = {"date": "2026-12-08", "value": 100, "open": 99, "high": 103, "low": 98}
    earlier = {**first, "date": "2026-12-07"}
    second = {**first, "date": "2026-12-09"}
    spx = {**market["indicators"][0], "id": "spx", "value": 100, "as_of": second["date"],
           "history": [earlier, first, second]}
    market["indicators"].append(spx)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    revised = {"date": second["date"], "value": 101}
    latest = {**first, "date": "2026-12-10", "value": 102}
    spx.update(history=[{"date": first["date"], "value": 100}, revised, latest], as_of=latest["date"], value=102)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    assert snapshot_data("market")["indicators"][1]["history"] == [earlier, first, revised, latest]


@pytest.mark.parametrize(("info", "day", "value", "limit"), [
    (SPX, "2026-12-09", 5500, 7),
    (CAPE, "2026-12-01", 38.33, 70),
    (MARGIN_DEBT, "2026-11-30", 1_360_714_000_000, 70),
], ids=["spx", "cape", "margin_debt"])
def test_optional_feed_outage_keeps_equities_fresh_until_saved_reading_expires(deployed, info, day, value, limit):
    clock, _, data = deployed
    market = data["market"]
    point = {"date": day, "value": value}
    reading = {**market["indicators"][0], "id": info.id, "label": info.label, "unit": info.unit,
               "as_of": day, "value": value, "history": [point]}
    market["indicators"].append(reading)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    market["warnings"] = [f"{info.label}: data unavailable from {info.source}."]
    market["indicators"][1] = {**reading, "as_of": None, "value": None, "history": []}
    market["indicators"][0]["value"] = 555
    market["indicators"][0]["history"][-1]["value"] = 555
    clock.now = datetime.fromisoformat(f"{day}T23:00:00Z") + timedelta(days=limit)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    spy, saved = snapshot_data("market")["indicators"]
    assert spy["value"] == 555 and saved["as_of"] == day and saved["history"] == [point]
    clock.now += timedelta(days=1)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    assert snapshot_data("market")["indicators"][1]["value"] is None


def test_retired_feeds_in_old_snapshots_do_not_block_publication(deployed):
    clock, store, data = deployed
    market = data["market"]
    retired = {**market["indicators"][0], "id": "retired", "label": "Retired"}
    old = {**market, "indicators": [*market["indicators"], retired],
           "warnings": ["Retired: data unavailable.", "Other warning."]}
    day = cloud._slot(clock.now)
    store.put(cloud._key("market", day), gzip.compress(json.dumps(old).encode()))
    brief = {**old, "partial_history": ["spy", "retired"], "prior_highs": {}}
    store.put(cloud._key("summary", day), gzip.compress(json.dumps(brief).encode()))
    summary = snapshot_data("summary")
    assert summary["partial_history"] == ["spy"]
    assert summary["warnings"] == ["Other warning."]
    assert summary["indicators"] == snapshot_data("market")["indicators"] == market["indicators"]

    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    assert snapshot_data("market")["indicators"] == market["indicators"]


def test_optional_sentiment_never_weakens_market_health_checks(deployed):
    _, _, data = deployed
    market = data["market"]
    previous = cloud.MarketSnapshot.model_validate(
        {**market, "indicators": [*market["indicators"], sentiment("2026-12-09")]}
    )

    def usable():
        return cloud._market_usable(cloud.MarketSnapshot.model_validate(market), previous)

    market["warnings"] = ["CNN Fear & Greed: data unavailable."]
    assert usable()
    spy, = market["indicators"]
    market["indicators"].append(sentiment())
    assert usable()
    market["warnings"].append("S&P 500: data unavailable from Yahoo Finance.")
    assert not usable()
    market["warnings"].pop()
    for required in ([], [{**spy, "value": None}], [{**spy, "as_of": "2026-12-08"}], [spy, spy]):
        market["indicators"] = [*required, sentiment()]
        assert not usable()


def test_retired_snapshots_are_never_read_or_refreshed(deployed):
    clock, store, _ = deployed
    path = cloud._key("retired", cloud._slot(clock.now))
    store.files[path] = b"old payload"
    assert cloud.read_snapshot("retired") is None
    assert set(cloud.refresh_snapshots()["sections"]) == {"market", "calendar", "earnings"}
    assert path not in store.reads


def test_calendar_merges_fresh_fed_with_upcoming_verified_bls_across_runs(deployed):
    clock, _, data = deployed
    original = data["calendar"]
    cpi, fed = original["events"]
    cpi["date"] = "2026-12-14"
    fed["date"] = "2027-01-27"
    jobs = {**cpi, "title": "Employment Situation", "date": "2026-12-10", "source_url": "https://example.com/jobs"}
    original["events"].append(jobs)
    assert cloud.refresh_snapshots()["sections"]["calendar"] == "saved"
    for day, fed_day in [(10, "2027-01-28"), (11, "2027-01-29"), (14, "2027-01-26")]:
        clock.now = datetime(2026, 12, day, 23, tzinfo=UTC)
        stamp = clock.now.isoformat()
        data["calendar"] = {
            "events": [{**fed, "date": fed_day}],
            "fetched_at": stamp, "source_fetched_at": {"Federal Reserve": stamp},
            "unavailable_sources": ["BLS"], "warnings": ["BLS calendar is currently unavailable."],
        }
        assert cloud.refresh_snapshots()["sections"]["calendar"] == "saved"
        updated = snapshot_data("calendar")
        assert updated["warnings"][0] == "BLS calendar is currently unavailable."
        assert updated["events"][-1]["date"] == fed_day
        if day < 14:
            assert updated["events"] == [cpi, {**fed, "date": fed_day}]
            assert datetime.fromisoformat(updated["source_fetched_at"]["BLS"]) == datetime(2026, 12, 10, 7, tzinfo=UTC)
            assert any("verified on 2026-12-10" in text for text in updated["warnings"])
        else:
            assert updated["events"] == [{**fed, "date": fed_day}]
            assert "BLS" not in updated["source_fetched_at"]
            assert datetime.fromisoformat(updated["fetched_at"]) == clock.now
            assert not any("verified on" in text for text in updated["warnings"])
    # A fresh revised BLS schedule takes precedence and clears outage notes.
    clock.now = datetime(2026, 12, 15, 23, tzinfo=UTC)
    data["calendar"] = {**original, "events": [{**cpi, "date": "2027-01-12"}, fed], "fetched_at": clock.now.isoformat()}
    assert cloud.refresh_snapshots()["sections"]["calendar"] == "saved"
    recovered = snapshot_data("calendar")
    assert recovered["events"][0]["date"] == "2027-01-12" and recovered["unavailable_sources"] == []
    assert all("unavailable" not in warning for warning in recovered["warnings"])


def test_calendar_preserves_all_release_types_and_recovers_one_provider(deployed):
    clock, _, data = deployed
    titles = {title for group in cloud.CALENDAR_GROUPS.values() for title in group}
    assert {"Producer Price Index", "GDP", "PCE inflation", "Retail sales", "Initial jobless claims"} <= titles
    rows = [{**data["calendar"]["events"][0], "title": title, "date": "2027-01-05"} for title in titles]
    data["calendar"].update(events=rows, warnings=[])
    assert cloud.refresh_snapshots()["sections"]["calendar"] == "saved"
    assert {row["title"] for row in snapshot_data("calendar")["events"]} == titles
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    data["calendar"].update(fetched_at=clock.now.isoformat(), unavailable_sources=["BEA"],
                            events=[row for row in rows if row["title"] not in cloud.CALENDAR_GROUPS["BEA"]])
    assert cloud.refresh_snapshots()["sections"]["calendar"] == "saved"
    snapshot = snapshot_data("calendar")
    assert {row["title"] for row in snapshot["events"]} == titles
    assert any("GDP" in warning and "verified on" in warning for warning in snapshot["warnings"])


def test_partial_provider_failure_preserves_pce_without_reverting_fresh_gdp(deployed):
    clock, _, data = deployed
    template = data["calendar"]["events"][0]
    gdp = {**template, "title": "GDP", "date": "2027-01-28"}
    pce = {**template, "title": "PCE inflation", "date": "2027-01-28"}
    original = clock.now
    data["calendar"].update(events=[gdp, pce], warnings=[])
    assert cloud.refresh_snapshots()["sections"]["calendar"] == "saved"
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    changed = {**gdp, "date": "2027-01-29"}
    data["calendar"].update(events=[changed], fetched_at=clock.now.isoformat(),
                            unavailable_sources=["BEA"], unavailable_releases=["PCE inflation"])
    assert cloud.refresh_snapshots()["sections"]["calendar"] == "saved"
    calendar = snapshot_data("calendar")
    assert calendar["events"] == [pce, changed]
    assert datetime.fromisoformat(calendar["release_fetched_at"]["GDP"]) == clock.now
    assert datetime.fromisoformat(calendar["release_fetched_at"]["PCE inflation"]) == original


def test_cold_storage_failure_falls_back_without_running_upstream_and_retention_is_bounded(deployed, monkeypatch):
    clock, store, data = deployed
    for day in (7, 8, 9, 10, 11):
        clock.now = datetime(2026, 12, day, 23, tzinfo=UTC)
        data.update(payloads(clock.now))
        spy = data["market"]["indicators"][0]
        data["market"]["indicators"].extend({**spy, "id": name} for name in ("qqq", "spx"))
        assert cloud.refresh_snapshots()["status"] == "complete"
    assert store.listings.count("charts") == 5
    assert [len(batch) for batch in store.deletes if batch[0].startswith(cloud._prefix("charts"))] == [3, 3]
    assert all(len(store.list(section, 8)) == 3 for section in (*cloud.MODELS, "summary", *cloud.CHARTS))
    assert all(json.loads(gzip.decompress(body)) for body in store.files.values())
    cloud._memory.clear()
    monkeypatch.setattr(store, "get", lambda path: (_ for _ in ()).throw(ConnectionError()))
    assert cloud.read_snapshot("market") is None
    monkeypatch.setattr(cloud, "_configured", lambda: False)
    assert cloud.refresh_snapshots()["status"] == "unconfigured"


def test_slow_workers_do_not_block_the_cron_response(deployed, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(cloud, "REFRESH_SECONDS", .03)
    monkeypatch.setattr(cloud, "_fetch", lambda section, previous: release.wait(2))
    try:
        assert set(cloud.refresh_snapshots()["sections"].values()) == {"timeout"}
        assert cloud.refresh_snapshots()["status"] == "busy"
    finally:
        release.set()
        cloud.wait(list(cloud._running.values()), timeout=2)


def test_official_blob_sdk_sends_scoped_oidc_and_immutable_private_upload(monkeypatch):
    import httpx2
    from vercel import api as vercel_api
    from vercel import oidc

    path = cloud._key("market", date(2026, 12, 10))
    address = "https://example.private.blob.vercel-storage.com/" + path
    client = cloud._PrivateBlobs()
    calls = []
    monkeypatch.setenv("BLOB_STORE_ID", "store_example")
    monkeypatch.setattr(oidc, "get_vercel_oidc_token_sync", lambda: "local-test-token")

    def transport(request):
        calls.append(request.method)
        assert request.headers["authorization"] == "Bearer local-test-token"
        assert request.headers["x-vercel-blob-store-id"] == "example"
        if "url" in request.url.params:
            assert request.url.params["url"] == path
            if "PUT" not in calls:
                return httpx2.Response(404, json={"error": {"code": "not_found"}})
            return httpx2.Response(200, json={
                "url": address, "downloadUrl": address, "pathname": path, "size": 10, "etag": "test",
                "uploadedAt": "2026-12-10T23:15:00Z", "contentType": "application/gzip",
                "contentDisposition": "attachment", "cacheControl": "max-age=86400",
            })
        if request.method == "GET":
            assert str(request.url) == address
            if len(calls) == 1:
                return httpx2.Response(404)
            return httpx2.Response(200, content=b"test bytes")
        assert request.url.params["pathname"] == path
        assert request.headers["x-vercel-blob-access"] == "private"
        assert request.headers["x-allow-overwrite"] == request.headers["x-add-random-suffix"] == "0"
        assert request.content == b"test bytes"
        return httpx2.Response(200, json={"url": address, "downloadUrl": address, "pathname": path,
                               "contentType": "application/gzip", "contentDisposition": "attachment", "etag": "test"})

    with vercel_api.session(httpx_client_factory=lambda: httpx2.Client(transport=httpx2.MockTransport(transport))):
        assert client.get(path) is None
        assert not client.exists(path)
        client.put(path, b"test bytes")
        assert client.exists(path)
        assert client.get(path) == b"test bytes"
    assert calls == ["GET", "GET", "PUT", "GET", "GET"]


@pytest.fixture
def crypto_feeds(deployed, monkeypatch):
    from backend.market.indicators import FEAR_GREED, _equity, _indicator

    clock, store, _ = deployed
    clock.now = datetime(2026, 12, 19, 4, tzinfo=UTC)  # Saturday, after UTC rollover
    monkeypatch.setattr(crypto, "datetime", cloud.datetime)
    monkeypatch.setattr(crypto, "BTC_START", clock.now.date() - timedelta(days=1))

    def prices(cache, *, now):
        return _indicator(_equity("BTC", "Bitcoin"), [
            Candle(now.date() - timedelta(days=1), 100, 98, 102, 95),
            Candle(now.date(), 108, 100, 110, 99),
        ])

    def sentiment(cache, *, now):
        score = _indicator(FEAR_GREED, [(now.date(), 35, "fear")])
        return score.model_copy(update={"id": "crypto_fear_greed"})

    monkeypatch.setattr(crypto, "bitcoin", prices)
    monkeypatch.setattr(crypto, "crypto_sentiment", sentiment)
    crypto._recent.cache_clear()
    yield clock, store, prices(None, now=clock.now), sentiment(None, now=clock.now)
    crypto._recent.cache_clear()


def test_crypto_day_is_immutable_excludes_spot_and_retains_only_three_days(crypto_feeds):
    clock, store, _, score = crypto_feeds
    for _ in range(4):
        assert crypto.refresh_crypto() == "saved"
        assert crypto.refresh_crypto() == "already_saved"
        saved = crypto._read(clock.now.date())
        prices, sentiment = saved.indicators
        assert prices.value is prices.change is prices.change_pct is None
        assert len(prices.history) == 1 and prices.history[-1].value == 100
        assert prices.history[-1].date == clock.now.date() - timedelta(days=1)
        assert sentiment.as_of == clock.now.date() and sentiment.value == 35
        clock.now += timedelta(days=1)
    assert len(store.files) == 3 and len(store.deletes) == 1
    assert not crypto._read(score.as_of)


def test_hosted_crypto_reads_backup_only_to_repair_missing_or_lagging_feeds(crypto_feeds, monkeypatch):
    clock, store, btc, score = crypto_feeds
    assert crypto.refresh_crypto() == "saved"
    store.reads.clear()
    app = hosted_api.create_hosted_app(FastAPI())
    with TestClient(app) as client:
        monkeypatch.setattr(market_api, "bitcoin", lambda cache: btc)
        monkeypatch.setattr(market_api, "crypto_sentiment", lambda cache: score)
        assert client.get("/api/crypto/btc").json()["series"]["value"] == 108
        assert client.get("/api/crypto/crypto_fear_greed/history").json()["value"] == 35
        assert not store.reads
        # A spot request that crossed UTC midnight is no longer current.
        previous = btc.model_copy(update={"history": btc.history[:1], "as_of": btc.history[0].date})
        assert crypto.fallback(previous).value is None
        btc.history.pop(0)
        repaired = client.get("/api/crypto/btc/history").json()
        assert repaired["value"] == 108 and len(repaired["history"]) == 2
        score.as_of -= timedelta(days=1)
        assert client.get("/api/crypto/crypto_fear_greed").json()["series"]["as_of"] == "2026-12-19"
        btc.history.clear()
        btc.as_of = btc.value = None
        restored = client.get("/api/crypto/btc").json()["series"]
        assert restored["value"] is None and restored["as_of"] == "2026-12-18"
        assert len(store.reads) == 1
        clock.now += timedelta(days=3)
        assert crypto.fallback(btc) is btc


def test_crypto_does_not_publish_stale_or_invalid_data(crypto_feeds, monkeypatch):
    clock, store, btc, _ = crypto_feeds
    monkeypatch.setattr(crypto, "bitcoin", lambda *args, **kwargs: btc)
    btc.history[0].high = 50
    assert crypto.refresh_crypto() == "incomplete"
    btc.history[0].high = 102
    clock.now += timedelta(days=2)
    assert crypto.refresh_crypto() == "incomplete"
    assert not store.files
