import { useEffect, useState } from "react";
import { fetchJson } from "../../lib/api";
import { timeEastern, validDate } from "../../lib/format";
import type { Indicator, Observation } from "../../lib/market";
import { pollVisible } from "../../lib/refresh";
import { hasPrices } from "../../charts/candles";

type Feed = {
  configured: boolean;
  session: string | null;
  bars: {spy: Observation[]; qqq: Observation[]};
  sectors: Record<string, number>;
  sector_as_of: string | null;
  warning: string | null;
};

export type Intraday = {
  day: string;
  bars: Observation[];
  previous?: number;
};

export function intradaySeries(feed?: Feed, daily?: Indicator): Intraday | undefined {
  if (!feed?.session || !daily || (daily.id !== "spy" && daily.id !== "qqq") ||
      (daily.as_of && daily.as_of > feed.session)) return;
  const bars = feed.bars[daily.id];
  if (!bars.length) return;
  const day = feed.session;
  const previous = daily.history.slice(-2).reverse().find(p => p.date < day && p.value > 0);
  return {day, bars, previous: previous && Date.parse(day) - Date.parse(previous.date) <= 7 * 86400000
    ? previous.value : undefined};
}

export function intradayQuote(daily: Indicator, session: Intraday): Indicator {
  const {day, bars, previous} = session;
  const last = bars[bars.length - 1];
  return {...daily, history: bars, value: last.value, as_of: day,
    change: previous ? last.value - previous : null,
    change_pct: previous ? (last.value / previous - 1) * 100 : null};
}

export const barTime = (stamp: string) => timeEastern(new Date(stamp)) + " ET";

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
        if (!signal.aborted) setSession(feed.configured && validFeed(feed) ? {feed, warning: feed.warning} : {});
      } catch {
        if (!signal.aborted) setSession({warning: "Tiingo unavailable. Showing daily closes."});
      }
    });
  }, [enabled, revision]);
  return enabled ? session : {};
}
