"""Yahoo daily chart data for local screening, with independent price and return histories."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from backend.market.indicators import valid_ohlc, valid_price, yahoo_closes
from backend.market.sessions import EASTERN


@dataclass
class DailyPrices:
    name: str
    price: float
    adjusted: dict[date, float]
    dates: list[date]
    highs: list[float]
    lows: list[float]
    closes: list[float]
    opens: list[float]
    volumes: list[int | None]

    def history(self, days: list[date]) -> list[float]:
        # The browser aligns shorter histories against the END of the date array.
        values = []
        for day in reversed(days):
            if day not in self.adjusted:
                break
            values.append(self.adjusted[day])
        return values[::-1]


def parse_chart(result: dict, symbol: str, instrument: str, days: list[date], now: datetime) -> DailyPrices:
    meta = result["meta"]
    if (meta["symbol"] != symbol or meta["instrumentType"] != instrument
            or meta["currency"] != "USD" or meta["dataGranularity"] != "1d"):
        raise ValueError("Mismatched daily history")

    # Reuse Vane's exchange-close, publication grace and delayed-trade checks.
    closes = {row[0]: row[1] for row in yahoo_closes(result, now)}
    if days[-1] not in closes:
        raise ValueError("Missing latest completed session")
    indicators = result["indicators"]
    quote = indicators["quote"][0]
    times = result["timestamp"]
    # Match yahoo_closes' last valid print when the provider duplicates a date.
    indices = {
        datetime.fromtimestamp(ts, EASTERN).date(): i
        for i, ts in enumerate(times) if valid_price(quote["close"][i])
    }

    # Do not zip a shortened column against the wrong trading days. Never fill
    # adjusted closes with raw closes, or use a missing volume as zero.
    def aligned(column: object) -> list:
        return column if isinstance(column, list) and len(column) == len(times) else [None] * len(times)

    adjustments = indicators.get("adjclose") or []
    adj = aligned(adjustments[0].get("adjclose") if adjustments and isinstance(adjustments[0], dict) else None)
    adjusted = {d: adj[i] for d, i in indices.items() if d in closes and valid_price(adj[i])}
    opens, highs, lows, volumes = [aligned(quote.get(k)) for k in ("open", "high", "low", "volume")]

    # A gap starts a fresh technical window. Keep all consecutive valid bars
    # after it, even if only the shortest indicators will be available.
    bars = []
    for day in reversed(days):
        if day not in closes:
            break
        i = indices[day]
        opening, high, low, close = opens[i], highs[i], lows[i], closes[day]
        if not valid_ohlc(opening, high, low, close):
            # Float representations can put an opening/closing print microscopically
            # outside the range. Allow sub-cent rounding only, never bad candles.
            if not all(valid_price(p) for p in (opening, high, low)) or low > high:
                break
            if max(opening, close) - high >= 0.005 or low - min(opening, close) >= 0.005:
                break
            high, low = max(high, opening, close), min(low, opening, close)
        volume = volumes[i]
        bars.append((day, high, low, close, opening, volume if type(volume) is int and volume >= 0 else None))
    bars.reverse()
    price = closes[days[-1]]
    return DailyPrices(
        name=meta.get("longName") or meta.get("shortName") or symbol,
        price=round(price, 4 if price < 1 else 2),
        adjusted=adjusted,
        dates=[b[0] for b in bars],
        highs=[b[1] for b in bars],
        lows=[b[2] for b in bars],
        closes=[b[3] for b in bars],
        opens=[b[4] for b in bars],
        volumes=[b[5] for b in bars],
    )
