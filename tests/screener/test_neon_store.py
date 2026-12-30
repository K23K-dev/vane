"""Exercise publication, local recovery and read-through behavior without credentials."""
import json
from datetime import datetime, timedelta
from unittest.mock import MagicMock, Mock, call

import pytest

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener import market_cache, neon_store as store
from backend.screener.history_projection import HistoryProjection

NOW = datetime(2026, 12, 24, 13, 20, tzinfo=EASTERN)
DAY = NOW.date()


def directory(asset="stock"):
    listing = {"symbol": "ABC", "price": 123.45, "exchange": "NYSE", "sector": "Other",
               "name": "ABC", "metrics": {"S038": 123.45}, "previous": {"S038": 122}}
    return {"asset": asset, "as_of": DAY.isoformat(), "stale": False, "warnings": [],
            "universe_size": 1, "directory": {"priced": 1}, "rows": [listing]}


@pytest.fixture
def local(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    monkeypatch.setattr(store, "configured", lambda _: True)
    db = MagicMock()
    db.__enter__.return_value = db
    monkeypatch.setattr(store, "_connect", Mock(return_value=db))
    monkeypatch.setattr(store, "market_snapshot", Mock(side_effect=AssertionError("unexpected provider call")))
    return cache, db


def test_private_config_is_never_used_for_isolated_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "screener_database_url", Mock(side_effect=AssertionError("secret lookup")))
    assert not store.configured(DiskCache(tmp_path))


def test_early_close_and_holiday_deadlines():
    assert store._next_check(DAY - timedelta(days=1)) == "2026-12-24T13:23:00-05:00"
    assert store._next_check(DAY) == "2026-12-28T16:23:00-05:00"


def test_load_once_per_version_and_recover_without_feeds(local):
    cache, db = local
    report = directory()
    rows = report.pop("rows")
    db.execute.return_value.fetchone.side_effect = [(NOW, report), ([],), (NOW, directory())]
    db.execute.return_value.__iter__.return_value = [(rows[0],)]
    first = store.directory_snapshot(cache, NOW, False, "stock")
    assert first["directory"]["source"] == "neon"
    assert market_cache.current_directory(cache, NOW, DAY, "stock") == {"ABC": ["NYSE", 123.45, "Other", 122]}
    assert store.load_market(cache, NOW, "stock") == first
    assert sum("SELECT listing" in c.args[0] for c in db.execute.call_args_list) == 1
    store._connect.side_effect = RuntimeError("offline")
    recovered = store.directory_snapshot(cache, NOW, False, "stock")
    assert recovered["rows"] == rows
    assert recovered["directory"]["source"] == "local"
    assert recovered["directory"]["next_check"] == (NOW + timedelta(minutes=5)).isoformat()
    store.market_snapshot.assert_not_called()


def test_missing_session_initializes_then_reads_database(local, monkeypatch):
    cache, _ = local
    fresh = directory("etf")
    monkeypatch.setattr(store, "load_market", Mock(side_effect=[None, fresh]))
    monkeypatch.setattr(store, "sync_market", Mock())
    assert store.directory_snapshot(cache, NOW, False, "etf") == fresh
    store.sync_market.assert_called_once_with(cache, NOW, force=False)


def test_existing_session_uses_no_provider_requests(local, monkeypatch):
    cache, db = local
    monkeypatch.setattr(store, "_counts", Mock(return_value={"stocks": 1, "etfs": 1}))
    assert not store.sync_market(cache, NOW)["updated"]
    store.market_snapshot.assert_not_called()
    db.execute.assert_not_called()


def test_incomplete_batch_retries_fresh_and_withholds_both_assets_on_failure(local, monkeypatch):
    cache, db = local
    monkeypatch.setattr(store, "_counts", lambda *_: {})
    incomplete = {**directory("etf"), "warnings": ["Some bulk quote requests failed. Refresh to retry missing prices."]}
    store.market_snapshot.side_effect = [directory(), incomplete, incomplete]
    with pytest.raises(ValueError):
        store.sync_market(cache, NOW)
    assert store.market_snapshot.call_args_list == [
        call(cache, NOW, False, "stock"), call(cache, NOW, False, "etf"), call(cache, NOW, True, "etf")]
    db.execute.assert_not_called()


@pytest.mark.parametrize("change", [{"stale": True}, {"as_of": "2026-12-23"}, {"asset": "etf"},
                                     {"universe_size": 2}, {"directory": {"priced": 0}}])
def test_inconsistent_session_is_rejected(change):
    with pytest.raises(ValueError):
        store._validate({**directory(), **change}, DAY, "stock")


def test_corrupt_or_thin_prices_fail_the_publication_guard():
    report = directory()
    for price in [0, -10, float("nan"), float("inf"), None]:
        report["rows"][0]["price"] = price
        with pytest.raises(ValueError):
            store._validate(report, DAY, "stock")
    thin = directory()
    thin["rows"].append({**thin["rows"][0], "symbol": "DEF", "price": None})
    thin["universe_size"] = 2
    with pytest.raises(ValueError):
        store._validate(thin, DAY, "stock")


def test_restore_only_matching_rows_and_preserve_local_results(local):
    cache, db = local
    records = {"DEF": "{}"}
    basis = ["NYSE", 123.45, "Other", 122]
    payload = json.dumps({"metrics": {"S027": 1.1}})
    db.execute.return_value = [("ABC", *basis, payload), ("BAD", *basis, payload)]
    store.restore_pages(cache, NOW, DAY, "history", "stock", {"ABC": basis, "BAD": ["NYSE", 99, "Other", 122]}, records)
    assert records == {"DEF": "{}", "ABC": payload}
    assert db.execute.call_args.args[1][2] == ["DEF"]
    db.execute.side_effect = RuntimeError("offline")
    store.restore_pages(cache, NOW, DAY, "details", "stock", {}, records)
    assert records["ABC"] == payload


def test_restored_neon_details_drop_legacy_extended_hours(local):
    cache, db = local
    basis = ["NYSE", 123.45, "Other", 122]
    payload = json.dumps({"metrics": {"S064": 122, "S049": 1, "S044": 0.9}, "missing": []})
    db.execute.return_value = [("ABC", *basis, payload)]
    records = {}
    store.restore_pages(cache, NOW, DAY, "details", "stock", {"ABC": basis}, records)
    assert json.loads(records["ABC"]) == {"metrics": {"S044": 0.9}, "missing": []}


def test_history_projection_reads_generated_columns_and_bound_json_keys(local):
    cache, db = local
    basis = ["NYSE", 123.45, "Other", 122]
    payload = json.dumps({"metrics": {"S027": None, "S027.63": 0.8, "S027.126": 0.9, "S096": 56}})
    db.execute.return_value = [("ABC", *basis, payload), ("BAD", *basis, payload)]
    directory = {"ABC": basis, "BAD": ["NYSE", 99, "Other", 122]}
    records = {"LOCAL": "{}"}
    fields = tuple(json.loads(payload)["metrics"])
    projection = HistoryProjection(fields, False)
    store.restore_pages(cache, NOW, DAY, "history", "etf", directory, records, projection)
    assert records == {"LOCAL": "{}", "ABC": payload}
    sql, args = db.execute.call_args.args
    assert all(column in sql for column in ("beta_252", "beta_63", "beta_126", "rsi_14"))
    assert "history_patch IS NOT NULL" in sql and "history_patch::text" not in sql and "history_patch->" not in sql
    assert args == (*fields, DAY, "etf", ["LOCAL"], None, None)
    projection = HistoryProjection(("S097.200", "S027"), True)
    db.execute.side_effect = RuntimeError("offline")
    store.restore_pages(cache, NOW, DAY, "history", "stock", directory, records, projection)
    sql, args = db.execute.call_args.args
    assert "S097.200" not in sql and "S027" not in sql
    assert sql.count("history_patch->'metrics'") == 1 and sql.count("history_patch->'previous'") == 2
    assert sql.count("%s") == len(args)
    assert records == {"LOCAL": "{}", "ABC": payload}


def test_upload_uses_original_price_when_directory_changes(local):
    cache, db = local
    old = {"ABC": ["NYSE", 123, "Other", 122]}
    cache.put_json("screener-directory-v1", f"stock:{DAY}", {"ABC": ["NYSE", 150, "Other", 122]})
    items = {"ABC": {"metrics": {"S027": 0.9}, "benchmark": 500}}
    store.store_page(cache, DAY, "stock", "history", items, old)
    sql, args = db.execute.call_args.args
    assert args[0].obj["ABC"]["basis"] == old["ABC"]
    assert "d.price=" in sql and "d.exchange=" in sql
    assert "{item,benchmark}" in sql and "symbol='SPY'" in sql
    with pytest.raises(ValueError):
        store.store_page(cache, DAY, "stock", "invalid", items, old)


def test_benchmark_revision_for_stock_queries_and_publication(local):
    cache, db = local
    report = directory()
    rows = report.pop("rows")
    db.execute.return_value.fetchone.side_effect = [(NOW, {**report, "spy_close": 500}), ([],)]
    db.execute.return_value.__iter__.return_value = [(rows[0],)]
    market_cache.bind_benchmark(cache, str(DAY), 490)
    stock = store.load_market(cache, NOW, "stock")
    assert "spy_close" not in stock and market_cache.benchmark_close(cache, str(DAY)) == 500

    db.execute.return_value.__iter__.return_value = []
    store.stored_symbols(cache, DAY, "stock", "history")
    sql = db.execute.call_args.args[0]
    assert "{benchmark}" in sql and "symbol='SPY'" in sql
    store.restore_pages(cache, NOW, DAY, "history", "stock", {}, {}, HistoryProjection(("S027",), False))
    sql = db.execute.call_args.args[0]
    assert "{benchmark}" in sql and "symbol='SPY'" in sql
    db.execute.reset_mock()
    store._publish(db, DAY)
    clear = next(c.args[0] for c in db.execute.call_args_list if "history_patch=NULL" in c.args[0])
    assert "{benchmark}" in clear and "symbol='SPY'" in clear


def test_partial_history_cannot_be_uploaded_as_complete(local):
    cache, db = local
    basis = {"ABC": ["NYSE", 123, "Other", 122]}
    partial = {"ABC": {"metrics": {"S096": 60}, "missing": ["S027:prior"], "benchmark": 500}}
    store.store_page(cache, DAY, "stock", "history", partial, basis)
    db.execute.assert_not_called()


def test_scheduled_warming_requires_a_publication_and_cannot_break_it(local, monkeypatch):
    from backend.screener import refresh_neon, warm_history

    result = dict(as_of=str(DAY), updated=True, stocks=1, etfs=1)
    monkeypatch.setattr(refresh_neon, "refresh", Mock(side_effect=[None, result]))
    monkeypatch.setattr(warm_history, "warm_history", Mock(side_effect=RuntimeError("offline")))
    for count in (0, 1):
        assert refresh_neon.main(["--warm-seconds", "600"]) == 0
        assert warm_history.warm_history.call_count == count
    assert warm_history.warm_history.call_args.kwargs == {"seconds": 600}


def test_forced_republication_rejects_regressed_coverage_before_staging(local, monkeypatch):
    cache, _ = local
    monkeypatch.setattr(store, "_counts", lambda *_: {"stocks": 1, "etfs": 2})
    monkeypatch.setattr(store, "_stage", Mock())
    store.market_snapshot.side_effect = [directory(), directory("etf")]
    with pytest.raises(ValueError, match="coverage dropped"):
        store.sync_market(cache, NOW, force=True)
    store._stage.assert_not_called()
