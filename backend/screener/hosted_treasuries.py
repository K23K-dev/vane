"""Scheduled Treasury issues from Fiscal Data and the Federal Reserve Board."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from backend.market.sessions import EASTERN
from backend.screener import bond_feeds, bonds

# The updated Fiscal Data auction table contains results and announced future
# events. Map only fields used by the existing issue and buyback calculations.
_RENAMED = {
    "auction_date": "comp_auction_close_date",
    "price_per100": "high_price",
    "first_int_period": "first_int_payment_length",
    "high_investment_rate": "investment_rate",
    "high_discnt_rate": "high_rate",
    "min_to_issue": "min_to_issue_amt",
    "multiples_to_issue": "multiples_to_issue_amt",
    "total_accepted": "grand_total_par_awarded",
    "inflation_index_security": "inflation_protected",
}
_FIELDS = {key: _RENAMED.get(key, key) for key in bond_feeds._FIELDS}


def _auctions(today: date) -> list[dict]:
    records = bond_feeds._fiscal(
        "accounting/od/treasury_securities_auctions_v2",
        f"maturity_date:gt:{today},announcemt_date:lte:{today}",
        "-comp_auction_close_date,cusip", ",".join([*_FIELDS.values(), "announcemt_date"]),
    )
    auctions = []
    for source in records:
        announced = bonds._date(source.get("announcemt_date"))
        if not announced or announced > today:
            continue
        row = {key: source.get(field) for key, field in _FIELDS.items()}
        # A future 13-week bill can set a scheduled FRN reset. Only settled
        # auctions with positive awards can enter the issue universe.
        row["announced"] = True
        if row["security_type"] == "Bill":
            # Some reopenings mark inapplicable flags null instead of No.
            for key in ("floating_rate", "inflation_index_security"):
                if row[key] in (None, "null"):
                    row[key] = "No"
        auctions.append(row)
    return auctions


def treasury_snapshot(now: datetime) -> dict:
    """Produce a dated publication without TreasuryDirect feeds or a disk cache."""
    today = now.astimezone(EASTERN).date()
    feeds = bond_feeds.load_treasury_tables(today, {"auctions": lambda: _auctions(today)})
    report = bonds._snapshot(feeds, today, fiscal_only=True)
    rows = report["rows"]
    # Reject truncated tables and old auction files, even if the HTTP response
    # declared a complete page. A normal session includes roughly 465 issues.
    if len(rows) < 350 or {r["sector"] for r in rows} != {"Bill", "Note", "Bond", "TIPS", "FRN"}:
        raise ValueError("Incomplete Treasury universe.")
    if max(r["metrics"]["B902"] for r in rows) < (today - timedelta(days=12)).isoformat():
        raise ValueError("Stale Treasury auctions.")
    report["source"] = "fiscal-data"
    return report
