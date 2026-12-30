"""Offline contracts for the generated catalog, custom lists and screener endpoints."""

import csv
import json
import re
from datetime import datetime
from itertools import islice, product
from string import ascii_uppercase
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener import api, bonds, details
from scripts import build_screener_catalog as catalog

ROOT = "/api/screener"
DETAILS = ROOT + "/details"
UNIVERSE = ROOT + "/universe"
NOW = datetime(2026, 12, 28, 17, tzinfo=EASTERN)
DAY = NOW.date().isoformat()


def test_checked_in_browser_catalog_and_implementation_ledger_are_reproducible():
    definitions, ledger = catalog.build()
    assert catalog.CATALOG.read_text(encoding="utf-8") == definitions, "Run python -m scripts.build_screener_catalog"
    assert catalog.TRACKER.read_text(encoding="utf-8") == ledger, "Run python -m scripts.build_screener_catalog"


def test_audited_filters_document_retirements_and_match_the_browser_catalog():
    with (catalog.DOCS / "filters.csv").open(encoding="utf-8-sig", newline="") as source:
        audit = list(csv.DictReader(source))
    with catalog.TRACKER.open(encoding="utf-8-sig", newline="") as source:
        ledger = list(csv.DictReader(source))
    by_id = {r["audit_id"]: r for r in ledger}
    assert len(audit) == len(ledger) == len(by_id) == 491
    assert set(by_id) == {r["id"] for r in audit}

    # Shared daily entries live in catalog.ts. The generator emits extra fields
    # as one JSON tuple per property in extended.ts, including non-audit metadata.
    manual = catalog.CATALOG.with_name("catalog.ts").read_text(encoding="utf-8")
    daily = re.findall(r'(?:metric\(|pivot\("[^"]+", )"(S\d{3})"', manual)
    assert len(daily) == len(set(daily))
    assert set(daily) == {r["key"] for r in ledger if r["implementation"] == "Daily"}
    definitions, aliases = catalog.CATALOG.read_text(encoding="utf-8").split("export const etfIds")
    etf_ids = json.loads(aliases.split("=", 1)[1].strip().removesuffix(";"))
    assert etf_ids == {r["key"]: r["audit_id"] for r in ledger
                       if r["key"] != r["audit_id"] and r["implementation"] != "Retired"}
    retired = {f"S{i:03}" for i in range(49, 66)} | {f"E{i:03}" for i in range(42, 59)}
    assert {r["audit_id"] for r in ledger if r["implementation"] == "Retired"} == retired
    extended = {}
    for line in definitions.splitlines():
        if line.strip().startswith('"'):
            (key, entry), = json.loads("{" + line.rstrip(",") + "}").items()
            assert key not in extended and key not in daily
            assert all(isinstance(v, str) and v.strip() for v in entry), key
            assert entry[4] in catalog.UNITS
            extended[key] = entry

    for original in audit:
        row = by_id[original["id"]]
        assert (row["asset"], row["category"], row["filter"]) == (
            original["asset"], original["category"], original["name"]
        )
        key, state = row["key"], row["implementation"]
        assert row["display"].strip() and row["method_or_gap"].strip(), row
        if state == "Retired":
            assert key not in extended and key not in daily and key not in etf_ids
            continue
        assert state in {"Daily", "Mapped", "Import only"}, row
        if key != row["audit_id"]:
            # Only an ETF's shared price or technical entry can reuse a stock key.
            stock = by_id[key]
            assert (row["asset"], stock["asset"]) == ("ETF", "Stock")
            assert row["category"] in {"Market data", "Technicals"}
            assert all(row[k] == stock[k] for k in ("category", "filter", "implementation", "display"))
        if state == "Daily":
            assert key in daily and row["asset"] in {"Stock", "ETF"}
            continue
        asset, group, label, _, _, hint, alias = extended[key]
        assert asset == row["asset"].lower() or (asset == "both" and row["asset"] in {"Stock", "ETF"})
        assert label == row["display"] and alias == row["filter"]
        assert (state == "Import only") == (group == "Imported data")
        assert row["method_or_gap"] in hint
    extras = set(extended) - {r["key"] for r in ledger}
    imports = set((catalog.DOCS / "initial-imports.txt").read_text().splitlines())
    assert len(imports) == 82
    assert all(re.fullmatch(r"[BES]9\d\d", key) or
               (key.endswith(".csv") and key[:-4] in imports and extended[key][1] == "Imported data") for key in extras)


def tickers(count):
    return ["".join(letters) for letters in islice(product(ascii_uppercase, repeat=3), count)]


def chart(symbol, kind="EQUITY", venue="NMS", currency="USD"):
    return {
        "meta": {"symbol": symbol, "instrumentType": kind, "exchangeName": venue,
                 "currency": currency, "dataGranularity": "1d"},
        "timestamp": [int(NOW.replace(hour=9, minute=30).timestamp())],
        "indicators": {"quote": [{"close": [100.0]}]},
    }


@pytest.fixture
def service(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    controls = SimpleNamespace(
        fetch=Mock(side_effect=AssertionError("Unexpected price request")),
        http=Mock(side_effect=AssertionError("Unexpected HTTP request")),
        page=Mock(return_value={"items": {}, "next": None}),
        bonds=Mock(return_value={"asset": "bond", "as_of": DAY, "rows": []}),
    )
    # Keep the real index HTML parser and replace only its HTTP transport.
    def offline_client(**kwargs):
        return httpx.Client(transport=httpx.MockTransport(controls.http), **kwargs)

    monkeypatch.setattr(details, "httpx", SimpleNamespace(Client=offline_client))
    monkeypatch.setattr(api, "datetime", Mock(now=Mock(return_value=NOW)))
    monkeypatch.setattr(api, "_fetch", controls.fetch)
    monkeypatch.setattr(api, "details_page", controls.page)
    monkeypatch.setattr(bonds, "bond_snapshot", controls.bonds)
    app = FastAPI()
    app.include_router(api.screener_router(cache))
    with TestClient(app) as client:
        controls.get = client.get
        yield controls


@pytest.mark.parametrize("path,params", [
    (ROOT, {"asset": "option"}),
    (ROOT, {"asset": "bond", "symbols": "ABC"}),
    (ROOT, {"asset": "bond", "fund": "LQD", "symbols": "ABC"}),
    (ROOT, {"asset": "etf", "fund": "LQD"}),
    (ROOT, {"fund": "HYG"}),
    (ROOT, {"asset": "bond", "fund": "UNKNOWN"}),
    (ROOT, {"refresh": "sometimes"}),
    (DETAILS, {}),
    (DETAILS, {"as_of": "2026-02-29"}),
    (DETAILS, {"as_of": "today"}),
    (DETAILS, {"as_of": DAY, "asset": "bond"}),
    (DETAILS, {"as_of": DAY, "asset": "equity"}),
    (DETAILS, {"as_of": DAY, "offset": -1}),
    (DETAILS, {"as_of": DAY, "offset": 51}),
    (DETAILS, {"as_of": DAY, "offset": "0.5"}),
    (UNIVERSE, {}),
    (UNIVERSE, {"index": "SPY"}),
])
def test_bad_request_rejected_before_provider_calls(service, path, params):
    assert service.get(path, params=params).status_code == 422
    for upstream in (service.http, service.page, service.fetch, service.bonds):
        upstream.assert_not_called()


@pytest.mark.parametrize("symbols", [
    "", "AAPL,", "ABC,,XYZ", "ABC DEF", "BRK.A.B", "TOOLONG", "1A", "X/Y",
    ",".join(tickers(51)), "ABC," * 126 + "ABC",
])
def test_snapshot_and_details_share_batch_validation(service, symbols):
    assert service.get(ROOT, params={"symbols": symbols}).status_code == 422
    assert service.get(DETAILS, params={"symbols": symbols, "as_of": DAY}).status_code == 422
    service.fetch.assert_not_called()
    service.page.assert_not_called()


def test_normalized_batch_preserves_order_and_only_matching_snapshot_can_be_enriched(service):
    symbols = ["BRK-B", *tickers(49)]
    service.fetch.side_effect = lambda path, *_args, **_kwargs: chart(path.split("/")[-1], "ETF", "PCX")
    response = service.get(ROOT, params={"asset": "etf", "symbols": " brk.b,BRK-B," + ",".join(symbols[1:])})
    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["asset"] == "etf" and snapshot["as_of"] == DAY
    assert [r["symbol"] for r in snapshot["rows"]] == symbols
    assert snapshot["universe_size"] == service.fetch.call_count == len(symbols)
    params = {"asset": "etf", "symbols": ",".join(symbols).lower(), "as_of": DAY}
    for mismatch in ({"asset": "stock"}, {"as_of": "2026-12-24"}, {"symbols": ",".join(reversed(symbols))}):
        assert service.get(DETAILS, params=params | mismatch).status_code == 409
    service.page.assert_not_called()
    assert service.get(DETAILS, params=params).status_code == 200
    assert service.page.call_args.args[1:] == (snapshot, 0, False, NOW)
    assert service.get(DETAILS, params=params | {"offset": details.PAGE, "refresh": True}).status_code == 200
    assert service.page.call_args.args[1:] == (snapshot, details.PAGE, True, NOW)
    assert service.fetch.call_count == len(symbols)


@pytest.mark.parametrize("asset,accepted,omitted", [
    ("stock", ["AAPL", "BRK-B"], ["SPY", "BND", "CAD", "OTC", "BAD", "MISS"]),
    ("etf", ["SPY", "BND"], ["AAPL", "BRK-B", "CAD", "OTC", "BAD", "MISS"]),
])
def test_mixed_custom_list_omits_wrong_asset_currency_venue_and_missing_closes(service, asset, accepted, omitted):
    requested = ["SPY", "AAPL", "BND", "BRK-B", "CAD", "OTC", "BAD", "MISS"]
    kind = "ETF" if asset == "etf" else "EQUITY"
    charts = {
        "SPY": chart("SPY", "ETF", "PCX"), "BND": chart("BND", "ETF", "NGM"),
        "AAPL": chart("AAPL"), "BRK-B": chart("BRK-B", venue="NYQ"),
        "CAD": chart("CAD", kind, currency="CAD"), "OTC": chart("OTC", kind, venue="PNK"),
        "BAD": chart("OTHER", kind),
    }

    def fetch(path, section, *_args, **_kwargs):
        symbol = path.split("/")[-1]
        if section == "quoteSummary":
            return {"price": {"symbol": symbol, "currency": "USD", "quoteType": "EQUITY"},
                    "financialData": {"financialCurrency": "USD"}, "defaultKeyStatistics": {"trailingEps": 4}}
        if symbol == "MISS":
            raise TimeoutError
        return charts[symbol]

    service.fetch.side_effect = fetch
    params = {"asset": asset, "symbols": ",".join(requested)}
    result = service.get(ROOT, params=params).json()
    assert [r["symbol"] for r in result["rows"]] == accepted
    assert result["omitted"] == omitted and result["partial"]
    assert result["universe_size"] == len(requested)
    assert all(r["pe"] == (25 if asset == "stock" else None) for r in result["rows"])
    quotes = {c.args[0].split("/")[-1] for c in service.fetch.call_args_list if c.args[1] == "quoteSummary"}
    assert quotes == (set(accepted) if asset == "stock" else set())
    assert service.get(ROOT, params=params | {"symbols": ",".join(omitted)}).status_code == 502


def test_bond_screen_bypasses_equity_providers_and_forwards_refresh(service):
    assert service.get(ROOT, params={"asset": "bond", "refresh": "true"}).json()["asset"] == "bond"
    assert service.bonds.call_args.args[1:] == (NOW, True)
    service.fetch.assert_not_called()
    service.page.assert_not_called()


def index_response(symbols):
    rows = "".join(f"<tr><td>{s}</td></tr>" for s in symbols)
    return httpx.Response(200, text=f'<table id="constituents"><tr><th>Symbol</th></tr>{rows}</table>')


@pytest.mark.parametrize("index", sorted(details.INDEXES))
def test_universe_sorts_deduplicates_and_serves_usable_cached_batches(service, index):
    url, expected = details.INDEXES[index]
    symbols = [*tickers(expected - 1), "BRK-B"]
    service.http.side_effect = [index_response(["BRK.B", "BRK.B", *reversed(symbols[:-1])])]
    for _ in range(2):
        response = service.get(UNIVERSE, params={"index": index})
        assert response.status_code == 200
        assert response.json() == {"symbols": sorted(symbols)}
    service.http.assert_called_once()
    assert str(service.http.call_args.args[0].url) == url
    for start in range(0, len(symbols), 50):
        batch = symbols[start:start + 50]
        assert list(api._universe("stock", ",".join(batch))) == batch


def test_universe_retries_outages_and_incomplete_tables_without_publishing_a_partial_list(service):
    params = {"index": "nasdaq100"}
    symbols = tickers(details.INDEXES[params["index"]][1])
    service.http.side_effect = [
        httpx.ConnectTimeout("offline"), index_response(symbols[:-1]),
        index_response(symbols[:-1] + ["A/B"]), index_response(symbols[:-1] + ["ABC1"]), index_response(symbols),
    ]
    for _ in range(4):
        assert service.get(UNIVERSE, params=params).status_code == 502
    assert service.get(UNIVERSE, params=params).json() == {"symbols": symbols}
    assert service.http.call_count == 5
    service.fetch.assert_not_called()
