"""Public, dated FedInvest price references for nominal Treasury notes and bonds."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import httpx
from bs4 import BeautifulSoup

from backend import USER_AGENT
from backend.screener.bond_math import _ny_fed_open, _root, coupon_period

_URL = "https://www.treasurydirect.gov/GA-FI/FedInvest/selectSecurityPriceDate"
_COLUMNS = ["CUSIP", "SECURITY TYPE", "RATE", "MATURITY DATE", "CALL DATE", "BUY", "SELL", "END OF DAY"]
_MONTHS = "January February March April May June July August September October November December".split()


@dataclass(frozen=True)
class Survey:
    day: date
    kind: str
    maturity: date
    coupon: float
    midpoint: float | None
    bid: float


def _parse(html: str, day: date) -> dict[str, Survey]:
    soup = BeautifulSoup(html, "html.parser")
    expected = {f"Prices For: {_MONTHS[day.month-1]} {d}, {day.year}" for d in (day.day, f"{day.day:02d}")}
    if not any(tag.get_text(" ", strip=True) in expected for tag in soup.find_all("h2")):
        raise ValueError("Unverified FedInvest observation date")
    rows = soup.select("table.data1 tr")
    if not rows or [c.get_text(" ", strip=True) for c in rows[0].find_all(["td", "th"])] != _COLUMNS:
        raise ValueError("Unexpected FedInvest price columns")
    prices, seen = {}, set()
    for row in rows[1:]:
        cells = [c.get_text(" ", strip=True) for c in row.find_all("td")]
        if len(cells) != len(_COLUMNS):
            continue
        cusip, kind, rate, mat, call, buy, sell, _ = cells
        if cusip in seen:
            prices.pop(cusip, None)
            continue
        seen.add(cusip)
        if (kind not in ("MARKET BASED NOTE", "MARKET BASED BOND") or call
                or not re.fullmatch(r"912[A-Z0-9]{5}[0-9]", cusip) or not rate.endswith("%")):
            continue
        try:
            maturity = datetime.strptime(mat, "%m/%d/%Y").date()
            coupon, mid, bid = float(rate[:-1]), float(buy), float(sell)
        except ValueError:
            continue
        if not (day < maturity and 0 < coupon < 100 and 0 < bid < 500):
            continue
        # Treasury sometimes publishes SELL only. A zero BUY is never an offer.
        if mid != 0 and not (bid <= mid < 500 and 2 * mid - bid < 500):
            continue
        prices[cusip] = Survey(day, kind.removeprefix("MARKET BASED ").title(), maturity, coupon, mid or None, bid)
    if not prices:
        raise ValueError("No eligible FedInvest price observations")
    return prices


def load_survey(today: date) -> dict[str, Survey]:
    """Submit only the public date form, using its own short-lived HTTP session."""
    with httpx.Client(timeout=4, follow_redirects=True, max_redirects=2, headers={"User-Agent": USER_AGENT}) as client:
        response = client.get(_URL).raise_for_status()
        form = BeautifulSoup(response.text, "html.parser").find("form", id="fromToDate")
        if not form:
            raise ValueError("Missing FedInvest date form")
        fields = {tag["name"]: tag.get("value", "") for tag in form.select("input[name]")}
        if fields.get("submit") != "Show Prices" or not fields.get("priceDate"):
            raise ValueError("Unrecognized FedInvest date form")
        # Treasury supplies a default date. Do not substitute the local clock for a missing date.
        for pattern in ("%m/%d/%y", "%Y-%m-%d", "%m/%d/%Y"):
            try:
                day = datetime.strptime(fields["priceDate"], pattern).date()
                break
            except ValueError:
                continue
        else:
            raise ValueError("Invalid FedInvest date")
        if not (today - timedelta(days=7) <= day <= today and _ny_fed_open(day)):
            raise ValueError("Outside the FedInvest observation window")
        fields["priceDate"] = day.isoformat()
        report = client.post(_URL, data=fields).raise_for_status()
        return _parse(report.text, day)


def survey_metrics(quote: Survey, metrics: dict, regular: bool, today: date) -> dict:
    """Use the fixed-principal rules in Treasury Financial Manual 2-4300, Appendix 1, p. 2."""
    day = quote.day
    if (day > today or not metrics.get("B901") or metrics["B901"] > day.isoformat()
            or quote.kind != metrics["B009"] or quote.maturity.isoformat() != metrics["B015"]
            or quote.coupon != metrics.get("B082") or metrics.get("B104") != 0):
        return {}
    if not regular or "B078" not in metrics:
        return {}
    # Same-day settlement scenario. 31 CFR 356 Appendix B uses a simple first
    # fractional period, followed by semiannual compounding.
    prev, following, n = coupon_period(quote.maturity, day)
    remain = (following - day).days / (following - prev).days
    coupon = quote.coupon / 2
    zero_price = 100 + coupon * (n - 1 + remain)
    if quote.bid >= zero_price - 0.000001:
        return {}  # The nominal FedInvest zero-yield transaction floor could bind.

    def dirty_price(rate: float) -> float:
        value = 100 + coupon
        for _ in range(n - 1):
            value = coupon + value / (1 + rate / 2)
        return value / (1 + remain * rate / 2)

    result = {"B913": day.isoformat(), "B003": quote.bid, "B005": quote.bid}
    accrued = coupon * (1 - remain)
    bid_yield = _root(dirty_price, quote.bid + accrued)
    if bid_yield is not None:
        result.update(B030=100 * bid_yield, B034=100 * bid_yield)
    mid = quote.midpoint
    if mid is not None and mid < zero_price - 0.000001:
        # BUY is the arithmetic mean and SELL the bid, both rounded by Treasury.
        offer = 2 * mid - quote.bid
        result.update(B001=offer, B002=offer, B004=100 * (offer - quote.bid) / mid)
        offer_yield = _root(dirty_price, offer + accrued)
        if offer_yield is not None:
            result.update(B029=100 * offer_yield, B033=100 * offer_yield)
    return result
