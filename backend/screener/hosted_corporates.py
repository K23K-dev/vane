"""Public LQD and HYG corporate debt positions from SEC Form N-PORT."""
from __future__ import annotations

import base64
import hashlib
import math
import os
import re
from collections import Counter
from datetime import date, datetime, timedelta
from time import monotonic, sleep
from xml.etree import ElementTree as ET

import httpx
from dateutil.relativedelta import relativedelta

from backend.market.sessions import EASTERN

_SERIES = {"LQD": "S000004361", "HYG": "S000016772"}
_CIK = "0001100663"
_BASE = "https://www.sec.gov"


def _holding(fund: str, stamp: date, name: str, identifier: str, country: str,
             maturity: str, rate: str, balance: str, amount: str, percent: str) -> dict:
    name = " ".join(name.split())
    end = date.fromisoformat(maturity)
    coupon, par, value, weight = map(float, (rate, balance, amount, percent))
    if (not name or name in {"N/A", "-"} or len(name) > 300 or end <= stamp or not 0 <= coupon < 100
            or not 0 < par < 1e13 or not 0 < value < 1e13 or not 0 <= weight <= 100):
        raise ValueError("Invalid debt terms")
    price = value * 100 / par
    if not math.isfinite(price):
        raise ValueError("Invalid position value")
    term = ("Under 3 years" if end < stamp + relativedelta(years=3)
            else "3 to 10 years" if end <= stamp + relativedelta(years=10) else "Over 10 years")
    # Use a fund-specific internal reference. No instrument identifiers are exported.
    identity = identifier if identifier not in ("", "000000000", "N/A") else f"{name}|{end}|{coupon}"
    digest = hashlib.sha256(f"{fund}|{identity}".encode()).digest()
    ref = fund[0] + base64.b32encode(digest[:5]).decode("ascii")
    metrics = {
        "B011": term, "B013": "USD", "B015": end.isoformat(), "B082": coupon,
        "B907": (end - stamp).days / 365.25, "B920": stamp.isoformat(), "B921": price,
        "B928": weight, "B929": value, "B930": par, "B931": fund, "B932": name,
    }
    if re.fullmatch("[A-Z]{2}", country):
        metrics["B927"] = country
    return {"symbol": ref, "name": name, "sector": "", "price": None, "history": [],
            "pe": None, "eps_growth": None, "metrics": metrics}


def _filing_url(accession: str) -> str:
    if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
        raise ValueError("Invalid N-PORT accession")
    return f"{_BASE}/Archives/edgar/data/{int(_CIK)}/{accession.replace('-', '')}/primary_doc.xml"


def _snapshot(fund: str, stamp: date, accession: str, holdings, net_assets: float) -> dict:
    candidates = []
    eligible = 0
    for terms in holdings:
        eligible += 1
        try:
            candidates.append(_holding(fund, stamp, *terms))
        except (ValueError, TypeError, OverflowError):
            continue
    counts = Counter(row["symbol"] for row in candidates)
    rows = [r for r in candidates if counts[r["symbol"]] == 1]
    rows.sort(key=lambda r: (-r["metrics"]["B929"], r["symbol"]))
    weight = sum(r["metrics"]["B928"] for r in rows)
    value = sum(r["metrics"]["B929"] for r in rows)
    if (len(rows) < 0.95 * eligible or not 85 <= weight <= 110 or not net_assets > 0
            or not math.isclose(value * 100 / net_assets, weight, abs_tol=0.2)):
        raise ValueError("Incomplete N-PORT corporate debt portfolio")
    warnings = []
    if eligible != len(rows):
        warnings.append(f"Excluded {eligible - len(rows)} of {eligible} debt holdings with ambiguous or unusable terms.")
    return {"source": "sec-nport", "source_url": _filing_url(accession), "asset": "bond", "scope": fund,
            "as_of": stamp.isoformat(), "dates": [], "universe_size": eligible, "stale": False,
            "partial": bool(warnings), "warnings": warnings, "rows": rows}


def _latest(index: bytes) -> tuple[date, str]:
    from bs4 import BeautifulSoup

    filings = []
    for row in BeautifulSoup(index, "html.parser").select("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td")]
        if len(cells) < 4 or cells[0] not in {"NPORT-P", "NPORT-P/A"}:
            continue
        match = re.search(r"Acc-no:\s*(\d{10}-\d{2}-\d{6})\b", cells[2])
        if match:
            filings.append((date.fromisoformat(cells[3]), match[1]))
    if not filings:
        raise ValueError("No N-PORT filings found for fund series")
    return max(filings)


def _positions(root: ET.Element):
    for item in root.iter("invstOrSec"):
        if (item.findtext("assetCat") != "DBT" or item.findtext("payoffProfile") != "Long"
                or item.findtext("curCd") != "USD" or item.findtext("units") != "PA"):
            continue
        yield tuple(item.findtext(field, "").strip() for field in (
            "name", "cusip", "invCountry", "debtSec/maturityDt", "debtSec/annualizedRt",
            "balance", "valUSD", "pctVal",
        ))


def _parse(document: bytes, fund: str, accession: str, filed: date, today: date) -> dict:
    if b"\0" in document or b"<!DOCTYPE" in document or b"<!ENTITY" in document:
        raise ValueError("Invalid N-PORT XML")
    root = ET.fromstring(document)
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    if (root.findtext("headerData/submissionType") not in {"NPORT-P", "NPORT-P/A"}
            or root.findtext("formData/genInfo/regCik", "").zfill(10) != _CIK
            or root.findtext("formData/genInfo/seriesId") != _SERIES[fund]):
        raise ValueError("Unexpected N-PORT filing or fund series")
    stamp = date.fromisoformat(root.findtext("formData/genInfo/repPdDate", ""))
    if not today - timedelta(days=180) <= stamp <= filed <= today:
        raise ValueError("Unexpected N-PORT report date")
    net_assets = float(root.findtext("formData/fundInfo/netAssets", ""))
    return _snapshot(fund, stamp, accession, _positions(root), net_assets)


def _download(client: httpx.Client, url: str, limit: int, deadline: float) -> bytes:
    content = bytearray()
    with client.stream("GET", url) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes(65536):
            if len(content) + len(chunk) > limit or monotonic() > deadline:
                raise ValueError("N-PORT download exceeded limits")
            content.extend(chunk)
    return bytes(content)


def corporate_snapshot(fund: str, now: datetime) -> dict:
    """Scheduled publication only. Never fetch EDGAR on behalf of visitors."""
    if fund not in _SERIES:
        raise ValueError("Unsupported bond fund")
    agent = os.environ.get("SEC_USER_AGENT", "").strip()
    if not agent:
        raise ValueError("SEC_USER_AGENT required for N-PORT refresh")
    # Both funds share a registrant with hundreds of unrelated ETFs. Search
    # by series, then verify the series again in the downloaded document.
    index = f"{_BASE}/cgi-bin/browse-edgar?CIK={_SERIES[fund]}&action=getcompany&type=NPORT-P"
    deadline = monotonic() + 30
    with httpx.Client(headers={"User-Agent": agent, "Accept-Encoding": "gzip, deflate"}, timeout=12) as client:
        filed, accession = _latest(_download(client, index, 1_000_000, deadline))
        sleep(0.25)
        document = _download(client, _filing_url(accession), 12_000_000, deadline)
    return _parse(document, fund, accession, filed, now.astimezone(EASTERN).date())
