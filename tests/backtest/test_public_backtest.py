from datetime import UTC, date, datetime

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.backtest import public as feed
from backend.cache import DiskCache
from scripts.build_pages import build_backtest


def csv_file(*rows, missing=None):
    header = "Date," + ",".join(feed._FUNDS.values())
    data = [f"{day}," + ",".join(
        "" if (day, column) == missing or (column.startswith("L ") and day < "2024-07-02") else value
        for column in feed._FUNDS.values()
    ) for day, value in rows]
    return "\n".join([header, *data, "," * len(feed._FUNDS)])


SAMPLE = csv_file(("2024-07-03", "13.5"), ("2024-07-02", "12"), ("2024-07-01", "11"))


@pytest.fixture
def hosted(tmp_path, monkeypatch):
    requests = []
    responses = []

    def fetch(request):
        requests.append(str(request.url))
        return responses.pop(0)

    monkeypatch.setattr(feed, "_BUNDLE", tmp_path / "missing.csv")
    app = FastAPI()
    app.include_router(feed.public_backtest_router(DiskCache(tmp_path)))
    with httpx.Client(transport=httpx.MockTransport(fetch)) as http, TestClient(app) as client:
        monkeypatch.setattr(feed.market_client, "get", lambda: http)
        yield client, requests, responses


def test_only_fixed_fund_ids_share_one_download_and_use_actual_start_dates(hosted):
    client, requests, responses = hosted
    for symbol in ("AAPL", "C", "TSP-C.US", "TSP2025", "TSP2076", "TSP2080"):
        assert client.get("/api/backtest/" + symbol).status_code == 422
    assert requests == []
    responses.append(httpx.Response(200, text=SAMPLE))
    result = client.get("/api/backtest/tsp-c")
    assert result.status_code == 200
    assert result.json() == {"symbol": "TSP-C", "prices": [
        {"date": "2024-07-01", "value": 11},
        {"date": "2024-07-02", "value": 12},
        {"date": "2024-07-03", "value": 13.5},
    ]}
    for symbol in ("TSP-LIN", "TSP2030", "TSP2075"):
        assert client.get("/api/backtest/" + symbol).json()["prices"] == result.json()["prices"][1:]
    assert requests == [feed._SOURCE]


def test_bundled_snapshot_has_all_16_funds_and_excludes_non_business_days():
    histories = feed._parse(feed._BUNDLE.read_text(encoding="utf-8"), date(2026, 12, 15))
    assert len(histories) == 16
    assert all(series[-1]["date"] == "2026-12-15" for series in histories.values())
    assert histories["TSP-C"][0]["date"] == "2003-06-02"
    assert histories["TSP2075"][0]["date"] == "2025-06-30"
    assert [histories["TSP-" + fund][-1]["value"] for fund in "CSIFG"] == [
        111.5037, 105.1819, 58.0899, 20.9685, 20.4767,
    ]


@pytest.mark.parametrize("bad", ["NaN", "inf", "-1", "0", ""])
def test_invalid_fund_prices_are_rejected(bad):
    with pytest.raises(ValueError):
        feed._parse(SAMPLE.replace("13.5", bad, 1), date(2024, 7, 3))


def test_missing_snapshot_and_failed_feed_return_a_clear_error_with_backoff(hosted):
    client, requests, responses = hosted
    responses.append(httpx.Response(403))
    for symbol in ("TSP-C", "TSP-S"):
        result = client.get("/api/backtest/" + symbol)
        assert result.status_code == 502
        assert "TSP share price history" in result.json()["detail"]
    assert requests == [feed._SOURCE]


def test_offline_fallback_then_refresh_never_regresses_to_older_or_malformed_data(hosted, monkeypatch):
    client, requests, responses = hosted
    feed._BUNDLE.write_text(SAMPLE, encoding="utf-8")
    elapsed = 0
    monkeypatch.setattr(feed, "monotonic", lambda: elapsed)
    responses.extend([
        httpx.Response(403),
        httpx.Response(200, text=csv_file(("2024-07-02", "12"), ("2024-07-01", "11"))),
        httpx.Response(200, text=csv_file(("2024-07-05", "15"), ("2024-07-03", "13.5"),
                                        ("2024-07-02", "12"), ("2024-07-01", "11"))),
        httpx.Response(200, text="<html>unavailable</html>"),
    ])
    for elapsed, end in [(0, "03"), (899, "03"), (900, "03"), (4500, "05"), (8100, "05")]:
        assert client.get("/api/backtest/TSP-F").json()["prices"][-1]["date"] == "2024-07-" + end
    assert requests == [feed._SOURCE] * 4


@pytest.mark.parametrize("missing", ["session", "lifecycle_start"])
def test_fund_refresh_rejects_entire_batch_if_history_shrinks(hosted, missing):
    client, _, responses = hosted
    rows = [("2024-07-01", "11"), ("2024-07-02", "12"), ("2024-07-03", "13.5"), ("2024-07-05", "15")]
    feed._BUNDLE.write_text(csv_file(*rows), encoding="utf-8")
    rows.append(("2024-07-08", "14"))
    if missing == "session":
        rows.pop(2)
        candidate = csv_file(*rows)
    else:
        # One lifecycle fund loses its first date while all core funds advance.
        candidate = csv_file(*rows, missing=("2024-07-02", "L 2075"))
    responses.append(httpx.Response(200, text=candidate))
    for symbol in ("TSP-C", "TSP2075"):
        prices = client.get("/api/backtest/" + symbol).json()["prices"]
        assert prices[-1]["date"] == "2024-07-05"
        assert [p["date"] for p in prices[-3:]] == ["2024-07-02", "2024-07-03", "2024-07-05"]


def test_treasury_uses_only_the_three_month_series_and_reuses_it(hosted, monkeypatch):
    monkeypatch.setattr(feed, "latest_close", lambda now: datetime(2024, 7, 1, 20, tzinfo=UTC))
    client, requests, responses = hosted
    responses.append(httpx.Response(200, text="observation_date,DGS3MO\n2024-07-01,4.25\n"))
    for _ in range(2):
        assert client.get("/api/backtest/rates/treasury").json() == {
            "rates": [{"date": "2024-07-01", "value": 4.25}],
        }
    assert requests == ["https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS3MO"]


def test_treasury_updates_reject_duplicate_observations():
    body = "Date,3 Mo\n07/01/2024,5.12\n07/01/2024,5.13\n"
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, text=body))) as client:
        with pytest.raises(ValueError, match="Duplicate Treasury observation"):
            feed.treasury_updates(client, date(2024, 7, 1), published=True)


def test_treasury_fallback_extends_the_bundle_without_revising_past_data(hosted, tmp_path, monkeypatch):
    client, requests, responses = hosted
    bundle = tmp_path / "treasury.csv"
    bundle.write_text("observation_date,DGS3MO\n2024-07-01,5.12\n")
    monkeypatch.setattr(feed, "_RATE_BUNDLE", bundle)
    responses.extend([httpx.Response(403), httpx.Response(200, text="Date,3 Mo\n07/02/2024,5.13\n07/01/2024,1\n")])
    for _ in range(2):
        rates = client.get("/api/backtest/rates/treasury").json()["rates"]
        assert rates == [{"date": "2024-07-01", "value": 5.12}, {"date": "2024-07-02", "value": 5.13}]
    assert len(requests) == 2


def test_offline_treasury_coverage(hosted):
    client, _, responses = hosted
    responses.extend([httpx.Response(502), httpx.Response(502)])
    rates = client.get("/api/backtest/rates/treasury").json()["rates"]
    assert len(rates) > 11000
    assert rates[0]["date"] == "1981-09-01"


def test_serverless_uses_mirror_and_rechecks_funds_at_close(hosted, monkeypatch):
    client, requests, responses = hosted
    monkeypatch.setattr(feed, "is_serverless", lambda: True)
    close = datetime(2024, 7, 3, 17, tzinfo=UTC)
    monkeypatch.setattr(feed, "latest_close", lambda now: close)
    fresh = csv_file(("2024-07-05", "15"), ("2024-07-03", "13.5"), ("2024-07-02", "12"), ("2024-07-01", "11"))
    responses.extend([httpx.Response(200, text=SAMPLE), httpx.Response(200, text=fresh)])
    assert client.get("/api/backtest/TSP-C").json()["prices"][-1]["date"] == "2024-07-03"
    close = datetime(2024, 7, 5, 20, tzinfo=UTC)
    assert client.get("/api/backtest/TSP-C").json()["prices"][-1]["date"] == "2024-07-05"
    assert requests == [f"{feed.PAGES_URL}/{feed.TSP_FILE}"] * 2


def test_serverless_appends_new_treasury_release_even_when_fred_succeeds(hosted, monkeypatch, tmp_path):
    _, requests, responses = hosted
    monkeypatch.setattr(feed, "is_serverless", lambda: True)
    monkeypatch.setattr(feed, "treasury_rates", lambda *_: [{"date": "2026-12-17", "value": 4.4}])
    cache = DiskCache(tmp_path)
    assert feed._rates(cache, datetime(2026, 12, 18, 20, 59, tzinfo=UTC))[-1]["date"] == "2026-12-17"
    assert requests == []
    responses.append(httpx.Response(200, text="Date,3 Mo\n12/18/2026,4.42\n12/17/2026,0\n"))
    for _ in range(2):
        rates = feed._rates(cache, datetime(2026, 12, 18, 21, 1, tzinfo=UTC))
        assert rates == [{"date": "2026-12-17", "value": 4.4}, {"date": "2026-12-18", "value": 4.42}]
    assert requests == [f"{feed.PAGES_URL}/{feed.YIELD_FILE}"]


def test_pages_retains_complete_funds_and_yields_on_partial_update(tmp_path, monkeypatch):
    bundle = tmp_path / "base.csv"
    bundle.write_text(SAMPLE)
    monkeypatch.setattr(feed, "_BUNDLE", bundle)
    tsp = tmp_path / "tsp.csv"
    prior = csv_file(("2024-07-05", "15"), ("2024-07-03", "13.5"), ("2024-07-02", "12"), ("2024-07-01", "11"))
    tsp.write_text(csv_file(("2024-07-08", "14"), ("2024-07-05", "15"), ("2024-07-02", "12"), ("2024-07-01", "11")))
    yields = "Date,3 Mo\n01/02/2026,4.0\n01/05/2026,4.1\n"

    def fetch(request):
        if request.url.path.endswith(feed.TSP_FILE):
            return httpx.Response(200, text=prior)
        if request.url.path.endswith(feed.YIELD_FILE):
            return httpx.Response(200, text=yields)
        return httpx.Response(200, text="Date,3 Mo\n01/02/2026,4.0\n01/06/2026,4.2\n")

    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        feeds = build_backtest(client, datetime(2026, 1, 6, 22, tzinfo=UTC), tmp_path, tsp)
    assert feeds["tsp"]["status"] == "stale" and feeds["tsp"]["as_of"] == date(2024, 7, 5)
    assert feeds["treasury"]["status"] == "fallback" and feeds["treasury"]["as_of"] == date(2026, 1, 5)
    assert (tmp_path / feed.TSP_FILE).read_text() == prior
    assert (tmp_path / feed.YIELD_FILE).read_text() == yields
