import hashlib
import json
import sys
from datetime import date
from functools import partial

import httpx
import pytest

from scripts import build_public_fundamentals as feed


ISSUER = {"cik": 45, "name": "Example", "symbol": "ABC", "sector": "Technology", "industry": "Computers"}
DAY = date(2026, 10, 4)


def annual(year, **changes):
    row = dict(year=year, end=f"{year}-12-31", filed=f"{year + 1}-02-01",
               accession=f"0000000045-{(year + 1) % 100:02d}-000001",
               revenue=100 * 1.1 ** (year - 2022), net_income=10 * 1.2 ** (year - 2022), fcf=5,
               operating_income=25 * 1.1 ** (year - 2022), invested_capital=100, tax_rate=.2,
               debt=10, cash=10, ebitda=20, shares=None)
    return {**row, **changes}


def test_quality_scales_five_factors_without_a_split_adjustment_or_market_prices():
    rows = [annual(y) for y in range(2012, 2026)]
    company = feed.stock(ISSUER, rows, DAY)
    assert len(company["annual"]) == 10
    assert company["annual"][0]["year"] == 2016
    assert company["annual"][-1]["roic"] == 26.62
    assert company["roic"] == 24.2733
    assert company["growth"] == 10
    assert company["quality"] == 100
    assert company["net_leverage"] == 0
    assert company["margin"] == 12.9827
    rows[-1]["fcf"] = None
    partial = feed.stock(ISSUER, rows, DAY)
    assert partial["quality"] is None and partial["annual"][-1]["fcf"] is None
    assert partial["roic"] == company["roic"]


def test_filings_are_original_consecutive_and_public_by_cutoff():
    rows = [annual(2021), annual(2023), annual(2024), annual(2025), annual(2025, filed="2026-04-03", fcf=99),
            annual(2026)]
    company = feed.stock(ISSUER, rows[::-1], DAY)
    assert [entry["year"] for entry in company["annual"]] == [2023, 2024, 2025]
    assert company["annual"][-1]["fcf"] == 5
    assert company["growth"] is company["roic"] is company["quality"] is None
    assert feed.stock(ISSUER, [annual(2023)], DAY) is None
    bank = feed.stock({**ISSUER, "sector": "Financials"}, [annual(year) for year in range(2022, 2026)], DAY)
    assert bank["margin"] and bank["growth"] == 10
    assert bank["quality"] is bank["net_leverage"] is bank["roic"] is None
    assert all(row["roic"] is None for row in bank["annual"])


def test_seed_uses_only_dated_sec_panel_and_sec_metadata(tmp_path, monkeypatch):
    def directory():
        yield 45, "ABC", {"name": "Example /DE/", "sic": "3571", "sicDescription": "Computers"}
        yield 46, "XYZ", {"name": "Other", "sic": "1000"}

    monkeypatch.setattr(feed, "_directory", directory)
    key = hashlib.sha256(b"2026-10-05-45").hexdigest() + ".cache"
    (tmp_path / feed.PANEL).mkdir()
    (tmp_path / feed.PANEL / key).write_text(json.dumps({"annual": [annual(2025, price=123, extra="private")]}))
    (tmp_path / "screener").mkdir()
    (tmp_path / "screener" / key).write_text("not a valid file")
    result, = feed.seed(tmp_path)
    assert {k: result[k] for k in ISSUER} == ISSUER
    assert set(result["annual"][0]) == {"year", "end", "filed", "accession", "revenue", "net_income", "fcf", "roic"}


def test_direct_updates_use_company_facts_only_for_changed_annual_reports():
    old = feed.stock(ISSUER, [annual(2024)], date(2025, 6, 1))
    previous = {"source": feed.SOURCE, "as_of": "2025-06-01", "stocks": [old]}
    recent = {"form": ["10-Q", "10-K"], "filingDate": ["2026-04-05", "2025-02-01"]}
    profile = {"cik": "0000000045", "tickers": ["ABC"], "name": "Example", "sic": "3571",
               "sicDescription": "Computers", "filings": {"recent": recent}}
    entry = {"form": "10-K", "fp": "FY", "accn": "0000000045-26-000001",
             "end": "2025-12-31", "filed": "2026-02-01"}
    inputs = {feed.TICKERS: {"0": {"ticker": "ABC", "cik_str": 45}},
              f"{feed.SEC}/submissions/CIK0000000045.json": profile}
    assert feed.refresh(previous, date(2026, 3, 1), inputs.__getitem__) == [old]
    recent["filingDate"][1] = "2026-02-01"
    facts = {"Assets": {"units": {"USD": [{**entry, "val": 200}]}}}
    for tag, amount in [("NetCashProvidedByUsedInOperatingActivities", 30),
                        ("PaymentsToAcquirePropertyPlantAndEquipment", 12), ("Revenues", 120)]:
        facts[tag] = {"units": {"USD": [{**entry, "start": "2025-01-01", "val": amount}]}}
    payload = {"cik": 45, "facts": {"us-gaap": facts}}
    inputs[f"{feed.SEC}/api/xbrl/companyfacts/CIK0000000045.json"] = payload
    company, = feed.refresh(previous, DAY, inputs.__getitem__)
    assert company["annual"][0]["fcf"] == 18 and company["annual"][0]["revenue"] == 120
    assert company["annual"][0]["accession"] == entry["accn"]
    payload["cik"] = 99
    with pytest.raises(ValueError, match="wrong issuer"):
        feed.refresh(previous, DAY, inputs.__getitem__)


@pytest.mark.parametrize("latest_parsed_year", [None, 2023, 2024, 2025])
def test_refresh_requires_latest_10k_at_cutoff_and_keeps_other_issuers(monkeypatch, caplog, latest_parsed_year):
    cutoff = date(2026, 2, 1)
    old = feed.stock(ISSUER, [annual(2023)], date(2024, 3, 1))
    other = {**feed.stock(ISSUER, [annual(2025)], cutoff), "cik": 46, "symbol": "XYZ"}
    previous = {"source": feed.SOURCE, "as_of": cutoff.isoformat(), "stocks": [old, other]}
    inputs = {feed.TICKERS: {}, f"{feed.SEC}/api/xbrl/companyfacts/CIK0000000045.json": {}}
    for cik, symbol in [(45, "ABC"), (46, "XYZ")]:
        inputs[feed.TICKERS][str(cik)] = {"ticker": symbol, "cik_str": cik}
        inputs[f"{feed.SEC}/submissions/CIK{cik:010d}.json"] = {
            "cik": cik, "tickers": [symbol], "name": "Example", "sic": "3571", "sicDescription": "Computers",
            "filings": {"recent": {"form": ["10-K", "10-K", "10-K", "10-Q"],
                                   "filingDate": ["2027-02-01", "2025-02-01", "2026-02-01", "2026-03-01"]}},
        }
    parsed = [annual(latest_parsed_year)] if latest_parsed_year else []
    monkeypatch.setattr(feed, "_annual", lambda payload, issuer, as_of: parsed)
    result = feed.refresh(previous, cutoff, inputs.__getitem__)
    if latest_parsed_year == 2025:
        assert result == [feed.stock(ISSUER, parsed, cutoff), other]
        assert not caplog.records
    else:
        assert result == [other]
        assert "Omitting ABC" in caplog.text and "2026-02-01" in caplog.text


def test_contract_fees_alone_are_not_consolidated_bank_revenue():
    year = annual(2025, operating_income=10, revenue=5)
    fee = {"item": "RevenueFromContractWithCustomerExcludingAssessedTax", "unit_type": "USD",
           "val_text": 95, "accn": year["accession"], "start": "2025-01-01", "end": year["end"]}
    feed._reconcile_revenue(ISSUER, [year], [fee])
    assert year["revenue"] == 95
    bank = {**ISSUER, "sector": "Financials"}
    feed._reconcile_revenue(bank, [year], [fee])
    assert year["revenue"] is None
    items = [fee, {**fee, "item": "NoninterestIncome", "val_text": 10},
             {**fee, "item": "InterestIncomeExpenseNet", "val_text": 30}]
    feed._reconcile_revenue(bank, [year], items)
    assert year["revenue"] == 40


def test_sec_reader_paces_separate_urls_and_retries_transient_errors(monkeypatch):
    waits = []
    monkeypatch.setattr(feed.time, "sleep", waits.append)
    results = iter([httpx.ReadTimeout("timeout"), httpx.RemoteProtocolError("interrupted"), 503, 200, 200])

    def handler(request):
        result = next(results)
        if isinstance(result, Exception):
            raise result
        return httpx.Response(result, json={"url": str(request.url)})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        for url in (feed.TICKERS, f"{feed.SEC}/submissions/CIK0000000045.json"):
            assert feed._sec_json(client, url) == {"url": url}
    assert waits == [.25, 1, 2, 4, .25]


@pytest.mark.parametrize(("header", "delay"), [
    ("13", 13), ("Thu, 01 Jan 1970 00:00:20 GMT", 20), ("invalid", 30), ("0", 1),
])
def test_sec_throttling_respects_retry_after(monkeypatch, header, delay):
    waits = []
    monkeypatch.setattr(feed.time, "sleep", waits.append)
    monkeypatch.setattr(feed.time, "time", lambda: 0)
    replies = iter([httpx.Response(429, headers={"Retry-After": header}), httpx.Response(200, json={})])
    with httpx.Client(transport=httpx.MockTransport(lambda request: next(replies))) as client:
        assert feed._sec_json(client, feed.TICKERS) == {}
    assert waits == [.25, delay]


@pytest.mark.parametrize(("status", "waits"), [
    (403, [.25]), (404, [.25]), (429, [.25]), (502, [.25, 1, 2, 4]),
])
def test_sec_request_failures_preserve_snapshot(tmp_path, monkeypatch, status, waits):
    snapshot = tmp_path / "screen.json"
    previous = json.dumps({"source": feed.SOURCE, "as_of": "2020-01-01", "stocks": []})
    snapshot.write_text(previous)
    monkeypatch.setenv("SEC_USER_AGENT", "Vane <research@example.org>")
    monkeypatch.setattr(sys, "argv", ["build", "--refresh", str(snapshot), "--output", str(snapshot)])
    slept = []
    monkeypatch.setattr(feed.time, "sleep", slept.append)

    def send(request):
        assert request.headers["User-Agent"] == "Vane <research@example.org>"
        headers = {"Retry-After": "600"} if status == 429 else {}
        return httpx.Response(status, headers=headers)

    monkeypatch.setattr(httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(send)))
    with pytest.raises(httpx.HTTPStatusError) as exc:
        feed.main()
    assert exc.value.response.status_code == status
    assert slept == waits
    assert snapshot.read_text() == previous


@pytest.mark.parametrize("identity", ["", "Vane", "research@example.org", "Vane research@example.org\nInjected: bad"])
def test_sec_requires_identifying_header_before_refresh(monkeypatch, identity, capsys):
    monkeypatch.setenv("SEC_USER_AGENT", identity)
    monkeypatch.setattr(sys, "argv", ["build", "--refresh", "missing.json", "--output", "screen.json"])
    with pytest.raises(SystemExit) as exc:
        feed.main()
    assert exc.value.code == 2
    assert "SEC_USER_AGENT" in capsys.readouterr().err
