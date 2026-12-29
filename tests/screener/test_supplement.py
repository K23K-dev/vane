from contextlib import contextmanager

import pytest

from backend.screener import supplement as mod


def test_dated_positive_positions_only():
    header = b"Date,Account,StockTicker,Shares,MarketValue\n"
    rows = (b"12/28/2026,SPUS,AAPL,10,120\n"
            b"12/28/2026,SPUS,MSFT,0,0\n"
            b"12/28/2026,SPUS,META,-1,120\n")
    assert mod._positive_holdings(header + rows, "2026-12-28") == {"AAPL"}
    assert not mod._positive_holdings(header + rows, "2026-12-27")
    assert not mod._positive_holdings(header + rows.replace(b"SPUS", b"OTHER"), "2026-12-28")


def test_single_request_for_multiple_tickers(monkeypatch):
    from backend.feed_http import market_client
    calls = []

    class Response:
        def raise_for_status(self):
            pass

        def iter_bytes(self, chunk_size):
            yield b"Date,Account,StockTicker,Shares,MarketValue\n12/29/2026,SPUS,MSFT,10,85\n"

    @contextmanager
    def stream(*args, **kwargs):
        calls.append(args)
        yield Response()

    monkeypatch.setattr(market_client.get(), "stream", stream)
    monkeypatch.setattr(mod, "monotonic", lambda: 123)
    mod._portfolio.cache_clear()
    try:
        assert mod.supplement_metrics("MSFT", 15, "2026-12-29") == {"S019": 1, "S921": "2026-12-29"}
        assert not mod.supplement_metrics("JPM", 15, "2026-12-29")
        assert len(calls) == 1
    finally:
        mod._portfolio.cache_clear()


def test_dated_snapshot_and_midpoint(monkeypatch):
    monkeypatch.setattr(mod, "_portfolio", lambda *args: frozenset())
    assert len(mod._REVIEWED_NAMES) == 21
    assert len(mod._GUIDANCE) == 12
    crm = mod.supplement_metrics("CRM", 173.20, "2026-12-28")
    assert crm == {"S019": 1, "S921": "2026-12-28", "S170": 10,
                   "S922": 17.32, "S923": "2027-01-31", "S924": "2026-12-02"}
    assert "S019" not in mod.supplement_metrics("CRM", 100, "2026-12-29")
    assert not mod.supplement_metrics("CRM", 100, "2026-12-01")
    assert not mod.supplement_metrics("CRM", 100, "2027-02-01")
    assert "S170" not in mod.supplement_metrics("GE", float("nan"), "2026-12-28")
    assert mod.supplement_metrics("MRK", 10, "2026-12-28")["S170"] == pytest.approx(10 / 2.795)
    assert not mod.supplement_metrics("UNH", 100, "2026-12-28")
