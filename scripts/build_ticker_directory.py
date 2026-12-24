"""Refresh the local search directory with python -m scripts.build_ticker_directory [folder].

A folder containing both Nasdaq Trader files reproduces a snapshot offline.
The web build uses the checked-in TSV. Curated names live in symbols.json.
"""

from __future__ import annotations

import argparse
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from backend.cache import atomic_write

BASE = "https://www.nasdaqtrader.com/dynamic/SymDir/"
OUTPUT = Path(__file__).resolve().parents[1] / "web/src/lib/listings.tsv"
HEADERS = {
    "nasdaqlisted.txt": "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares",
    "otherlisted.txt": "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol",
}
MIN_ROWS = {"nasdaqlisted.txt": 4000, "otherlisted.txt": 6000}
MIN_LISTINGS = 10_000
SYMBOL = re.compile(r"[A-Z]{1,5}(?:-[A-Z])?")
# Nasdaq marks some exchange-traded notes as ETFs. A fund tracking bonds,
# preferred stock or an ETN ticker is still a fund.
DEBT = re.compile(r"\b(?:ETNs?|exchange[ -]traded notes?|trust (?:securities )?certificates?)\b", re.I)
EXCLUDED = re.compile(
    r"\b(?:warrants?|rights?|notes?|debentures?|bonds due|mortgage bonds?|preferred|preference"
    r"|STRATS|CorTS|capital trust [IVX]+|Tr Ctf|perpetual|subordinated debt)\b|%", re.I,
)
ADR = re.compile(r"\s+(?:(?:American|Global) Deposit[ao]ry (?:Shares?|Receipts?)|ADSs?|ADRs?)\b", re.I)
SHARE = re.compile(
    r"\s+(?:(?:new|subordinate|limited|non[- ]?voting|voting|registered|capital|common|ordinary|ord"
    r"|new york registry|ny registry)\s+)*(?:stock|shares?|units?)\b"
    r"(?=\s*(?:,|of beneficial|of limited|representing|when-issued|new\b|\$|\(|$))", re.I,
)
CLASS = re.compile(r"\b(Class|Series) ([A-Z])\b", re.I)


def display_name(symbol: str, name: str, etf: bool, nasdaq: bool) -> str | None:
    name = " ".join(name.split())
    if DEBT.search(name) and not re.search(r"\bETF\b", name, re.I):
        return None
    if etf:
        if name.lower() == "common units":
            return None
        name = re.sub(r"^Common (?:Shares|Units) of Beneficial Interest of ", "", name, flags=re.I)
        if name.lower() in {"etf", "common shares of beneficial interest"}:
            return f"{symbol} ETF"
        name = re.sub(r"(?<=\d)a\?\?(?=\d)", "-", name)
        return re.sub(r"\bETF ETF\b", "ETF", name)

    # Nasdaq separates the issue type with a dash. Check that suffix so
    # issuer names such as Preferred Bank do not disqualify ordinary stock.
    issuer, _, issue = name.rpartition(" - ") if nasdaq else ("", "", name)
    if EXCLUDED.search(issue) and not re.search(r"preferred (?:and |& )?income.*fund", issue, re.I):
        return None
    if re.search(r"\bunits?\b", issue, re.I) and not re.search(
        r"\b(?:common units|units of beneficial interest|units representing limited partner)", issue, re.I
    ):
        return None
    if issue.lower() == "depositary shares":
        return None

    share_class = CLASS.search(name)
    suffix = ""
    if "-" in symbol:
        suffix = " Class " + symbol[-1]
    elif share_class:
        suffix = f" {share_class[1].title()} {share_class[2].upper()}"
    if ADR.search(name):
        suffix += " ADR"
    issuer = issuer or ADR.split(name, 1)[0]
    issuer = re.split(r"\s+\(each representing", issuer, flags=re.I)[0]
    issuer = SHARE.split(CLASS.split(issuer, 1)[0], 1)[0].strip()
    issuer = re.sub(r"\s+\(The\)$", "", issuer, flags=re.I)
    issuer = re.sub(r",?\s+(?:incorporated|inc|corporation|corp|plc|limited|ltd)\.?$", "", issuer, flags=re.I)
    return issuer.rstrip(", ") + suffix


def parse_file(filename: str, text: str) -> tuple[date, dict[str, str]]:
    lines = text.splitlines()
    if not lines or lines[0] != HEADERS[filename] or len(lines) < MIN_ROWS[filename] + 2:
        raise ValueError(f"Missing or incomplete {filename}")
    trailer = re.fullmatch(r"File Creation Time:\s*(\d{10}:\d{2})\|+", lines[-1])
    if not trailer:
        raise ValueError(f"Missing timestamp in {filename}")
    day = datetime.strptime(trailer[1], "%m%d%Y%H:%M").date()
    fields = lines[0].split("|")
    test, etf = fields.index("Test Issue"), fields.index("ETF")
    listings = {}
    for number, line in enumerate(lines[1:-1], 2):
        row = line.split("|")
        if (len(row) != len(fields) or not row[0].strip() or not row[1].strip()
                or row[test] not in ("N", "Y") or row[etf] not in ("N", "Y")):
            raise ValueError(f"Invalid row {number} in {filename}")
        symbol = row[0].replace(".", "-")
        if row[test] == "Y" or not SYMBOL.fullmatch(symbol):
            continue
        name = display_name(symbol, row[1], row[etf] == "Y", filename == "nasdaqlisted.txt")
        if name is None:
            continue
        if not name or symbol in listings:
            raise ValueError(f"Missing name or duplicate symbol {symbol}")
        listings[symbol] = name
    return day, listings


def build(folder: Path | None = None) -> dict[str, str]:
    listings = {}
    days = set()
    for filename in HEADERS:
        if folder is None:
            data = httpx.get(BASE + filename, timeout=20).raise_for_status().content
        else:
            data = (folder / filename).read_bytes()
        day, batch = parse_file(filename, data.decode("utf-8-sig"))
        if listings.keys() & batch.keys():
            raise ValueError("Duplicate tickers across directories")
        listings.update(batch)
        days.add(day)
    if len(days) != 1:
        raise ValueError("Mismatched directory publication dates")
    if folder is None:
        today = datetime.now(ZoneInfo("America/New_York")).date()
        if not today - timedelta(days=7) <= day <= today:
            raise ValueError("Stale or future directory publication")
    return listings


def refresh(folder: Path | None = None, output: Path = OUTPUT) -> None:
    listings = build(folder)
    if len(listings) < MIN_LISTINGS:
        raise ValueError(f"Only {len(listings)} eligible listings. Check both inputs.")
    # display_name collapses whitespace so each row has exactly two fields.
    body = "".join(f"{symbol}\t{name}\n" for symbol, name in sorted(listings.items()))
    atomic_write(output, body.encode("utf-8"))
    print(f"Wrote {len(listings):,} listings to {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    refresh(parser.parse_args().folder)
