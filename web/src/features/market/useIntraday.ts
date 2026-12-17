import { useEffect, useState } from "react";
import { fetchJson } from "../../lib/api";
import { formatDate, timeEastern, todayEastern, validDate } from "../../lib/format";
import type { Indicator, Observation } from "../../lib/market";
import { pollVisible } from "../../lib/refresh";
import { hasPrices } from "../../charts/candles";

type Bar = Observation & {open: number; high: number; low: number};

type Feed = {
  configured: boolean;
  source?: "Yahoo Finance" | "Tiingo";
  session: string | null;
  previous_session?: string | null;
  bars: {spy: Bar[]; qqq: Bar[]};
  sectors: Record<string, number>;
  sector_as_of: string | null;
  warning: string | null;
};

export type Intraday = {
  day: string;
  source: NonNullable<Feed["source"]>;
  bars: Bar[];
  previous?: number;
  candle?: Bar;
};

export function intradaySeries(feed?: Feed, daily?: Indicator): Intraday | undefined {
  if (!feed?.session || !daily || (daily.id !== "spy" && daily.id !== "qqq") ||
      (daily.as_of && daily.as_of > feed.session)) return;
  // Both feeds timestamp the start of each completed interval. Display the close.
  const bars = feed.bars[daily.id].map(bar => ({
    ...bar, date: new Date(Date.parse(bar.date) + 300_000).toISOString(),
  }));
  if (!bars.length) return;
  const day = feed.session;
  // An old daily snapshot must not turn a multi-session gain into a 1D move.
  const previous = daily.history.slice(-2).reverse().find(p => p.value > 0 && p.date < day &&
    (!feed.previous_session || p.date === feed.previous_session));
  const candle = daily.as_of === day ? undefined : {
    date: day, open: bars[0].open, high: Math.max(...bars.map(b => b.high)),
    low: Math.min(...bars.map(b => b.low)), value: bars.at(-1)!.value,
  };
  return {
    day, bars, candle, source: feed.source ?? "Tiingo",
    previous: previous && Date.parse(day) - Date.parse(previous.date) <= 7 * 86400000 ? previous.value : undefined,
  };
}

// Overlay a single provisional session after loading the daily history. An
// official close always wins, and no cached indicator or price is mutated.
export function withSession(daily: Indicator, session: Intraday): Indicator {
  const {day, candle, previous} = session;
  if (!candle || (daily.as_of && daily.as_of >= day)) return daily;
  return {...daily, history: [...daily.history, candle], value: candle.value, as_of: day,
    change: previous ? candle.value - previous : null,
    change_pct: previous ? (candle.value / previous - 1) * 100 : null};
}

export const barTime = (stamp: string) => timeEastern(new Date(stamp)) + " ET";

export function quoteTime(stamp: string) {
  const today = todayEastern();
  return stamp.startsWith(today) ? barTime(stamp) : formatDate(stamp, today) + " · " + barTime(stamp);
}

function validFeed(feed: Feed) {
  const day = feed.session;
  if (!day || !validDate(day)) return false;
  return [feed.bars.spy, feed.bars.qqq].every(bars => Array.isArray(bars) && bars.every((bar, i) =>
    hasPrices(bar) && bar.date.startsWith(day) && Number.isFinite(Date.parse(bar.date)) &&
    (!i || Date.parse(bar.date) > Date.parse(bars[i - 1].date))));
}

// The intraday feed stays in the visible dashboard and never enters the daily cache.
export function useIntraday(enabled: boolean, revision?: number) {
  const [session, setSession] = useState<{feed?: Feed; warning?: string | null}>({});
  useEffect(() => {
    if (!enabled) {
      setSession({});
      return;
    }
    return pollVisible(async signal => {
      try {
        const feed = await fetchJson<Feed>("/api/market/intraday", signal);
        if (!signal.aborted) {
          if (feed.configured && !validFeed(feed)) throw new Error("Invalid intraday prices.");
          setSession(feed.configured ? {feed, warning: feed.warning} : {});
        }
      } catch {
        if (!signal.aborted) setSession({warning: "Intraday prices unavailable. Showing daily closes."});
      }
    });
  }, [enabled, revision]);
  return enabled ? session : {};
}
