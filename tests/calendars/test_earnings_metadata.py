from datetime import UTC, datetime, timedelta

import httpx
import pytest

from backend.cache import DiskCache
from backend.calendars import earnings

NOW = datetime(2026, 12, 11, 19, tzinfo=UTC)
START = NOW.date()
END = START + timedelta(days=29)
REPORT = datetime(2026, 12, 17, 21, tzinfo=UTC)


def calendar(*rows):
    return {"from": str(START), "to": str(END), "count": len(rows), "events": [
        {"symbol": "MU", "company": "Micron", "reportDate": "2026-12-17", **row} for row in rows
    ]}


def index_html(header, symbols):
    rows = "".join(f"<tr><td><a>{symbol}</a></td><td>Example</td></tr>" for symbol in symbols)
    return f'<table id="constituents"><tr><th>{header}</th><th>Company</th></tr>{rows}</table>'


def test_verified_metadata_is_attached_to_the_correct_report_and_cached(tmp_path, monkeypatch):
    downloads = []
    def fetch(request):
        downloads.append(request.url.path)
        if request.url.host == "earningsnxt.ai":
            return httpx.Response(200, json=calendar(
                {"reportDate": "2026-12-23", "estimates": {"consensusEps": 100}, "impliedMovePct": 14},
                {"symbol": "BRK-B", "company": "Berkshire", "estimates": {"consensusEps": 0}, "impliedMovePct": 5.9},
            ))
        if str(request.url) == earnings.SP500:
            return httpx.Response(200, text=index_html("Symbol", ["BRK.B", "MU", *[f"S{i}" for i in range(501)]]))
        assert str(request.url) == earnings.NASDAQ100
        return httpx.Response(200, text=index_html("Ticker", ["MU", *[f"N{i}" for i in range(100)]]))

    calls = []
    class Yahoo:
        def get_raw_json(self, url, params, timeout):
            calls.append((url, params))
            return {"quoteSummary": {"result": [{"calendarEvents": {
                "earnings": {"earningsDate": [REPORT.timestamp()], "earningsAverage": -0.34}
            }}]}}

    quote = {"market": "us_market", "quoteType": "EQUITY", "currency": "USD", "marketCap": 858_000_000_000,
             "earningsTimestamp": REPORT.timestamp(), "earningsTimestampStart": REPORT.timestamp(),
             "earningsTimestampEnd": REPORT.timestamp(), "isEarningsDateEstimate": False}
    monkeypatch.setattr(earnings, "_quotes", lambda names: dict.fromkeys(names, quote))
    monkeypatch.setattr("backend.yahoo_client.YfData", Yahoo)
    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        result = earnings.EarningsService(DiskCache(tmp_path)).upcoming(client, NOW)
        cached = earnings.EarningsService(DiskCache(tmp_path)).upcoming(client, NOW)
    assert cached == result and len(downloads) == 3
    assert len(calls) == 1 and calls[0][0].endswith("/MU") and calls[0][1]["modules"] == "calendarEvents"
    brk, mu = result.events
    assert brk.symbol == "BRK-B" and brk.is_sp500 is True and brk.is_nasdaq100 is False
    assert brk.expected_eps == 0 and brk.implied_move_pct == 5.9
    assert mu.is_sp500 is True and mu.is_nasdaq100 is True and mu.market_cap == 858_000_000_000
    assert mu.date == REPORT.date() and mu.expected_eps == -0.34 and mu.implied_move_pct is None


@pytest.mark.parametrize("bad", [None, True, "5.1", float("inf"), float("nan"), 10**400, {}])
def test_malformed_optional_numbers_do_not_discard_dates(bad, monkeypatch):
    items = earnings._events(calendar({"estimates": {"consensusEps": bad}, "impliedMovePct": bad}), START, END)
    monkeypatch.setattr(earnings, "_quotes", lambda names: {
        "MU": {"market": "us_market", "quoteType": "EQUITY", "currency": "USD", "marketCap": bad}})
    [item], _ = earnings._verify(items, START, END)
    assert item.expected_eps is None and item.implied_move_pct is None and item.market_cap is None


def test_missing_membership_is_distinct_from_nonmembership_and_non_usd_cap_is_omitted(monkeypatch):
    items = earnings._events(calendar({"estimates": {"consensusEps": -1.25}, "impliedMovePct": -5}), START, END)
    monkeypatch.setattr(earnings, "_quotes", lambda names: {
        "MU": {"market": "us_market", "quoteType": "EQUITY", "currency": "CAD", "marketCap": 1_000}})
    verified, _ = earnings._verify(items, START, END)
    def fetch(request):
        if str(request.url) == earnings.SP500:
            raise httpx.ReadTimeout("index feed unavailable")
        return httpx.Response(200, text=index_html("Ticker", ["MU"]))
    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        earnings._enrich(client, verified)
    [item] = verified
    assert item.market_cap is None and item.is_sp500 is None and item.is_nasdaq100 is None
    assert item.expected_eps == -1.25 and item.implied_move_pct is None


@pytest.mark.parametrize("dates", [[], [REPORT.timestamp() - 86400], [REPORT.timestamp(), REPORT.timestamp() + 86400]])
def test_wrong_or_ambiguous_report_dates_cannot_supply_eps(monkeypatch, dates):
    class Yahoo:
        def get_raw_json(self, *args, **kwargs):
            return {"quoteSummary": {"result": [{"calendarEvents": {
                "earnings": {"earningsDate": dates, "earningsAverage": 8.25}
            }}]}}
    monkeypatch.setattr("backend.yahoo_client.YfData", Yahoo)
    [item] = earnings._events(calendar({}), START, END)
    assert earnings._expected_eps(item, earnings.monotonic() + 2) is None


def test_bad_yahoo_symbol_does_not_discard_other_earnings_quotes(monkeypatch):
    valid = {"symbol": "MU", "marketCap": 123}

    class Yahoo:
        def get_raw_json(self, url, **kwargs):
            return {"quoteResponse": {"result": [None, {"symbol": []}, valid, {"symbol": "OTHER"}]}}

    monkeypatch.setattr("backend.yahoo_client.YfData", Yahoo)
    assert earnings._quotes(["MU"]) == {"MU": valid}


def test_optional_eps_requests_are_bounded_and_fail_independently(monkeypatch):
    calls = []
    class Yahoo:
        def get_raw_json(self, url, **kwargs):
            calls.append(url)
            raise TimeoutError()
    monkeypatch.setattr("backend.yahoo_client.YfData", Yahoo)
    monkeypatch.setattr(earnings, "MAX_EPS_LOOKUPS", 1)
    monkeypatch.setattr(earnings, "_constituents", lambda client, url, count: {"MU"})
    items = earnings._events(calendar({"symbol": "LATER", "reportDate": "2026-12-18"}, {}, {"symbol": "SMALL"}), START, END)
    for item, cap in zip(items, [30, 20, 10], strict=True):
        item.market_cap = cap
    with httpx.Client(transport=httpx.MockTransport(lambda req: pytest.fail("Unexpected request"))) as client:
        earnings._enrich(client, items)
    assert len(calls) == 1 and calls[0].endswith("/MU")
    assert all(item.expected_eps is None for item in items) and items[1].is_sp500 is True
