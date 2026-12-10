import os
import time
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantdesk import option_opcalc, put_api, put_monitor
from quantdesk.cache import DiskCache
from quantdesk.put_monitor import PutMonitor, PutRow, PutSnapshot


URL = "/api/puts/QQQ"
NOW = datetime(2026, 12, 10, 7, tzinfo=UTC)
QUOTE_TIME = datetime(2026, 12, 9, 21, 32, tzinfo=UTC)
JAN_8 = date(2027, 1, 8)
JAN_15 = date(2027, 1, 15)


def quote_csv():
    return (
        '"Invesco QQQ Trust, Series 1",Last: 653.69\n'
        '"Date: December 9, 2026, 4:32 PM EST",Bid: 653.68,Ask: 653.70\n'
        'Expiration Date,Calls,Bid,Ask,Strike,Puts,Last Sale,Bid,Ask,IV\n'
        '2027-01-08,QQQ270108C00621000,38,39,621,QQQ270108P00621000,11,10.75,11.15,0.3133\n'
        '2027-01-15,QQQ270115C00620000,40,41,620,QQQ270115P00620000,12,11.80,12.10,29.5%\n'
    ).encode()


def snapshot(source, requested, now, *, two_sided):
    expiry = requested or JAN_8
    quote = PutRow(symbol=f"QQQ{expiry:%y%m%d}P00621000", strike=621, last_price=8,
                   last_trade_at=QUOTE_TIME, bid=7 if two_sided else None,
                   ask=9 if two_sided else None, iv=.24 if two_sided else None)
    return PutSnapshot(source=source, fetched_at=now, quote_as_of=QUOTE_TIME if two_sided else None,
                       spot=650, spot_as_of=QUOTE_TIME, expiry=expiry, expirations=[JAN_8, JAN_15],
                       dte=(expiry - now.date()).days, puts=[quote])


@pytest.fixture
def api(tmp_path, monkeypatch):
    config = {"token": "", "now": NOW}
    monkeypatch.delenv("QUANTDESK_HOSTED", raising=False)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return config["now"].astimezone(tz)

    monitor = PutMonitor(DiskCache(tmp_path / "data" / "cache"))
    yahoo = Mock(side_effect=lambda requested, now: snapshot("Yahoo fixture", requested, now, two_sided=False))
    opc = Mock(side_effect=lambda requested, now, token, cache: snapshot("OPC fixture", requested, now, two_sided=True))
    monkeypatch.setattr(put_api, "_monitor", lambda: monitor)
    monkeypatch.setattr(put_api, "datetime", Clock)
    monkeypatch.setattr(put_monitor, "datetime", Clock)
    monkeypatch.setattr(put_monitor, "option_quote_token", lambda: config["token"])
    monkeypatch.setattr(put_monitor, "load_yahoo_puts", yahoo)
    monkeypatch.setattr(option_opcalc, "load_opcalc_puts", opc)
    app = FastAPI()
    app.include_router(put_api.router)
    try:
        with TestClient(app) as client:
            yield SimpleNamespace(client=client, monitor=monitor, config=config, yahoo=yahoo, opc=opc)
    finally:
        monitor._pool.shutdown(wait=True)


def upload(client, content, mime="application/octet-stream", *, expiry=None):
    return client.post(URL + "/import", params={"expiry": expiry} if expiry else {}, content=content,
                       headers={"Content-Type": mime})


def test_hosted_uploads_from_two_browsers_stay_out_of_shared_file_and_public_market(api, monkeypatch):
    # Exercise transition from a populated desktop cache to a hosted deployment.
    original = quote_csv()
    assert upload(api.client, original).json()["import_scope"] == "desktop"
    assert api.client.get(URL).json()["source"] == "Cboe CSV"
    monkeypatch.setenv("QUANTDESK_HOSTED", "true")
    hosted = PutMonitor(api.monitor.cache)
    monkeypatch.setattr(put_api, "_monitor", lambda: hosted)
    try:
        with TestClient(api.client.app) as visitor_b:
            public = visitor_b.get(URL).json()
            assert public["source"] == "Yahoo fixture" and public["puts"][0]["bid"] is None
            assert public["import_scope"] == "browser" and public["quote_setup_required"]
            cache_before = {p: p.read_bytes() for p in hosted.cache.root.rglob("*.cache")}
            first_file = original.replace(b"10.75", b"8.25").replace(b"11.80", b"9.45")
            second_file = original.replace(b"10.75", b"4.25").replace(b"11.80", b"5.45")
            for client, contents, expected_bid in [(api.client, first_file, 8.25), (visitor_b, second_file, 4.25)]:
                res = upload(client, contents)
                assert res.status_code == 200 and res.headers["cache-control"] == "private, no-store"
                assert res.json()["import_scope"] == "browser" and res.json()["puts"][0]["bid"] == expected_bid
            for client, contents, expected_bid in [(api.client, first_file, 9.45), (visitor_b, second_file, 5.45)]:
                selected = upload(client, contents, expiry="2027-01-15").json()
                assert selected["expiry"] == "2027-01-15" and selected["puts"][0]["bid"] == expected_bid
                assert datetime.fromisoformat(selected["quote_as_of"]) == QUOTE_TIME
                assert upload(client, contents, expiry="2027-02-19").status_code == 422
                explicit = client.get(URL, params={"source": "csv"}).json()
                assert not explicit["puts"] and explicit["import_scope"] == "browser"
                assert client.get(URL).json() == public
            assert hosted.csv_path.read_bytes() == original
            assert {p: p.read_bytes() for p in hosted.cache.root.rglob("*.cache")} == cache_before
    finally:
        hosted._pool.shutdown(wait=True)


def test_upload_replaces_warm_empty_quote_chain_and_populates_each_expiration(api):
    assert api.client.get(URL).json()["puts"][0]["bid"] is None
    good = quote_csv()
    result = upload(api.client, good)
    assert result.status_code == 200
    imported = result.json()
    assert imported["expirations"] == ["2027-01-08", "2027-01-15"]
    assert datetime.fromisoformat(imported["quote_as_of"]) == QUOTE_TIME
    assert api.monitor.csv_path.read_bytes() == good
    for query, prices in [
        ({}, (10.75, 11.15, .3133)),
        ({"expiry": "2027-01-15"}, (11.8, 12.1, .295)),
    ]:
        chain = api.client.get(URL, params=query).json()
        row, = chain["puts"]
        assert chain["source"] == "Cboe CSV"
        assert (row["bid"], row["ask"], row["iv"]) == pytest.approx(prices)
    assert upload(api.client, good.replace(b"10.75", b"10.85")).status_code == 200
    assert api.client.get(URL).json()["puts"][0]["bid"] == 10.85
    assert api.yahoo.call_count == 1
    api.opc.assert_not_called()


@pytest.mark.parametrize("body,mime,status", [
    (b"invalid", "text/plain", 415),
    (b"this is not a CSV chain", "application/octet-stream", 422),
    (quote_csv().replace(b"December 9", b"December 1"), "application/octet-stream", 422),
    (quote_csv().replace(b"QQQ Trust", b"SPY Trust"), "application/octet-stream", 422),
    (None, "application/octet-stream", 413),
])
def test_rejected_uploads_leave_previous_file_intact(api, body, mime, status):
    previous = quote_csv()
    assert upload(api.client, previous).status_code == 200
    if body is None:
        body = b"x" * (16 * 1024 * 1024 + 1)
    rejected = upload(api.client, body, mime)
    assert rejected.status_code == status
    assert isinstance(rejected.json()["detail"], str)
    assert api.monitor.csv_path.read_bytes() == previous
    assert list(api.monitor.csv_path.parent.glob("*.csv")) == [api.monitor.csv_path]
    assert api.client.get(URL).json()["puts"][0]["ask"] == 11.15


def test_explicit_import_source_isolated_from_configured_and_cached_provider(api):
    api.config["token"] = "token-for-this-test-only"
    assert upload(api.client, quote_csv()).status_code == 200
    automatic = api.client.get(URL).json()
    assert automatic["source"] == "OPC fixture" and automatic["puts"][0]["bid"] == 7
    explicit = api.client.get(URL, params={"source": "csv"}).json()
    assert explicit["source"] == "Cboe CSV" and explicit["puts"][0]["bid"] == 10.75
    assert datetime.fromisoformat(explicit["quote_as_of"]) == QUOTE_TIME
    for expiry in ("2027-01-15", "2027-02-19"):
        selected = api.client.get(URL, params={"source": "csv", "expiry": expiry}).json()
        if expiry == "2027-01-15":
            assert selected["puts"][0]["bid"] == 11.8
        else:
            assert not selected["puts"] and selected["warnings"]
    api.monitor.csv_path.unlink()
    missing = api.client.get(URL, params={"source": "csv"}).json()
    assert not missing["puts"] and missing["warnings"]
    assert api.opc.call_count == 1
    api.yahoo.assert_not_called()


def test_automatic_mode_prefers_import_over_yahoo_when_configured_feed_fails(api):
    api.config["token"] = "test-token"
    api.opc.side_effect = option_opcalc.OpCalcError("The configured feed is unavailable.")
    assert upload(api.client, quote_csv()).status_code == 200
    chain = api.client.get(URL).json()
    assert chain["source"] == "Cboe CSV" and chain["quote_fallback"]
    assert chain["quote_issue"] and chain["puts"][0]["ask"] == 11.15
    api.yahoo.assert_not_called()


def test_saved_default_two_sided_quote_survives_empty_feeds_for_same_expiry_only(api):
    api.config["token"] = "first-test-token"
    initial = api.client.get(URL).json()
    assert initial["source"] == "OPC fixture"
    api.opc.side_effect = lambda requested, now, token, cache: snapshot("Empty OPC", requested, now, two_sided=False)
    for path in api.monitor.cache.root.rglob("*.cache"):
        previous = time.time() - 240
        os.utime(path, (previous, previous))
    saved = api.client.get(URL, params={"expiry": initial["expiry"]}).json()
    assert saved["puts"][0]["bid"] == 7 and saved["quote_fallback"]
    assert saved["quote_as_of"] == initial["quote_as_of"]
    other = api.client.get(URL, params={"expiry": "2027-01-15"}).json()
    assert other["puts"][0]["bid"] is None
    api.config["token"] = "second-test-token"
    isolated = api.client.get(URL, params={"expiry": initial["expiry"]}).json()
    assert isolated["puts"][0]["bid"] is None


@pytest.mark.parametrize("timestamped", [True, False])
def test_new_session_checks_online_and_keeps_newer_quote_when_provider_later_empties(api, timestamped):
    assert upload(api.client, quote_csv()).status_code == 200
    api.config["now"] = datetime(2026, 12, 10, 14, 29, tzinfo=UTC)
    assert api.client.get(URL).json()["source"] == "Cboe CSV"
    api.yahoo.assert_not_called()
    api.config["now"] = datetime(2026, 12, 10, 15, tzinfo=UTC)

    def newer(requested, now):
        result = snapshot("Yahoo fixture", requested, now, two_sided=True)
        result.spot_as_of = datetime(2026, 12, 10, 15, tzinfo=UTC)
        result.quote_as_of = now if timestamped else None
        result.puts[0].bid = 8 if now.hour == 16 else 7
        return result

    api.yahoo.side_effect = newer
    fresh = api.client.get(URL).json()
    assert fresh["source"] == "Yahoo fixture" and fresh["puts"][0]["bid"] == 7
    assert not fresh["quote_fallback"]
    if not timestamped:
        assert fresh["quote_as_of"] is None
    api.config["now"] = datetime(2026, 12, 10, 16, tzinfo=UTC)
    later = api.client.get(URL, params={"expiry": "2027-01-08"}).json()
    assert later["puts"][0]["bid"] == 8 and not later["quote_fallback"]
    assert api.yahoo.call_args.args[0] == JAN_8
    # The explicit action still shows the originally uploaded file.
    assert api.client.get(URL, params={"source": "csv"}).json()["puts"][0]["bid"] == 10.75
    api.config["now"] = datetime(2026, 12, 11, 16, tzinfo=UTC)
    api.yahoo.side_effect = lambda expiry, now: snapshot("Yahoo fixture", expiry, now, two_sided=False)
    saved = api.client.get(URL, params={"expiry": "2027-01-08"}).json()
    assert saved["source"] == "Yahoo fixture" and saved["puts"][0]["bid"] == 8
    assert saved["quote_fallback"] and saved["quote_cached"] and saved["quote_issue"]


@pytest.mark.parametrize("mode", ["empty", "older", "old_underlying", "unavailable"])
def test_imported_quote_is_flagged_after_new_open_if_online_has_no_comparable_market(api, mode):
    assert upload(api.client, quote_csv()).status_code == 200
    api.config["now"] = datetime(2026, 12, 10, 15, tzinfo=UTC)

    def uncertain(requested, now):
        if mode == "unavailable":
            raise RuntimeError("No connection")
        result = snapshot("Yahoo fixture", requested, now, two_sided=mode != "empty")
        previous = datetime(2026, 12, 9, 16, tzinfo=UTC)
        result.quote_as_of = None if mode == "old_underlying" else previous
        result.spot_as_of = previous
        return result

    api.yahoo.side_effect = uncertain
    fallback = api.client.get(URL).json()
    assert api.yahoo.call_count == 1
    assert fallback["source"] == "Cboe CSV"
    assert fallback["quote_fallback"] and fallback["quote_cached"] and fallback["quote_issue"]
    assert datetime.fromisoformat(fallback["quote_as_of"]) == QUOTE_TIME


def test_weekend_and_observed_holiday_do_not_advance_automatic_quote_session():
    # Friday, December 24 is the observed Christmas holiday in 2027.
    for day in (24, 25, 26):
        opening = put_monitor._latest_open(datetime(2027, 12, day, 19, tzinfo=UTC))
        assert opening == datetime(2027, 12, 23, 14, 30, tzinfo=UTC)
    assert put_monitor._latest_open(datetime(2027, 12, 27, 14, 30, tzinfo=UTC)) == datetime(2027, 12, 27, 14, 30, tzinfo=UTC)
