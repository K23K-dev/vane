"""Validate the offline Vane screener catalog with Python 3.11+ (standard library)."""
from collections import Counter
from pathlib import Path
import csv

ROOT = Path(__file__).resolve().parent
# Category, count, 32-bit rolling checksum from the displayed English option names.
# Join names with | and restore the UI's upgrade suffix before hashing.
MENUS = {
    "Stock": [("Security info",25,4018776794),("Market data",40,2838616107),
              ("Technicals",39,1828354290),("Financials",47,3641733235),
              ("Valuation",24,1011320506),("Growth",9,3985334544),
              ("Margins",69,1876574967),("Dividends",8,733562081)],
    "ETF": [("Security info",17,2038665925),("Market data",41,1989869156),
            ("Technicals",39,1828354290),("Analysis",20,176292447),
            ("Dividends",4,728641578)],
    "Bond": [("Security info",34,1125736133),("Risk and spreads",7,2790043071),
             ("Ratings",17,4117566058),("Issuer",6,2558143277),
             ("Amounts",6,305190743),("Coupon",15,2729212846),("Bond terms",24,2071076730)],
}
STATES = ("Ready", "Limited", "Proxy", "Gap")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_csv(name):
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for i, row in enumerate(rows, 2):
        check(None not in row and all(v and v.strip() for v in row.values()),
              f"{name} line {i} has empty or excess columns")
    return rows


def checksum(labels):
    h = 0
    for ch in "|".join(labels):
        h = (31*h + ord(ch)) % 2**32
    return h


def verify():
    sources = read_csv("sources.csv")
    ids = {r["id"] for r in sources}
    check(len(ids) == len(sources), "Repeated source ID")
    for s in sources:
        check(s["url"].startswith("https://"), s)
    rows = read_csv("filters.csv")
    check(len(rows)==491 and len({r["id"] for r in rows})==491, "Expected 491 distinct IDs")
    check(len({r["name"] for r in rows})==398, "Expected 398 distinct labels")
    check(sum(r["upgrade_badge"]=="Yes" for r in rows)==23, "Badge total changed")
    totals = Counter((r["status"], r["route"]) for r in rows)
    check(totals == {("Ready","API"):203, ("Ready","Files / mixed"):5,
                     ("Limited","API"):134, ("Limited","Files / mixed"):27,
                     ("Limited","Disclosure"):16, ("Proxy","Alternative"):43,
                     ("Gap","Unverified"):63}, "Reconcile status and route counts with README")
    badges = Counter(r["status"] for r in rows if r["upgrade_badge"]=="Yes")
    check(badges=={"Limited":4, "Proxy":5, "Gap":14}, "Reconcile upgrade findings with README")
    groups = 0
    byasset = {}
    for asset, menu in MENUS.items():
        data = [r for r in rows if r["asset"]==asset]
        check(len(data)==sum(n for _,n,_ in menu), asset)
        byasset[asset] = {r["name"]:r for r in data}
        check(len(byasset[asset])==len(data), f"Duplicate name in {asset}")
        for category, size, expected in menu:
            group = [r for r in data if r["category"]==category]
            labels = [r["name"]+(" Upgrade to access" if r["upgrade_badge"]=="Yes" else "") for r in group]
            check(len(group)==size and checksum(labels)==expected, f"Menu mismatch in {asset} {category}")
            groups += 1
        totals = Counter(r["status"] for r in data)
        print(asset, len(data), dict((s,totals[s]) for s in STATES))
    for r in rows:
        check(r["status"] in STATES and r["upgrade_badge"] in ("Yes","No"),r["id"])
        codes = set(r["sources"].split(","))
        check(codes <= ids or (codes=={"-"} and r["status"]=="Gap"), r["id"]+" "+str(codes-ids))
        if r["route"]=="API":
            providers = {"BAR","MIN","TRADE","DIV","SEC","SUB","AVO","AVE","FMP","FEMP",
                         "IERN","BAUC","BBUY","BMS"}
            check(bool(codes & providers), r["id"]+" needs a primary API")
        check((r["status"]=="Gap")== (r["route"]=="Unverified"), r["id"])
        check((r["status"]=="Proxy")== (r["route"]=="Alternative"), r["id"])
    shared = set(byasset["Stock"]) & set(byasset["ETF"])
    check(len(shared)==86,"Expected 86 stock/ETF labels in common")
    same = [k for k in shared if byasset['Stock'][k]['category'] in ('Market data','Technicals')]
    check(len(same)==79, "Shared market or technical rows missing")
    for k in same:
        for field in ("inputs","calculation","limitation","status","route","sources"):
            check(byasset["Stock"][k][field]==byasset["ETF"][k][field], k+" "+field)
    print(f"{len(rows)} rows, {groups} menus, {len(sources)} sources, {len(same)} shared definitions verified.")


if __name__=="__main__":
    verify()
