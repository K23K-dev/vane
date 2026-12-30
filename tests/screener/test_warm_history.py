"""Offline tests using the real local history index and simulated remote services."""
import logging
import shutil
import sys
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener import warm_history as job
from backend.screener.market_cache import current_directory, save_patches

NOW = datetime(2026, 12, 29, 18, 20, tzinfo=EASTERN)
DAY = NOW.date()
STAMP = DAY.isoformat()


def snapshot(asset, count):
    key = "S162" if asset == "stock" else "E107"
    rows = [{"symbol": f"{asset[0].upper()}{i:02}", "price": 20, "exchange": "NASDAQ",
             "metrics": {key: i + 1}} for i in range(count)]
    return {"asset": asset, "as_of": STAMP, "rows": rows, "universe_size": len(rows)}


@pytest.fixture
def env(tmp_path, monkeypatch):
    state = SimpleNamespace(cache=DiskCache(tmp_path), clock=0, sleeps=[], duration=0, partial=False,
                            snapshots={"stock": snapshot("stock", 1)}, remote={"stock": {}, "etf": {}})

    def sleep(seconds):
        state.sleeps.append(seconds)
        state.clock += seconds

    def load(cache, now, asset):
        data = state.snapshots.get(asset)
        if data:
            cache.put_json("screener-directory-v1", asset + ":" + STAMP,
                           {r["symbol"]: [r["exchange"], r["price"], "Other", None] for r in data["rows"]})
        return data

    def stored(cache, as_of, asset, kind):
        assert as_of == DAY and kind == "history"
        return set(state.remote[asset])

    def fetch(cache, now, as_of, symbols, kind, asset, *, directory):
        assert as_of == DAY and kind == "history"
        symbols = symbols.split(",")
        assert 1 <= len(symbols) <= 15 and len(set(symbols)) == len(symbols)
        if state.partial:
            symbols = symbols[:-int(state.partial)]
        items = {s: {"metrics": {"S096": 60}, "history": [19, 20]} for s in symbols}
        save_patches(cache, asset, STAMP, kind, directory, items)
        state.clock += state.duration
        return {"asset": asset, "as_of": STAMP, "items": items}

    def store(cache, as_of, asset, kind, items, directory):
        assert as_of == DAY and kind == "history"
        assert items.keys() <= directory.keys()
        assert not state.remote[asset].keys() & items.keys()
        state.remote[asset].update(items)

    state.load = Mock(side_effect=load)
    state.store = Mock(side_effect=store)
    state.fetch = Mock(side_effect=fetch)
    neon = SimpleNamespace(load_market=state.load, stored_symbols=stored, store_page=state.store)
    monkeypatch.setitem(sys.modules, "backend.screener.neon_store", neon)
    monkeypatch.setattr(job, "market_page", state.fetch)
    monkeypatch.setattr(job, "monotonic", lambda: state.clock)
    monkeypatch.setattr(job, "sleep", sleep)
    return state


def test_prioritizes_each_asset_and_interleaves_only_priced_rows(env):
    env.snapshots = {asset: snapshot(asset, job.BATCH + 3) for asset in ("stock", "etf")}
    for data in env.snapshots.values():
        data["rows"][0]["price"] = None
        data["rows"][1]["price"] = 0
    result = job.warm_history(env.cache, NOW)
    assert result == {"as_of": STAMP, "stock": job.BATCH + 1, "etf": job.BATCH + 1,
                      "batches": 4, "reason": "complete"}
    calls = env.fetch.call_args_list
    assert [c.args[-1] for c in calls] == ["stock", "etf", "stock", "etf"]
    for asset, rows in env.snapshots.items():
        assert list(env.remote[asset]) == [r["symbol"] for r in reversed(rows["rows"][2:])]
    assert env.sleeps == [job.PACE] * 3


def test_uses_remote_coverage_and_only_matching_sqlite_patches(env):
    env.snapshots["stock"] = snapshot("stock", 4)
    env.remote["stock"]["S00"] = {"metrics": {"S096": 10}}
    directory = {"S01": ["NASDAQ", 20], "S02": ["NASDAQ", 19], "S03": ["NYSE", 20]}
    save_patches(env.cache, "stock", STAMP, "history", directory,
                 {s: {"metrics": {"S096": 30}} for s in directory})
    result = job.warm_history(env.cache, NOW)
    assert result["stock"] == 3
    assert env.fetch.call_args.args[3] == "S03,S02"
    assert [env.remote["stock"][f"S0{i}"]["metrics"]["S096"] for i in range(4)] == [10, 30, 60, 60]
    assert job.warm_history(DiskCache(env.cache.root), NOW)["batches"] == 0
    assert env.fetch.call_count == env.store.call_count == 1


def test_interrupted_upload_replays_matching_local_history_without_a_second_fetch(env):
    store = env.store.side_effect
    env.store.side_effect = RuntimeError("offline")
    with pytest.raises(RuntimeError):
        job.warm_history(env.cache, NOW)
    env.store.side_effect = store
    assert job.warm_history(DiskCache(env.cache.root), NOW)["stock"] == 1
    assert env.fetch.call_count == 1
    assert env.remote["stock"]["S00"]["history"] == [19, 20]


def test_time_budget_stops_before_next_batch_and_resumes(env):
    env.snapshots["stock"] = snapshot("stock", job.BATCH + 1)
    assert job.warm_history(env.cache, NOW, seconds=job.PACE)["reason"] == "time limit"
    assert env.fetch.call_count == 1 and not env.sleeps
    assert job.warm_history(env.cache, NOW)["stock"] == 1
    assert env.fetch.call_args.args[3] == "S00"


def test_scheduled_passes_cover_both_directories_across_fresh_runners(env, monkeypatch):
    # Exercise a full-sized queue with simulated provider time and no local
    # history from earlier runs. Only Neon carries successful patches forward.
    sizes = {"stock": 5900, "etf": 5300}
    env.snapshots = {asset: snapshot(asset, n) for asset, n in sizes.items()}
    env.duration = 6
    monkeypatch.setattr(sys.modules[__name__], "save_patches", Mock())

    def empty_index(cache, local, day, asset, batch):
        directory = {s: [venue, price] for _, s, venue, price in batch}
        return {}, list(directory), directory

    monkeypatch.setattr(job, "_local_items", empty_index)
    for i, hour in enumerate((16, 18, 20, 22, 2)):
        runner = DiskCache(env.cache.root / f"runner-{i}")
        now = NOW.replace(day=30 if hour == 2 else 29, hour=hour)
        result = job.warm_history(runner, now, seconds=2700)
        if not i:
            assert result["reason"] == "time limit" and result["stock"] and result["etf"]
    assert result["reason"] == "complete" and not result["batches"]
    assert {asset: len(rows) for asset, rows in env.remote.items()} == sizes
    assert env.fetch.call_count == sum(sizes.values()) // job.BATCH


def test_slow_page_is_uploaded_before_the_runner_exits_without_starting_another(env):
    env.snapshots["stock"] = snapshot("stock", job.BATCH + 1)
    env.duration = 5
    assert job.warm_history(env.cache, NOW, seconds=2)["reason"] == "time limit"
    assert len(env.remote["stock"]) == job.BATCH
    assert env.fetch.call_count == 1
    assert job.warm_history(env.cache, NOW, seconds=2)["stock"] == 1
    assert env.fetch.call_count == 2


def test_interactive_page_finishing_during_pacing_is_reused(env, monkeypatch):
    env.snapshots["stock"] = snapshot("stock", job.BATCH + 1)
    sleep = job.sleep

    def user_request(seconds):
        sleep(seconds)
        directory = current_directory(env.cache, NOW, DAY, "stock")
        save_patches(env.cache, "stock", STAMP, "history", directory, {"S00": {"metrics": {"S096": 17}}})

    monkeypatch.setattr(job, "sleep", user_request)
    assert job.warm_history(env.cache, NOW)["stock"] == job.BATCH + 1
    assert env.fetch.call_count == 1
    assert env.remote["stock"]["S00"]["metrics"]["S096"] == 17


@pytest.mark.parametrize("seconds", [0, -1, float("inf"), float("nan")])
def test_invalid_time_budget_never_starts(env, seconds):
    with pytest.raises(ValueError):
        job.warm_history(env.cache, NOW, seconds=seconds)
    env.load.assert_not_called()


@pytest.mark.parametrize("duration", [0, 2])
def test_new_close_during_pause_or_fetch_stops_stale_uploads(env, duration):
    env.snapshots["stock"] = snapshot("stock", job.BATCH + 1)
    env.duration = duration
    before_close_check = NOW.replace(day=30, hour=16, minute=14, second=59)
    assert job.warm_history(env.cache, before_close_check)["reason"] == "session changed"
    assert env.fetch.call_count == 1
    assert env.store.call_count == (0 if duration else 1)


def test_isolated_bad_quotes_slow_down_but_do_not_stop_either_asset(env):
    env.snapshots = {asset: snapshot(asset, 2 * job.BATCH) for asset in ("stock", "etf")}
    env.partial = True
    result = job.warm_history(env.cache, NOW)
    assert result["reason"] == "partial pages"
    assert result["stock"] == result["etf"] == 2 * (job.BATCH - 1)
    assert env.sleeps == [job.PACE * 2] * 3
    env.partial = False
    assert job.warm_history(env.cache, NOW)["batches"] == 2
    assert all(len(rows) == 2 * job.BATCH for rows in env.remote.values())


def test_backoff_and_stop_after_two_widespread_failures(env):
    env.snapshots["stock"] = snapshot("stock", 3 * job.BATCH)
    env.partial = job.BATCH // 2
    result = job.warm_history(env.cache, NOW)
    assert result["reason"] == "partial pages"
    assert env.sleeps == [job.BACKOFF]
    assert result["stock"] == 2 * (job.BATCH - env.partial)
    assert env.fetch.call_count == 2


def test_restored_attempts_prioritize_unseen_symbols_and_stop_retrying_bad_quotes(env):
    env.snapshots["stock"] = snapshot("stock", 3 * job.BATCH)
    env.partial = job.BATCH
    assert job.warm_history(env.cache, NOW)["batches"] == 2
    # A fresh runner restores the retry database, without the per-symbol cache.
    other = DiskCache(env.cache.root / "runner")
    other.root.mkdir()
    shutil.copyfile(env.cache.root / job.LOCK, other.root / job.LOCK)
    env.fetch.reset_mock()
    assert job.warm_history(other, NOW)["batches"] == 2
    assert env.fetch.call_args_list[0].args[3].split(",") == [f"S{i:02}" for i in reversed(range(job.BATCH))]
    assert job.warm_history(other, NOW)["batches"] == 2
    result = job.warm_history(other, NOW)
    assert result["batches"] == 0 and result["reason"] == "retry limit"
    env.partial = False
    env.snapshots["stock"]["rows"][0]["price"] = 30
    assert job.warm_history(other, NOW)["stock"] == 1
    assert env.fetch.call_args.args[3] == "S00"


def test_throttled_page_keeps_successes_and_resumes_next_pass(env):
    env.snapshots["stock"] = snapshot("stock", 2 * job.BATCH)
    env.partial = True
    fetch = env.fetch.side_effect
    env.fetch.side_effect = lambda *a, **kw: {**fetch(*a, **kw), "throttled": True}
    result = job.warm_history(env.cache, NOW)
    assert result["reason"] == "throttled"
    assert result["stock"] == job.BATCH - 1 and env.fetch.call_count == 1
    env.fetch.side_effect = fetch
    env.partial = False
    assert job.warm_history(env.cache, NOW)["stock"] == job.BATCH + 1


def test_throttling_stops_immediately(env):
    env.snapshots["etf"] = snapshot("etf", 10)
    env.fetch.side_effect = HTTPException(429)
    assert job.warm_history(env.cache, NOW)["reason"] == "throttled"
    assert env.fetch.call_count == 1
    env.store.assert_not_called()


def test_incomplete_adjusted_history_stays_retryable_after_interruption(env):
    fetch = env.fetch.side_effect
    env.fetch.side_effect = None
    env.fetch.return_value = {"asset": "stock", "as_of": STAMP, "items": {
        "S00": {"metrics": {"S096": 45}, "history": [], "missing": ["history", "S027"]},
    }}
    result = job.warm_history(env.cache, NOW)
    assert result["stock"] == 0 and result["reason"] == "partial pages"
    env.store.assert_not_called()
    env.fetch.side_effect = fetch
    assert job.warm_history(env.cache, NOW)["stock"] == 1
    assert env.remote["stock"]["S00"]["history"] == [19, 20]


def test_missing_and_stale_snapshots_are_never_fetched(env):
    env.snapshots["stock"]["as_of"] = "2026-12-28"
    env.snapshots["etf"] = {**snapshot("etf", 1), "stale": True}
    assert job.warm_history(env.cache, NOW)["reason"] == "no current directory"
    env.fetch.assert_not_called()


def test_does_not_overlap_another_local_warmer(env):
    load = env.load.side_effect

    def overlap(*args):
        assert job.warm_history(DiskCache(env.cache.root), NOW)["reason"] == "already running"
        return load(*args)

    env.load.side_effect = overlap
    assert job.warm_history(env.cache, NOW)["stock"] == 1
    assert env.fetch.call_count == 1


def test_cli_uses_app_cache_and_sanitizes_errors(env, monkeypatch, capsys):
    monkeypatch.setattr(job.Settings, "from_env", lambda: SimpleNamespace(cache_dir=env.cache.root))
    monkeypatch.setattr(job, "datetime", SimpleNamespace(now=lambda tz: NOW))
    assert job.main(["--seconds", "30"]) == 0
    assert "Stocks 1" in capsys.readouterr().out
    assert env.load.call_args.args[0].root == env.cache.root

    def fail(*args):
        logging.error("sensitive URL")
        raise RuntimeError("sensitive URL")

    env.load.side_effect = fail
    assert job.main([]) == 1
    output = capsys.readouterr()
    assert "failed" in output.err and "sensitive" not in output.err and not output.out
