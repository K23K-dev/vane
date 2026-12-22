import { calendarPeriod, groupCandles } from "../../charts/candles";
import { scanPatterns } from "./patterns";
import type { Bar, ScannedChart } from "./types";

export const dailyRanges = {"3M": 63, "6M": 126, "1Y": 252};

// Chart edges can be partial. Only the scanner needs to discard them.
// Without exchange dates (older servers), wait for the next period to start.
export function periodBars(prices: Bar[], interval: keyof typeof calendarPeriod, previous?: string, next?: string) {
  const period = calendarPeriod[interval];
  const grouped = groupCandles(prices.map(b => ({...b, value: b.close})), interval);
  const result: Bar[] = [];
  let index = 0;
  for (const bar of grouped.bars) {
    const first = index;
    let total = 0, count = 0;
    // Compare average daily activity so a holiday week does not look quiet
    // just because there was one fewer day of trading.
    while (index < prices.length && prices[index].date <= bar.date) {
      const day = prices[index++];
      if (day.short_session) continue;
      const v = day.volume;
      total += v != null && v > 0 ? v : NaN;
      count++;
    }
    if (!first && (!previous || period(new Date(previous)) === period(new Date(bar.date)))) continue;
    if (index === prices.length && (!next || period(new Date(next)) === period(new Date(bar.date)))) continue;
    const {startDate, date, open, high, low, value: close} = bar;
    const volume = count && Number.isFinite(total) ? total / count : undefined;
    result.push({startDate, date, open, high, low, close, volume});
  }
  return result;
}

export function scanTimeframes(prices: Bar[], previous?: string, next?: string): ScannedChart["scans"] {
  const bars = periodBars(prices, "Weekly", previous, next);
  // Keep the full history for pivots and baselines. Only send results visible
  // in a daily view, and don't copy the original prices back to the caller.
  return {
    Daily: {patterns: scanPatterns(prices, dailyRanges["1Y"])},
    Weekly: {bars, patterns: scanPatterns(bars)},
  };
}
