"""Selected as-issued USD note terms from final SEC prospectus supplements."""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from .support import GUARANTEES, support_terms

FIELDS = {
    "B088": ("text", "One selected indenture provision as filed. See the linked prospectus for qualifications and exceptions.", "Prospectus covenant"),
    "B094": ("date", "Last calendar day before the contractual par-call window. No notice or business-day adjustment assumed.", "Make-whole cutoff"),
    "B095": ("number", "Contractual increment over the defined Treasury Rate for make-whole redemption, in basis points.", "Make-whole spread (bp)"),
    "B098": ("date", "First day of the contractual par-call window if still ahead or today. Earlier make-whole calls are possible.", "Par-call window opens"),
    "B099": ("percent", "Stated principal redemption price in the par-call window, excluding accrued interest. Earlier make-whole amounts vary.", "Par-call price %"),
    "B102": ("flag", "A negative value requires an express unsecured ranking in the matched supplement at issue.", "Collateral pledged at issue"),
    "B106": ("text", "Legal priority at the issuing entity in the final prospectus supplement.", "Seniority at issue"),
    "B108": ("flag", "Reported only for issues with explicit sinking fund language in the prospectus supplement.", "Sinking fund at issue"),
    "B936": ("text", "SEC EDGAR link to the final offering document for these note terms. Later amendments are not monitored.", "SEC prospectus URL"),
}

# Verified series only. Each entry identifies the legal borrower as reported by iShares,
# effective date, SEC filing, and (coupon %, maturity, inclusive par-call date, spread bp).
_OFFERINGS = (
    ("APPLE INC", "2026-11-09",
     "https://www.sec.gov/Archives/edgar/data/320193/000114036126042505/ny20084621x2_424b2.htm", (
         (4.9, "2031-11-09", "2031-10-09", 10.0),
         (5.1, "2033-11-09", "2033-09-09", 10.0),
         (5.35, "2036-11-09", "2036-08-09", 10.0),
     )),
    ("APPLE INC", "2025-05-12",
     "https://www.sec.gov/Archives/edgar/data/320193/000114036125017543/ny20048442x3_424b2.htm", (
         (4.2, "2030-05-12", "2030-04-12", 5.0),
         (4.5, "2032-05-12", "2032-03-12", 10.0),
         (4.75, "2035-05-12", "2035-02-12", 10.0),
     )),
    ("APPLE INC", "2023-05-10",
     "https://www.sec.gov/Archives/edgar/data/320193/000114036123023700/ny20007635x3_424b2.htm", (
         (4.3, "2033-05-10", "2033-02-10", 12.5),
         (4.85, "2053-05-10", "2052-11-10", 20.0),
     )),
    ("APPLE INC", "2022-08-08",
     "https://www.sec.gov/Archives/edgar/data/320193/000119312522210056/d358144d424b2.htm", (
         (3.35, "2032-08-08", "2032-05-08", 12.5),
         (3.95, "2052-08-08", "2052-02-08", 20.0),
         (4.1, "2062-08-08", "2062-02-08", 20.0),
     )),
    ("APPLE INC", "2021-08-05",
     "https://www.sec.gov/Archives/edgar/data/320193/000119312521231584/d175814d424b2.htm", (
         (1.7, "2031-08-05", "2031-05-05", 10.0),
         (2.7, "2051-08-05", "2051-02-05", 12.5),
         (2.85, "2061-08-05", "2061-02-05", 15.0),
     )),
    ("APPLE INC", "2021-02-08",
     "https://www.sec.gov/Archives/edgar/data/320193/000119312521025910/d66851d424b2.htm", (
         (1.65, "2031-02-08", "2030-11-08", 10.0),
         (2.65, "2051-02-08", "2050-08-08", 15.0),
         (2.8, "2061-02-08", "2060-08-08", 15.0),
     )),
    ("APPLE INC", "2020-08-20",
     "https://www.sec.gov/Archives/edgar/data/320193/000119312520220410/d23503d424b2.htm", (
         (1.25, "2030-08-20", "2030-05-20", 10.0),
         (2.4, "2050-08-20", "2050-02-20", 15.0),
         (2.55, "2060-08-20", "2060-02-20", 20.0),
     )),
    ("APPLE INC", "2020-05-11",
     "https://www.sec.gov/Archives/edgar/data/320193/000119312520133777/d926392d424b2.htm", (
         (1.65, "2030-05-11", "2030-02-11", 20.0),
         (2.65, "2050-05-11", "2049-11-11", 25.0),
     )),
    ("AMAZON.COM INC", "2026-07-09",
     "https://www.sec.gov/Archives/edgar/data/1018724/000110465926081786/tm2619352-2_424b5.htm", (
         (4.8, "2031-07-09", "2031-06-09", 10.0),
         (5.1, "2033-07-09", "2033-05-09", 15.0),
         (5.3, "2036-07-09", "2036-04-09", 15.0),
         (6.0, "2046-07-09", "2046-01-09", 15.0),
         (6.1, "2056-07-09", "2056-01-09", 20.0),
         (6.25, "2066-07-09", "2066-01-09", 20.0),
     )),
    ("AMAZON.COM INC", "2026-03-13",
     "https://www.sec.gov/Archives/edgar/data/1018724/000110465926027125/tm266670-4_424b5.htm", (
         (4.25, "2031-03-13", "2031-02-13", 10.0),
         (4.55, "2033-03-13", "2033-01-13", 10.0),
         (5.65, "2046-03-13", "2045-09-13", 15.0),
         (5.8, "2056-03-13", "2055-09-13", 20.0),
         (5.95, "2066-03-13", "2065-09-13", 20.0),
         (6.05, "2076-03-13", "2075-09-13", 20.0),
     )),
    ("AMAZON.COM INC", "2025-11-20",
     "https://www.sec.gov/Archives/edgar/data/1018724/000110465925114098/tm2530638-4_424b5.htm", (
         (4.1, "2030-11-20", "2030-10-20", 10.0),
         (4.35, "2033-03-20", "2033-01-20", 10.0),
         (4.65, "2035-11-20", "2035-08-20", 10.0),
         (5.45, "2055-11-20", "2055-05-20", 15.0),
         (5.55, "2065-11-20", "2065-05-20", 15.0),
     )),
    ("AMAZON.COM INC", "2022-12-01",
     "https://www.sec.gov/Archives/edgar/data/1018724/000119312522295511/d423388d424b5.htm", (
         (4.65, "2029-12-01", "2029-10-01", 15.0),
         (4.7, "2032-12-01", "2032-09-01", 15.0),
     )),
    ("AMAZON.COM INC", "2022-04-13",
     "https://www.sec.gov/Archives/edgar/data/1018724/000119312522103074/d318345d424b5.htm", (
         (3.6, "2032-04-13", "2032-01-13", 15.0),
         (3.95, "2052-04-13", "2051-10-13", 20.0),
         (4.1, "2062-04-13", "2061-10-13", 20.0),
     )),
    ("AMAZON.COM INC", "2021-05-12",
     "https://www.sec.gov/Archives/edgar/data/1018724/000119312521157863/d123111d424b2.htm", (
         (2.1, "2031-05-12", "2031-02-12", 10.0),
         (3.1, "2051-05-12", "2050-11-12", 15.0),
         (3.25, "2061-05-12", "2060-11-12", 15.0),
     )),
    ("MICROSOFT CORPORATION", "2026-11-04",
     "https://www.sec.gov/Archives/edgar/data/789019/000119312526442618/d150456d424b2.htm", (
         (5.2, "2031-11-03", "2031-10-03", 10.0),
         (5.35, "2033-11-03", "2033-09-03", 10.0),
         (5.55, "2036-11-03", "2036-08-03", 10.0),
         (6.15, "2046-11-03", "2046-05-03", 15.0),
         (6.25, "2056-11-03", "2056-05-03", 15.0),
         (6.35, "2066-11-03", "2066-05-03", 20.0),
     )),
)
_INDEX = {
    (issuer, effective, coupon, maturity): (url, par_date, spread)
    for issuer, effective, url, series in _OFFERINGS
    for coupon, maturity, par_date, spread in series
}


def _identity(row: dict) -> tuple:
    m = row["metrics"]
    return m.get("B932"), m.get("B933"), m.get("B082"), m.get("B015")


def add_terms(snapshot: dict) -> dict:
    """Join each reviewed series once. Never mutate a cached holdings response."""
    if snapshot.get("scope") != "LQD" or snapshot.get("asset") != "bond":
        return snapshot
    try:
        stamp = date.fromisoformat(snapshot["as_of"]).isoformat()
    except (ValueError, TypeError, KeyError):
        return snapshot
    counts = Counter(map(_identity, snapshot["rows"]))
    rows = []
    for row in snapshot["rows"]:
        m = row["metrics"]
        key = _identity(row)
        issuer, effective, _, maturity = key
        supplement = support_terms(key)
        if ((key not in _INDEX and not supplement) or counts[key] != 1 or row.get("name") != issuer
                or m.get("B013") != "USD" or m.get("B931") != "LQD"
                or m.get("B920") != stamp or not effective <= stamp < maturity):
            rows.append(row)
            continue
        if supplement and key not in GUARANTEES:
            rows.append({**row, "metrics": {**m, **supplement}})
            continue
        url, par_date, spread = GUARANTEES[key] if key in GUARANTEES else _INDEX[key]
        # Every included series permits continuous optional redemption before
        # the par date under a Treasury-based formula, then at par until maturity.
        terms = {
            "B086": "Continuous · 10–60 days’ notice", "B093": int(stamp < par_date),
            "B099": 100, "B102": 0, "B104": 1, "B106": "Senior", "B936": url,
            **supplement,
        }
        if key in _INDEX:
            terms["B088"] = ("Additional secured debt permitted" if issuer == "AMAZON.COM INC"
                             else "No financial covenants")
        if stamp < par_date:
            terms["B094"] = (date.fromisoformat(par_date) - timedelta(days=1)).isoformat()
            terms["B095"] = spread
        if stamp <= par_date:
            terms["B098"] = par_date
        if issuer in ("AMAZON.COM INC", "MICROSOFT CORPORATION"):
            terms["B108"] = 0
        rows.append({**row, "metrics": {**m, **terms}})
    return {**snapshot, "rows": rows}
