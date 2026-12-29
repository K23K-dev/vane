"""Last-bar daily technicals for both asset classes.

The public keys are the audited stock IDs in docs/screener/filters.csv. A suffix
selects a companion line. Calculations use unrounded values. Internal NaNs carry
missing windows through arithmetic and are converted to JSON null at the boundary.
"""

from __future__ import annotations

from collections.abc import Sequence
from math import fsum, isfinite, nan, sqrt

_PERIODS = (10, 20, 30, 50, 100, 200)


def _ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator > 0 else nan


def _last(values: list[float], ago: int = 0) -> float:
    return values[-1 - ago] if len(values) > ago else nan


def _mean(values: list[float], n: int) -> float:
    if len(values) < n:
        return nan
    # Center the sum so a flat run of decimal prices stays exactly flat. A
    # one-ulp difference can otherwise give a direction vote or a nonzero CCI.
    anchor = values[-1]
    return anchor + fsum(x - anchor for x in values[-n:]) / n


def _smooth(values: list[float], n: int, *, wilder: bool = False) -> list[float]:
    """SMA-seeded smoothing. The first output corresponds to input n − 1."""
    if len(values) < n:
        return []
    weight = 1 / n if wilder else 2 / (n + 1)
    result = [_mean(values[:n], n)]
    for i in range(n, len(values)):
        result.append(result[-1] + weight * (values[i] - result[-1]))
    return result


def _hull9(closes: list[float]) -> float:
    def weighted(window: list[float]) -> float:
        n = len(window)
        delta = fsum(i * (x - window[-1]) for i, x in enumerate(window, 1))
        return window[-1] + delta / (n * (n + 1) / 2)

    if len(closes) < 11:
        return nan
    tail = closes[-11:]
    return weighted([2 * weighted(tail[i - 4:i]) - weighted(tail[i - 9:i]) for i in (9, 10, 11)])


def _midpoint(highs: list[float], lows: list[float], n: int, ago: int = 0) -> float:
    end = len(highs) - ago
    if end < n:
        return nan
    return (max(highs[end - n:end]) + min(lows[end - n:end])) / 2


def _directional(highs: list[float], lows: list[float], atr: list[float]) -> tuple[float, ...]:
    plus, minus = [], []
    for i in range(1, len(highs)):
        up, down = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        plus.append(up if up > max(down, 0) else 0.0)
        minus.append(down if down > max(up, 0) else 0.0)

    positive, negative = nan, nan
    dx = []
    for p, m, tr in zip(_smooth(plus, 14, wilder=True), _smooth(minus, 14, wilder=True), atr, strict=True):
        positive, negative = _ratio(100 * p, tr), _ratio(100 * m, tr)
        if p + m > 0:
            dx.append(100 * abs(p - m) / (p + m))
        else:
            # Restart the ADX warmup after a stretch with no directional movement.
            dx.clear()
    adx = _smooth(dx, 14, wilder=True)
    return positive, negative, _last(adx), _last(adx, 1)


def _cci(typical: list[float]) -> float:
    if len(typical) < 20:
        return nan
    window = typical[-20:]
    center = _mean(window, 20)
    deviation = fsum(abs(t - center) for t in window) / 20
    return _ratio(window[-1] - center, 0.015 * deviation)


def _rsi(closes: list[float]) -> list[float]:
    changes = [c - prev for c, prev in zip(closes[1:], closes)]
    gains = _smooth([max(d, 0) for d in changes], 14, wilder=True)
    losses = _smooth([max(-d, 0) for d in changes], 14, wilder=True)
    return [100 * _ratio(g, g + d) for g, d in zip(gains, losses, strict=True)]


def _stochastic(highs: list[float], lows: list[float], values: list[float]) -> tuple[float, float]:
    """14,3,3 stochastic uses at most five raw observations for the final K and D."""
    raw = []
    for end in range(max(14, len(values) - 4), len(values) + 1):
        h, l = highs[end - 14:end], lows[end - 14:end]
        if not all(map(isfinite, h)) or not all(map(isfinite, l)):
            raw.append(nan)
            continue
        low = min(l)
        raw.append(100 * _ratio(values[end - 1] - low, max(h) - low))
    k = [_mean(raw[:end], 3) for end in range(3, len(raw) + 1)]
    return _last(k), _mean(k, 3)


def _williams(highs: list[float], lows: list[float], closes: list[float]) -> float:
    if len(closes) < 14:
        return nan
    high = max(highs[-14:])
    return -100 * _ratio(high - closes[-1], high - min(lows[-14:]))


def _sar(highs: list[float], lows: list[float]) -> float:
    """Use TA-Lib's initial direction, extreme resets and reversal bounds."""
    if len(highs) < 2:
        return nan
    rising = lows[0] - lows[1] <= max(0, highs[1] - highs[0])
    extreme, stop = (highs[1], lows[0]) if rising else (lows[1], highs[0])
    acceleration = 0.02
    for i in range(1, len(highs)):
        # The second session seeds the first pair of bounds.
        prev = max(1, i - 1)
        ceiling = max(highs[i], highs[prev])
        floor = min(lows[i], lows[prev])
        if (rising and lows[i] <= stop) or (not rising and highs[i] >= stop):
            rising = not rising
            stop = min(extreme, floor) if rising else max(extreme, ceiling)
            extreme = highs[i] if rising else lows[i]
            acceleration = 0.02
        elif (rising and highs[i] > extreme) or (not rising and lows[i] < extreme):
            extreme = highs[i] if rising else lows[i]
            acceleration = min(acceleration + 0.02, 0.20)
        if i == len(highs) - 1:
            return stop
        projected = stop + acceleration * (extreme - stop)
        stop = min(projected, floor) if rising else max(projected, ceiling)
    return nan


def _pivots(o: float, h: float, l: float, c: float, today_open: float) -> dict[str, float]:
    """Previous session OHLC plus the current session's opening price for Woodie."""
    pivot, span = (h + l + c) / 3, h - l
    woodie = (h + l + 2 * today_open) / 4
    demark = (h + l + c + (l if c < o else h if c > o else c)) / 4
    out = {"S090": pivot, "S091": pivot, "S092": demark, "S093": pivot, "S094": woodie}
    for i, k in enumerate((12, 6, 4, 2), 1):
        out[f"S090.r{i}"], out[f"S090.s{i}"] = c + 1.1 * span / k, c - 1.1 * span / k
    out["S090.r5"] = _ratio(h * c, l)
    out["S090.s5"] = 2 * c - out["S090.r5"]
    for key in ("S091", "S092", "S094"):
        out[key + ".r1"], out[key + ".s1"] = 2 * out[key] - l, 2 * out[key] - h
    for i in (1, 2, 3):
        out[f"S091.r{i + 1}"], out[f"S091.s{i + 1}"] = pivot + i * span, pivot - i * span
    for i, k in enumerate((0.382, 0.618, 1), 1):
        out[f"S093.r{i}"], out[f"S093.s{i}"] = pivot + k * span, pivot - k * span
    out["S094.r2"], out["S094.s2"] = woodie + span, woodie - span
    out["S094.r3"], out["S094.s3"] = h + 2 * (woodie - l), l - 2 * (h - woodie)
    out["S094.r4"], out["S094.s4"] = out["S094.r3"] + span, out["S094.s3"] - span
    return out


def _ma_score(out: dict[str, float], close: float) -> float:
    averages = [v for k, v in out.items() if k.startswith(("S080", "S097"))]
    averages.extend((out["S081"], out["S103"]))
    conversion, base, a, b = (out[k] for k in ("S082", "S082.base", "S082.a", "S082.b"))
    if not all(map(isfinite, [*averages, conversion, base, a, b])):
        return nan
    votes = sum((close > m) - (close < m) for m in averages)
    votes += (close > conversion > base > a > b) - (close < conversion < base < a < b)
    return votes / 15


def _oscillator_score(
    out: dict[str, float], prev_rsi: float, prev_cci: float, prev_adx: float, prev_ao: float,
    older_ao: float, prev_momentum: float, prev_wr: float, trend: float, prev_bull: float, prev_bear: float,
) -> float:
    """Eleven documented votes. Trend-dependent votes use Vane's EMA13 slope."""
    rsi, cci, adx, ao = out["S096"], out["S077"], out["S069"], out["S072"]
    plus, minus = out["S078"], out["S078.minus"]
    k, d, kr, dr = out["S098"], out["S098.d"], out["S099"], out["S099.d"]
    mom, hist, wr, uo = out["S084"], out["S086.histogram"], out["S104"], out["S101"]
    bull, bear = out["S074.bull"], out["S074.bear"]
    if not all(map(isfinite, (
        rsi, prev_rsi, cci, prev_cci, adx, prev_adx, plus, minus, ao, prev_ao, older_ao, k, d, kr, dr,
        mom, prev_momentum, hist, wr, prev_wr, uo, trend, bull, prev_bull, bear, prev_bear,
    ))):
        return nan

    def vote(up: bool, down: bool) -> int:
        return int(up) - int(down)

    votes = (
        vote(rsi < 30 and rsi > prev_rsi, rsi > 70 and rsi < prev_rsi),
        vote(20 > k > d, 80 < k < d),
        vote(cci < -100 and cci > prev_cci, cci > 100 and cci < prev_cci),
        vote(plus > minus and adx > 20 and adx > prev_adx, minus > plus and adx > 20 and adx < prev_adx),
        vote(prev_ao <= 0 < ao or (ao > prev_ao > 0 and older_ao > prev_ao),
             prev_ao >= 0 > ao or (ao < prev_ao < 0 and older_ao < prev_ao)),
        vote(mom > prev_momentum, mom < prev_momentum),
        vote(hist > 0, hist < 0),
        vote(trend < 0 and 20 > kr > dr, trend > 0 and 80 < kr < dr),
        vote(wr < -80 and wr > prev_wr, wr > -20 and wr < prev_wr),
        vote(trend > 0 and prev_bear < bear < 0, trend < 0 and prev_bull > bull > 0),
        vote(uo > 70, uo < 30),
    )
    return sum(votes) / len(votes)


def _volume_indicators(
    highs: list[float], lows: list[float], closes: list[float], volumes: Sequence[int | None],
    typical: list[float],
) -> tuple[float, float, float]:
    mfi = cmf = vwma = nan
    # These filters have different windows. Retain the contiguous tail only.
    recent = []
    for v in reversed(volumes[-20:]):
        if v is None:
            break
        recent.append(v)
    recent.reverse()
    if len(closes) >= 15 and len(recent) >= 14:
        positive = negative = 0.0
        for i in range(-14, 0):
            if typical[i] > typical[i - 1]:
                positive += typical[i] * recent[i]
            elif typical[i] < typical[i - 1]:
                negative += typical[i] * recent[i]
        mfi = 100 * _ratio(positive, positive + negative)
    if len(recent) == 20:
        total = fsum(recent)
        flow = fsum(
            v * (2 * c - h - l) / (h - l) if h > l else 0.0
            for h, l, c, v in zip(highs[-20:], lows[-20:], closes[-20:], recent, strict=True)
        )
        cmf = _ratio(flow, total)
        delta = fsum((c - closes[-1]) * v for c, v in zip(closes[-20:], recent, strict=True))
        vwma = closes[-1] + _ratio(delta, total)
    return cmf, mfi, vwma


def technicals(
    highs: list[float], lows: list[float], closes: list[float], opens: list[float], volumes: Sequence[int | None],
) -> dict[str, float | None]:
    """Compute the 37 audited daily technical filters on a valid, contiguous OHLCV tail."""
    size = len(closes)
    if not all(len(series) == size for series in (highs, lows, opens, volumes)):
        raise ValueError("Technical indicators require aligned OHLCV.")
    c = _last(closes)
    out = _pivots(_last(opens, 1), _last(highs, 1), _last(lows, 1), _last(closes, 1), _last(opens))

    # Aroon uses the most recent occurrence of an extreme over 14 intervals.
    out["S066"] = out["S066.down"] = nan
    if size >= 15:
        high, low = highs[-15:], lows[-15:]
        out["S066"] = 100 * (14 - high[::-1].index(max(high))) / 14
        out["S066.down"] = 100 * (14 - low[::-1].index(min(low))) / 14

    out["S067"] = _mean([h - l for h, l in zip(highs[-14:], lows[-14:])], 14)
    out["S068"] = _ratio(100 * out["S067"], c)
    # The first bar lacks a previous close and cannot enter true range or buying pressure.
    true_ranges, pressure = [], []
    for i in range(1, size):
        low = min(lows[i], closes[i - 1])
        true_ranges.append(max(highs[i], closes[i - 1]) - low)
        pressure.append(closes[i] - low)
    atr = _smooth(true_ranges, 14, wilder=True)
    out["S070"] = _last(atr)
    out["S071"] = _ratio(100 * out["S070"], c)
    out["S078"], out["S078.minus"], out["S069"], prev_adx = _directional(highs, lows, atr)
    out["S101"] = nan
    if len(pressure) >= 28:
        out["S101"] = 100 / 7 * fsum(
            w * _ratio(fsum(pressure[-n:]), fsum(true_ranges[-n:])) for n, w in ((7, 4), (14, 2), (28, 1))
        )

    median = [(h + l) / 2 for h, l in zip(highs[-36:], lows[-36:])]
    ao = [_mean(m, 5) - _mean(m, 34) for m in (median, median[:-1], median[:-2])]
    out["S072"] = ao[0]
    typical = [(h + l + price) / 3 for h, l, price in zip(highs[-21:], lows[-21:], closes[-21:])]
    out["S076"], out["S085"], out["S103"] = _volume_indicators(highs, lows, closes, volumes, typical)
    out["S077"] = _cci(typical)
    for n in _PERIODS:
        suffix = "" if n == 20 else f".{n}"
        out["S080" + suffix] = _last(_smooth(closes, n))
        out["S097" + suffix] = _mean(closes, n)
    out["S081"] = _hull9(closes)
    ema13 = _smooth(closes, 13)
    out["S074.bull"] = _last(highs) - _last(ema13)
    out["S074.bear"] = _last(lows) - _last(ema13)
    out["S074"] = out["S074.bull"] + out["S074.bear"]

    center = out["S073"] = out["S097"]
    width = 2 * sqrt(fsum((x - center) ** 2 for x in closes[-20:]) / 20) if size >= 20 else nan
    out["S073.upper"], out["S073.lower"] = center + width, center - width
    out["S079"] = _midpoint(highs, lows, 20)
    out["S079.upper"] = max(highs[-20:]) if size >= 20 else nan
    out["S079.lower"] = min(lows[-20:]) if size >= 20 else nan
    center = out["S083"] = out["S080"]
    width = 2 * _last(_smooth(true_ranges, 10, wilder=True))
    out["S083.upper"], out["S083.lower"] = center + width, center - width

    out["S082"] = _midpoint(highs, lows, 9)
    out["S082.base"] = _midpoint(highs, lows, 26)
    out["S082.leadingA"] = (out["S082"] + out["S082.base"]) / 2
    out["S082.leadingB"] = _midpoint(highs, lows, 52)
    # Today's cloud is what was projected 26 sessions ago.
    out["S082.a"] = (_midpoint(highs, lows, 9, 26) + _midpoint(highs, lows, 26, 26)) / 2
    out["S082.b"] = _midpoint(highs, lows, 52, 26)
    out["S089"] = _sar(highs, lows)

    out["S084"] = c - _last(closes, 10)
    out["S095"] = 100 * (_ratio(c, _last(closes, 10)) - 1)
    fast, slow = _smooth(closes, 12), _smooth(closes, 26)
    macd = [f - s for f, s in zip(fast[14:], slow, strict=True)]
    signal = _smooth(macd, 9)
    out["S086"] = _last(macd) if signal else nan
    out["S086.signal"] = _last(signal)
    out["S086.histogram"] = out["S086"] - out["S086.signal"]
    rsi = _rsi(closes)
    out["S096"] = _last(rsi)
    out["S098"], out["S098.d"] = _stochastic(highs, lows, closes)
    out["S099"], out["S099.d"] = _stochastic(rsi, rsi, rsi)
    out["S104"] = _williams(highs, lows, closes)

    out["S087"] = _ma_score(out, c)
    out["S088"] = _oscillator_score(
        out, _last(rsi, 1), _cci(typical[:-1]), prev_adx, ao[1], ao[2],
        _last(closes, 1) - _last(closes, 11), _williams(highs[:-1], lows[:-1], closes[:-1]),
        _last(ema13) - _last(ema13, 1), _last(highs, 1) - _last(ema13, 1),
        _last(lows, 1) - _last(ema13, 1),
    )
    out["S100"] = (out["S087"] + out["S088"]) / 2
    return {k: v if isfinite(v) else None for k, v in out.items()}
