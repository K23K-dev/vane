import gzip
import json
from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.hosted import bonds, snapshots
from backend.hosted.api import create_hosted_app
from backend.market.sessions import EASTERN


def report(fund=None, *, age=0):
    stamp = datetime.now(EASTERN).date() - timedelta(days=age)
    metrics = {"B015": (stamp + timedelta(days=1000)).isoformat()}
    if fund:
        metrics.update(B920=stamp.isoformat(), B931=fund)
    return {
        "source": "sec-nport" if fund else "fiscal-data", "asset": "bond",
        "as_of": stamp.isoformat(), "scope": fund, "universe_size": 1, "dates": [],
        "stale": False, "partial": False, "warnings": [],
        "rows": [{"symbol": "example", "name": "Test issue", "price": None, "metrics": metrics}],
    }


@pytest.fixture
def store(monkeypatch):
    saved = {}
    def put(path, body):
        assert path not in saved
        saved[path] = body

    blob = Mock()
    blob.list.side_effect = lambda name, n: sorted(k for k in saved if k.startswith(snapshots._prefix(name)))[:n]
    blob.put.side_effect = put
    blob.get.side_effect = saved.get
    blob.delete.side_effect = lambda paths: [saved.pop(path) for path in paths]
    monkeypatch.setattr(snapshots, "_blobs", blob)
    monkeypatch.setattr(bonds, "_memory", {})
    monkeypatch.setenv("CRON_SECRET", "only-cron")
    return saved


def test_only_cron_can_publish_and_public_calls_only_read(store, monkeypatch):
    provider = Mock(side_effect=lambda fund, now: report(fund))
    monkeypatch.setattr(bonds, "_load", provider)
    client = TestClient(create_hosted_app(FastAPI()))
    url = "/api/screener?asset=bond"
    assert client.get(url).status_code == 503
    assert client.get("/api/cron/bonds").status_code == 401
    assert client.get("/api/cron/bonds", headers={"Authorization": "Bearer wrong"}).status_code == 401
    provider.assert_not_called()
    result = client.get("/api/cron/bonds", headers={"Authorization": "Bearer only-cron"})
    assert result.status_code == 200 and len(store) == 3
    for fund in (None, "HYG", "LQD"):
        endpoint = url + (f"&fund={fund}" if fund else "")
        response = client.get(endpoint)
        assert response.status_code == 200
        assert response.json() == report(fund)
        assert client.get(endpoint + "&refresh=true").status_code == 422
        assert client.get(endpoint).json()["scope"] == fund
    assert provider.call_count == 3
    assert snapshots._blobs.put.call_count == 3
    assert snapshots._blobs.get.call_count == 3


@pytest.mark.parametrize("fund,age", [(None, 6), ("LQD", 170)])
def test_corrupt_or_wrong_scope_cannot_hide_prior_report(store, fund, age):
    today = datetime.now(EASTERN).date()
    prior = report(fund, age=age)
    assert bonds.publish(fund, prior, today) == "published"
    section = bonds._SECTIONS[fund]
    store[snapshots._key(section, today)] = b"invalid"
    store[snapshots._key(section, today - timedelta(days=1))] = gzip.compress(
        json.dumps(report("HYG", age=1)).encode())
    data = bonds.read_bonds(fund)
    assert data["as_of"] == prior["as_of"] and data["stale"]


def test_refresh_independent_and_cannot_roll_back(store, monkeypatch):
    today = datetime.now(EASTERN).date()
    current = report("HYG", age=90)
    bonds.publish("HYG", current, today)
    assert bonds.publish("HYG", report("HYG", age=91), today) == "unchanged"
    assert bonds.publish("HYG", current, today) == "unchanged"
    monkeypatch.setattr(bonds, "_load", Mock(side_effect=[report(), report("LQD"), ValueError("provider failed")]))
    refresh = bonds.refresh_bonds()
    assert refresh == {"status": "partial", "sections": {"treasury": "published", "LQD": "published", "HYG": "failed"}}
    assert bonds.read_bonds("HYG") == current
    assert bonds.publish("HYG", report("HYG", age=5), today) == "published"
    assert bonds.read_bonds("HYG")["as_of"] == report("HYG", age=5)["as_of"]


def test_rejects_local_or_inconsistent_publications(store):
    today = datetime.now(EASTERN).date()
    survey = report()
    survey["rows"][0]["metrics"]["B913"] = today.isoformat()
    for fund, data in ((None, survey), (None, report(age=-1)), ("HYG", report("LQD")),
                       ("LQD", {**report("LQD"), "source": "workbook"}),
                       (None, {**report(), "rows": []})):
        with pytest.raises(ValueError):
            bonds.publish(fund, data, today)
    assert not store
