from collections import Counter
from pathlib import Path

from backend.screener.api import _STOCK_SECTORS
from backend.screener.jurisdiction import COUNTRIES, REVIEWED, REVIEWED_ON, SINGLE_VENUE, VENUES


def test_registration_snapshot_keeps_issuer_and_class_separate():
    assert _STOCK_SECTORS.keys() == REVIEWED.keys() == COUNTRIES.keys()
    assert len({cik for cik, _, _ in REVIEWED.values()}) == 44
    assert Counter(COUNTRIES.values()) == {"United States": 43, "Ireland": 1}
    assert REVIEWED["LIN"] == ("0001707925", "L2", "Nasdaq")
    assert COUNTRIES["LIN"] == "Ireland"
    assert REVIEWED["AVGO"][1] == REVIEWED["ORCL"][1] == "DE"
    assert REVIEWED["XOM"][:2] == ("0002115436", "TX")
    assert "GOOGL" in COUNTRIES and "GOOG" not in COUNTRIES
    assert "SPY" not in COUNTRIES


def test_single_venue_proxy_is_limited_to_matched_classes():
    assert Counter(VENUES.values()) == {"Nasdaq": 16, "NYSE": 28}
    assert SINGLE_VENUE.keys() == VENUES.keys() == REVIEWED.keys()
    assert all(value is True for value in SINGLE_VENUE.values())
    assert VENUES["WMT"] == "Nasdaq"
    assert SINGLE_VENUE.get("GOOG") is None
    assert SINGLE_VENUE.get("ORCL-PD") is None


def test_registration_document_tracks_codes_and_filing_fallbacks():
    guide = (Path(__file__).resolve().parents[2] / "docs/screener/registration.md").read_text(encoding="utf-8")
    rows = {parts[1].strip(): [s.strip() for s in parts[2:-1]]
            for line in guide.splitlines() if line.startswith("| ") and "data.sec.gov" in line
            for parts in [line.split("|")]}
    assert rows.keys() == REVIEWED.keys()
    assert REVIEWED_ON == "2026-12-29"
    for symbol, (cik, code, venue) in REVIEWED.items():
        assert len(cik) == 10 and cik.isdecimal()
        _, source, state, country, listing, method = rows[symbol]
        assert source == f"[{cik}](https://data.sec.gov/submissions/CIK{cik}.json)"
        assert (state, country, listing) == (code, COUNTRIES[symbol], venue)
        if symbol in {"AVGO", "ORCL"}:
            assert f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/" in method
        else:
            assert method == "Submissions"
