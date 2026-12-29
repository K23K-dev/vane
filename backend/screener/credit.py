"""Current public issuer disclosures for exact, reviewed LQD/HYG holding names."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import httpx
from bs4 import BeautifulSoup, SoupStrainer

from backend.cache import DiskCache
from backend.feed_http import market_client

SOURCES = {
    "JPMORGAN CHASE & CO": ("JPMorgan Chase & Co.", "https://www.jpmorganchase.com/ir/fixed-income"),
    "BANK OF AMERICA CORP MTN": ("Bank of America Corporation", "https://investor.bankofamerica.com/fixed-income/credit-ratings"),
    "HSBC HOLDINGS PLC": ("HSBC Holdings plc", "https://www.hsbc.com/investors/fixed-income-investors/credit-ratings"),
}
FIELDS = {
    "B043": ("text", "Vane median of three mapped long-term parent grades on a common letter scale. "
             "Uses senior grades where indicated. This is not a rating of the individual bond.", "Parent median (Vane)"),
    "B044": ("text", "Vane classifies the parent median at BBB− or better as investment grade. "
             "This describes the issuer proxy only.", "Parent grade band (Vane)"),
    "B934": ("date", "Eastern date of retrieval of the issuer disclosure. Not a rating action date.", "Ratings checked"),
    "B935": ("text", "Basis of the three long-term grades. Senior credit is a proxy for issuer credit.", "Ratings basis"),
}
for i, agency in enumerate(("Fitch", "Moody’s", "S&P")):
    for j, term in enumerate(("long term", "outlook", "short term")):
        FIELDS[f"B{47+3*i+j:03}"] = (
            "text", f"{agency} {term} as listed on the parent’s investor relations page. "
            "Check the basis and retrieval date. Senior credit can differ from an issuer rating. No issue-level inference.",
            f"{agency} parent {term}",
        )
# The two scales share notch order through Caa3/CCC-. Exclude lower, default,
# withdrawn and missing grades from any conversion.
LETTERS = "AAA AA+ AA AA- A+ A A- BBB+ BBB BBB- BB+ BB BB- B+ B B- CCC+ CCC CCC-".split()
MOODYS = "Aaa Aa1 Aa2 Aa3 A1 A2 A3 Baa1 Baa2 Baa3 Ba1 Ba2 Ba3 B1 B2 B3 Caa1 Caa2 Caa3".split()
SHORT = [{"F1+", "F1", "F2", "F3", "B", "C"}, {"P-1", "P-2", "P-3", "NP"},
         {"A-1+", "A-1", "A-2", "A-3", "B", "C"}]


def parse_credit(name: str, html: str) -> dict:
    issuer = SOURCES[name][0]
    doc = BeautifulSoup(html, "html.parser", parse_only=SoupStrainer(["h2", "h3", "h4", "h5", "p", "table"]))
    for table in doc.find_all("table"):
        rows = [[c.get_text(" ", strip=True).replace("’", "'").replace("−", "-")
                 for c in tr.find_all(["th", "td"])] for tr in table.find_all("tr")]
        if not rows:
            continue
        if issuer == "HSBC Holdings plc":
            if rows[0] != [issuer] or len(rows) < 8 or rows[1][-2:] != ["Rating", "Outlook"]:
                continue
            groups = []
            for i, agency in enumerate(("Fitch", "Moody's", "Standard and Poor's")):
                long, short = rows[2 + i * 2:4 + i * 2]
                if len(long) != 4 or long[:2] != [agency, "Long Term / Senior"] or len(short) != 3 or short[0] != "Short Term":
                    return {}
                groups.append((long[2], long[3], short[1]))
            basis = "HSBC · long term / senior"
        else:
            heading = table.find_previous(["h2", "h3", "h4", "h5", "p"])
            if not heading or heading.get_text(" ", strip=True) != issuer or len(rows) < 4:
                continue
            jpm = issuer == "JPMorgan Chase & Co."
            header = ["Moody's", "S&P" if jpm else "Standard & Poor's", "Fitch"]
            if rows[0][1:] != header or any(len(r) != 4 for r in rows[1:4]):
                return {}
            if [r[0] for r in rows[1:4]] != ["Outlook", "Long-term issuer rating" if jpm else "Long-term senior",
                                             "Short-term issuer rating" if jpm else "Short-term"]:
                return {}
            groups = [(rows[2][i], rows[1][i], rows[3][i]) for i in (3, 1, 2)]
            basis = "JPMorgan · issuer" if jpm else "BofA · senior"
        result = {"B935": basis}
        grades = []
        for i, (long, outlook, short) in enumerate(groups):
            scale = MOODYS if i == 1 else LETTERS
            if long in scale:
                grades.append(scale.index(long))
                result[f"B{47+i*3:03}"] = long
                if outlook in {"Stable", "Positive", "Negative", "Developing"}:
                    result[f"B{48+i*3:03}"] = outlook
            if short in SHORT[i]:
                result[f"B{49+i*3:03}"] = short
        if len(grades) == 3:
            median = sorted(grades)[1]
            result["B043"] = LETTERS[median]
            result["B044"] = "Investment grade" if median <= 9 else "Speculative grade"
        return result if grades else {}
    return {}


def _get(cache: DiskCache, name: str, now: datetime, refresh: bool) -> dict:
    namespace = "screener-issuer-credit-v1"
    if not refresh:
        cached = cache.get_json(namespace, name, max_age_seconds=21600)
        if cached:
            return cached
    try:
        r = market_client.get().get(SOURCES[name][1], timeout=4)
        r.raise_for_status()
        # HSBC may omit the charset on a Windows-1252 response.
        html = r.content.decode("utf8", "replace").replace("Moody�s", "Moody's").replace("Poor�s", "Poor's")
        values = parse_credit(name, html)
    except (httpx.HTTPError, ValueError):
        return {}
    if values:
        values["B934"] = now.date().isoformat()
        cache.put_json(namespace, name, values)
    return values


def add_credit(snapshot: dict, cache: DiskCache, now: datetime, refresh: bool) -> dict:
    names = set(SOURCES).intersection(row["name"] for row in snapshot["rows"])
    if not names:
        return snapshot
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {n: pool.submit(_get, cache, n, now, refresh) for n in names}
        by_name = {n: t.result() for n, t in tasks.items()}
    rows = [{**r, "metrics": {**r["metrics"], **by_name[r["name"]]}} if r["name"] in names else r
            for r in snapshot["rows"]]
    if not all(by_name.values()):
        snapshot = {**snapshot, "partial": True,
                    "warnings": [*snapshot["warnings"], "Some issuer rating disclosures were unavailable."]}
    return {**snapshot, "rows": rows}
