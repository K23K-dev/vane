"""Coupon dates and historical Treasury buyback analytics, quoted per $100."""
from __future__ import annotations

from calendar import monthrange
from collections.abc import Callable
from datetime import date, timedelta
from math import exp, expm1, floor, fsum, isfinite

from dateutil.relativedelta import relativedelta


def last_day(d: date) -> bool:
    return d.day == monthrange(d.year, d.month)[1]


def coupon_period(maturity: date, settle: date, frequency: int = 2) -> tuple[date, date, int]:
    """Anchor to maturity to avoid drifting from month end after a February."""
    if maturity <= settle or frequency not in (2, 4) or maturity > settle + relativedelta(years=32):
        raise ValueError("Outside regular Treasury coupon life")
    n, following = 0, maturity
    while True:
        n += 1
        previous = maturity - relativedelta(months=n * (12 // frequency))
        if last_day(maturity):
            previous = previous.replace(day=monthrange(previous.year, previous.month)[1])
        if previous <= settle:
            return previous, following, n
        following = previous


def _ny_fed_open(d: date) -> bool:
    # Regular Federal Reserve schedule, including Friday before Saturday holidays.
    # https://www.newyorkfed.org/aboutthefed/holiday_schedule
    if d.weekday() >= 5:
        return False
    if d.weekday() == 0 and (
        (d.month in (1, 2) and 15 <= d.day <= 21) or (d.month == 5 and d.day >= 25)
        or (d.month == 9 and d.day <= 7) or (d.month == 10 and 8 <= d.day <= 14)
    ):
        return False
    if d.month == 11 and d.weekday() == 3 and 22 <= d.day <= 28:
        return False
    for month, day in ((1, 1), (6, 19), (7, 4), (11, 11), (12, 25)):
        holiday = date(d.year, month, day)
        if d == holiday or (holiday.weekday() == 6 and d == holiday + timedelta(days=1)):
            return False
    return True


def frn_metrics(today: date, maturity: date, spread: float, issues: set[date],
                bills: dict[date, float | None]) -> dict:
    """Reset on the day after the 13-week auction, subject to the two-day lockout."""
    previous, following, _ = coupon_period(maturity, today, 4)
    lockouts = []
    for event in issues | {previous, following}:
        start = event
        for _ in range(2):
            start -= timedelta(days=1)
            while not _ny_fed_open(start):
                start -= timedelta(days=1)
        lockouts.append((start, event))
    result = {"B908": spread}
    for auction, rate in sorted(bills.items()):
        effective = auction + timedelta(days=1)
        for start, event in sorted(lockouts):
            if start <= effective < event:
                effective = event
        if effective >= maturity:
            continue
        if effective > today:
            # A projected reset requires an actual announcement and a known auction day.
            result["B077"] = effective.isoformat()
            break
        if rate is not None and (today - auction).days <= 12:
            result.update(B082=max(0.0, rate + spread), B910=auction.isoformat())
    return result


def _root(price: Callable[[float], float], target: float) -> float | None:
    low, high = -0.25, 1.0
    if not 0 < price(high) <= target <= price(low):
        return None
    for _ in range(56):
        mid = (low + high) / 2
        if price(mid) > target:
            low = mid
        else:
            high = mid
    return mid if abs(price(mid) - target) < 1e-7 else None


def _spreads(cash: list[tuple[float, float]], dirty: float, ytm: float, lag: float, curve: dict) -> dict:
    """Use the Fed Svensson fit from the operation date and rebase it to settlement."""
    b0, b1, b2, b3, tau1, tau2 = (float(curve[k]) for k in ("BETA0", "BETA1", "BETA2", "BETA3", "TAU1", "TAU2"))
    if not (tau1 > 0 and tau2 > 0):
        return {}

    def zero(t: float) -> float:
        x, y = t / tau1, t / tau2
        a, b = -expm1(-x) / x, -expm1(-y) / y
        return (b0 + b1*a + b2*(a - exp(-x)) + b3*(b - exp(-y))) / 100

    # Check the date-specific parameter interpretation against published zeroes.
    for n in (1, 10):
        if not abs(100 * zero(n) - float(curve[f"SVENY{n:02d}"])) < .0002:
            return {}

    term = cash[-1][0]
    result = {}
    if 1 <= term <= 30:
        n = floor(term)
        start = float(curve[f"SVENPY{n:02d}"])
        end = float(curve[f"SVENPY{min(30, n+1):02d}"])
        par = start + (term - n) * (end - start)
        if isfinite(par):
            result["B038"] = 100 * (100 * ytm - par)

    base = lag * zero(lag) if lag else 0.0
    spot = [(t, payment, zero(t+lag) * (t+lag) - base) for t, payment in cash]
    forwards = [(t, payment * exp(-r)) for t, payment, r in spot]
    annual = [(t, payment, exp(r/t)) for t, payment, r in spot]
    if any(not .5 < growth < 2 for _, _, growth in annual):
        return result
    f = _root(lambda s: fsum(pv * exp(-s*t) for t, pv in forwards), dirty)
    z = _root(lambda s: fsum(p / (g+s)**t for t, p, g in annual), dirty)
    if f is not None and z is not None:
        result.update(B037=f*10_000, B041=z*10_000)
    return result


def buyback_metrics(clean: float, coupon_pct: float, maturity: date,
                    settle: date, operation: date, curve: dict | None) -> dict:
    """Only for regular semiannual noncallable nominal notes or bonds."""
    if not (0 < clean < 500 and 0 < coupon_pct < 100 and operation <= settle < maturity):
        return {}
    previous, following, n = coupon_period(maturity, settle)
    elapsed = (settle - previous).days / (following - previous).days
    coupon = coupon_pct / 2
    accrued = coupon * elapsed
    dirty = clean + accrued
    cash = [((k - elapsed) / 2, coupon + (100 if k == n else 0)) for k in range(1, n + 1)]

    def price(rate: float) -> float:
        return fsum(value / (1 + rate/2)**(2*t) for t, value in cash)

    result = {"B008": 100 * coupon_pct / clean, "B071": accrued, "B911": dirty}
    y = _root(price, dirty)
    if y is None:
        return result
    step = .0001
    down, up = price(y - step), price(y + step)
    mac = fsum(t * value / (1 + y/2)**(2*t) for t, value in cash) / dirty
    result.update(B028=100*y, B032=100*y, B035=(down + up - 2*dirty)/(dirty*step**2),
                  B036=(down - up)/2, B039=mac, B040=mac/(1+y/2))
    if curve and curve.get("Date") == operation.isoformat():
        try:
            result.update(_spreads(cash, dirty, y, (settle - operation).days / 365.25, curve))
        except (KeyError, ValueError, TypeError, ArithmeticError):
            pass  # An incomplete fitted curve cannot invalidate the transaction.
    return result
