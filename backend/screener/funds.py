"""Local, per-ETF enrichment. Screens use percentage points, actual USD and ISO dates."""
from __future__ import annotations

import logging
import math
from datetime import UTC, date, datetime, timedelta
from statistics import median

from backend.market.sessions import EASTERN, previous_trading_day
from backend.market.venues import US_EXCHANGES
from backend.screener.fund_ishares import ISSUERS, issuer_data
from backend.screener.fund_mandates import mandate

log = logging.getLogger(__name__)
FIELDS = {
    "E001": ("text", "Mandate for reviewed products. Otherwise classifies an 80%+ reported stock or bond allocation.", "Asset class (Vane)"),
    "E002": ("text", "Reviewed brand on the U.S. product. Other funds use the reported family.", "Brand or family"),
    "E003": ("text", "Fund category reported by Yahoo Finance.", "Fund category"),
    "E006": ("text", "Legal domicile from a reviewed registrant filing. Coverage is limited to matched funds.", "Registration country"),
    "E007": ("text", "Fund listing venue from Nasdaq Trader or the quote provider. Holdings may trade elsewhere."),
    "E008": ("text", "Vane's grouping by investment objective for reviewed funds.", "Fund focus (Vane)"),
    "E009": ("text", "Largest region by reported positive physical weight in the dated holdings file. Requires at least 90% mapped.", "Largest region (holdings)"),
    "E010": ("text", "Reviewed underlying index. Excludes comparisons used by active managers."),
    "E011": ("text", "Legal trust or issuing entity on a reviewed U.S. filing.", "Issuing trust or registrant"),
    "E012": ("text", "Narrower exposure or portfolio theme from the reviewed product mandate.", "Fund niche (Vane)"),
    "E013": ("flag", "Confirms a known U.S. listing venue in the quote. No international primary ranking.", "U.S. listing venue"),
    "E014": ("text", "Broad approach from the product mandate for reviewed funds.", "Strategy (Vane)"),
    "E015": ("text", "Quote currency of the listed instrument."),
    "E022": ("percent", "100 × (closing price / issuer NAV − 1) on matching dates only. Negative means discount.", "Premium / discount to NAV"),
    "E098": ("flag", "Explicit USD currency hedge mandate for reviewed international products.", "USD currency hedge"),
    "E099": ("flag", "Futures, options, forwards, swaps or warrants explicitly present in complete dated holdings.", "Derivatives in holdings"),
    "E100": ("text", "Index family for the reviewed tracking objective.", "Index family"),
    "E101": ("flag", "Yes if the reviewed daily target magnitude exceeds 1×. A −1× target is inverse only.", "Leveraged daily target"),
    "E102": ("ratio", "Explicit signed daily multiple in the investment objective. Realized multi-day returns can differ.", "Daily target multiple"),
    "E103": ("text", "Reviewed product objective, including active management and index tracking."),
    "E104": ("flag", "A dated issuer holdings export was validated within 31 days. Missing is unknown. Does not assess legal obligations.", "Dated holdings disclosed"),
    "E105": ("text", "Broad eligibility screen for the reviewed objective. No reconstitution modeling.", "Selection (Vane)"),
    "E106": ("text", "Reviewed index weighting method. Describes the target before drift.", "Index weighting"),
    "E107": ("usd", "Issuer NAV × shares when available, else Yahoo totalAssets in USD. Can include other classes.", "Fund assets ($)"),
    "E108": ("percent", "Change in NAV × shares over 21 consecutive sessions. Includes both market moves and creations.", "Asset change 21D"),
    "E109": ("percent", "Annual expense ratio from the Yahoo quote or fund profile, in percentage points.", "Annual expense ratio"),
    "E110": ("usd", "Sum of daily share changes × same-day NAV over 21 sessions. Excludes large share jumps. Estimate only.", "Estimated net creations 21D"),
    "E111": ("percent", "Change in issuer NAV per share over 21 sessions before distributions.", "NAV price change 21D"),
    "E112": ("percent", "Yahoo fundPerformance trailing NAV total return over one year. Can lag the price date.", "NAV total return 1Y"),
    "E113": ("price", "Issuer NAV when available, otherwise the latest Yahoo NAV, which can be undated.", "Reported NAV"),
    "E114": ("shares", "Fund shares from the dated issuer NAV series."),
    "E115": ("percent", "Ten largest positive holdings by market weight. Uses a complete report or ten reported Yahoo positions.", "Top 10 weight"),
    "E116": ("percent", "Largest 25 positions in a complete dated issuer holdings file, excluding cash and derivatives.", "Top 25 weight"),
    "E117": ("percent", "Largest 50 positions in a complete dated issuer holdings file, excluding cash and derivatives.", "Top 50 weight"),
    "E118": ("text", "Inferred from regular historical ex-date spacing. Not a contractual schedule.", "Observed distribution frequency"),
    "E119": ("flag", "Positive payout observed in 12 months. A no does not establish an accumulating mandate.", "Paid distributions in 12M"),
    "E120": ("percent", "Annualized last issuer income payout / close × 100. Excludes reported gains and capital returns. Estimate only.", "Annualized income yield"),
    "E121": ("price", "Latest issuer income per share × observed payments per year. Variable amounts make this an estimate.", "Annualized last income"),
    "E900": ("date", "First investment date reported for the fund.", "Inception date"),
    "E901": ("date", "Date of the issuer NAV. Left empty for undated NAVs.", "NAV date"),
    "E902": ("date", "Date of issuer holdings. Empty for Yahoo-only data.", "Holdings date"),
    "E903": ("percent", "Equity allocation from Yahoo topHoldings.", "Stock weight"),
    "E904": ("percent", "Bond allocation from Yahoo topHoldings.", "Bond weight"),
    "E905": ("percent", "Reported cash exposure. Can be negative.", "Cash weight"),
    "E906": ("percent", "Annual turnover from Yahoo fund profile.", "Portfolio turnover"),
    "E907": ("date", "Latest observed Yahoo distribution ex-date within the last year.", "Last ex-date"),
    "E908": ("price", "Yahoo cash distributions in 365 days per share, including unclassified payouts.", "Distributions 12M"),
    "E909": ("percent", "Trailing 365-day cash distributions divided by closing price. Can include non-income payouts.", "Distribution yield 12M"),
    "E910": ("percent", "Yahoo fundPerformance trailing NAV total return over three months.", "NAV total return 3M"),
    "E911": ("percent", "Yahoo fundPerformance trailing NAV total return year to date.", "NAV total return YTD"),
    "E912": ("date", "Reporting date on the fund performance section. NAV values can lag this date.", "Fund performance report"),
    "E913": ("text", "Yahoo Finance fund family. This can differ from the legal trust.", "Fund family"),
}


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _number(value, multiplier=1.0) -> float | None:
    if type(value) in (int, float) and math.isfinite(value) and math.isfinite(value * multiplier):
        return value * multiplier
    return None


def _positive(value) -> float | None:
    v = _number(value)
    return v if v is not None and v > 0 else None


def _text(value) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() not in {"", "-", "--", "N/A"} else None


def _stamp(value, tz=UTC) -> date | None:
    if _positive(value) is not None:
        try:
            return datetime.fromtimestamp(value, tz).date()
        except (OverflowError, OSError, ValueError):
            pass
    return None


def _concentration(holdings) -> float | None:
    if not isinstance(holdings, list) or len(holdings) != 10:
        return None
    weights = {}
    for position in holdings:
        ticker = _text(_dict(position).get("symbol"))
        w = _positive(_dict(position).get("holdingPercent"))
        if not ticker or ticker in weights or w is None or w > 1 or "CASH" in ticker.upper():
            return None
        weights[ticker] = w
    return 100 * math.fsum(weights.values())


def _cadence(days: list[date], as_of: date) -> tuple[str | None, int]:
    if len(days) < 3:
        return None, 0
    gaps = [(b - a).days for a, b in zip(days, days[1:])][-12:]
    typical = median(gaps)
    for label, times, low, high in (
        ("Weekly", 52, 4, 10), ("Monthly", 12, 22, 40),
        ("Quarterly", 4, 68, 115), ("Semiannual", 2, 145, 220),
    ):
        if not low <= typical <= high:
            continue
        # A short interval in late December can replace the expected January payment.
        # Do not annualize unclassified extra payments or stale schedules.
        regular = sum(low <= gap <= high for gap in gaps)
        current = (as_of - days[-1]).days <= high + 10
        if regular >= len(gaps) * 0.75 and current:
            return label, times if low <= gaps[-1] <= high else 0
    return "Irregular", 0


def _events(symbol: str) -> dict:
    from backend.yahoo_client import YfData

    data = YfData().get_raw_json(
        f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}",
        params={"range": "2y", "interval": "1d", "events": "div,splits"}, timeout=2,
    )
    return data["chart"]["result"][0]


def _distributions(symbol: str, day: date, price: float) -> tuple[dict, int]:
    chart = _events(symbol)
    meta = chart["meta"]
    if (meta["symbol"] != symbol or meta["instrumentType"] != "ETF" or meta["currency"] != "USD"
            or meta["dataGranularity"] != "1d"):
        return {}, 0
    start = day - timedelta(days=365)
    timestamps = chart["timestamp"]
    sessions = {_stamp(ts, EASTERN) for ts in timestamps}
    if day not in sessions:
        return {}, 0
    events = _dict(chart.get("events"))
    payouts = {}
    for event in events.get("dividends", {}).values():
        when, amount = _stamp(event["date"], EASTERN), _positive(event["amount"])
        if not when or amount is None or when in payouts:
            return {}, 0
        if when <= day:
            payouts[when] = amount
    dates = sorted(payouts)
    out, freq = {}, 0
    if dates and dates[-1] > start:
        cadence, freq = _cadence(dates, day)
        out.update(E118=cadence, E119=1, E907=dates[-1].isoformat())
    # Show trailing yields only for a full session history. Explicit split events
    # can change the basis, so avoid mixing pre- and post-split cash amounts.
    current = day
    while current > start:
        if current not in sessions:
            return out, freq
        current = previous_trading_day(current)
    if "E119" not in out:
        # An absent events container may also reflect unavailable provider data.
        if "dividends" in events:
            out["E119"] = 0
        return out, 0
    for split in events.get("splits", {}).values():
        when = _stamp(split["date"], EASTERN)
        if not when or start < when <= day:
            return out, freq if when and when < dates[-1] else 0
    total = math.fsum(cash for ex, cash in payouts.items() if ex > start)
    out.update(E908=total, E909=100 * total / price)
    return out, freq


def fund_metrics(symbol: str, price: float, summary: dict, as_of: str, *,
                 missing: list[str] | None = None) -> dict[str, float | str | None]:
    """Derive fund features independently so optional feed errors stay local."""
    day = date.fromisoformat(as_of)
    quote, detail = _dict(summary.get("price")), _dict(summary.get("summaryDetail"))
    if (quote.get("symbol") != symbol or quote.get("quoteType") != "ETF" or quote.get("currency") != "USD"
            or detail.get("currency", "USD") != "USD" or _positive(price) is None):
        return {}
    stats, profile = _dict(summary.get("defaultKeyStatistics")), _dict(summary.get("fundProfile"))
    fees = _dict(profile.get("feesExpensesInvestment"))
    holdings, performance = _dict(summary.get("topHoldings")), _dict(summary.get("fundPerformance"))
    family = _text(profile.get("family")) or _text(stats.get("fundFamily"))
    exchange = _text(quote.get("exchangeName")) or _text(quote.get("exchange"))
    fee = _number(fees.get("annualReportExpenseRatio"), 100)
    out = {
        "E002": family, "E003": _text(profile.get("categoryName")) or _text(stats.get("category")),
        "E007": exchange, "E913": family, "E015": quote["currency"],
        "E107": _positive(detail.get("totalAssets")) or _positive(stats.get("totalAssets")),
        "E109": fee if fee is not None and 0 <= fee <= 100 else None,
        "E113": _positive(detail.get("navPrice")),
        "E115": _concentration(holdings.get("holdings")),
        "E903": _number(holdings.get("stockPosition"), 100),
        "E904": _number(holdings.get("bondPosition"), 100),
        "E905": _number(holdings.get("cashPosition"), 100),
        "E906": _number(fees.get("annualHoldingsTurnover"), 100),
    }
    if quote.get("exchange") in US_EXCHANGES:
        out["E013"] = 1
    if (out["E903"] or 0) >= 80 > (out["E904"] or 0):
        out["E001"] = "Equity"
    elif (out["E904"] or 0) >= 80 > (out["E903"] or 0):
        out["E001"] = "Fixed income"
    out.update(mandate(symbol, family or ""))
    inception = _stamp(stats.get("fundInceptionDate"))
    if inception and inception <= day:
        out["E900"] = inception.isoformat()
    nav = _dict(performance.get("trailingReturnsNav"))
    report = _stamp(nav.get("asOfDate") or _dict(performance.get("trailingReturns")).get("asOfDate"))
    if report and report <= day:
        out.update(E912=report.isoformat(), E112=_number(nav.get("oneYear"), 100),
                   E910=_number(nav.get("threeMonth"), 100), E911=_number(nav.get("ytd"), 100))
    freq = 0
    try:
        distributions, freq = _distributions(symbol, day, price)
        out.update(distributions)
    except Exception as exc:
        if missing is not None:
            missing.append("distributions")
        log.debug("ETF distributions unavailable for %s (%s)", symbol, type(exc).__name__)
    if symbol in ISSUERS and family == "iShares":
        try:
            out.update(issuer_data(symbol, price, day, freq, out.get("E907")))
        except Exception as exc:
            log.debug("ETF issuer file unavailable for %s (%s)", symbol, type(exc).__name__)
    return {k: v for k, v in out.items() if v is not None and (isinstance(v, str) or math.isfinite(v))}
