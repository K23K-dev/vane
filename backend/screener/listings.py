"""Nasdaq and NYSE stocks and U.S. ETFs from Nasdaq Trader's public symbol directories."""
from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import datetime, timedelta
from threading import Lock

import httpx
from fastapi import HTTPException

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.sessions import EASTERN, latest_close_check

log = logging.getLogger(__name__)
_NAMESPACE = "screener-listings-v1"
_KEY = "us-equities-etfs"
_lock = Lock()
_FILES = {"NASDAQ": "nasdaqlisted.txt", "NYSE": "otherlisted.txt"}
_VENUES = {
    "N": "NYSE", "P": "NYSE Arca", "Z": "Cboe BZX", "A": "NYSE American",
    "V": "IEX", "M": "NYSE Texas", "F": "TXSE",
}
# Safety floors for a cold cache. A warm refresh also checks prior counts.
_MINIMUM = {"NASDAQ": 3000, "NYSE": 2200}
_ETF_MINIMUM = {"NASDAQ": 900, "NYSE Arca": 2000, "Cboe BZX": 1100}
_MAX_BYTES = 4 * 1024 * 1024
_SYMBOL = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)*")
_LISTED = re.compile(r"[A-Z0-9]+(?:[.-][A-Z0-9]+|\$[A-Z0-9]*)?")
_NY_NONSTOCK = re.compile(r"(?:\.WS(?:\.[A-Z])?w?|\.U|rw?)$")
_ETN = re.compile(r"\b(?:ETNs?|exchange[- ]traded notes?)\b", re.I)
_ETF = re.compile(r"\b(?:ETFs?|exchange[- ]traded funds?)\b", re.I)
_DEBT = re.compile(
    r"\b(?:notes?|debentures?|ETNs?|exchange[- ]traded funds?|ETFs?|STRATS|CorTS|ZONES|"
    r"synthetic fixed[- ]income|structured repackaged|backed tr certs|pplus tr|mortgage bonds?)\b"
    r"|\bbonds?\b[, ]+(?:\d|due\b)|\bbonds?$", re.I,
)
_UNIT_INTEREST = re.compile(
    r"\b(?:preferred|preference|common|depositary|beneficial|partnership|trust)\s+units?\b"
    r"|\bunits?\s+of\s+beneficial\s+interest\b|\bL\.?P\.?\s+units?\b", re.I,
)


def common_stock_metrics(symbol: str) -> bool:
    """Preferred and temporary issues may receive the common stock's profile."""
    return "-P" not in symbol and not symbol.endswith(("-WI", "-WD"))


def _equity(name: str, cqs: str) -> bool:
    # Prefer the Nasdaq security description to the issuer's own name. A bond
    # fund can issue common stock and an ADR can represent units or rights.
    label = name.rsplit(" - ", 1)[-1]
    if _NY_NONSTOCK.search(cqs) or _DEBT.search(label):
        return False
    # The 2026 TVA 10-K identifies both of these as debt, even though the
    # directory labels TVC "Common Stock". Keep this exception issuer-specific.
    if cqs in {"TVC", "TVE"} and name.startswith("Tennessee Valley Authority"):
        return False
    if re.search(r"\bwarrants?\b", label, re.I):
        return False
    if re.search(r"\bAmerican Depositary Shares?\b", label, re.I):
        return True
    if re.search(r"\brights?\b", label, re.I):
        return False
    if re.search(r"\bunits?\b", label, re.I):
        return bool(_UNIT_INTEREST.search(label)) and not re.search(r"\bconsist(?:s|ing)?\b", label, re.I)
    return True


def _symbol(listed: str, cqs: str) -> str:
    # ACT .V can mean a voting class (MKC.V) or a temporary when-issued line.
    # CQS distinguishes the two. $A is a preferred series, distinct from .A.
    if not _LISTED.fullmatch(listed):
        raise ValueError("Unexpected directory symbol")
    if cqs.endswith("w"):
        return cqs[:-1].replace("p", "-P").replace(".", "-") + "-WI"
    if cqs.endswith(".WD"):
        return cqs[:-3].replace("p", "-P").replace(".", "-") + "-WD"
    return listed.replace("$", "-P").replace(".", "-")


def _parse(text: str, exchange: str) -> tuple[datetime, list[dict], list[dict]]:
    lines = text.lstrip("\ufeff").strip().splitlines()
    if len(lines) < 3:
        raise ValueError("Empty directory")
    match = re.fullmatch(r"File Creation Time:\s*(\d{10}:\d{2})\|*", lines[-1])
    if not match:
        raise ValueError("Incomplete directory footer")
    stamp = datetime.strptime(match[1], "%m%d%Y%H:%M").replace(tzinfo=EASTERN)
    header = lines[0].split("|")
    other = exchange == "NYSE"
    ticker = "ACT Symbol" if other else "Symbol"
    required = {ticker, "Security Name", "Test Issue", "ETF"}
    required.update({"Exchange", "CQS Symbol"} if other else {"Market Category", "Financial Status"})
    if len(header) != len(set(header)) or not required.issubset(header):
        raise ValueError("Unexpected directory columns")
    stocks, etfs = [], []
    for line in lines[1:-1]:
        record = dict(zip(header, line.split("|"), strict=True))
        if record["Test Issue"] not in {"Y", "N"} or record["ETF"] not in {"Y", "N"}:
            raise ValueError("Unknown directory flags")
        if record["Test Issue"] == "Y":
            continue
        etf = record["ETF"] == "Y"
        if not etf and (record.get("NextShares") == "Y" or (other and record["Exchange"] != "N")):
            continue
        listed = record[ticker].strip()
        name = " ".join(record["Security Name"].split())
        cqs = record["CQS Symbol"].strip() if other else ""
        venue = _VENUES.get(record["Exchange"]) if other else "NASDAQ"
        if not name or not listed or not venue or (other and not cqs):
            raise ValueError("Missing directory identity")
        if etf:
            # The flag includes notes. In a fund name, e.g. ETNG, "ETN" can
            # also be the underlying ticker (Eaton), so respect the ETF label.
            if _ETN.search(name) and not _ETF.search(name):
                continue
        elif not _equity(name, cqs):
            continue
        rows = etfs if etf else stocks
        rows.append({"symbol": _symbol(listed, cqs), "listed_symbol": listed,
                     "name": name, "exchange": venue})
    return stamp, stocks, etfs


def _download(filename: str) -> str:
    url = "https://www.nasdaqtrader.com/dynamic/SymDir/" + filename
    data = bytearray()
    with market_client.get().stream("GET", url, timeout=5) as reply:
        reply.raise_for_status()
        for chunk in reply.iter_bytes():
            if len(data) + len(chunk) > _MAX_BYTES:
                raise ValueError("Oversized directory")
            data.extend(chunk)
    return data.decode("utf-8-sig")


def _counts(rows: list[dict], seen: set[str], *, etf: bool = False) -> Counter:
    """Validate new and cached directories, including normalized join keys."""
    native = set()
    counts = Counter()
    venues = {"NASDAQ", *_VENUES.values()} if etf else set(_FILES)
    minimums = _ETF_MINIMUM if etf else _MINIMUM
    for row in rows:
        symbol = row["symbol"]
        if (row["exchange"] not in venues or not _SYMBOL.fullmatch(symbol)
                or not _LISTED.fullmatch(row["listed_symbol"]) or not isinstance(row["name"], str)
                or not row["name"].strip() or symbol in seen or row["listed_symbol"] in native):
            raise ValueError("Invalid or ambiguous listing")
        counts[row["exchange"]] += 1
        seen.add(symbol)
        native.add(row["listed_symbol"])
    if any(counts[k] < minimum for k, minimum in minimums.items()):
        raise ValueError("Directory below completeness threshold")
    return counts


def _read(cache: DiskCache, now: datetime) -> dict | None:
    saved = cache.get_json(_NAMESPACE, _KEY, max_age_seconds=7 * 86400)
    if not isinstance(saved, dict):
        return None
    try:
        seen = set()
        generated = datetime.fromisoformat(saved["generated"])
        retrieved = datetime.fromisoformat(saved["retrieved"])
        if (not now.date() - timedelta(days=7) <= generated.date() <= retrieved.date() <= now.date()
                or generated.tzinfo is None or retrieved.tzinfo is None
                or _counts(saved["rows"], seen) != saved["counts"]
                or _counts(saved["etfs"], seen, etf=True) != saved["etf_counts"]):
            return None
        return saved
    except (ValueError, TypeError, KeyError):
        return None


def _refresh(now: datetime, saved: dict | None) -> dict:
    stamps, rows, etfs = [], [], []
    for venue, filename in _FILES.items():
        stamp, entries, funds = _parse(_download(filename), venue)
        stamps.append(stamp)
        rows.extend(entries)
        etfs.extend(funds)
    oldest = min(stamps)
    if oldest.date() != max(stamps).date() or oldest.date() > now.date():
        raise ValueError("Directory dates disagree or are in the future")
    if oldest.date() < now.date() - timedelta(days=7):
        raise ValueError("Outdated directory")
    seen = set()
    counts = _counts(rows, seen)
    etf_counts = _counts(etfs, seen, etf=True)
    if saved:
        if oldest < datetime.fromisoformat(saved["generated"]):
            raise ValueError("Directory timestamps regressed")
        if (any(counts[k] < prior * 0.90 for k, prior in saved["counts"].items())
                or any(etf_counts[k] < prior * 0.90 for k, prior in saved["etf_counts"].items()
                       if k in _ETF_MINIMUM or prior >= 50)):
            raise ValueError("Directory lost over 10% of a venue")
    rows.sort(key=lambda row: row["symbol"])
    etfs.sort(key=lambda row: row["symbol"])
    return {"generated": oldest.isoformat(), "retrieved": now.isoformat(),
            "counts": dict(counts), "rows": rows, "etf_counts": dict(etf_counts), "etfs": etfs}


def get_listings(cache: DiskCache, now: datetime, refresh: bool = False) -> dict:
    """Current non-test equity-like Nasdaq and NYSE securities."""
    return _get(cache, now, refresh, etf=False)


def get_etf_listings(cache: DiskCache, now: datetime, refresh: bool = False) -> dict:
    """Current non-test ETF-flagged U.S. listings excluding explicit notes."""
    return _get(cache, now, refresh, etf=True)


def _get(cache: DiskCache, now: datetime, refresh: bool, *, etf: bool) -> dict:
    """Return a single, coherent dated pair, or a clearly marked cached pair."""
    now = now.astimezone(EASTERN)
    latest = latest_close_check(now).date()
    with _lock:
        saved = _read(cache, now)
        warnings = []
        # A Friday file fetched Saturday is still fresh for an hour. Always
        # recheck on a change of Eastern date, even across a short interval.
        if (refresh or not saved or saved["retrieved"][:10] != now.date().isoformat()
                or now - datetime.fromisoformat(saved["retrieved"]) >= timedelta(hours=1)):
            try:
                current = _refresh(now, saved)
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("Listing directory unavailable (%s)", type(exc).__name__)
                if not saved:
                    raise HTTPException(502, "Could not verify the U.S. listing directory. Try refreshing.") from exc
                warnings.append("Listing refresh failed. Showing the last verified U.S. listing directory.")
            else:
                cache.put_json(_NAMESPACE, _KEY, current)
                saved = current
        day = saved["generated"][:10]
        if day < latest.isoformat():
            warnings.append("The listing directory predates the latest completed session.")
        return {"rows": saved["etfs" if etf else "rows"], "as_of": day, "stale": bool(warnings), "warnings": warnings}
