"""Small, public Treasury issue, financing, buyback and nominal curve requests."""
from __future__ import annotations

import csv
import logging
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, timedelta

from backend.feed_http import market_client

_FISCAL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/"
_DIRECT = "https://www.treasurydirect.gov/TA_WS/securities/search"
_CURVE = "https://www.federalreserve.gov/data/yield-curve-tables/feds200628.csv"
_FIELDS = {
    "cusip": "cusip", "security_type": "securityType", "security_term": "securityTerm",
    "auction_date": "competitiveAuctionCloseDate", "issue_date": "issueDate", "maturity_date": "maturityDate",
    "price_per100": "highPrice", "callable": "callable", "called_date": "calledDate", "dated_date": "datedDate",
    "first_int_period": "firstInterestPaymentLength", "floating_rate": "floatingRate",
    "high_yield": "highYield", "high_investment_rate": "investmentRate", "high_discnt_rate": "highRate",
    "int_payment_frequency": "frequencyOfInterestPayments", "int_rate": "interestRate",
    "min_to_issue": "minimumToIssueAmount", "multiples_to_issue": "multipleToIssueAmount",
    "original_issue_date": "originalIssueDate", "original_security_term": "originalSecurityTerm",
    "reopening": "reopening", "total_accepted": "grandTotalParAwarded",
    "inflation_index_security": "inflationProtected", "spread": "spread",
}
log = logging.getLogger(__name__)


def _fiscal(path: str, filters: str, sort: str, fields: str = "") -> list[dict]:
    params = {"filter": filters, "sort": sort, "page[size]": "10000"}
    if fields:
        params["fields"] = fields
    rows: list[dict] = []
    # Each selected slice normally fits a single page. Bound any upstream schema surprise.
    for page in range(1, 5):
        params["page[number]"] = str(page)
        body = market_client.get().get(_FISCAL + path, params=params).raise_for_status().json()
        chunk, meta = body["data"], body["meta"]
        if not isinstance(chunk, list) or not all(isinstance(r, dict) for r in chunk):
            raise ValueError("Invalid Treasury table")
        rows.extend(chunk)
        if page >= int(meta["total-pages"]):
            if len(rows) != int(meta["total-count"]):
                raise ValueError("Incomplete Treasury table")
            return rows
    raise ValueError("Excessive Treasury pages")


def _direct(today: date) -> list[dict]:
    # Fiscal Data sometimes lags. This source also includes upcoming, announced auctions.
    params = {"format": "json", "startDate": (today - timedelta(days=150)).isoformat(),
              "endDate": (today + timedelta(days=14)).isoformat()}
    data = market_client.get().get(_DIRECT, params=params).raise_for_status().json()
    output = []
    for item in data:
        if not item.get("announcementDate") or item["announcementDate"][:10] > today.isoformat():
            continue
        row = {field: item.get(name) for field, name in _FIELDS.items()}
        for field, value in row.items():
            if field.endswith("_date") and value:
                row[field] = value[:10]
        if row["security_type"] == "Bill":
            row.update(floating_rate="No", inflation_index_security="No")
        row["direct"] = True
        output.append(row)
    return output


def _curves(today: date) -> dict[str, dict]:
    # Read just the header and the trailing ~500 trading days of a multi-decade file.
    # Check the server's ETag to avoid pairing different CSV versions across requests.
    client = market_client.get()
    header = client.get(_CURVE, headers={"Range": "bytes=0-4095", "Accept-Encoding": "identity"})
    header.raise_for_status()
    lines = header.text.splitlines()
    columns = next(s for s in lines if s.startswith("Date,BETA0,")).split(",")
    if header.status_code == 206:
        response = client.get(_CURVE, headers={"Range": "bytes=-650000", "Accept-Encoding": "identity"})
        response.raise_for_status()
        if header.headers.get("etag") != response.headers.get("etag"):
            raise ValueError("Fed data changed during download")
        lines = response.text.splitlines()[1:]
    start = (today - timedelta(days=365)).isoformat()
    return {
        row["Date"]: row for row in csv.DictReader(lines, fieldnames=columns)
        if row.get("Date") and start <= row["Date"] <= today.isoformat()
    }


def load_feeds(today: date) -> dict:
    from backend.screener.bond_prices import load_survey

    feeds = load_treasury_tables(today, {
        "auctions": lambda: _fiscal(
            "accounting/od/auctions_query", f"maturity_date:gt:{today},issue_date:lte:{today}",
            "-auction_date,cusip", ",".join(_FIELDS),
        ),
        "recent auctions": lambda: _direct(today),
        "survey": lambda: load_survey(today),
    })
    feeds.setdefault("survey", {})
    return feeds


def load_treasury_tables(today: date, auction_sources: dict) -> dict:
    """Fetch the selected issue sources alongside Fiscal Data and Fed reference tables."""
    events = f"operation_date:gte:{today-timedelta(days=365)},operation_date:lte:{today}"
    jobs = {
        **auction_sources,
        "balances": lambda: _fiscal(
            "debt/mspd/mspd_table_3_market",
            f"record_date:gte:{today-timedelta(days=70)},record_date:lte:{today}",
            "-record_date,src_line_nbr",
            "record_date,security_class2_desc,maturity_date,outstanding_amt,src_line_nbr",
        ),
        "operations": lambda: _fiscal(
            "accounting/od/buybacks_operations", events, "-operation_date,operation_start_time_est",
        ),
        "buybacks": lambda: _fiscal(
            "accounting/od/buybacks_security_details", events + ",par_amt_accepted:gt:0",
            "-operation_date,operation_start_time_est,cusip_nbr",
        ),
        "curves": lambda: _curves(today),
    }
    pool = ThreadPoolExecutor(max_workers=5)
    feeds = {}
    try:
        futures = {pool.submit(job): label for label, job in jobs.items()}
        done, _ = wait(futures, timeout=12)
        for task in done:
            label = futures[task]
            try:
                feeds[label] = task.result()
            except Exception as exc:
                log.warning("Treasury %s unavailable (%s)", label, type(exc).__name__)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return feeds
