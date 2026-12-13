import pytest

from quantdesk import daily_refresh
from quantdesk.cache import DiskCache
from quantdesk.screener import scan


QUOTE = {"as_of": "2026-06-30", "price": 75, "high_52w": 100, "market_cap": 300, "pe": 20}


def annual(year, **overrides):
    return dict({"year": year, "end": f"{year}-12-31", "revenue": 100, "net_income": 10,
                 "debt": 20, "equity": 40, "fcf": 15}, **overrides)


def test_metrics_use_consecutive_years_and_average_equity():
    rows = [annual(2022), annual(2023, net_income=0), annual(2024, equity=60),
            annual(2025, revenue=133.1), annual(2026, revenue=999)]
    values = scan.metrics(QUOTE, {"annual": rows})
    assert len(values["annual"]) == 4
    assert values["roe"] == 20 and values["debt_equity"] == 0.5
    assert values["growth"] == pytest.approx(10)
    assert values["margin"] == pytest.approx(1000 / 133.1)
    assert values["profitable_years"] == 3
    assert values["fcf_yield"] == 5 and values["drawdown"] == -25


@pytest.mark.parametrize("equity", [None, 0, -20])
def test_invalid_equity_excludes_roe_and_current_negative_book_leverage(equity):
    for latest in (False, True):
        rows = [annual(2024), annual(2025)]
        rows[int(latest)]["equity"] = equity
        result = scan.metrics(QUOTE, {"annual": rows})
        assert result["roe"] is None
        assert result["debt_equity"] == (None if latest else 0.5)
        assert result["margin"] == 10


def test_missing_years_and_stale_statements_do_not_produce_multiyear_metrics():
    rows = [annual(y) for y in (2021, 2022, 2023, 2025)]
    gap = scan.metrics(QUOTE, {"annual": rows})
    assert gap["roe"] is gap["growth"] is gap["profitable_years"] is None
    assert gap["margin"] == 10
    stale = scan.metrics(QUOTE, {"annual": rows[:-1]})
    assert stale["annual"] == [] and stale["margin"] is stale["fcf_yield"] is None
    assert stale["drawdown"] == -25


def test_pe_rank_uses_strictly_lower_positive_prior_observations():
    history = [{"end": f"{year}-12-31", "pe": pe}
               for year, pe in enumerate([12, -3, 20, 0, 22, 18], start=2020)]
    history.append({"end": QUOTE["as_of"], "pe": 10})
    result = scan.metrics(QUOTE, {"pe_history": history})
    assert [p["value"] for p in result["valuations"]] == [12, 20, 22, 18]
    assert result["pe_count"] == 4 and result["pe_rank"] == 50
    assert scan.metrics(QUOTE, {"pe_history": history[:3]})["pe_rank"] is None
    assert scan.metrics(dict(QUOTE, pe=None), {"pe_history": history})["pe_rank"] is None


def test_peers_prefer_industry_then_sector_and_count_each_other_issuer_once():
    def stock(symbol, cik, pe, industry="Software", sector="Technology"):
        return dict(symbol=symbol, cik=cik, pe=pe, industry=industry, sector=sector)

    rows = [stock("A", 1, 120), stock("A-B", 1, 121), stock("B", 2, 10), stock("C", 3, 20),
            stock("D", 4, 30), stock("E", 5, 40), stock("F", None, 60, "Chips"),
            stock("G", None, None, "Utilities", "Utilities")]
    scan.add_peers(rows)
    for row in rows[:2]:
        assert (row["peer_group"], row["peer_pe"]) == ("Software", 25)
    assert (rows[-2]["peer_group"], rows[-2]["peer_pe"]) == ("Technology", 30)
    assert rows[-1]["peer_group"] is rows[-1]["peer_pe"] is None


def test_snapshot_accepts_partial_coverage_but_preserves_last_good_scan_on_outage(tmp_path, monkeypatch):
    members = [dict(symbol=str(i), cik=i, sector="A", industry="B") for i in range(10)]
    quotes = {str(i): QUOTE for i in range(9)}
    quotes["9"] = dict(QUOTE, as_of="2026-06-29")
    missing = {"8"}

    def statements(symbol, root):
        if symbol in missing:
            raise OSError("unavailable")
        return {"annual": [annual(2025)]}

    monkeypatch.setattr(scan, "constituents", lambda root: members)
    monkeypatch.setattr(scan, "quotes", lambda symbols: quotes)
    monkeypatch.setattr(scan, "fundamentals", statements)
    monkeypatch.setattr(scan, "filings_for_screen", lambda *_: {})
    progress = []
    result = scan.build_snapshot(tmp_path, lambda done, total: progress.append((done, total)))
    assert progress[0] == (0, 10) and progress[-1] == (10, 10)
    assert result["total"] == 10 and len(result["stocks"]) == 9
    assert {s["as_of"] for s in result["stocks"]} == {QUOTE["as_of"]}
    assert next(s for s in result["stocks"] if s["symbol"] == "8")["roe"] is None
    missing.add("7")
    with pytest.raises(ValueError, match="annual"):
        scan.build_snapshot(tmp_path)
    del quotes["0"]
    with pytest.raises(ValueError, match="quotes"):
        scan.build_snapshot(tmp_path)
    assert DiskCache(tmp_path).get_json("screener", scan.SNAPSHOT, max_age_seconds=None) == result


def test_daily_refresh_only_scans_after_local_use_and_skips_options_only(monkeypatch, tmp_path):
    calls = []

    def fake_scan(path):
        calls.append(path)
        return {"stocks": [{}], "as_of": QUOTE["as_of"]}

    monkeypatch.setattr(scan, "build_snapshot", fake_scan)
    for job in ("_puts", "_market", "_calendar", "_earnings"):
        monkeypatch.setattr(daily_refresh, job, lambda: {"ok": True})
    assert daily_refresh.run(tmp_path) == 0 and not calls
    (tmp_path / "screener").mkdir()
    assert daily_refresh.run(tmp_path, options_only=True) == 0 and not calls
    assert daily_refresh.run(tmp_path, if_due=True) == 0
    assert daily_refresh.run(tmp_path, if_due=True) == 0 and calls == [tmp_path]
    status = daily_refresh._read_status(tmp_path / "daily-refresh.json")
    assert status["sections"]["screener"] == {"ok": True, "as_of": QUOTE["as_of"], "stocks": 1}
