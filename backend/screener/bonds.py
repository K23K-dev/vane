"""Treasury terms and historical operations, with optional local survey observations."""

from __future__ import annotations

import logging
import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta

from dateutil.relativedelta import relativedelta
from fastapi import HTTPException

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener.bond_feeds import load_feeds
from backend.screener.bond_math import buyback_metrics, coupon_period, frn_metrics, last_day

# Labels for dated or substitute fields explicitly identify the source and basis.
FIELDS = {
    "B006": ("text", "Treasury contract structure, including separate floating and inflation-linked designs."),
    "B008": ("percent", "Annual coupon dollars divided by the historical clean buyback price.", "Buyback current yield"),
    "B009": ("text", "Treasury bill, nominal note, nominal bond, floating-rate note (FRN) or inflation-protected security (TIPS)."),
    "B011": ("text", "Residual maturity in calendar years, grouped at 3 and 10 years.", "Remaining term"),
    "B013": ("text", "Issue currency for Treasuries or the security currency in the fund report."),
    "B014": ("text", "A settled auction confirms issuance. Outstanding status requires a positive monthly balance.", "Issue status"),
    "B015": ("date", "Maturity from Treasury issue terms or the dated fund holdings report.", "Maturity"),
    "B016": ("percent", "Original auction price per $100 nominal principal. Reopenings are excluded.", "Original offer %"),
    "B017": ("text", "Treasury electronic issuance form. Does not identify registered or bearer status.", "Treasury holding form"),
    "B018": ("text", "Placement method of the completed issue."),
    "B019": ("price", "Latest accepted nominal Treasury buyback in the past year, per $100. See Buyback date.", "Buyback price"),
    "B020": ("percent", "Weighted accepted price on the historical buyback date in percent of par.", "Buyback % of par"),
    "B021": ("text", "Basis of the historical accepted buyback price.", "Buyback price type"),
    "B022": ("text", "Nominal or inflation-adjusted lump sum at maturity.", "Principal redemption"),
    "B023": ("text", "Contractual redemption rights on standard noncallable Treasury issues.", "Redemption terms"),
    "B024": ("text", "Provider of the latest settled auction in this record.", "Auction source"),
    "B025": ("text", "Original Treasury auction term, preserved across reopenings.", "Original tenor"),
    "B026": ("usd", "Par accepted at the indicated Treasury buyback. This is specific to one operation.", "Buyback par accepted"),
    "B028": ("percent", "Historical nominal annual yield from the accepted price at buyback settlement with semiannual compounding.", "Buyback YTM"),
    "B032": ("percent", "Yield to maturity for plain option-free Treasuries at the historical buyback.", "Buyback YTW"),
    "B035": ("number", "Historical buyback yield convexity in years squared, using 1 bp bumps.", "Buyback convexity"),
    "B036": ("usd", "Dollar change per $100 face for a 1 bp move in historical buyback yield.", "Buyback DV01 / $100"),
    "B037": ("number", "Continuous spread over the operation-day Fed fitted zero curve, in basis points.", "Buyback F-spread (bp)"),
    "B038": ("number", "Yield less interpolated Fed par yield on the buyback date, in basis points.", "Buyback G-spread (bp)"),
    "B039": ("number", "Present-value weighted years until payments at buyback settlement.", "Buyback Macaulay (yr)"),
    "B040": ("number", "Macaulay duration divided by one plus half the historical buyback yield.", "Buyback mod. duration"),
    "B041": ("number", "Annual-effective spread over the operation-day Fed fitted zero curve in basis points.", "Buyback Z-spread (bp)"),
    "B061": ("text", "Legal issuer of the Treasury security."),
    "B062": ("text", "Country of the issuing government.", "Issuer country"),
    "B063": ("text", "Government issuer classification."),
    "B064": ("text", "Vane category for U.S. sovereign issues.", "Vane issuer sector"),
    "B065": ("usd", "Dollar face basis used for nominal Treasury analytics. Individual minimums are separate.", "Calculation basis"),
    "B066": ("usd", "Total accepted nominal par at the original auction, excluding subsequent reopenings.", "Original issuance"),
    "B067": ("usd", "Minimum denomination at original issuance. Broker lot sizes can differ.", "Minimum issue size"),
    "B068": ("usd", "Required multiple at original issuance.", "Issue increment"),
    "B069": ("usd", "Latest monthly Treasury statement balance. Check the balance date for each issue.", "Outstanding"),
    "B070": ("percent", "Monthly nominal balance divided by original accepted par. Reopenings may take this above 100%.", "Balance / original"),
    "B071": ("usd", "Interest per $100 on the buyback settlement date, based on elapsed days in the coupon period.", "Buyback accrued"),
    "B072": ("text", "How the coupon changes over the life of the security."),
    "B073": ("text", "Payment currency of coupon-bearing Treasury securities."),
    "B074": ("text", "Day count convention for nominal fixed coupons or FRNs.", "Coupon day count"),
    "B075": ("number", "Contractual payments per year. Discount bills have no periodic coupon.", "Coupons / year"),
    "B076": ("text", "Coupon-rate linkage. TIPS index their principal separately.", "Coupon linkage"),
    "B077": ("date", "Next announced 13-week auction reset for an FRN, after the two-business-day lockout.", "Scheduled FRN reset"),
    "B078": ("text", "Unadjusted contractual due date convention.", "Coupon schedule"),
    "B079": ("text", "Treasury FRNs use the weekly auction index with daily accrual.", "FRN reset frequency"),
    "B080": ("text", "Contractual coupon type. A discount bill pays no periodic coupon."),
    "B081": ("text", "FRN reference derived from the 13-week Treasury bill auction high discount rate.", "FRN underlying"),
    "B082": ("percent", "Annual coupon from Treasury terms or the fund report. Treasury FRNs use the current index plus spread, floored at zero. TIPS use adjusted principal.", "Coupon"),
    "B083": ("text", "Current contractual coupon regime."),
    "B085": ("percent", "Treasury FRN daily accrual cannot be negative.", "FRN floor"),
    "B091": ("percent", "Principal repaid at maturity per $100 for standard nominal Treasuries.", "Redemption %"),
    "B092": ("flag", "Treasury inflation indexation flag. FRN coupons alone do not protect principal against inflation."),
    "B097": ("text", "Contractual, dated Treasury maturity."),
    "B104": ("flag", "Early call right from Treasury terms or selected SEC prospectuses. Discretionary buyback offers do not qualify.", "Issuer call right"),
    "B900": ("date", "Date of the published monthly outstanding amount.", "Balance date"),
    "B901": ("date", "Original issue date, before reopenings.", "Issue date"),
    "B902": ("date", "Most recent completed auction for which the issue has settled.", "Auction date"),
    "B903": ("price", "Published auction dollars per $100 face at the indicated auction date, excluding TIPS.", "Auction price"),
    "B904": ("percent", "High yield of a nominal fixed auction, or investment rate of a bill. Historical result only.", "Auction yield"),
    "B905": ("date", "Most recent settled, positive nominal buyback award during the trailing year.", "Buyback date"),
    "B906": ("date", "Settlement date of the indicated Treasury buyback.", "Buyback settlement"),
    "B907": ("number", "Days until contractual maturity divided by 365.25.", "Years left"),
    "B908": ("percent", "Fixed margin over the Treasury FRN reference rate, in percentage points.", "FRN spread"),
    "B909": ("date", "Next unadjusted coupon date. Payment may roll to a business day.", "Next coupon"),
    "B910": ("date", "13-week bill auction date used to calculate the current FRN coupon.", "FRN index date"),
    "B911": ("price", "Accepted buyback price plus accrued interest at settlement, per $100.", "Buyback dirty price"),
    "B912": ("percent", "High real yield at the most recent settled inflation-protected auction.", "TIPS auction real yield"),
}

EXTRA_FIELDS = {
    "B001": ("percent", "Dated NY Fed survey offer as % of par, inferred from twice FedInvest BUY less SELL. Indicative only.", "Implied survey ask %"),
    "B002": ("price", "Implied NY Fed survey offer in USD per $100 nominal principal. See survey date. No executable quote.", "Implied survey ask / $100"),
    "B003": ("percent", "FedInvest SELL for a fixed nominal Treasury gives the dated NY Fed survey bid as % of par.", "Survey bid %"),
    "B004": ("percent", "Implied survey offer minus survey bid, divided by the FedInvest midpoint. Rounding can hide small gaps.", "Implied survey spread %"),
    "B005": ("price", "FedInvest SELL survey reference in USD per $100 nominal principal. See survey date. No executable quote.", "Survey bid / $100"),
    "B010": ("date", "Earliest settled auction with a published price in Vane’s Treasury history. Listing dates can differ.", "First priced auction"),
    "B029": ("percent", "Annualized nominal yield at the implied survey ask, assuming settlement on the survey day.", "Implied survey ask YTM"),
    "B030": ("percent", "Annualized nominal yield at the survey bid, assuming settlement on the survey day.", "Survey bid YTM"),
    "B033": ("percent", "For regular noncallable Treasuries the worst yield equals the implied survey ask yield to maturity.", "Implied survey ask YTW"),
    "B034": ("percent", "For regular noncallable Treasuries the worst yield equals the survey bid yield to maturity.", "Survey bid YTW"),
    "B086": ("text", "Explicit Treasury noncallability or a documented corporate exercise schedule and notice period.", "Call schedule"),
    "B093": ("flag", "Make-whole provision before the contractual par transition on selected corporate notes. Explicitly noncallable Treasuries are negative.", "Make-whole call"),
    "B913": ("date", "Observation date printed on TreasuryDirect’s FedInvest report for the dealer survey. Prices are indicative.", "Survey date"),
}

_NAMESPACE = "screener-treasuries-v2"
log = logging.getLogger(__name__)


def _num(value) -> float | None:
    try:
        number = float(value)
        if not isinstance(value, bool) and math.isfinite(number):
            return number
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def _date(value) -> date | None:
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except (ValueError, TypeError):
        pass
    return None


def _positive(value) -> float | None:
    number = _num(value)
    return number if number and number > 0 else None


def _balances(rows: list[dict], today: date) -> dict:
    # Only the most recent report can contribute. Never sum reopenings.
    latest = max((d for r in rows if (d := _date(r.get("record_date"))) and d <= today), default=None)
    balances = defaultdict(set)
    if latest is None:
        return {}
    for r in rows:
        if r.get("record_date") == latest.isoformat() and (amount := _num(r.get("outstanding_amt"))) is not None:
            balances[r.get("security_class2_desc")].add((r.get("maturity_date"), round(amount * 1_000_000, 2)))
    return {key: (*next(iter(items)), latest) for key, items in balances.items() if len(items) == 1}


def _awards(operations: list[dict], details: list[dict], today: date) -> dict:
    def key(row):
        return row.get("operation_date"), row.get("operation_start_time_est")

    # A positive bid must be part of a completed operation with matching totals.
    groups = defaultdict(list)
    for row in details:
        if _positive(row.get("par_amt_accepted")):
            groups[key(row)].append(row)
    latest = {}
    for op in operations:
        date_str, start = key(op)
        day, settle = _date(date_str), _date(op.get("settlement_date"))
        if not (day and settle and start and today - timedelta(days=365) <= day <= settle <= today):
            continue
        if op.get("security_type") != "Nominal Coupons" or op.get("results_pdf") in (None, "", "null"):
            continue
        awards = groups[key(op)]
        if len(awards) != _num(op.get("nbr_issues_accepted")) or len({r.get("cusip_nbr") for r in awards}) != len(awards):
            continue
        if sum(float(r["par_amt_accepted"]) for r in awards) != _positive(op.get("total_par_amt_accepted")):
            continue
        try:
            event_time = datetime.strptime(start, "%I:%M %p").time()
        except (TypeError, ValueError):
            continue
        for award in awards:
            cusip = award.get("cusip_nbr")
            if cusip not in latest or (day, event_time) > latest[cusip][:2]:
                latest[cusip] = (day, event_time, settle, award)
    return latest


def _auctions(records: list[dict], today: date):
    events = defaultdict(dict)
    retired = set()
    bills: dict[date, float | None] = {}
    frn_issues = defaultdict(set)
    for row in records:
        cusip = row.get("cusip")
        auction, issue, maturity = (_date(row.get(k)) for k in ("auction_date", "issue_date", "maturity_date"))
        if not (isinstance(cusip, str) and re.fullmatch("912[A-Z0-9]{5}[0-9]", cusip)
                and auction and issue and maturity and auction <= issue < maturity and today < maturity
                and (maturity - issue).days <= 32 * 366):
            continue
        if row.get("security_type") not in ("Note", "Bond", "Bill"):
            continue
        accepted = _positive(row.get("total_accepted"))
        if row.get("security_type") == "Bill" and row.get("security_term") == "13-Week":
            rate = _num(row.get("high_discnt_rate"))
            days = (maturity - issue).days
            if accepted and auction <= today and rate is not None and -10 < rate < 100 and 85 <= days <= 97:
                # Treasury simple-interest money market basis, actual/360.
                bills[auction] = rate / (1 - rate * days / 36000)
            elif auction >= today and (row.get("direct") or row.get("announced")):
                bills.setdefault(auction, None)
        if row.get("floating_rate") == "Yes":
            frn_issues[cusip].add(issue)
        if (_date(row.get("called_date")) or date.max) <= today:
            retired.add(cusip)
        if issue > today or not accepted:
            continue
        events[cusip][(auction, issue)] = row
    for cusip in retired:
        events.pop(cusip, None)
    return events, bills, frn_issues


def _terms(cusip: str, events: dict, today: date, balance: tuple | None,
           bills: dict, issues: set[date], award: tuple | None, curves: dict) -> dict | None:
    ordered = [events[key] for key in sorted(events)]
    latest = ordered[-1]
    # A reopening can change price, yield and size but cannot redefine the contract.
    static = ("maturity_date", "security_type", "floating_rate", "inflation_index_security")
    if len({tuple(r.get(k) for k in static) for r in ordered}) != 1:
        return None
    for field in ("int_rate", "spread"):
        if len({_num(r.get(field)) for r in ordered} - {None}) > 1:
            return None
    originals = [r for r in ordered if r.get("reopening") == "No"]
    if len(originals) > 1:
        return None
    first = originals[0] if originals else {}
    original_dates = {_date(r.get("original_issue_date")) for r in ordered}
    original_dates.add(_date(first.get("issue_date")))
    original_dates.discard(None)
    if len(original_dates) > 1:
        return None
    original = next(iter(original_dates), None)
    maturity = date.fromisoformat(latest["maturity_date"])
    if original and original > _date(latest["issue_date"]):
        return None
    bill = latest["security_type"] == "Bill"
    if not bill and any(latest.get(k) not in ("Yes", "No") for k in ("floating_rate", "inflation_index_security")):
        return None
    frn, tips = latest.get("floating_rate") == "Yes", latest.get("inflation_index_security") == "Yes"
    if (frn and tips) or (bill and (tips or frn)):
        return None
    kind = "TIPS" if tips else "FRN" if frn else latest["security_type"]
    coupon_type = "None" if bill else "Floating" if frn else "Fixed"
    fixed = not (bill or tips or frn)
    coupon = _num(latest.get("int_rate")) if not (bill or frn) else None
    noncallable = latest.get("callable") == "No"
    frequency = 0 if bill else 4 if frn else 2
    term = ("Under 3 years" if maturity < today + relativedelta(years=3)
            else "3 to 10 years" if maturity <= today + relativedelta(years=10) else "Over 10 years")
    tenor = latest.get("original_security_term")
    if tenor in ("null", "", None):
        tenor = first.get("security_term")
    values = {
        "B006": "Discount" if bill else "Floating" if frn else "Inflation-linked" if tips else "Fixed nominal",
        "B009": kind, "B011": term, "B013": "USD", "B014": "Issued", "B015": maturity.isoformat(),
        "B017": "Book-entry", "B018": "Public auction", "B022": "Indexed at maturity" if tips else "At maturity",
        "B024": "TreasuryDirect" if latest.get("direct") else "Fiscal Data",
        "B025": tenor if tenor != "null" else None, "B061": "U.S. Treasury", "B062": "US",
        "B063": "Sovereign", "B064": "Sovereign", "B067": _positive(first.get("min_to_issue")),
        "B068": _positive(first.get("multiples_to_issue")), "B075": frequency,
        "B080": coupon_type, "B082": coupon, "B083": coupon_type, "B092": int(tips),
        "B097": "Dated", "B901": original.isoformat() if original else None,
        "B902": latest["auction_date"], "B907": (maturity - today).days / 365.25,
    }
    if not tips:
        values.update(B016=_positive(first.get("price_per100")), B065=100,
                      B066=_positive(first.get("total_accepted")), B091=100,
                      B903=_positive(latest.get("price_per100")))
        if not frn:
            values["B904"] = _num(latest.get("high_investment_rate" if bill else "high_yield"))
    else:
        values["B912"] = _num(latest.get("high_yield"))
    if noncallable:
        values.update(B023="Noncallable Treasury", B104=0)
    elif latest.get("callable") == "Yes":
        values.update(B023="Callable", B104=1)
    if balance and balance[0] == maturity.isoformat() and original and original <= balance[2]:
        if balance[1] > 0:
            values.update(B069=balance[1], B900=balance[2].isoformat(), B014="Outstanding")
            if values.get("B066"):
                values["B070"] = 100 * balance[1] / values["B066"]
    if not bill:
        values.update(B072="Index plus margin" if frn else "Constant", B073="USD",
                      B076="13-week bill" if frn else "Unlinked")
        if maturity.day == 15 or last_day(maturity):
            _, following, _ = coupon_period(maturity, today, frequency)
            values.update(B078="Month end" if last_day(maturity) else "15th", B909=following.isoformat())
    if frn:
        values.update(B074="Actual/360", B079="Weekly auction, daily accrual", B081="13-week bill high rate", B085=0)
        margin = _num(latest.get("spread"))
        if margin is not None:
            values.update(frn_metrics(today, maturity, margin, issues, bills))
    elif fixed:
        values["B074"] = "Actual/actual"

    if award and fixed and coupon is not None:
        day, _, settle, detail = award
        clean = _positive(detail.get("weighted_avg_accepted_price"))
        if (clean and detail.get("maturity_date") == maturity.isoformat()
                and _num(detail.get("coupon_rate_pct")) == coupon and original and original <= day and settle < maturity):
            values.update(B019=clean, B020=clean, B021="Weighted clean per $100",
                          B026=float(detail["par_amt_accepted"]), B905=day.isoformat(), B906=settle.isoformat())
            if (noncallable and latest.get("int_payment_frequency") == "Semi-Annual"
                    and first.get("first_int_period") == "Normal" and "B078" in values):
                values.update(buyback_metrics(clean, coupon, maturity, settle, day, curves.get(day.isoformat())))
    return {
        "symbol": cusip, "name": f"U.S. Treasury {kind} · {maturity}", "sector": kind, "price": None,
        "history": [], "pe": None, "eps_growth": None,
        "metrics": {k: v for k, v in values.items() if v is not None},
    }


def _extra_terms(row: dict, events: dict, survey: dict, today: date) -> None:
    values = row["metrics"]
    first = min((auction for (auction, _), event in events.items()
                 if _positive(event.get("price_per100"))), default=None)
    if first:
        values["B010"] = first.isoformat()
    if values.get("B104") != 0 or any(event.get("callable") == "Yes" for event in events.values()):
        return
    values.update(B086="No call", B093=0)
    quote = survey.get(row["symbol"])
    if quote:
        from backend.screener.bond_prices import survey_metrics

        regular = any(event.get("reopening") == "No" and event.get("first_int_period") == "Normal"
                      and event.get("int_payment_frequency") == "Semi-Annual" for event in events.values())
        values.update(survey_metrics(quote, values, regular, today))


def _snapshot(feeds: dict, today: date, *, fiscal_only: bool = False) -> dict:
    # Failure of the historical universe cannot turn a recent-auctions list into a complete snapshot.
    if not feeds.get("auctions"):
        raise ValueError("Missing Treasury auction history")
    if fiscal_only and ("recent auctions" in feeds or "survey" in feeds):
        raise ValueError("Local Treasury supplements cannot enter a hosted snapshot")
    warnings = []
    expected = ("balances", "operations", "buybacks", "curves")
    if not fiscal_only:
        expected = ("recent auctions", *expected)
    missing = [key for key in expected if not feeds.get(key)]
    if missing:
        warnings.append("Unavailable Treasury data · " + ", ".join(missing) + ".")
    events, bills, issues = _auctions(feeds["auctions"] + feeds.get("recent auctions", []), today)
    balances = _balances(feeds.get("balances", []), today)
    awards = _awards(feeds.get("operations", []), feeds.get("buybacks", []), today)
    rows = []
    for cusip, observations in events.items():
        row = _terms(cusip, observations, today, balances.get(cusip), bills,
                     issues.get(cusip, set()), awards.get(cusip), feeds.get("curves", {}))
        if row:
            if fiscal_only or "survey" in feeds:
                _extra_terms(row, observations, feeds.get("survey", {}), today)
            rows.append(row)
    rows.sort(key=lambda r: (r["metrics"]["B015"], r["symbol"]))
    if not rows:
        raise ValueError("No settled Treasury issues")
    if len(rows) < len(events):
        warnings.append(f"Excluded {len(events)-len(rows)} issues with conflicting or incomplete terms.")
    if max(r["metrics"]["B902"] for r in rows) < (today - timedelta(days=12)).isoformat():
        warnings.append("Auction results are delayed. Recently issued securities may be absent.")
    if feeds.get("balances") and not any("B069" in r["metrics"] for r in rows):
        warnings.append("Monthly balances could not be matched.")
    if feeds.get("operations") and feeds.get("buybacks") and not any("B019" in r["metrics"] for r in rows):
        warnings.append("No accepted nominal buybacks could be matched.")
    if "survey" in feeds and not any("B913" in r["metrics"] for r in rows):
        warnings.append("Dated Treasury survey prices unavailable or unmatched.")
    return {
        "asset": "bond", "as_of": today.isoformat(), "dates": [], "universe_size": len(events),
        "stale": False, "partial": bool(warnings), "warnings": warnings, "rows": rows,
    }


def bond_snapshot(cache: DiskCache, now: datetime, refresh: bool = False) -> dict:
    """The caller serializes refreshes with the bond route lock."""
    today = now.astimezone(EASTERN).date()
    saved = cache.get_json(_NAMESPACE, "complete", max_age_seconds=7 * 86400)
    if not isinstance(saved, dict) or not saved.get("rows"):
        saved = None
    if not refresh:
        cached = cache.get_json(_NAMESPACE, "current", max_age_seconds=6 * 3600)
        if isinstance(cached, dict) and cached.get("rows") and cached.get("as_of") == today.isoformat():
            if not cached.get("partial") or cache.get_json(_NAMESPACE, "current", max_age_seconds=300):
                return cached
    try:
        result = _snapshot(load_feeds(today), today)
        if result["partial"] and saved and saved["as_of"] == result["as_of"]:
            return {**saved, "stale": True, "warnings": result["warnings"]}
        if not result["partial"]:
            cache.put_json(_NAMESPACE, "complete", result)
        cache.put_json(_NAMESPACE, "current", result)
        return result
    except (ValueError, TypeError, OverflowError, KeyError) as exc:
        log.warning("Treasury snapshot unavailable (%s)", type(exc).__name__)
        previous = saved or cache.get_json(_NAMESPACE, "current", max_age_seconds=7 * 86400)
        if isinstance(previous, dict) and previous.get("rows"):
            return {**previous, "stale": True}
        raise HTTPException(502, "Could not load Treasury issues. Please try again.") from exc
