"""End-of-day screener metrics. Stock audit IDs also identify the same ETF calculations."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, timedelta
from math import isfinite
from statistics import fmean

from backend.market.sessions import trading_day

Metrics = dict[str, float | None]


def _pct(value: float, base: float) -> float | None:
    return (value - base) * 100 / base if base > 0 else None


def _beta(
    dates: list[date], adjusted: list[float | None], benchmark: dict[date, float], n: int,
) -> float | None:
    """Match n+1 total-return closes on actual dates. Never bridge a missing SPY session."""
    if len(dates) <= n:
        return None
    market = [benchmark.get(day) for day in dates[-n-1:]]
    asset = adjusted[-n-1:]
    if any(p is None or not isfinite(p) or p <= 0 for p in asset + market):
        return None
    x = [b / a - 1 for a, b in zip(market, market[1:])]
    y = [b / a - 1 for a, b in zip(asset, asset[1:])]
    mx, my = fmean(x), fmean(y)
    ss = sum((v - mx) ** 2 for v in x)
    if ss <= 1e-20:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / ss


def market_metrics(
    dates: list[date], highs: list[float], lows: list[float], closes: list[float],
    opens: list[float], volumes: list[int | None], adjusted: list[float | None],
    benchmark: dict[date, float],
) -> Metrics:
    """The caller supplies a contiguous tail of aligned, validated regular daily bars."""
    c, o, h, low, v = closes[-1], opens[-1], highs[-1], lows[-1], volumes[-1]
    prior = closes[-2] if len(closes) > 1 else None
    v1 = volumes[-2] if len(volumes) > 1 else None
    result: Metrics = {
        "S028": _pct(c, o), "S029": c - o, "S030": _pct(o, prior) if prior else None,
        "S031": h, "S033": low, "S036": o, "S038": c,
        "S040": c * v if v is not None else None,
        "S041": _pct(c, prior) if prior else None, "S042": c - prior if prior else None,
        "S045": 100 * max(h - low, abs(h - prior), abs(low - prior)) / low if prior else None,
        "S046": v,
        "S047": _pct(v, v1) if v is not None and v1 is not None else None,
        "S048": v - v1 if v is not None and v1 is not None else None,
    }
    for n in (10, 20, 50, 90):
        suffix = "" if n == 10 else f".{n}"
        window = volumes[-n:]
        avg = fmean(window) if len(window) == n and None not in window else None
        result["S026" + suffix] = avg
        result["S039" + suffix] = c * avg if avg is not None else None
        # Relative volume always excludes the current bar from the baseline.
        previous = volumes[-n-1:-1]
        baseline = fmean(previous) if len(previous) == n and None not in previous else None
        result["S043" + suffix] = v / baseline if baseline and v is not None else None

    for n in (63, 126, 252):
        result["S027" + ("" if n == 252 else f".{n}")] = _beta(dates, adjusted, benchmark, n)
    for n in (20, 50, 252):
        suffix = "" if n == 252 else f".{n}"
        result["S034" + suffix] = int(h > max(highs[-n-1:-1])) if len(highs) > n else None
        result["S035" + suffix] = int(low < min(lows[-n-1:-1])) if len(lows) > n else None

    last = dates[-1]
    for days in (7, 30, 90, 180, 365):
        start = last - timedelta(days=days)
        i = bisect_right(dates, start) - 1
        result["S037" + ("" if days == 30 else f".{days}")] = _pct(c, opens[i]) if i >= 0 else None
        if days in (7, 30):
            # Calendar window (last−days, last], excluding the reference session.
            first = start + timedelta(days=1)
            while not trading_day(first):
                first += timedelta(days=1)
            result[f"S045.{days}"] = fmean(
                100 * (highs[j] - lows[j]) / lows[j] for j in range(i + 1, len(dates))
            ) if dates[0] <= first else None
    jan = date(last.year, 1, 1)
    while not trading_day(jan):
        jan += timedelta(days=1)
    idx = bisect_left(dates, jan)
    result["S037.ytd"] = _pct(c, opens[idx]) if idx < len(dates) and dates[idx] == jan else None
    return result


def calculate_metrics(
    dates: list[date], highs: list[float], lows: list[float], closes: list[float],
    opens: list[float], volumes: list[int | None], adjusted: list[float | None],
    benchmark: dict[date, float],
) -> Metrics:
    from .technicals import technicals

    if not dates:
        return {}
    result = market_metrics(dates, highs, lows, closes, opens, volumes, adjusted, benchmark)
    result.update(technicals(highs, lows, closes, opens, volumes))
    return {key: value if value is not None and isfinite(value) else None for key, value in result.items()}
