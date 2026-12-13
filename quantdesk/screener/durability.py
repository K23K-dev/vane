"""Ten-year operating history, recent changes and valuation within each issuer's own history."""

from __future__ import annotations

from datetime import date, timedelta
from math import prod
from statistics import median

from quantdesk.screener.scores import _margin, _roic


def _days(end: str, start: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _years(filings: dict, financials: dict, prices: dict, as_of: str) -> list[dict]:
    """Extend original filings with newer fiscal years only. Never count a restated year twice."""
    rows = []
    splits = prices.get("splits")
    reports = [entry for entry in filings.get("annual", []) if entry["filed"] < as_of and entry["end"] <= as_of]
    ambiguous = set()
    for day, ratio in (splits or {}).items():
        # Yahoo also records some spin-offs as fractional splits. Don't infer
        # new shares unless the two surrounding statements corroborate them.
        if float(ratio).is_integer() or float(1 / ratio).is_integer():
            continue
        before = next((row.get("shares") for row in reversed(reports) if row["end"] < day), None)
        after = next((row.get("shares") for row in reports if row["end"] >= day), None)
        if not before or not after or abs(after / before - ratio) >= abs(after / before - 1):
            ambiguous.add(day)
    for entry in reports:
        row = dict(entry)
        shares = row.get("shares")
        if splits is None or not shares or shares <= 0:
            shares = None
        else:
            # Reported shares can already reflect a split between the balance sheet and filing.
            events = [(d, ratio) for d, ratio in splits.items() if entry["end"] < d <= as_of]
            if any(d <= entry["filed"] or d in ambiguous for d, _ in events):
                shares = None
            else:
                shares *= prod(ratio for _, ratio in events)
        row["shares"] = shares
        rows.append(row)
    for entry in financials.get("annual", []):
        if entry["end"] <= as_of and (not rows or _days(entry["end"], rows[-1]["end"]) >= 300):
            # Yahoo ordinary share observations are already in current split units.
            rows.append(dict(entry))

    # Only a continuous series ending in the most recent year can qualify.
    rows = rows[-11:]
    for i in range(len(rows) - 1, 0, -1):
        if not 330 <= _days(rows[i]["end"], rows[i-1]["end"]) <= 400:
            rows = rows[i:]
            break
    for row in rows:
        shares, fcf = row.get("shares"), row.get("fcf")
        row["fcf_per_share"] = fcf / shares if shares and shares > 0 and fcf is not None else None
    return rows


def _quarter(filings: dict, financials: dict, as_of: str) -> dict | None:
    reported = filings.get("quarter")
    if reported and reported["end"] > as_of:
        reported = None
    rows = [r for r in financials.get("quarters", []) if r["end"] <= as_of and (r.get("revenue") or 0) > 0]
    if not rows or (reported and _days(rows[-1]["end"], reported["end"]) < 40):
        return reported
    latest = rows[-1]
    previous = next((r for r in rows if 350 <= _days(latest["end"], r["end"]) <= 380), None)
    if not previous:
        return None
    return dict(end=latest["end"], growth=100 * (latest["revenue"] / previous["revenue"] - 1),
                prior_growth=None, margin=_margin(latest), prior_margin=_margin(previous))


def _rank(value, sample):
    if len(sample) < 7 or value is None:
        return None
    return 100 * sum(1 if x < value else .5 if x == value else 0 for x in sample) / len(sample)


def _relative(stock, rows, closes):
    # Pair both metrics on the same positive-earnings fiscal years. These are
    # historical reference points, not information available on the closing day.
    pes, yields = [], []
    for row in rows[-10:]:
        end = date.fromisoformat(row["end"])
        price = next((closes[d] for age in range(5) if (d := (end - timedelta(days=age)).isoformat()) in closes), None)
        shares, earnings = row.get("shares"), row.get("net_income")
        if (price and price > 0 and shares and shares > 0 and earnings and earnings > 0
                and row.get("fcf") is not None and row["end"] < stock["as_of"]):
            cap = price * shares
            pes.append(cap / earnings)
            yields.append(100 * row["fcf"] / cap)
    return dict(pe_rank=_rank(stock["pe"], pes), yield_rank=_rank(stock["fcf_yield"], yields),
                median_pe=median(pes) if len(pes) >= 7 else None,
                median_yield=median(yields) if len(yields) >= 7 else None, observations=len(pes))


def _annual_growth(values):
    if len(values) == 11 and (values[0] or 0) > 0 and (values[-1] or 0) > 0:
        return round(100 * ((values[-1] / values[0]) ** .1 - 1), 10)
    return None


def _growth_years(values):
    if len(values) == 11 and None not in values:
        return sum(b > a for a, b in zip(values, values[1:]))
    return None


def _risks(stock, annual, returns, quarter, median_pe):
    flags = list(stock["warnings"])
    sales = [r.get("revenue") for r in annual[-4:]]
    if len(sales) == 4 and all((x or 0) > 0 for x in sales):
        first, middle, last = [100 * (b / a - 1) for a, b in zip(sales, sales[1:])]
        if first > middle > last and first - last >= 5:
            flags.append(f"Annual sales growth slowed from {first:.1f}% to {last:.1f}% over two years")
    if len(returns) >= 5 and None not in returns[-5:]:
        drop = median(returns[-5:-2]) - median(returns[-2:])
        if drop >= 5:
            flags.append(f"Two-year ROIC down {drop:.1f} pp vs prior three years")
    if len(annual) >= 2:
        prior, latest = [r["fcf_per_share"] for r in annual[-2:]]
        if prior and prior > 0 and latest is not None and latest <= .9 * prior:
            flags.append(f"FCF per share down {100 * (1 - latest / prior):.1f}% year over year")
    if quarter:
        growth = quarter["growth"]
        baseline = quarter["prior_growth"]
        if baseline is None:
            baseline = stock.get("growth")
        if growth < 0:
            flags.append(f"Quarterly sales down {-growth:.1f}% year over year")
        elif baseline is not None and baseline - growth >= 5:
            comparison = "prior year" if quarter["prior_growth"] is not None else "three-year trend"
            flags.append(f"Quarterly sales growth {baseline - growth:.1f} pp below {comparison}")
        if quarter["margin"] is not None and quarter["prior_margin"] is not None:
            drop = quarter["prior_margin"] - quarter["margin"]
            if drop >= 2:
                flags.append(f"Quarterly operating margin down {drop:.1f} pp year over year")
    # Very large multiple resets warrant a separate review, regardless of business history.
    if median_pe and stock["pe"] and stock["pe"] <= .5 * median_pe:
        flags.append(f"P/E is {100 * (1 - stock['pe'] / median_pe):.0f}% below its historical median")
    return flags


def _check(label: str, value, passed: bool, suffix="%", decimals=1):
    if value is None:
        return dict(label=label, value="—", passed=None)
    return dict(label=label, value=f"{value:.{decimals}f}{suffix}", passed=passed)


def durability(stock: dict, filings: dict, financials: dict, prices: dict) -> dict:
    as_of = stock["as_of"]
    rows = _years(filings, financials, prices, as_of)
    full = len(rows) == 11 and _days(as_of, rows[-1]["end"]) <= 550
    revenue = [r.get("revenue") for r in rows]
    cash = [r.get("fcf") for r in rows[-10:]]
    per_share = [r["fcf_per_share"] for r in rows]
    margins = [_margin(r) for r in rows[-10:]]
    shares = [r.get("shares") for r in rows]
    returns = [_roic(a, b) for a, b in zip(rows, rows[1:])]
    observed = [x for x in returns if x is not None]
    roic = median(observed) if full and len(observed) >= 7 else None
    sales_years = _growth_years(revenue) if full else None
    positive = sum(x > 0 for x in cash) if full and None not in cash else None
    margin_change = None
    if full and None not in margins:
        margin_change = round(median(margins[-3:]) - median(margins[:3]), 10)
    leverage = stock.get("net_leverage")
    dilution = _annual_growth(shares) if full else None
    cash_growth = _annual_growth(per_share) if full else None
    cash_years = _growth_years(per_share) if full else None
    checks = [
        _check("Revenue grew in at least 8 years", sales_years, sales_years is not None and sales_years >= 8, "/10", 0),
        _check("Positive FCF every year", positive, positive == 10, "/10", 0),
        _check("FCF per share grew in at least 7 years", cash_years, cash_years is not None and cash_years >= 7, "/10", 0),
        _check("FCF per share growth ≥ 5% a year", cash_growth, cash_growth is not None and cash_growth >= 5),
        _check("Median ROIC above 15%", roic, roic is not None and roic > 15),
        _check("Operating margin change ≥ −2 pp", margin_change, margin_change is not None and margin_change >= -2, " pp"),
        _check("Net debt / EBITDA ≤ 2×", leverage, leverage is not None and leverage <= 2, "×"),
        _check("Share count growth ≤ 1% a year", dilution, dilution is not None and dilution <= 1),
    ]
    compounder = all(c["passed"] for c in checks)
    quarter = _quarter(filings, financials, as_of)
    fresh = quarter and _days(as_of, quarter["end"]) <= 155
    recent = bool(fresh and quarter["margin"] is not None and quarter["prior_margin"] is not None)
    relative = _relative(stock, rows, prices.get("closes", {}))
    risks = _risks(stock, rows, returns, quarter if fresh else None, relative["median_pe"])
    pe, yld = relative["pe_rank"], relative["yield_rank"]
    drop = stock.get("drawdown")
    cheap = (pe is not None and pe <= 25) or (yld is not None and yld >= 75)
    sale_checks = [
        dict(label="Meets Compounder criteria", value="Yes" if compounder else "No", passed=compounder),
        _check("At least 15% below 52W high", drop, drop is not None and drop <= -15),
        dict(label="Bottom 25% P/E or top 25% FCF yield",
             value=("Yes" if cheap else "No") if pe is not None or yld is not None else "—",
             passed=cheap if pe is not None or yld is not None else None),
        dict(label="Recent quarter reviewed", value=quarter["end"] if quarter else "—", passed=True if recent else None),
        _check("No review flags", len(risks), not risks, "", 0),
    ]
    annual = [{k: row.get(k) for k in ("end", "year", "revenue", "net_income", "fcf", "fcf_per_share")} for row in rows]
    return dict(years=len(rows), annual=annual, compounder=compounder, checks=checks, risks=risks,
                sale_checks=sale_checks, on_sale=all(c["passed"] for c in sale_checks), recent=recent,
                quarter_end=quarter["end"] if quarter else None, **relative,
                revenue_years=sales_years, positive_years=positive, fcf_cagr=cash_growth, median_roic=roic)
