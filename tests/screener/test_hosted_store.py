"""Hosted reads must never fall back to the publisher, disk or quote providers."""
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import HTTPException

from backend.market.sessions import EASTERN
from backend.screener import hosted_store as store
from backend.screener.history_projection import HistoryProjection

NOW = datetime(2026, 12, 28, 16, 45, tzinfo=EASTERN)
DAY = NOW.date()
VERSION = NOW.astimezone(UTC).isoformat()
URI = "postgresql://reader:p%40ss@ep-demo-pooler.us-east-1.aws.neon.tech/vane"


def test_reader_uses_only_the_separate_verified_connection(monkeypatch):
    secrets = {"VANE_SCREENER_DATABASE_URL": URI}
    monkeypatch.setattr(store, "os", SimpleNamespace(environ=secrets))
    connect = Mock()
    monkeypatch.setattr(store.psycopg, "connect", connect)
    for uri in ("", URI + "_other", URI.replace(".neon.tech", ".invalid"), URI.replace("p%40ss", "")):
        if uri:
            secrets["VANE_SCREENER_READONLY_URL"] = uri
        with pytest.raises(HTTPException) as error:
            store.directory("stock")
        assert error.value.status_code == 503
    connect.assert_not_called()
    secrets["VANE_SCREENER_READONLY_URL"] = URI + "?sslmode=disable&host=ignore.invalid"
    store._connect()
    kwargs = connect.call_args.kwargs
    assert kwargs["sslmode"] == "verify-full" and kwargs["sslrootcert"] and kwargs["channel_binding"] == "require"
    assert kwargs["host"] == "ep-demo-pooler.us-east-1.aws.neon.tech"
    assert kwargs["user"] == "reader" and kwargs["password"] == "p@ss"


@pytest.fixture
def db(monkeypatch):
    db = MagicMock()
    db.__enter__.return_value = db
    db.cursor.return_value.__enter__.return_value = db.patches
    db.execute.return_value.fetchone.side_effect = [(True,), (DAY, NOW)]
    monkeypatch.setattr(store, "_connect", Mock(return_value=db))
    monkeypatch.setattr(store, "datetime", Mock(now=Mock(return_value=NOW)))
    return db


def test_refuse_publisher_before_reading_a_session(db):
    db.execute.return_value.fetchone.side_effect = [(False,)]
    with pytest.raises(HTTPException) as error:
        store.directory("etf")
    assert error.value.status_code == 503
    start, timeout, check = [c.args[0] for c in db.execute.call_args_list]
    assert "REPEATABLE READ READ ONLY" in start and "statement_timeout" in timeout
    assert "has_table_privilege" in check and "has_any_column_privilege" in check
    assert "has_schema_privilege" in check and "transaction_read_only" in check
    db.cursor.assert_not_called()


def test_database_failure_never_exposes_connection_details(db, caplog):
    db.execute.side_effect = RuntimeError(URI)
    with pytest.raises(HTTPException) as error:
        store.market_cache("stock", DAY, "history")
    assert error.value.status_code == 503 and URI not in str(error.value) + caplog.text


@pytest.mark.parametrize("asset, ranking", [("stock", "market_cap"), ("etf", "fund_assets")])
@pytest.mark.parametrize("late", [False, True])
def test_latest_directory_is_complete_and_versioned(db, monkeypatch, asset, ranking, late):
    report = dict(as_of=str(DAY), asset=asset, directory={"priced": 3}, universe_size=4, stale=False, warnings=[])
    db.execute.return_value.fetchone.side_effect = [(True,), (DAY, NOW, report, [{"symbol": "D", "price": None}])]
    db.execute.return_value.__iter__.return_value = [({"symbol": s, "price": 10},) for s in "ABC"]
    now = NOW + timedelta(days=int(late))
    monkeypatch.setattr(store.datetime.now, "return_value", now)
    result = store.directory(asset)
    assert [r["symbol"] for r in result["rows"]] == list("ABCD")
    assert result["stale"] is late
    assert result["directory"]["version"] == VERSION and result["directory"]["source"] == "neon"
    deadline = (now + timedelta(minutes=5)).isoformat() if late else "2026-12-29T16:23:00-05:00"
    assert result["directory"]["next_check"] == deadline
    assert f"ORDER BY {ranking} DESC" in db.execute.call_args.args[0]


def test_bad_manifest_fails_closed(db):
    report = dict(as_of=str(DAY), asset="stock", directory={"priced": 3}, universe_size=3, stale=False, warnings=[])
    db.execute.return_value.fetchone.side_effect = [(True,), (DAY, NOW, report, [])]
    with pytest.raises(HTTPException) as error:
        store.directory("stock")
    assert error.value.status_code == 503


@pytest.mark.parametrize("record", [None, (DAY - timedelta(days=1), NOW), (DAY, NOW + timedelta(seconds=1))])
def test_cache_rejects_changed_date_or_same_day_republication(db, record):
    db.execute.return_value.fetchone.side_effect = [(True,), record]
    with pytest.raises(HTTPException) as error:
        store.market_cache("etf", DAY, "history", version=VERSION)
    assert error.value.status_code == 409
    db.cursor.assert_not_called()


def test_projected_page_is_bounded_and_uses_a_bound_cursor(db, monkeypatch):
    patch = {"metrics": {"S027": None, "S096": 43}}
    payload = json.dumps(patch)
    monkeypatch.setattr(store, "_PAGE_BYTES", len(payload) + 10)
    db.patches.__iter__.return_value = [("ABC", payload), ("DEF", payload)]
    projection = HistoryProjection(("S027", "S096"), False)
    result = store.market_cache("stock", DAY, "history", projection, after="AAA", version=VERSION)
    assert result["items"] == {"ABC": patch} and result["next"] == "ABC"
    assert result["version"] == VERSION and result["fields"] == projection.fields and not result["previous"]
    sql, params = db.patches.execute.call_args.args
    assert "AAA" not in sql and params == ("S027", "S096", DAY, "stock", "AAA", None, None)
    assert "beta_252" in sql and "rsi_14" in sql and "history_patch::text" not in sql
    assert "symbol>%s" in sql and "ORDER BY symbol" in sql and "symbol='SPY'" in sql and "{benchmark}" in sql


@pytest.mark.parametrize("projection", [None, HistoryProjection(("S027",), True)])
def test_performance_reads_series_without_entire_patch(db, projection):
    result = store.market_cache("etf", DAY, "history", projection, series=True)
    sql, params = db.patches.execute.call_args.args
    assert result["series"] and result["next"] is None and result["items"] == {}
    assert ("fields" in result) == bool(projection)
    assert "history_patch->'history'" in sql and "history_patch::text" not in sql
    assert ("beta_252" in sql and "history_patch->'previous'" in sql) == bool(projection)
    assert sql.count("%s") == len(params)


def test_details_retain_expiry_and_omit_retired_fields(db):
    db.patches.__iter__.return_value = [("ABC", '{"metrics":{"S064":122,"S044":0.9}}')]
    result = store.market_cache("stock", DAY, "details")
    assert result["items"] == {"ABC": {"metrics": {"S044": 0.9}}}
    sql, params = db.patches.execute.call_args.args
    assert "details_checked_at" in sql and params[-1] == NOW - timedelta(minutes=15)


def test_unsupported_reads_stop_before_connecting(db):
    for asset, kind, series in [("bond", "details", False), ("stock", "unknown", False), ("etf", "details", True)]:
        with pytest.raises(HTTPException) as error:
            store.market_cache(asset, DAY, kind, series=series)
        assert error.value.status_code == 422
    store._connect.assert_not_called()
