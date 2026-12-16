"""Vane's operating-company screens. Percentages and spreads are in percentage points."""

from __future__ import annotations

from statistics import mean, median

EXCLUDED = {"Financials", "Real Estate"}


def operating_company(stock: dict) -> bool:
    # Payment processors have operating revenue and costs distinct from loan books.
    return (stock["sector"] not in EXCLUDED or
            (stock["sector"] == "Financials" and
             stock.get("industry") == "Transaction & Payment Processing Services"))


def _part(label, value, unit, weight, zero, full):
    # Reverse the endpoints for metrics where a lower value is better.
    points = None
    if value is not None:
        fraction = (value - zero) / (full - zero)
        points = round(weight * min(1., max(0., fraction)), 1)
    return dict(label=label, value=value, unit=unit, weight=weight, points=points)


def _total(parts):
    if not parts or any(p["points"] is None for p in parts):
        return None
    return round(sum(p["points"] for p in parts))


def _ratio(numerator, denominator):
    if numerator is not None and denominator is not None and denominator > 0:
        return numerator / denominator
    return None


def _cagr(last, first):
    if last is not None and last > 0 and first is not None and first > 0:
        return ((last / first) ** (1 / 3) - 1) * 100
    return None


def _roic(previous, current):
    start, end = previous.get("invested_capital"), current.get("invested_capital")
    income, tax = current.get("operating_income"), current.get("tax_rate")
    if (start and start > 0 and end and end > 0 and income is not None
            and tax is not None and 0 <= tax <= 1):
        return 100 * income * (1 - tax) / mean((start, end))
    return None


def _margin(row):
    margin = _ratio(row.get("operating_income"), row.get("revenue"))
    return None if margin is None else 100 * margin


def _flags(rows):
    flags = []
    if len(rows) >= 2:
        prior, latest = rows[-2:]
        for field, label in (("net_income", "Net income"), ("fcf", "Free cash flow")):
            ratio = _ratio(latest.get(field), prior.get(field))
            if ratio is not None and ratio <= .8:
                flags.append(f"{label} down {(1 - ratio) * 100:.0f}% year over year")
        a, b = _margin(prior), _margin(latest)
        if a is not None and b is not None and a - b >= 2:
            flags.append(f"Operating margin down {a - b:.1f} pp year over year")
    return flags


def measures(quote: dict, rows: list[dict]) -> dict:
    """Use a contiguous series ending in the latest fiscal year. Never bridge a gap."""
    latest = rows[-1] if rows else {}
    cap = quote.get("market_cap")
    debt, cash = latest.get("debt"), latest.get("cash")
    ebit, da = latest.get("ebit"), latest.get("da")
    ebitda = ebit + da if ebit is not None and da is not None and da >= 0 else latest.get("ebitda")
    net = debt - cash if debt is not None and debt >= 0 and cash is not None and cash >= 0 else None
    leverage = _ratio(net, ebitda)
    ev = cap + net if cap and cap > 0 and net is not None else None
    multiple = _ratio(ev, ebitda) if ev and ev > 0 else None
    history = [r["ev_multiple"] for r in rows if (r.get("ev_multiple") or 0) > 0]
    flags = _flags(rows)
    if leverage is not None and leverage > 2:
        flags.append("Net debt above 2× EBITDA")

    roic = growth = spread = dilution = positive = None
    if len(rows) == 4:
        returns = [_roic(a, b) for a, b in zip(rows, rows[1:])]
        if None not in returns:
            roic = mean(returns)
        if all(r.get("fcf") is not None for r in rows):
            positive = sum(r["fcf"] > 0 for r in rows)
        growth = _cagr(latest.get("net_income"), rows[0].get("net_income"))
        margins = [_margin(r) for r in rows]
        if None not in margins:
            spread = max(margins) - min(margins)
        dilution = _cagr(latest.get("shares"), rows[0].get("shares"))

    parts = [
        _part("3Y average ROIC", roic, "pct", 25, 0, 20),
        _part("Positive FCF years", positive, "years", 20, 0, 4),
        _part("Net debt / EBITDA", leverage, "x", 20, 3, 0),
        _part("3Y earnings CAGR", growth, "pct", 15, -5, 10),
        _part("Operating margin range", spread, "pp", 10, 12, 2),
        _part("Annual share change", dilution, "pct", 10, 3, -1),
    ]
    # A flat cash-flow scenario, assuming no net borrowing. Cap a strong year at the median.
    normal_yield = fair_price = safety = None
    cash_flows = [r.get("fcf") for r in rows[-3:]]
    if len(cash_flows) == 3 and None not in cash_flows and cap and cap > 0:
        normalized = min(median(cash_flows), cash_flows[-1])
        normal_yield = normalized / cap * 100
        if normalized > 0:
            fair_price = quote["price"] * normalized / cap / .10
            safety = 100 * (1 - cap * .10 / normalized)
    return dict(quality=_total(parts), quality_parts=parts, roic=roic, net_leverage=leverage,
                ev_ebitda=multiple, historical_ev_ebitda=median(history) if len(history) >= 3 else None,
                normal_yield=normal_yield, fair_price=fair_price, safety_margin=safety, warnings=flags)


def _discount(multiple, benchmark):
    ratio = _ratio(multiple, benchmark)
    return None if ratio is None else (1 - ratio) * 100


def add_valuation(stock: dict) -> None:
    if not operating_company(stock):
        stock.update(quality=None, quality_parts=[], valuation=None, value_parts=[], roic=None,
                     net_leverage=None, ev_ebitda=None, historical_ev_ebitda=None,
                     normal_yield=None, fair_price=None, safety_margin=None, warnings=[])
        return
    multiple = stock.get("ev_ebitda")
    parts = [
        _part("Normalized FCF yield", stock.get("normal_yield"), "pct", 40, 0, 10),
        _part("EV/EBITDA discount vs peers", _discount(multiple, stock["peer_ev_ebitda"]), "pct", 30, -40, 40),
        _part("Discount vs own history", _discount(multiple, stock.get("historical_ev_ebitda")), "pct", 30, -40, 40),
    ]
    stock.update(valuation=_total(parts), value_parts=parts)
