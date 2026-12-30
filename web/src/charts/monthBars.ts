import { useEffect } from "react";
import { fetchJson } from "../lib/api";
import { isoDay, timeEastern } from "../lib/format";
import type { Observation } from "../lib/market";
import { pollVisible, useFeed } from "../lib/refresh";
import type { Intraday } from "../features/market/useIntraday";
import { hasPrices, intradayIntervalMs, type Candle, type Prices } from "./candles";

export type MonthBar = Prices & { start: string };

export function useMonthBars(symbol?: string) {
  const { data, update } = useFeed<{symbol: string; bars: MonthBar[]} | null>(null);
  useEffect(() => {
    if (symbol !== "spy" && symbol !== "qqq" && symbol !== "btc") return;
    return pollVisible(signal => update(signal, async publish => {
      const result = await fetchJson<{bars: MonthBar[]}>("/api/market/month-bars/" + symbol, signal);
      if (Array.isArray(result?.bars)) publish({symbol, bars: result.bars});
    }));
  }, [symbol, update]);
  return data && data.symbol === symbol ? data.bars : undefined;
}

// During an open session the 1D chart can be ahead of the historical feed.
// Build the last day's hours from its completed five-minute bars when continuous.
function sessionHours(session: Intraday): MonthBar[] | undefined {
  const bars = session.bars;
  if (!bars.length) return;
  const open = Date.parse(bars[0].date) - intradayIntervalMs;
  if (timeEastern(new Date(open)) !== "09:30") return;
  const hours: MonthBar[] = [];
  for (const [i, bar] of bars.entries()) {
    const start = open + i * intradayIntervalMs;
    if (bar.closing_print || Date.parse(bar.date) !== start + intradayIntervalMs) return;
    if (i % 12 === 0) {
      hours.push({...bar, date: session.day, start: timeEastern(new Date(start))});
    } else {
      const hour = hours[hours.length - 1];
      hour.high = Math.max(hour.high, bar.high);
      hour.low = Math.min(hour.low, bar.low);
      hour.value = bar.value;
    }
  }
  return hours;
}

export function monthCandles(daily: Observation[], rows: MonthBar[], bitcoin: boolean, limit: number, session?: Intraday) {
  if (!daily.length || !rows.length) return;
  const days = new Map<string, MonthBar[]>();
  for (const row of rows) {
    if (!row || !hasPrices(row) || typeof row.date !== "string" || typeof row.start !== "string") return;
    const bars = days.get(row.date) ?? [];
    const hour = bitcoin ? bars.length * 4 : 9 + bars.length;
    if (row.start !== String(hour).padStart(2, "0") + (bitcoin ? ":00" : ":30")) return;
    bars.push(row);
    days.set(row.date, bars);
  }
  if (!bitcoin && session?.candle) {
    const hours = sessionHours(session);
    if (hours) days.set(session.day, hours);
  }
  // A partial response must never silently shorten the selected range.
  const sessions: MonthBar[][] = [];
  const now = new Date();
  const today = isoDay(now.getTime());
  for (const [i, point] of daily.entries()) {
    const bars = days.get(point.date);
    if (!bars || !Number.isFinite(point.value) || point.value <= 0) return;
    if (bitcoin) {
      // Fall back to daily slots when the feed omits a whole UTC day.
      if (i && Date.parse(point.date) - Date.parse(daily[i - 1].date) !== 86_400_000) return;
      const count = point.date === today ? Math.floor(now.getUTCHours() / 4) + 1 : 6;
      if (bars.length !== count) return;
    } else if (point.date !== session?.day || !session.candle) {
      if (bars.length !== 7 && bars.length !== 4) return;
    }
    sessions.push(bars);
  }
  // Narrow plots combine adjacent hours within a session, never across a close.
  const size = (bitcoin ? [1, 2, 3] : [1, 2, 4]).find(n =>
    sessions.reduce((count, bars) => count + Math.ceil(bars.length / n), 0) <= limit);
  if (!size) return;
  const candles: Candle[] = [];
  sessions.forEach((bars, index) => {
    const {date, value: close} = daily[index];
    for (let i = 0; i < bars.length; i += size) {
      const group = bars.slice(i, i + size);
      // Settle each session against the same close or live quote as Market indicators.
      const value = i + size >= bars.length ? close : group[group.length - 1].value;
      candles.push({date, startDate: date, startTime: group[0].start, slot: candles.length,
        open: group[0].open, high: Math.max(value, ...group.map(p => p.high)),
        low: Math.min(value, ...group.map(p => p.low)), value});
    }
  });
  return {bars: candles, slotDates: candles.map(bar => bar.date), interval: (bitcoin ? 4 * size : size) + "h"};
}
