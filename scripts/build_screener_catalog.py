"""Generate the browser definition list and the per-filter implementation ledger from one registry."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from backend.screener.details import FIELDS as SECURITY
from backend.screener.sessions import FIELDS as SESSION, RETIRED_SESSION_FIELDS
from backend.screener.credit import FIELDS as CREDIT
from backend.screener.offering import FIELDS as OFFERS
from backend.screener.indentures import FIELDS as TERMS
from backend.screener.support import FIELDS as SUPPORT
from backend.screener.supplement import FIELDS as SUPPLEMENT
from backend.screener.cfi import FIELDS as CFI
from backend.screener.bonds import EXTRA_FIELDS as SURVEY
from backend.screener.issuers import SCENARIOS

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/screener"
CATALOG = ROOT / "web/src/features/screener/extended.ts"
TRACKER = DOCS / "implementation.csv"

SHORT = {
    "S007": "Float %", "S024": "Shares out.", "S126": "Revenue", "S135": "Free cash flow",
    "S162": "Market cap", "S164": "P/B", "S168": "P/E TTM", "S169": "Forward P/E",
    "S174": "P/S", "S182": "Revenue growth", "S220": "Net margin", "S233": "ROE",
    "S259": "Div yield", "S214": "Gross margin", "S203": "EBITDA margin", "S224": "Operating margin",
    "S900": "TTM through",
    "E107": "Assets", "E109": "Expenses", "E113": "NAV", "E115": "Top 10 %", "E120": "Ann. income %",
    "E118": "Frequency", "E121": "Ann. income", "E112": "NAV return 1Y", "E909": "Cash yield 12M",
    "B009": "Type", "B015": "Maturity", "B082": "Coupon", "B069": "Outstanding", "B900": "Balance date",
    "B901": "Issued", "B902": "Last auction", "B903": "Auction price", "B904": "Auction yield",
    "B016": "Offer price", "B066": "Initial amount", "B905": "Buyback date", "B019": "Buyback price",
    "B028": "Buyback YTM", "B040": "Mod. duration", "B036": "DV01", "B907": "Years left",
}
UNITS = {"price", "usd", "percent", "flag", "shares", "number", "ratio", "text", "date", "time", "rating"}


def input_unit(key):
    if key in {"S012", "B010", "B094", "B096", "B098", "B100"}:
        return "date"
    if key in {"S016", "S019", "E017", "B087", "B089", "B093", "B102", "B103", "B107", "B108"}:
        return "flag"
    if key in {"S013", "S107", "S189", "B002", "B005"}:
        return "price"
    if key in {"S165", "S170"}:
        return "ratio"
    if key in {"S014", "B095"}:
        return "number"
    if key in {"S015", "B001", "B003", "B004", "B027", "B029", "B030", "B031",
               "B033", "B034", "B084", "B099", "B101"}:
        return "percent"
    if key.startswith("S") and (key == "S011" or int(key[1:]) > 100):
        return "usd"
    return "text"


def source_for(key, state):
    """Identify implemented sources independently of the feasibility study's proposed vendors."""
    if state == "Import only":
        return "User-supplied CSV", "import.md"
    if key in {"S005", "E007"}:
        return "Nasdaq Trader listing files or Yahoo for custom lists", "listings.md"
    if key == "E109":
        return "Yahoo bulk net expense ratio or fund profile", "market-quotes.md"
    if key in CFI:
        return "Reviewed ESMA FIRDS classifications", "cfi.md"
    if key in SUPPLEMENT:
        return ("SP Funds SPUS holdings" if key == "S019" else "Reviewed SEC earnings releases + price"), "supplement.md"
    if key in SUPPORT:
        return ("Verizon green bond reports" if key == "B109" else "T-Mobile final SEC supplements"), "support.md"
    if key in TERMS:
        return "Reviewed SEC final prospectus supplements", "indentures.md"
    if key in {"B086", "B093", "B104"}:
        return "U.S. Treasury issue terms or SEC prospectuses", "treasury-extra.md / indentures.md"
    if key in OFFERS:
        return "Reviewed issuer reports, prospectuses and fund disclosures", "offerings.md"
    if key in CREDIT:
        return "JPMorgan, HSBC and Bank of America investor relations", "credit.md"
    if key in SURVEY:
        return ("U.S. Treasury auction terms" if key in {"B010","B086","B093"} else
                "TreasuryDirect FedInvest survey + Treasury terms"), "treasury-extra.md"
    if key == "S120":
        return "Yahoo financials and signed credit-loss provision", "estimates.md"
    if state == "Daily":
        return ("Yahoo daily chart + SPY" if key == "S027" else "Yahoo daily chart"), "phase-1.md"
    if key in SESSION:
        return ("Yahoo daily chart" if key == "S075" else "Yahoo 5-minute chart + daily close"), "implementation.md"
    if key in SECURITY:
        if key in {"S004", "S016"}:
            return "Reviewed SEC filings and listings + Yahoo venue check", "registration.md"
        if key == "S009":
            return "Wikipedia S&P 500 and Nasdaq-100 constituent tables", "implementation.md"
        if key == "S018":
            return "Yahoo quote, company profile or reviewed sector", "implementation.md"
        return "Yahoo quotes and company profile", "implementation.md"
    if key.startswith("S"):
        if key in SCENARIOS:
            return "Vane model using Yahoo estimates and financials", "estimates.md"
        return "Yahoo financials, quote summary and price history", "issuers.md"
    if key.startswith("E"):
        if key in {"E006", "E011"}:
            return "Reviewed registrant filings + fund family match", "funds.md"
        if key in {"E001", "E002", "E008", "E010", "E012", "E014", "E098", "E100",
                   "E101", "E102", "E103", "E105", "E106"}:
            return "Reviewed fund mandates + Yahoo profile", "funds.md"
        if key in {"E107", "E113", "E115", "E120", "E121", "E022"}:
            return "iShares issuer workbook + Yahoo fund and price data", "funds.md"
        if key in {"E009", "E099", "E104", "E108", "E110", "E111", "E114", "E116", "E117"}:
            return "iShares issuer workbook", "funds.md"
        return "Yahoo fund profile, performance or distributions", "funds.md"
    if key == "B060":
        return "iShares LQD and HYG holdings", "corporates.md"
    if key in {"B011", "B013", "B015", "B082"}:
        return "U.S. Treasury issue terms or iShares holdings", "treasuries.md / corporates.md"
    if key in {"B069", "B070"}:
        return "Monthly Statement of the Public Debt + auction terms", "treasuries.md"
    if key in {"B037", "B038", "B041"}:
        return "Treasury buybacks + Federal Reserve fitted curve", "treasuries.md"
    if key in {"B008", "B019", "B020", "B021", "B026", "B028", "B032", "B035", "B036", "B039", "B040", "B071"}:
        return "U.S. Treasury buybacks and issue terms", "treasuries.md"
    return "TreasuryDirect and Fiscal Data auctions + Treasury terms", "treasuries.md"


def build():
    from backend.screener.issuers import FIELDS as STOCK
    from backend.screener.funds import FIELDS as ETF
    from backend.screener.bonds import FIELDS as BOND
    from backend.screener.corporates import FIELDS as CORPORATE

    sources = (SESSION, SECURITY, STOCK, ETF, BOND, CORPORATE, CREDIT, OFFERS, SURVEY,
               TERMS, SUPPORT, SUPPLEMENT, CFI)
    registry = {k: v for source in sources for k, v in source.items()}
    assert len(registry) == sum(map(len, sources))
    with (DOCS / "filters.csv").open(encoding="utf-8-sig") as stream:
        audit = list(csv.DictReader(stream))
    lookup = {r["id"]: r for r in audit}
    shared = {(r["category"], r["name"]): r["id"] for r in audit if r["asset"] == "Stock"
              and r["category"] in ("Market data", "Technicals")}
    code, aliases = {}, {}
    ledger = io.StringIO()
    writer = csv.writer(ledger, lineterminator="\n")
    writer.writerow(["audit_id", "asset", "category", "filter", "implementation", "key", "display",
                     "method_or_gap", "source", "guide"])

    for r in audit:
        key = shared.get((r["category"], r["name"]), r["id"])
        if key != r["id"] and r["asset"] != "ETF":
            key = r["id"]
        if key in RETIRED_SESSION_FIELDS:
            # Preserve the original audit rows without exposing retired fields as CSV inputs.
            writer.writerow([r["id"], r["asset"], r["category"], r["name"], "Retired", key, r["name"],
                             "Screener uses regular-session data only.", "Removed", "filter-review.md"])
            continue
        if key != r["id"]:
            aliases[key] = r["id"]
        matches = key in shared.values() and lookup[key]["status"] == "Ready"
        if matches:
            state, label, desc = "Daily", r["name"], r["calculation"]
        elif key in registry:
            unit, desc, *alias = registry[key]
            label = alias[0] if alias else r["name"]
            state = "Mapped"
        else:
            state, label, desc = "Import only", r["name"], r["limitation"]
            hint = "Local CSV only · " + key + ". " + desc
            code[key] = [r["asset"].lower(), "Imported data", label, label, input_unit(key), hint, label]
        writer.writerow([r["id"], r["asset"], r["category"], r["name"], state, key, label, desc,
                         *source_for(key, state)])

    for key, entry in sorted(registry.items()):
        unit, hint, *alias = entry
        assert unit in UNITS and key[0] in "SEB", (key, entry)
        origin = lookup.get(key, {})
        name = alias[0] if alias else origin["name"]
        group = origin.get("category") or {"S": "Financials", "E": "Analysis", "B": "Treasury events"}[key[0]]
        if key in SESSION:
            group = "Technicals" if key in {"S075", "S102", "S909"} else "Market data"
        if key in CORPORATE:
            group = "Fund holdings"
        if key == "B907":
            group = "Security info"
        if key in SCENARIOS:
            group = "Modeled scenarios"
        if key in CREDIT:
            group = "Ratings"
        if key in TERMS or key in SUPPORT:
            group = "Prospectus terms"
        if key in {"S920", "S921"}:
            group = "Security info"
        asset = "both" if key in SESSION else {"S": "stock", "E": "etf", "B": "bond"}[key[0]]
        code[key] = [asset, group, name, SHORT.get(key, name), unit, hint, origin.get("name", name)]
    # Older import templates remain readable. Place optional imported values beside
    # new provider fields so a model or a dated proxy never overwrites exact inputs.
    for key in (DOCS / "initial-imports.txt").read_text(encoding="utf8").splitlines():
        if key in registry:
            r = lookup[key]
            label = r["name"]
            code[key + ".csv"] = [r["asset"].lower(), "Imported data", label, label + " · local",
                                  input_unit(key), "User-provided value from the optional local file.", label]
    output = "// Generated by python -m scripts.build_screener_catalog. Edit the Python field registries.\n"
    output += "export const extended = {\n" + "".join(
        f'  "{k}": {json.dumps(v, ensure_ascii=False)},\n' for k, v in code.items()
    ) + "} as const;\n"
    output += "export const etfIds: Record<string, string> = " + json.dumps(aliases, indent=2) + ";\n"
    return output, ledger.getvalue()


if __name__ == "__main__":
    definition, tracking = build()
    CATALOG.write_text(definition, encoding="utf-8", newline="\n")
    TRACKER.write_text(tracking, encoding="utf-8", newline="\n")
    print(f"Wrote {CATALOG.name} and {TRACKER.name}")
