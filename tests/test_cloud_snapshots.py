import gzip
import json
import threading
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

from quantdesk import cloud_snapshots as cloud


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
        return sorted(p for p in self.files if p.startswith(f"{cloud.PREFIX}/{section}/"))[:limit]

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
    row = {"id": "1", "ticker": "ABC", "company_name": "Issuer", "cik": "01", "accession_number": "01",
           "filing_url": "https://www.sec.gov/Archives/test", "form": "4", "filing_date": day,
           "code": "P", "side": "purchase", "transaction_date_start": day, "transaction_date_end": day,
           "insider_name": "Test", "role": "Director", "transaction_count": 1, "cluster_size": 1}
    discover = {"fetched_at": timestamp, "side": "both", "official_filing_date": day, "feed_pages_loaded": 1,
                "entries_seen": 2, "unique_filings_found": 1, "filings_considered": 1, "filings_loaded": 1,
                "filings_failed": 0, "scope_complete": False, "latest_prefix_complete": True,
                "stop_reason": "limit_satisfied", "items_truncated": True, "items": [row]}
    return {"market": market, "calendar": calendar, "earnings": earnings, "discover": discover}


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
    monkeypatch.setattr(cloud, "_fetch", lambda section, service: data[section])
    monkeypatch.setenv("BLOB_STORE_ID", "store_test")
    monkeypatch.setattr(cloud, "_memory", {})
    return clock, store, data


def test_preclose_seed_and_postclose_publication_are_separate_and_idempotent(deployed):
    clock, store, data = deployed
    assert cloud.refresh_snapshots()["status"] == "complete"
    assert cloud._key("market", date(2026, 12, 9)) in store.files
    assert len(store.files) == 4
    assert set(cloud.refresh_snapshots()["sections"].values()) == {"already_saved"}
    assert cloud.read_snapshot("earnings")["events"][0]["symbol"] == "ABC"
    prior_reads = len(store.reads)
    assert cloud.read_snapshot("earnings")["refreshing"] is False
    assert len(store.reads) == prior_reads
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    data["market"]["indicators"][0]["value"] = 555
    assert cloud.refresh_snapshots()["status"] == "complete"
    assert len(store.files) == 8
    assert cloud.read_snapshot("market")["indicators"][0]["value"] == 555
    assert cloud.read_snapshot("earnings")["events"] == []
    assert [event["title"] for event in cloud.read_snapshot("calendar")["events"]] == ["FOMC policy decision"]
    for hour in (0, 22):
        assert cloud._slot(datetime(2026, 12, 14, hour, tzinfo=UTC)) == date(2026, 12, 11)
    assert cloud._slot(datetime(2026, 12, 12, 23, tzinfo=UTC)) == date(2026, 12, 11)


def test_partial_results_keep_last_good_slots_and_consistent_discover_coverage(deployed):
    clock, store, data = deployed
    assert cloud.refresh_snapshots()["status"] == "complete"
    clock.now = datetime(2026, 12, 10, 23, tzinfo=UTC)
    data["market"]["sectors"][0]["as_of"] = "2026-11-01"
    data["earnings"]["warnings"] = ["Yahoo Finance could not verify report dates."]
    data["calendar"]["warnings"] = ["BLS calendar unavailable.", "Federal Reserve calendar is currently unavailable."]
    data["discover"]["stop_reason"] = "feed_failure"
    assert set(cloud.refresh_snapshots()["sections"].values()) == {"upstream_partial"}
    assert len(store.files) == 4
    assert cloud.read_snapshot("market")["sectors"][0]["as_of"] == "2026-12-10"
    assert any("snapshot from" in message for message in cloud.read_snapshot("earnings")["warnings"])
    assert cloud.read_snapshot("discover", side="sale", limit=1) is None
    one = cloud.read_snapshot("discover", side="purchase", limit=1)
    assert one["side"] == "purchase" and one["items"][0]["side"] == "purchase"
    assert cloud.read_snapshot("puts") is None
    assert all("puts" not in path for path in store.files)


def test_bounded_sec_scan_and_informational_warnings_are_usable(deployed):
    _, _, data = deployed
    data["market"]["warnings"] = ["Latest published Shiller observation is dated last month."]
    data["earnings"]["warnings"] = ["EarningsNxt reached its calendar limit. Some reports may be missing."]
    data["discover"].update(stop_reason="safety_limit", latest_prefix_complete=False)
    assert cloud.refresh_snapshots()["status"] == "complete"
    result = cloud.read_snapshot("discover")
    assert result["stop_reason"] == "safety_limit" and result["items_truncated"] and not result["latest_prefix_complete"]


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
        updated = cloud.read_snapshot("calendar")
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
    recovered = cloud.read_snapshot("calendar")
    assert recovered["events"][0]["date"] == "2027-01-12" and recovered["unavailable_sources"] == []
    assert all("unavailable" not in warning for warning in recovered["warnings"])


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
    monkeypatch.setattr(cloud, "_fetch", lambda section, service: release.wait(2))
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
