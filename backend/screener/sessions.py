"""Observed five-minute bars for the daily screen. No quote or volume interpolation."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from math import isfinite
from statistics import fmean

from backend.market.indicators import valid_ohlc
from backend.market.sessions import EASTERN, OPEN, regular_close, trading_day
from .technicals import _rsi

FIELDS = {
    "S032": ("time", "Time of the regular-market print reported by Yahoo on the selected day, Eastern time.",
             "Last regular print (ET)"),
    "S044": ("ratio", "Volume of the last regular five-minute slot divided by its average across ten previous matching sessions.",
             "Relative volume at close"),
    "S075": ("text", "Vane daily patterns. Doji, engulfing, inside, outside, hammer or shooting star shapes, or unclassified.",
             "Candlestick pattern"),
    "S102": ("price", "Regular-session sum of HLC3 × volume divided by total volume. Requires every five-minute slot.",
             "VWAP · 5 min bars"),
    "S909": ("number", "Wilder RSI at the daily close, seeded at the session open. Requires every regular five-minute slot.",
             "RSI 14 · 5 min"),
}
for i, label in enumerate(("Change %", "Change", "High", "Low", "Open", "Price", "Volume",
                           "Change %", "Change", "Change from open %", "Change from open", "Gap %",
                           "High", "Low", "Open", "Price", "Volume"), 49):
    session = "post-market" if i <= 55 else "pre-market"
    basis = "the same day's regular close" if i <= 55 else "the previous regular close"
    unit = "percent" if "%" in label else "shares" if label == "Volume" else "usd" if "Change" in label else "price"
    hint = f"{label} across observed {session} five-minute bars on the selected date."
    if "Change" in label:
        hint += " Last price versus " + ("first observed open" if "from" in label else basis) + "."
    if "Gap" in label:
        hint += " First observed open versus the previous regular close."
    if "Volume" in label:
        hint += " Withheld for zero-only data, gaps or ambiguous closing auction volume."
    FIELDS[f"S{i:03}"] = (unit, hint)


def candle(opens, highs, lows, closes) -> str:
    o, h, l, c = opens[-1], highs[-1], lows[-1], closes[-1]
    span = h - l
    body = abs(c - o)
    if span <= 0:
        return "Flat"
    if body <= span * 0.1:
        return "Doji"
    if len(closes) >= 2:
        a, b = opens[-2], closes[-2]
        if c > o and b < a and c >= a and o <= b:
            return "Bullish engulfing"
        if c < o and b > a and o >= b and c <= a:
            return "Bearish engulfing"
        if h < highs[-2] and l > lows[-2]:
            return "Inside bar"
        if h > highs[-2] and l < lows[-2]:
            return "Outside bar"
    top, bottom = h - max(c, o), min(c, o) - l
    if bottom >= 2 * body and top <= body * 0.5:
        return "Hammer shape"
    if top >= 2 * body and bottom <= body * 0.5:
        return "Shooting star shape"
    return "Unclassified"


STEP = timedelta(minutes=5)


def regular_slots(day: date):
    t = datetime.combine(day, OPEN, EASTERN)
    end = regular_close(day)
    while t < end:
        yield t
        t += STEP


def session_metrics(result: dict, symbol: str, asset: str, day: date, prior: float | None,
                    close: float, now: datetime) -> dict:
    meta = result["meta"]
    kind = "ETF" if asset == "etf" else "EQUITY"
    if (meta.get("symbol"), meta.get("currency"), meta.get("dataGranularity"), meta.get("instrumentType")) != (
        symbol, "USD", "5m", kind,
    ):
        raise ValueError("Wrong intraday instrument")
    values = {}
    stamp = meta.get("regularMarketTime")
    if type(stamp) in (float, int):
        at = datetime.fromtimestamp(stamp, EASTERN)
        if at.date() == day and at <= now:
            values["S032"] = at.hour * 3600 + at.minute * 60 + at.second

    ticks = result["timestamp"]
    quote = result["indicators"]["quote"][0]
    columns = [quote.get(k) or [] for k in ("open", "high", "low", "close", "volume")]
    if any(len(col) != len(ticks) for col in columns[:4]):
        return values
    if len(columns[-1]) != len(ticks):
        columns[-1] = [None] * len(ticks)
    bars = {}
    for ts, o, h, low, c, v in zip(ticks, *columns):
        t = datetime.fromtimestamp(ts, EASTERN)
        # Exclude Yahoo's appended last quote, partial or misaligned bars.
        if t.date() > day or t + STEP > now or t.minute % 5 or t.second or t.microsecond:
            continue
        if valid_ohlc(o, h, low, c):
            bars[t] = (o, h, low, c, v if type(v) is int and v >= 0 else None)
    slots = list(regular_slots(day))
    start, end = slots[0], regular_close(day)
    pre = [bars[t] for t in sorted(bars) if start.replace(hour=4, minute=0) <= t < start]
    after = end.replace(hour=17 if end.hour == 13 else 20)
    post = [bars[t] for t in sorted(bars) if end <= t < after]
    for data, anchor, index in ((pre, prior, 61), (post, close, 51)):
        if not data:
            continue
        opening = data[0][0]
        last = data[-1][3]
        if anchor and anchor > 0:
            change = 56 if index == 61 else 49
            values[f"S{change:03}"] = (last / anchor - 1) * 100
            values[f"S{change+1:03}"] = last - anchor
            if index == 61:
                values["S060"] = (opening / anchor - 1) * 100
        if index == 61:
            values.update(S058=(last / opening - 1) * 100, S059=last - opening)
        for i, v in enumerate((max(b[1] for b in data), min(b[2] for b in data), opening, last), index):
            values[f"S{i:03}"] = v
        # Yahoo often places the closing auction in the 16:00 bucket, followed
        # by zero placeholders. Do not report that auction as post-market flow.
        measured = data[1:] if index == 51 and end in bars else data
        expected = (after - end) // STEP - 1 if index == 51 else (start - start.replace(hour=4, minute=0)) // STEP
        if len(measured) == expected and all(b[4] is not None and b[4] > 0 for b in measured):
            volume = sum(b[4] for b in measured)
            if volume > 0:
                values[f"S{index+4:03}"] = volume

    regular = [bars.get(t) for t in slots]
    if all(b and b[4] is not None for b in regular):
        total = sum(b[4] for b in regular)
        if total:
            values["S102"] = sum(sum(b[1:4]) * b[4] for b in regular) / (3 * total)
    # Intraday RSI ends at the regular close and starts at the session open.
    if all(regular):
        rsi = _rsi([b[3] for b in regular])
        if rsi and isfinite(rsi[-1]):
            values["S909"] = rsi[-1]
    slot = slots[-1]
    if slot in bars and bars[slot][4] is not None:
        baseline = []
        for t in sorted(bars, reverse=True):
            if t.date() >= day or t.time() != slot.time() or t >= regular_close(t.date()) or not trading_day(t.date()):
                continue
            if bars[t][4] is not None:
                baseline.append(bars[t][4])
            if len(baseline) == 10:
                if sum(baseline):
                    values["S044"] = bars[slot][4] / fmean(baseline)
                break
    return values
