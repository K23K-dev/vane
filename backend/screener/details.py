"""Local, paged enrichments. Never replace a valid daily snapshot on a secondary outage."""
from __future__ import annotations

import logging
import re
from datetime import date, datetime
from math import isfinite
from threading import Lock
from time import monotonic

import httpx

from backend.cache import DiskCache
from backend.calendars.earnings import NASDAQ100, SP500, _constituents, _quotes, listing_exchange
from backend.market.sessions import EASTERN
from .sessions import FIELDS as SESSION_FIELDS, RETIRED_SESSION_FIELDS, session_metrics
from .listings import common_stock_metrics
from .jurisdiction import COUNTRIES, SINGLE_VENUE, VENUES
from .offering import offering_metrics
from .supplement import supplement_metrics
from .cfi import cfi_values

log = logging.getLogger(__name__)
PAGE = 15
DETAILS = "screener-details-v4"
SUMMARY = "screener-profiles-v1"
MODULES = {
    "stock": ("price,defaultKeyStatistics,financialData,summaryDetail,earningsTrend,earningsHistory,"
              "earnings,calendarEvents,assetProfile,quoteType"),
    "etf": "price,summaryDetail,defaultKeyStatistics,fundProfile,fundPerformance,topHoldings,quoteType,assetProfile",
}
INDEXES = {"sp500": (SP500, 500), "nasdaq100": (NASDAQ100, 100)}
TICKER = re.compile(r"[A-Z]{1,5}(?:-[A-Z])?")
_index_lock = Lock()
FIELDS = {
    "S001": ("number", "Yahoo mean analyst recommendation. 1 is strong buy and 5 is strong sell.",
             "Yahoo analyst mean"),
    "S004": ("text", "Jurisdiction of incorporation from reviewed SEC issuer filings, December 2026. Available for reviewed listings only.",
             "Registration country"),
    "S005": ("text", "U.S. listing venue from Nasdaq Trader or the quote provider."),
    "S006": ("text", "Nasdaq tier decoded from the listing code. Other venues have no value.", "Nasdaq tier"),
    "S007": ("percent", "Yahoo float shares divided by shares outstanding, restricted to 0–100%."),
    "S008": ("shares", "Reported float shares from Yahoo. Provider observation dates may vary."),
    "S009": ("text", "Membership in Vane’s S&P 500 and Nasdaq-100 constituent lists. Current snapshot only.",
             "Index membership"),
    "S010": ("text", "Industry label from the Yahoo company profile.", "Industry"),
    "S016": ("flag", "Single U.S. listing venue in reviewed SEC and Nasdaq Trader records. Does not establish global primary status.",
             "One venue in directories"),
    "S017": ("date", "Most recent past earnings timestamp reported by Yahoo, Eastern date. Excludes same-day releases.",
             "Last earnings date"),
    "S018": ("text", "Provider sector or a reviewed sector mapping when available.", "Sector"),
    "S020": ("text", "Trading currency verified on this listing."),
    "S021": ("text", "Yahoo listing type, verified against daily bars.", "Instrument type"),
    "S022": ("price", "Mean analyst target from Yahoo, where currency and coverage are available.", "Mean target"),
    "S023": ("percent", "Mean analyst target divided by the regular close, less one.", "Target upside %"),
    "S024": ("shares", "Provider-reported shares outstanding for this ticker. Multi-class totals can differ.",
             "Shares outstanding"),
    "S025": ("date", "Earliest future earnings date supplied by Yahoo. The date may be estimated.",
             "Next earnings date"),
    "S900": ("date", "End of the trailing period used for stock statements.", "TTM through"),
    "S901": ("date", "Last annual statement end date.", "Fiscal year end"),
    "S902": ("date", "Forecast period end date for the provider estimate.", "Forecast end"),
    "S903": ("date", "Most recent balance sheet date in use.", "Balance date"),
}


def members(cache: DiskCache, index: str) -> list[str]:
    url, count = INDEXES[index]
    with _index_lock:
        current = cache.get_json("screener-index", index, max_age_seconds=86400)
        if (isinstance(current, list) and count <= len(current) <= count + 10
                and all(isinstance(s, str) and TICKER.fullmatch(s) for s in current)):
            return current
        with httpx.Client(follow_redirects=True) as client:
            symbols = _constituents(client, url, count)
        if not symbols or not all(TICKER.fullmatch(s) for s in symbols):
            return []
        result = sorted(symbols)
        cache.put_json("screener-index", index, result)
        return result


def profile(cache: DiskCache, symbol: str, asset: str, as_of: str, deadline: float, refresh: bool = False):
    from .api import _fetch

    key = f"{asset}:{as_of}:{symbol}"
    data = None if refresh else cache.get_json(SUMMARY, key, max_age_seconds=86400)
    if not data:
        data = _fetch(
            f"v10/finance/quoteSummary/{symbol}", "quoteSummary", deadline,
            modules=MODULES[asset], formatted="false",
        )
        quote = data["price"]
        expected = "ETF" if asset == "etf" else "EQUITY"
        if (quote.get("symbol"), quote.get("currency"), quote.get("quoteType", expected)) != (symbol, "USD", expected):
            raise ValueError("Incorrect issuer profile")
        cache.put_json(SUMMARY, key, data)
    return data


def _day(t):
    if type(t) in (int, float) and 0 < t < 4102444800:
        return datetime.fromtimestamp(t, EASTERN).date().isoformat()
    return None


def identity(row: dict, summary: dict, quote: dict, as_of: str, indexes: dict) -> dict:
    stats, financial = summary.get("defaultKeyStatistics") or {}, summary.get("financialData") or {}
    company = summary.get("assetProfile") or {}
    info = summary.get("price", {})
    if quote.get("currency") != "USD" or quote.get("quoteType") != "EQUITY":
        quote = {}
    sector = row["sector"] if row["sector"] != "Other" else company.get("sector")
    found = [name for name, symbols in indexes.items() if row["symbol"] in symbols]
    values = {
        "S005": listing_exchange(info) or info.get("exchangeName"),
        "S006": {"NMS": "Global Select", "NGM": "Global Market", "NCM": "Capital Market"}.get(info.get("exchange")),
        "S009": " / ".join(found) or ("Neither" if all(indexes.values()) else None),
        "S010": company.get("industry"), "S018": sector, "S020": "USD", "S021": "Equity",
    }
    if not all(indexes.values()):
        values.pop("S009")
    if not common_stock_metrics(row["symbol"]):
        return values
    dates = ((summary.get("calendarEvents") or {}).get("earnings") or {}).get("earningsDate") or []
    actual = _day(quote.get("earningsTimestamp"))
    if actual and actual < as_of:
        values["S017"] = actual
    future = [_day(ts) for ts in [*dates, quote.get("earningsTimestampStart")]]
    values["S025"] = min((day for day in future if day and day > as_of), default=None)
    for key, x in (("S008", stats.get("floatShares")), ("S024", stats.get("sharesOutstanding")),
                   ("S001", financial.get("recommendationMean")), ("S022", financial.get("targetMeanPrice"))):
        if type(x) in (int, float) and isfinite(x) and x > 0:
            values[key] = x
    if "S008" in values and values.get("S024", 0) >= values["S008"]:
        values["S007"] = 100 * values["S008"] / values["S024"]
    if financial.get("financialCurrency") != "USD":
        values.pop("S022", None)
    if "S022" in values:
        values["S023"] = 100 * (values["S022"] / row["price"] - 1)
    return values


def _clean(values: dict) -> dict:
    return {k: int(v) if type(v) is bool else v for k, v in values.items()
            if (isinstance(v, str) and v.strip()) or (isinstance(v, (int, float)) and isfinite(v))}


def detail_key(asset, as_of, symbol, price, sector, venue=None, prior=None):
    key = f"{asset}:{as_of}:{symbol}:{price}:{sector}"
    return f"{key}:{venue}:{prior}" if venue else key


def clean_details(asset, symbol, item):
    """Apply listing eligibility to old detail records from disk and shared storage."""
    metrics = item["metrics"]
    if asset == "stock" and not common_stock_metrics(symbol):
        allowed = {"S005", "S006", "S009", "S010", "S018", "S020", "S021", *SESSION_FIELDS}
        clean = {**item, "metrics": {k: v for k, v in metrics.items() if k in allowed},
                 "missing": [key for key in item.get("missing", []) if key != "statements"]}
        clean.pop("eps_growth", None)
        return clean
    if RETIRED_SESSION_FIELDS.isdisjoint(metrics):
        return item
    return {**item, "metrics": {k: v for k, v in metrics.items() if k not in RETIRED_SESSION_FIELDS}}


def decorate(asset, as_of, symbol, item):
    item = clean_details(asset, symbol, item)
    if asset == "stock" and symbol in VENUES and item["metrics"].get("S005") == VENUES[symbol].upper():
        item = {**item, "metrics": {**item["metrics"], "S004": COUNTRIES[symbol],
                                      "S016": int(SINGLE_VENUE[symbol])}}
    extra = cfi_values(asset, symbol, item["metrics"], as_of)
    return {**item, "metrics": {**item["metrics"], **extra}} if extra else item


def details_page(cache: DiskCache, snapshot: dict, offset: int, refresh: bool, now: datetime) -> dict:
    from .api import _batch, _fetch

    asset, as_of = snapshot["asset"], snapshot["as_of"]
    day = date.fromisoformat(as_of)
    rows = {row["symbol"]: row for row in snapshot["rows"][offset:offset + PAGE]}
    # Preserve the directory cache key so existing regular-session data is reusable.
    keys = {s: detail_key(asset, as_of, s, r["price"], r["sector"], r.get("exchange"),
                          r.get("previous", {}).get("S038")) for s, r in rows.items()}
    expires = 900 if now.date() == day else 86400
    saved = {s: cache.get_json(DETAILS, k, max_age_seconds=expires) for s, k in keys.items()}
    pending = [s for s in rows if refresh or not saved[s] or saved[s].get("missing")]
    deadline = monotonic() + 16
    quotes, indexes = {}, {}
    if pending and asset == "stock":
        quotes = _quotes(pending)
        indexes = {"S&P 500": members(cache, "sp500"), "Nasdaq-100": members(cache, "nasdaq100")}

    def load(symbol: str):
        row = rows[symbol]
        values, missing = {}, []
        try:
            summary = profile(cache, symbol, asset, as_of, deadline, refresh and asset == "etf")
            if asset == "stock":
                from .issuers import issuer_metrics
                values.update(identity(row, summary, quotes.get(symbol, {}), as_of, indexes))
                if common_stock_metrics(symbol):
                    report = issuer_metrics(symbol, row["price"], summary, as_of)
                    if (summary.get("financialData") or {}).get("financialCurrency") == "USD" and "period" not in report:
                        missing.append("statements")
                    for k, field in (("period", "S900"), ("annual", "S901"), ("forecast", "S902"), ("balance", "S903")):
                        if k in report:
                            report[field] = report.pop(k)
                    values.update(report)
            else:
                from .funds import fund_metrics
                values.update(fund_metrics(symbol, row["price"], summary, as_of, missing=missing))
        except Exception as exc:
            log.debug("Screener profile %s failed (%s)", symbol, type(exc).__name__)
            missing.append("profile")
        try:
            result = _fetch(f"v8/finance/chart/{symbol}", "chart", deadline,
                            range="1mo", interval="5m", includePrePost="false")
            values.update(session_metrics(result, symbol, asset, day, now))
        except Exception as exc:
            log.debug("Screener bars %s failed (%s)", symbol, type(exc).__name__)
            missing.append("intraday")
        values.update(offering_metrics(symbol, asset, row["price"], as_of))
        if asset == "stock":
            values.update(supplement_metrics(symbol, row["price"], as_of))
        metrics = _clean(values)
        item = {"metrics": metrics, "missing": missing, "retrieved": now.isoformat(timespec="seconds")}
        if not missing or not saved[symbol] or saved[symbol].get("missing"):
            cache.put_json(DETAILS, keys[symbol], item)
        return item

    updated = _batch(pending, load, deadline)
    output = {}
    for symbol in rows:
        item = updated.get(symbol)
        if symbol not in pending:
            item = saved[symbol]
        elif saved[symbol] and (not item or (item.get("missing") and not saved[symbol].get("missing"))):
            item = {**saved[symbol], "cached": True}
        if item:
            output[symbol] = decorate(asset, as_of, symbol, item)
    return {"asset": asset, "as_of": as_of, "items": output,
            "next": offset + PAGE if offset + PAGE < len(snapshot["rows"]) else None}
