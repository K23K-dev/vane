"""Dated USD fixed-income holdings from the LQD and HYG issuer workbooks."""
from __future__ import annotations

import base64
import hashlib
import logging
import re
from collections import Counter
from datetime import date, datetime, timedelta
from io import BytesIO
from time import monotonic
from xml.etree import ElementTree

import httpx
from dateutil.relativedelta import relativedelta
from fastapi import HTTPException

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.sessions import EASTERN
from backend.screener.fund_ishares import _DOCUMENT, _day, _number

log = logging.getLogger(__name__)
_PRODUCTS = {
    "LQD": (239566, "iShares iBoxx $ Investment Grade Corporate Bond ETF"),
    "HYG": (239565, "iShares iBoxx $ High Yield Corporate Bond ETF"),
}
_NAMESPACE = "screener-corporates-v1"
_MAX_BYTES = 14_000_000
_SPREADSHEET = "{urn:schemas-microsoft-com:office:spreadsheet}"
FIELDS = {
    "B060": ("text", "Sector assigned to this holding by iShares. This is a proxy for industry.", "iShares sector"),
    "B920": ("date", "Holdings observation date in the iShares workbook.", "Holdings date"),
    "B921": ("price", "iShares valuation price per $100 on the holdings date. No bid or ask is implied.", "Fund price"),
    "B922": ("percent", "Yield to maturity reported by iShares on the holdings date. Values can be capped.", "Fund YTM"),
    "B923": ("percent", "Yield to worst reported by iShares on the holdings date. Values can be capped.", "Fund YTW"),
    "B924": ("number", "Modified duration in years reported by iShares.", "Modified duration"),
    "B925": ("number", "Duration in years from the issuer's Duration column.", "Fund duration"),
    "B927": ("text", "The iShares location field for this holding, which may differ from legal domicile.", "Location"),
    "B928": ("percent", "This line's weight in the portfolio, in percentage points.", "Portfolio weight"),
    "B929": ("usd", "USD market value of this position in the selected fund.", "Position value"),
    "B930": ("usd", "Principal held in the selected fund, distinct from total debt outstanding.", "Par held"),
    "B931": ("text", "Ticker of the iShares fund that disclosed this holding.", "Source fund"),
    "B932": ("text", "Unmodified holding name supplied by iShares.", "Holding name"),
    "B933": ("date", "Effective date supplied for this line. Separates positions with otherwise identical names and terms.", "Effective date"),
}


def _download(product: int) -> bytes:
    # These portfolios have thousands of lines and exceed the smaller NAV feed's size and time budgets.
    params = {
        "appSubType": "ISHARES", "appType": "PRODUCT_PAGE", "component": "fundDownload",
        "locale": "en_US", "portfolioId": product, "targetSite": "us-ishares", "userType": "individual",
    }
    deadline = monotonic() + 21
    data = bytearray()
    with market_client.get().stream("GET", _DOCUMENT, params=params, timeout=12) as response:
        response.raise_for_status()
        if int(response.headers.get("Content-Length", 0)) > _MAX_BYTES:
            raise ValueError("Oversize holdings file")
        for chunk in response.iter_bytes(chunk_size=65_536):
            if monotonic() > deadline or len(data) + len(chunk) > _MAX_BYTES:
                raise ValueError("Holdings file exceeded time or size limit")
            data.extend(chunk)
    return bytes(data)


def _holdings(raw: bytes) -> list[list[str]]:
    if (len(raw) > _MAX_BYTES or b"\0" in raw or b"<!DOCTYPE" in raw or b"<!ENTITY" in raw
            or not raw.lstrip().startswith(b"<?xml")):
        raise ValueError("Unexpected issuer workbook")
    clean = re.sub(rb"&(?!amp;|lt;|gt;|quot;|apos;|#[0-9]+;|#x[\da-fA-F]+;)", b"&amp;", raw)
    rows = []
    active = False
    for event, element in ElementTree.iterparse(BytesIO(clean), events=("start", "end")):
        if element.tag == _SPREADSHEET + "Worksheet":
            if active and event == "end":
                return rows
            active = event == "start" and element.get(_SPREADSHEET + "Name") == "Holdings"
        if element.tag == _SPREADSHEET + "Row" and event == "end":
            if active:
                row = []
                for cell in element.findall(_SPREADSHEET + "Cell"):
                    index = int(cell.get(_SPREADSHEET + "Index", len(row) + 1))
                    if not len(row) < index <= 80:
                        raise ValueError("Unexpected holdings columns")
                    row.extend([""] * (index - len(row) - 1))
                    row.append((cell.findtext(_SPREADSHEET + "Data") or "").strip())
                rows.append(row)
            element.clear()
    raise ValueError("No complete holdings sheet")


def _local_id(fund: str, name: str, maturity: date, coupon: float, effective: date) -> str:
    """Stable within this fund while the reported identity tuple remains unchanged."""
    parts = (fund, " ".join(name.upper().split()), str(maturity), str(coupon), str(effective))
    digest = hashlib.sha256("\x1f".join(parts).encode()).digest()
    return fund[0] + base64.b32encode(digest[:5]).decode("ascii")


def _position(h: dict[str, str], stamp: date, fund: str) -> dict | None:
    if h["Market Currency"] != "USD" or h["Currency"] != "USD":
        return None
    name, sector = h["Name"], h["Sector"]
    if name in ("", "--", "-") or sector in ("", "-", "--", "Cash and/or Derivatives"):
        return None
    maturity, effective = _day(h["Maturity"]), _day(h["Effective Date"])
    price, par, amount, weight, coupon = (
        _number(h[field]) for field in ("Price", "Par Value", "Market Value", "Weight (%)", "Coupon (%)")
    )
    if not (effective <= stamp < maturity and min(price, par, amount) > 0 and 0 <= weight <= 100 and 0 <= coupon < 100):
        return None
    term = ("Under 3 years" if maturity < stamp + relativedelta(years=3)
            else "3 to 10 years" if maturity <= stamp + relativedelta(years=10) else "Over 10 years")
    metrics = {
        "B011": term, "B013": "USD", "B015": maturity.isoformat(), "B060": sector, "B082": coupon,
        "B907": (maturity - stamp).days / 365.25, "B920": stamp.isoformat(), "B921": price, "B928": weight,
        "B929": amount, "B930": par, "B931": fund, "B932": name, "B933": effective.isoformat(),
    }
    if h["Location"] not in ("", "-", "--"):
        metrics["B927"] = h["Location"]
    for field, key in (("YTM (%)", "B922"), ("Yield to Worst (%)", "B923"),
                       ("Mod. Duration", "B924"), ("Duration", "B925")):
        try:
            value = _number(h[field])
        except ValueError:
            continue
        if value == 0 and key in ("B924", "B925"):
            continue  # Some distressed positions use zero alongside absent yield observations.
        metrics[key] = value
    return {
        "symbol": _local_id(fund, name, maturity, coupon, effective),
        "name": name, "sector": sector, "price": None, "history": [], "pe": None, "eps_growth": None,
        "metrics": metrics,
    }


def _snapshot(rows: list[list[str]], today: date, fund: str) -> dict:
    if rows[1][0] != _PRODUCTS[fund][1]:
        raise ValueError("Wrong holdings product")
    stamp = _day(next(row[1] for row in rows if row and row[0] == "Fund Holdings as of"))
    if not today - timedelta(days=10) <= stamp <= today:
        raise ValueError("Holdings date outside freshness policy")
    start = next(i for i, row in enumerate(rows) if "Asset Class" in row)
    header = rows[start]
    if len(set(header)) != len(header):
        raise ValueError("Ambiguous columns")
    total = 0.0
    eligible = 0
    candidates = []
    for row in rows[start+1:]:
        if not any(row):
            continue
        holding = dict(zip(header, row, strict=True))
        total += _number(holding["Weight (%)"])
        if holding["Asset Class"] != "Fixed Income":
            continue
        eligible += 1
        try:
            candidate = _position(holding, stamp, fund)
        except ValueError:
            continue
        if candidate:
            candidates.append(candidate)
    counts = Counter(r["symbol"] for r in candidates)
    positions = [r for r in candidates if counts[r["symbol"]] == 1]
    if not 98 <= total <= 102 or not positions or len(positions) < 0.95 * eligible:
        raise ValueError("Incomplete holdings portfolio")
    warnings = []
    if len(positions) != eligible:
        warnings.append(f"Excluded {eligible-len(positions)} of {eligible} fixed-income rows with expired, ambiguous or unusable terms.")
    return {
        "asset": "bond", "scope": fund, "as_of": stamp.isoformat(), "dates": [], "universe_size": eligible,
        "stale": False, "partial": bool(warnings), "warnings": warnings, "rows": positions,
    }


def corporate_snapshot(cache: DiskCache, now: datetime, refresh: bool = False, fund: str = "LQD") -> dict:
    """Caller holds the bond lock. Return a previously validated dated file on transient outages."""
    if fund not in _PRODUCTS:
        raise HTTPException(422, "Choose LQD or HYG.")
    today = now.astimezone(EASTERN).date()
    saved = cache.get_json(_NAMESPACE, fund, max_age_seconds=14 * 86400)
    if isinstance(saved, dict) and saved.get("scope") == fund and saved.get("rows"):
        if not refresh and cache.get_bytes(_NAMESPACE, fund, max_age_seconds=6 * 3600):
            return saved
    else:
        saved = None
    try:
        data = _snapshot(_holdings(_download(_PRODUCTS[fund][0])), today, fund)
        if saved and data["as_of"] < saved["as_of"]:
            raise ValueError("Holdings date moved backwards")
    except (ValueError, TypeError, IndexError, KeyError, StopIteration, httpx.HTTPError, ElementTree.ParseError) as exc:
        log.warning("Corporate holdings unavailable for %s (%s)", fund, type(exc).__name__)
        if saved:
            return {**saved, "stale": True}
        raise HTTPException(502, f"Could not load dated iShares {fund} holdings. Try refreshing.") from exc
    cache.put_json(_NAMESPACE, fund, data)
    return data
