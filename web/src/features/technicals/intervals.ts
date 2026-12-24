import { groupCandles, week } from "../../charts/candles";
import { scanPatterns } from "./patterns";
import type { Bar, ScannedChart } from "./types";

export const dailyRanges = {"3M": 63, "6M": 126, "1Y": 252};

// Chart edges can be partial. Only the scanner needs to discard them.
// Without exchange dates (older servers), wait for the next week to start.
function weeklyBars(prices: Bar[], previous?: string, next?: string) {
  const grouped = groupCandles(prices.map(b => ({...b, value: b.close})), "Weekly");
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
    if (!first && (!previous || week(new Date(previous)) === week(new Date(bar.date)))) continue;
    if (index === prices.length && (!next || week(new Date(next)) === week(new Date(bar.date)))) continue;
    const {startDate, date, open, high, low, value: close} = bar;
    const volume = count && Number.isFinite(total) ? total / count : undefined;
    result.push({startDate, date, open, high, low, close, volume});
  }
  return result;
}

export function scanTimeframes(prices: Bar[], previous?: string, next?: string): ScannedChart["scans"] {
  const bars = weeklyBars(prices, previous, next);
  // Keep the full history for pivots and baselines. Only send results visible
  // in a daily view, and don't copy the original prices back to the caller.
  return {
    Daily: {patterns: scanPatterns(prices, dailyRanges["1Y"])},
    Weekly: {bars, patterns: scanPatterns(bars)},
  };
}
