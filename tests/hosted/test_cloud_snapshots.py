import gzip
import json
import threading
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.hosted import snapshots as cloud


class PrivateStore:
    def __init__(self):
        self.files = {}
        self.reads = []

    def get(self, path):
        self.reads.append(path)
        return self.files.get(path)

    def put(self, path, body):
        if path in self.files:
            raise FileExistsError(path)
        self.files[path] = body

    def list(self, section, limit):
        return sorted(p for p in self.files if p.startswith(cloud._prefix(section)))[:limit]

    def delete(self, paths):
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
    monkeypatch.setattr(cloud, "_blobs", store)
    monkeypatch.setattr(cloud, "_fetch", lambda section: data[section])
    monkeypatch.setenv("BLOB_STORE_ID", "store_test")
    monkeypatch.setattr(cloud, "_memory", {})
    return clock, store, data


def snapshot_data(section):
    snapshot = cloud.read_snapshot(section)
    assert snapshot is not None
    return snapshot.model_dump(mode="json")


def test_preclose_seed_and_postclose_publication_are_separate_and_idempotent(deployed):
    clock, store, data = deployed
    assert cloud.refresh_snapshots()["status"] == "complete"
    assert cloud._key("market", date(2026, 12, 9)) in store.files
    assert len(store.files) == 3
    assert set(cloud.refresh_snapshots()["sections"].values()) == {"already_saved"}
    assert snapshot_data("earnings")["events"][0]["symbol"] == "ABC"
    prior_reads = len(store.reads)
    assert snapshot_data("earnings")["refreshing"] is False
    assert len(store.reads) == prior_reads
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    data["market"]["indicators"][0]["value"] = 555
    assert cloud.refresh_snapshots()["status"] == "complete"
    assert len(store.files) == 6
    assert snapshot_data("market")["indicators"][0]["value"] == 555
    assert snapshot_data("earnings")["events"] == []
    assert [event["title"] for event in snapshot_data("calendar")["events"]] == ["FOMC policy decision"]
    for hour in (0, 22):
        assert cloud._slot(datetime(2026, 12, 14, hour, tzinfo=UTC)) == date(2026, 12, 11)
    assert cloud._slot(datetime(2026, 12, 12, 23, tzinfo=UTC)) == date(2026, 12, 11)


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
    assert len(store.files) == 3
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


@pytest.mark.parametrize("info", [cloud.SPX, cloud.FORWARD_PE], ids=lambda info: info.id)
def test_daily_indicator_outage_keeps_equities_fresh_and_expires_after_seven_days(deployed, info):
    clock, _, data = deployed
    market = data["market"]
    reading = {**market["indicators"][0], "id": info.id, "label": info.label, "unit": info.unit, "as_of": "2026-12-09"}
    market["indicators"].append(reading)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    market["warnings"] = [f"{info.label}: data unavailable from {info.source}."]
    market["indicators"][1] = {**reading, "as_of": None, "value": None, "history": []}
    market["indicators"][0]["value"] = 555
    clock.now = datetime(2026, 12, 16, 23, tzinfo=UTC)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    spy, saved = snapshot_data("market")["indicators"]
    assert spy["value"] == 555 and saved["as_of"] == "2026-12-09"
    clock.now += timedelta(days=1)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    assert snapshot_data("market")["indicators"][1]["value"] is None


def test_forward_pe_keeps_earlier_estimates_on_a_short_refresh(deployed):
    clock, _, data = deployed
    market = data["market"]
    credit = {"_attribution": cloud.FORWARD_PE.source}
    first = {"date": "2026-12-10", "value": 16.47}
    latest = {"date": "2026-12-11", "value": 16.58}
    pe = {**market["indicators"][0], "id": "forward_pe", "label": "Forward P/E", "unit": "multiple",
          "value": first["value"], "history": [first], "attribution": credit}
    market["indicators"].append(pe)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    clock.now = datetime(2026, 12, 11, 23, tzinfo=UTC)
    pe.update(value=latest["value"], as_of=latest["date"], history=[latest], change=None)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    saved = snapshot_data("market")["indicators"][1]
    assert saved["history"] == [first, latest] and saved["change"] == .11
    assert saved["attribution"] == credit


def test_finra_outage_keeps_equities_fresh_and_only_carries_recent_balances(deployed):
    clock, _, data = deployed
    market = data["market"]
    point = {"date": "2026-11-30", "value": 1_360_714_000_000}
    debt = {**market["indicators"][0], "id": "margin_debt", "label": "Margin debt",
            "value": point["value"], "as_of": point["date"], "history": [point]}
    market["indicators"].append(debt)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    market["warnings"] = ["Margin debt: data unavailable from FINRA."]
    market["indicators"][0]["value"] = 555
    market["indicators"][1] = {**debt, "as_of": None, "value": None, "history": []}
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    spy, saved = snapshot_data("market")["indicators"]
    assert spy["value"] == 555 and saved["history"] == [point]
    clock.now = datetime(2027, 2, 9, 23, tzinfo=UTC)
    assert cloud.refresh_snapshots()["sections"]["market"] == "saved"
    assert snapshot_data("market")["indicators"][1]["value"] is None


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
        assert cloud.refresh_snapshots()["status"] == "complete"
    assert len(store.files) == 3 * len(cloud.MODELS)
    assert all(json.loads(gzip.decompress(body)) for body in store.files.values())
    cloud._memory.clear()
    monkeypatch.setattr(store, "get", lambda path: (_ for _ in ()).throw(ConnectionError()))
    assert cloud.read_snapshot("market") is None
    monkeypatch.setattr(cloud, "_configured", lambda: False)
    assert cloud.refresh_snapshots()["status"] == "unconfigured"


def test_slow_workers_do_not_block_the_cron_response(deployed, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(cloud, "REFRESH_SECONDS", .03)
    monkeypatch.setattr(cloud, "_fetch", lambda section: release.wait(2))
    try:
        assert set(cloud.refresh_snapshots()["sections"].values()) == {"timeout"}
        assert cloud.refresh_snapshots()["status"] == "busy"
    finally:
        release.set()
        cloud.wait(list(cloud._running.values()), timeout=2)


def test_official_blob_sdk_sends_scoped_oidc_and_immutable_private_upload(monkeypatch):
    vercel_api = pytest.importorskip("vercel.api")
    import httpx2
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
        client.put(path, b"test bytes")
        assert client.get(path) == b"test bytes"
    assert calls == ["GET", "PUT", "GET"]
