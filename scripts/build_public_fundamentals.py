"""Make a small, price-free snapshot from the numerical facts in original 10-Ks.

Seed: python -m scripts.build_public_fundamentals --archive-cache data/cache --output screen.json
Update: python -m scripts.build_public_fundamentals --refresh screen.json --output screen.json

The seed uses just the SEC Company Facts issuer summaries and original
facts from backend.screener.archive plus an SEC submissions mirror. No quotes, exchange
feeds, index lists or mixed-provider screen files enter the output. Subsequent
updates use SEC data directly and need only the public JSON plus SEC_USER_AGENT
(name and contact email per https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import os
import re
import time
from contextlib import ExitStack
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from backend.cache import atomic_write
from backend.screener.archive import Archive
from backend.screener.filings import _facts, parse_filings
from backend.screener.scores import _cagr, _roic, measures

# The archive parser filters filed < cutoff. This is its last included day.
ARCHIVE_DAY = date(2026, 10, 4)
PANEL = "screener-sec-e4088db1b1-panel-v2"
# Public SEC submissions.zip, converted to Parquet. Pin and verify the source files.
SUBMISSIONS = ("https://huggingface.co/datasets/syncster-data/economic-data/resolve/"
               "10990903244941e14a354db9882057f32968a2a7/sec/submissions/companies")
PARTS = {
    51: "3e421ed3f14fd4b6dd31d82a2618528a51f8a401ddeda1858992b3dd02101aed",
    77: "b57dbf7fb6e2039644e12968177b865684290bc556cd6a0b6bf851b71ad5cecb",
    91: "a4172c6710823313f44fc5bdbed886d51909b7141bc6aac41f831405b6cbd07b",
    94: "c1171641e8c63250556181748fdba8f072dd4d28ee940231baf7686f9c1189f4",
}
TICKERS = "https://www.sec.gov/files/company_tickers.json"
SEC = "https://data.sec.gov"
SOURCE = "SEC EDGAR · Original 10-K filings"
_RETRIES = 3
_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


def sector(sic: str) -> str:
    """Vane groups based on the SEC's SIC codes, not a third-party classification."""
    code = int(sic) if sic and sic.isdigit() else 0
    if code in (6798, 6799):
        return "Real Estate" if code == 6798 else "Financials"
    for first, last, name in (
        (100, 999, "Agriculture"), (1000, 1499, "Mining & extraction"),
        (1500, 1799, "Construction"), (2830, 2839, "Healthcare"),
        (3570, 3579, "Technology"), (3670, 3679, "Technology"),
        (3840, 3859, "Healthcare"), (2000, 3999, "Manufacturing"),
        (4000, 4799, "Transportation"), (4800, 4899, "Communications"),
        (4900, 4999, "Utilities"), (5000, 5199, "Wholesale"),
        (5200, 5999, "Retail"), (6500, 6599, "Real Estate"),
        (6000, 6999, "Financials"), (7370, 7379, "Technology"),
        (8000, 8099, "Healthcare"), (7000, 8999, "Services"),
    ):
        if first <= code <= last:
            return name
    return "Unclassified"


def _rounded(value):
    return round(value, 4) if value is not None else None


def _dollars(value):
    return int(value) if value is not None and value == int(value) else value


def _reconcile_revenue(issuer, reports, records):
    # Contract revenue can describe only fees at a bank or a sideline business
    # at a REIT. Require a consolidated tag or both parts of net banking revenue.
    financial = issuer["sector"] in {"Financials", "Real Estate"}
    for year in reports:
        income, revenue = year["operating_income"], year["revenue"]
        if not financial and not (revenue and income and income > revenue):
            continue
        get = _facts((r for r in records if r["accn"] == year["accession"]), year["end"], 330, 400)
        if financial:
            total = get("Revenues", "SalesRevenueNet")
            interest, other = get("InterestIncomeExpenseNet"), get("NoninterestIncome")
            if total is None and interest is not None and other is not None:
                total = interest + other
        else:
            # A minority venture's Revenues can appear alongside company sales.
            total = get("RevenueFromContractWithCustomerExcludingAssessedTax",
                        "RevenueFromContractWithCustomerIncludingAssessedTax")
            if total is not None and total < income:
                total = None
        year["revenue"] = total


def stock(issuer: dict, reports: list[dict], as_of: date) -> dict | None:
    """Only contiguous, originally filed annual reports qualify for comparisons."""
    rows = []
    for row in sorted(reports, key=lambda x: (x["end"], x["filed"])):
        if not row["end"] < row["filed"] <= as_of.isoformat():
            continue
        if rows:
            days = (date.fromisoformat(row["end"]) - date.fromisoformat(rows[-1]["end"])).days
            if days == 0:
                continue
            if not 330 <= days <= 400:
                rows.clear()
        rows.append(row)
    if not rows or (as_of - date.fromisoformat(rows[-1]["end"])).days > 550:
        return None
    latest = rows[-1]
    revenue, income = latest["revenue"], latest["net_income"]
    margin = income / revenue * 100 if income is not None and revenue and revenue > 0 else None
    growth = _cagr(revenue, rows[-4]["revenue"]) if len(rows) >= 4 else None
    operating = issuer["sector"] not in {"Financials", "Real Estate"}
    roic = leverage = quality = None
    if operating:
        # Retain Vane's 25/20/20/15/10 factors. Original filings have no reliable
        # split history so omit the dilution factor and normalize 90 points to 100.
        metrics = measures({"market_cap": None}, rows[-4:])
        roic, leverage = metrics["roic"], metrics["net_leverage"]
        parts = metrics["quality_parts"][:5]
        if all(part["points"] is not None for part in parts):
            quality = round(100 * sum(p["points"] for p in parts) / sum(p["weight"] for p in parts))
    annual = []
    for i in range(max(0, len(rows) - 10), len(rows)):
        row = rows[i]
        annual.append({
            "year": row["year"], "end": row["end"], "filed": row["filed"], "accession": row["accession"],
            "revenue": _dollars(row["revenue"]), "net_income": _dollars(row["net_income"]),
            "fcf": _dollars(row["fcf"]), "roic": _rounded(_roic(rows[i - 1], row)) if i and operating else None,
        })
    return {**issuer, "quality": quality, "roic": _rounded(roic), "growth": _rounded(growth),
            "margin": _rounded(margin), "net_leverage": _rounded(leverage), "annual": annual}


def _identity(cik, symbol, profile):
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,15}", symbol):
        raise ValueError("Malformed SEC ticker.")
    name = re.sub(r"\s*[/\\]\s*(?:[A-Z]{2}|NEW)[/\\]?$", "", profile["name"]).strip(" /\\")
    return {"cik": cik, "symbol": symbol, "name": name, "sector": sector(profile.get("sic", "")),
            "industry": profile.get("sicDescription") or "Unclassified"}


def _directory():
    import pyarrow.parquet as pq

    with httpx.Client(follow_redirects=True, timeout=90) as client:
        for part, digest in PARTS.items():
            raw = client.get(f"{SUBMISSIONS}/part-{part:05}.parquet").raise_for_status().content
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("SEC directory integrity check failed.")
            source = pq.ParquetFile(io.BytesIO(raw))
            for batch in source.iter_batches(columns=["cik", "name", "sic", "sicDescription", "tickers"]):
                for row in batch.to_pylist():
                    tickers = json.loads(row["tickers"] or "[]")
                    if tickers:
                        yield int(row["cik"]), tickers[0], row


def seed(root: Path) -> list[dict]:
    """Use the same immutable CIK/day key as backend.screener.archive."""
    files = {p.stem: p for p in (root / PANEL).glob("*.cache")}
    if not files:
        raise ValueError("Missing SEC Company Facts panel.")
    stocks = []
    cutoff = ARCHIVE_DAY + timedelta(days=1)
    with ExitStack() as stack:
        archive = None
        for cik, symbol, profile in _directory():
            key = hashlib.sha256(f"{cutoff}-{cik}".encode()).hexdigest()
            if key not in files:
                continue
            issuer = _identity(cik, symbol, profile)
            reports = json.loads(files[key].read_bytes())["annual"]
            if issuer["sector"] in {"Financials", "Real Estate"} or any(
                    r.get("revenue") and (r.get("operating_income") or 0) > r["revenue"] for r in reports):
                if archive is None:
                    archive = stack.enter_context(Archive(root))
                _reconcile_revenue(issuer, reports, archive.read(cik))
            item = stock(issuer, reports, ARCHIVE_DAY)
            if item:
                stocks.append(item)
    return stocks


def _annual(payload: dict, issuer: dict, as_of: date) -> list[dict]:
    if int(payload["cik"]) != issuer["cik"]:
        raise ValueError("Company Facts returned the wrong issuer.")
    rows = [
        {**entry, "item": item, "unit_type": unit, "val_text": entry["val"]}
        for item, data in payload["facts"]["us-gaap"].items()
        for unit, observations in data["units"].items()
        for entry in observations if entry.get("form") == "10-K"
    ]
    years = parse_filings(rows, (as_of + timedelta(days=1)).isoformat())["annual"]
    _reconcile_revenue(issuer, years, rows)
    return years


def _retry_after(response: httpx.Response) -> float:
    value = response.headers.get("Retry-After", "").strip()
    if value.isdecimal():
        return float(value)
    if value:
        try:
            deadline = parsedate_to_datetime(value)
            if deadline.tzinfo is not None:
                return deadline.timestamp() - time.time()
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    return 30 if response.status_code == 429 else 0


def _sec_json(client: httpx.Client, url: str) -> dict:
    # All issuers share this sequential reader. Space even the first attempt
    # of each new URL so a refresh cannot exceed four requests per second.
    delay = .25
    attempt = 0
    while True:
        time.sleep(delay)
        retry_after = 0
        try:
            response = client.get(url)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            if attempt == _RETRIES:
                raise
        else:
            if response.status_code not in _RETRYABLE_STATUS or attempt == _RETRIES:
                return response.raise_for_status().json()
            retry_after = _retry_after(response)
            if retry_after > 300:  # Leave a longer cooldown to the next scheduled run.
                response.raise_for_status()
        delay = max(2 ** attempt, retry_after)
        attempt += 1


def refresh(previous: dict, as_of: date, get) -> list[dict]:
    """Refresh a fixed cohort using SEC submissions and only changed Company Facts."""
    if previous["source"] != SOURCE or date.fromisoformat(previous["as_of"]) > as_of:
        raise ValueError("Expected an earlier Vane SEC screen.")
    tickers = {}
    for record in get(TICKERS).values():
        tickers.setdefault(int(record["cik_str"]), []).append(record["ticker"])
    result = []
    for old in previous["stocks"]:
        cik = int(old["cik"])
        if cik not in tickers:
            continue
        profile = get(f"{SEC}/submissions/CIK{cik:010d}.json")
        if int(profile["cik"]) != cik:
            raise ValueError("SEC submissions returned the wrong issuer.")
        symbol = next((s for s in profile["tickers"] if s in tickers[cik]), None)
        if not symbol:
            raise ValueError("Inconsistent SEC issuer identifiers.")
        issuer = _identity(cik, symbol, profile)
        recent = profile["filings"]["recent"]
        prior = old["annual"][-1]
        latest = max((filed for form, filed in zip(recent["form"], recent["filingDate"], strict=True)
                      if form == "10-K" and prior["filed"] < filed <= as_of.isoformat()), default=None)
        if latest or issuer["sector"] != old["sector"]:
            payload = get(f"{SEC}/api/xbrl/companyfacts/CIK{cik:010d}.json")
            item = stock(issuer, _annual(payload, issuer, as_of), as_of)
            if latest and (not item or item["annual"][-1]["filed"] != latest):
                # Submissions can precede Company Facts. Retry from the seed next run.
                logging.getLogger(__name__).warning(
                    "Omitting %s because SEC Company Facts lack a usable 10-K filed %s.", symbol, latest
                )
                continue
            if not item:
                raise ValueError(f"Incomplete Company Facts update for {symbol}.")
            result.append(item)
        elif (as_of - date.fromisoformat(prior["end"])).days <= 550:
            result.append({**old, **issuer})
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--archive-cache", type=Path)
    mode.add_argument("--refresh", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.archive_cache:
        day = ARCHIVE_DAY
        stocks = seed(args.archive_cache)
        minimum = 400
    else:
        user_agent = os.environ.get("SEC_USER_AGENT", "").strip()
        if not (user_agent.isascii() and user_agent.isprintable()
                and re.search(r"[A-Za-z].*\s+[^\s@]+@[^\s@.]+(?:\.[A-Za-z0-9-]+)+\b", user_agent)):
            parser.error("Set SEC_USER_AGENT to your organization and contact email for EDGAR access.")
        previous = json.loads(args.refresh.read_bytes())
        day = datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=1)
        with httpx.Client(headers={"User-Agent": user_agent}, timeout=45) as client:
            stocks = refresh(previous, day, partial(_sec_json, client))
        minimum = max(400, .95 * len(previous["stocks"]))
    if (len(stocks) < minimum or len({row["symbol"] for row in stocks}) != len(stocks)
            or len({row["cik"] for row in stocks}) != len(stocks)):
        raise ValueError("Incomplete or duplicate issuer coverage. Keeping the existing screen.")
    snapshot = {"as_of": day.isoformat(), "source": SOURCE, "stocks": sorted(stocks, key=lambda row: row["symbol"])}
    atomic_write(args.output, json.dumps(snapshot, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode())
    print(f"Wrote {len(stocks)} stocks, {sum(s['quality'] is not None for s in stocks)} rated. Cutoff {day}.")


if __name__ == "__main__":
    main()
