"""Bounded, optional personal-use iShares SpreadsheetML supplement."""
from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from io import BytesIO
from time import monotonic
from xml.etree import ElementTree

from backend.feed_http import market_client
from backend.market.sessions import previous_trading_day

# Key each product by both its issuer ID and an expected title in the export.
ISSUERS = {
    "IVV": (239726, "Core S&P 500"), "IWM": (239710, "Russell 2000"),
    "EFA": (239623, "MSCI EAFE"), "EEM": (239637, "MSCI Emerging Markets"),
    "USMV": (239695, "MSCI USA Min Vol"), "SGOV": (314116, "0-3 Month Treasury"),
    "SHY": (239452, "1-3 Year Treasury"), "IEF": (239456, "7-10 Year Treasury"),
    "TLT": (239454, "20+ Year Treasury"), "TIP": (239467, "TIPS Bond"),
}
_MAX_BYTES = 6_000_000
_DOCUMENT = "https://www.blackrock.com/varnish-api/blk-one01-product-data/product-data/api/v1/get-fund-document"


def _download(portfolio_id: int) -> bytes:
    params = {
        "appSubType": "ISHARES", "appType": "PRODUCT_PAGE", "component": "fundDownload",
        "locale": "en_US", "portfolioId": portfolio_id, "targetSite": "us-ishares", "userType": "individual",
    }
    deadline = monotonic() + 4.5
    data = bytearray()
    with market_client.get().stream("GET", _DOCUMENT, params=params, timeout=3) as response:
        response.raise_for_status()
        if int(response.headers.get("Content-Length", 0)) > _MAX_BYTES:
            raise ValueError("Oversize issuer file")
        for chunk in response.iter_bytes(chunk_size=65_536):
            if monotonic() > deadline or len(data) + len(chunk) > _MAX_BYTES:
                raise ValueError("Issuer file exceeded time or size limit")
            data.extend(chunk)
    return bytes(data)


def _sheets(raw: bytes) -> dict[str, list[list[str]]]:
    if (len(raw) > _MAX_BYTES or b"\0" in raw or b"<!DOCTYPE" in raw or b"<!ENTITY" in raw
            or not raw.lstrip().startswith(b"<?xml")):
        raise ValueError("Unexpected issuer file")
    # Some product names contain bare ampersands. Preserve existing XML escapes.
    clean = re.sub(rb"&(?!amp;|lt;|gt;|quot;|apos;|#[0-9]+;|#x[\da-fA-F]+;)", b"&amp;", raw)
    sheets = {"Historical": [], "Holdings": [], "Distributions": []}
    active = None
    for event, element in ElementTree.iterparse(BytesIO(clean), events=("start", "end")):
        tag = element.tag.rsplit("}", 1)[-1]
        if tag == "Worksheet":
            name = element.get("{urn:schemas-microsoft-com:office:spreadsheet}Name")
            active = sheets.get(name) if event == "start" else None
        if tag == "Row" and event == "end":
            if active is not None and (active is sheets["Holdings"] or len(active) < 35):
                active.append([(c.findtext("{*}Data") or "").strip() for c in element.findall("{*}Cell")])
            element.clear()
    return sheets


def _number(s: str) -> float:
    result = float(s.replace(",", ""))
    if not math.isfinite(result):
        raise ValueError("Invalid value")
    return result


def _day(s: str) -> date:
    return datetime.strptime(s, "%b %d, %Y").date()


def _nav(rows: list[list[str]], day: date, price: float) -> dict:
    header = rows[0]
    nav, count = header.index("NAV per Share"), header.index("Shares Outstanding")
    points = {}
    for r in rows[1:]:
        d = _day(r[header.index("As Of")])
        if d <= day:
            n, shares = _number(r[nav]), _number(r[count])
            if d in points or n <= 0 or shares <= 0:
                break
            points[d] = n, shares
    if not points or (day - max(points)).days > 7:
        return {}
    last = max(points)
    n, shares = points[last]
    out = {"E901": last.isoformat(), "E113": n, "E114": shares, "E107": n * shares}
    if last == day:
        out["E022"] = 100 * (price / n - 1)
    end = last
    creations = 0.0
    for _ in range(21):
        prior = previous_trading_day(end)
        if prior not in points:
            return out
        this_nav, this_shares = points[end]
        prior_nav, prior_shares = points[prior]
        if not (0.65 < this_shares / prior_shares < 1.5 and 0.65 < this_nav / prior_nav < 1.5):
            return out  # Ambiguous split or other discontinuity.
        creations += (this_shares - prior_shares) * this_nav
        end = prior
    out.update(E108=100 * (n * shares / (prior_nav * prior_shares) - 1),
               E110=creations, E111=100 * (n / prior_nav - 1))
    return out


_REGIONS = {
    "North America": {"United States", "Canada"},
    "Europe": {"Austria", "Belgium", "Denmark", "Finland", "France", "Germany", "Ireland", "Italy",
               "Netherlands", "Norway", "Portugal", "Spain", "Sweden", "Switzerland", "United Kingdom"},
    "Asia Pacific": {"Japan", "South Korea", "Korea (South)", "Taiwan", "India", "China", "Hong Kong",
                     "Singapore", "Australia", "New Zealand", "Malaysia", "Thailand", "Indonesia"},
    "Latin America": {"Chile", "Brazil", "Mexico", "Colombia", "Peru"},
    "Middle East and Africa": {"Israel", "Saudi Arabia", "South Africa", "Qatar", "United Arab Emirates"},
}
_DERIVATIVES = {"Futures", "Options", "Swaps", "Forwards", "FX Forwards"}
_CASH = {"Cash", "Money Market", "Cash Collateral and Margins"}


def _positions(rows: list[list[str]], day: date) -> dict:
    stamp = _day(next(r[1] for r in rows if r and r[0] == "Fund Holdings as of"))
    if not day - timedelta(days=31) <= stamp <= day:
        return {}
    idx = next(i for i, row in enumerate(rows) if "Asset Class" in row)
    header = rows[idx]
    weight = "Market Weight" if "Market Weight" in header else "Weight (%)"
    amounts, places = defaultdict(float), defaultdict(float)
    derivative = unknown = False
    unassigned = 0.0
    total = 0.0
    for row in rows[idx + 1:]:
        if not any(row):
            continue
        holding = dict(zip(header, row, strict=True))
        asset = holding["Asset Class"]
        amount = 0 if holding[weight] == "--" else _number(holding[weight])
        total += amount
        if asset in _DERIVATIVES or holding.get("Type") == "WARRANT":
            derivative = True
            continue
        if asset in _CASH or asset == "FX":
            unknown |= asset == "FX"  # Spot and derivative FX cannot be distinguished.
            continue
        if asset not in {"Equity", "Fixed Income"}:
            unknown = True
            unassigned += abs(amount)
            continue
        if asset == "Equity":
            ident = holding["Ticker"], holding["Exchange"]
            if ident[0] in {"", "-", "--"}:
                unassigned += abs(amount)
                continue
        else:
            ident = holding["Name"], holding["Maturity"], holding["Coupon (%)"]
        amounts[ident] += amount
        if amount > 0:
            region = next((r for r, names in _REGIONS.items() if holding["Location"] in names), "Other")
            places[region] += amount
    if not 98 <= total <= 102:
        return {}
    out = {"E902": stamp.isoformat(), "E104": 1}
    if derivative or not unknown:
        out["E099"] = int(derivative)
    weights = sorted((x for x in amounts.values() if x > 0), reverse=True)
    if weights:
        for n, key in ((10, "E115"), (25, "E116"), (50, "E117")):
            # Omitted tiny rights or placeholder rows must be immaterial even
            # when grouped together. Never put their weight into other positions.
            if not unassigned or (len(weights) >= n and unassigned < min(weights[n - 1], 0.005)):
                out[key] = math.fsum(weights[:n])
        if places and places.get("Other", 0) + unassigned <= 0.1 * sum(places.values()):
            out["E009"] = max(places, key=places.get)
    return out


def _income(rows: list[list[str]], day: date, price: float, frequency: int, ex_date: str | None) -> dict:
    if not frequency or not ex_date:
        return {}
    for row in rows[1:]:
        r = dict(zip(rows[0], row, strict=True))
        when = _day(r["Ex-Date"])
        if when > day:
            continue
        income = _number(r["Income"])
        if when.isoformat() != ex_date or income <= 0 or abs(income - _number(r["Total Distribution"])) > 1e-6:
            return {}
        if any(_number(r[k]) != 0 for k in ("ST Cap Gains", "LT Cap Gains", "Return of Capital")):
            return {}
        return {"E120": 100 * frequency * income / price, "E121": income * frequency}
    return {}


def issuer_data(symbol: str, price: float, day: date, frequency: int, ex_date: str | None) -> dict:
    product, title = ISSUERS[symbol]
    sheets = _sheets(_download(product))
    if title.lower() not in sheets["Holdings"][1][0].lower():
        raise ValueError("Mismatched issuer product")
    result = {}
    for read, args in ((_nav, ("Historical", price)), (_positions, ("Holdings",)),
                       (_income, ("Distributions", price, frequency, ex_date))):
        try:
            result.update(read(sheets[args[0]], day, *args[1:]))
        except (ValueError, IndexError, KeyError, StopIteration):
            # A format change on one sheet must not discard other, validated observations.
            continue
    return result
