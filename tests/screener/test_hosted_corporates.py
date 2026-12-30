"""Synthetic EDGAR disclosures for the scheduled bond refresh."""
from datetime import date, datetime
from unittest.mock import Mock

import httpx
import pytest

from backend.market.sessions import EASTERN
from backend.screener import hosted_corporates as sec

NOW = datetime(2026, 12, 29, 9, tzinfo=EASTERN)
ACCESSION = "0000000001-26-000002"
INDEX = b"""
<table>
<tr><td>497</td><td></td><td>Acc-no: 0000000001-26-000003</td><td>2026-11-10</td></tr>
<tr><td>NPORT-P/A</td><td><a href="https://example.org/">Documents</a></td>
<td>Form N-PORT<br>Acc-no: 0000000001-26-000002&nbsp;(40 Act)</td><td>2026-10-24</td></tr>
<tr><td>NPORT-P</td><td></td><td>Acc-no: 0000000001-26-000001</td><td>2026-10-23</td></tr>
</table>"""
ISSUE = b"""
<invstOrSec>
  <name>Example Co.</name><cusip>ABCD12345</cusip>
  <balance>10000</balance><units>PA</units><curCd>USD</curCd>
  <valUSD>9800</valUSD><pctVal>98</pctVal>
  <payoffProfile>Long</payoffProfile><assetCat>DBT</assetCat><invCountry>US</invCountry>
  <debtSec><maturityDt>2032-11-10</maturityDt><annualizedRt>4.75</annualizedRt></debtSec>
</invstOrSec>"""
DOCUMENT = b"""
<edgarSubmission xmlns="http://www.sec.gov/edgar/nport">
  <headerData><submissionType>NPORT-P/A</submissionType></headerData>
  <formData>
    <genInfo><regCik>0001100663</regCik><seriesId>S000004361</seriesId>
      <repPdDate>2026-08-31</repPdDate></genInfo>
    <fundInfo><netAssets>10000</netAssets></fundInfo>
    <invstOrSecs>""" + ISSUE + ISSUE.replace(b"DBT", b"EC") + b"""</invstOrSecs>
  </formData>
</edgarSubmission>"""


def parse(document=DOCUMENT, fund="LQD"):
    return sec._parse(document, fund, ACCESSION, date(2026, 10, 24), NOW.date())


@pytest.mark.parametrize("fund,series", [("LQD", "S000004361"), ("HYG", "S000016772")])
def test_refresh_takes_newest_matching_filing_and_reports_holdings_as_of_period_end(monkeypatch, fund, series):
    calls = []

    def respond(request):
        calls.append(request)
        assert request.headers["User-Agent"] == "Test research test@example.org"
        assert request.url.host == "www.sec.gov"
        if len(calls) == 1:
            assert request.url.params["CIK"] == series
            return httpx.Response(200, content=INDEX)
        return httpx.Response(200, content=DOCUMENT.replace(b"S000004361", series.encode()))

    client = httpx.Client
    monkeypatch.setenv("SEC_USER_AGENT", "Test research test@example.org")
    monkeypatch.setattr(sec, "sleep", Mock())
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    report = sec.corporate_snapshot(fund, NOW)
    assert len(calls) == 2
    assert str(calls[1].url) == report["source_url"] == sec._filing_url(ACCESSION)
    assert report["as_of"] == "2026-08-31" and report["source"] == "sec-nport"
    assert report["universe_size"] == 1 and not report["partial"]
    row, = report["rows"]
    assert row["symbol"].startswith(fund[0]) and "ABCD12345" not in str(report)
    assert row["metrics"]["B931"] == fund and row["metrics"]["B920"] == report["as_of"]
    assert row["metrics"]["B921"] == 98 and row["metrics"]["B082"] == 4.75
    assert row["metrics"]["B015"] == "2032-11-10" and row["metrics"]["B927"] == "US"
    assert "B922" not in row["metrics"]  # No issuer-quoted YTM in N-PORT.


def test_reference_stable_across_prices_but_specific_to_fund():
    def symbol(report):
        return report["rows"][0]["symbol"]

    original = symbol(parse())
    assert original == symbol(parse(DOCUMENT.replace(b"9800", b"9801")))
    assert original != symbol(parse(DOCUMENT.replace(b"S000004361", b"S000016772"), "HYG"))


@pytest.mark.parametrize("before,after", [
    (b"S000004361", b"S000016772"), (b"0001100663", b"0000000001"), (b"NPORT-P/A", b"N-CSR"),
    (b"2026-08-31", b"2026-11-30"), (b"2026-08-31", b"2024-05-31"), (b"9800", b"1000"),
    (b"2032-11-10", b"2025-04-30"), (b"4.75", b"NaN"), (b"<pctVal>98", b"<pctVal>45"),
    (b"USD</curCd>", b"EUR</curCd>"), (b"<invstOrSecs>", b"<invstOrSecs>" + ISSUE),
])
def test_invalid_or_incomplete_portfolio_rejected(before, after):
    with pytest.raises(ValueError):
        parse(DOCUMENT.replace(before, after))


def test_refuses_unknown_fund_or_unidentified_access(monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    with pytest.raises(ValueError, match="Unsupported"):
        sec.corporate_snapshot("other", NOW)
    with pytest.raises(ValueError, match="SEC_USER_AGENT"):
        sec.corporate_snapshot("LQD", NOW)
    with pytest.raises(ValueError, match="No N-PORT"):
        sec._latest(b"<html><body>Request blocked</body></html>")
