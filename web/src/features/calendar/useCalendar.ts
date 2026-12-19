import { useEffect, useState } from "react";
import { fetchJson } from "../../lib/api";
import { pollVisible, recentlyLoaded, useFeed } from "../../lib/refresh";
import { todayEastern } from "../../lib/format";
import { useTabCache } from "../../lib/tabCache";

export type Release = { date: string; time_et: string | null; title: string; source_url: string };
export type Schedule = { events: Release[]; unavailable_sources?: string[] };
export type EarningsEvent = {
  date: string;
  symbol: string;
  company: string;
  session: string | null;
  status: string | null;
  exchange?: string | null;
  market_cap?: number | null;
  is_sp500?: boolean | null;
  is_nasdaq100?: boolean | null;
  expected_eps?: number | null;
  implied_move_pct?: number | null;
};
export type Earnings = { events: EarningsEvent[]; end_date: string; warnings: string[]; refreshing?: boolean };

export function useCalendar() {
  const cache = useTabCache();
  const [revision, setRevision] = useState(0);
  const today = todayEastern();
  const {update: updateReleases, ...releases} = useFeed(cache.calendar?.day === today ? cache.calendar.data : null);
  const {update: updateEarnings, data: saved, ...status} = useFeed(cache.earnings);

  // Slow earnings updates must not delay economic releases.
  useEffect(() => pollVisible(async signal => {
    const prior = cache.calendar;
    if (!revision && prior?.day === todayEastern() && recentlyLoaded(prior.received)) return;
    return updateReleases(signal, async publish => {
      const data = await fetchJson<Schedule>("/api/calendar", signal);
      const day = todayEastern();
      if (!Array.isArray(data?.events) || (data.unavailable_sources?.length && !data.events.length
          && prior?.day === day && prior.data.events.length)) throw new Error("Calendar unavailable");
      publish(data);
      cache.calendar = { data, received: Date.now(), day };
    });
  }), [cache, revision, updateReleases]);

  useEffect(() => pollVisible(signal => updateEarnings(signal, async publish => {
    async function load(path: string) {
      const data = await fetchJson<Earnings>(path, signal);
      const day = todayEastern();
      if (!Array.isArray(data?.events) || !Array.isArray(data.warnings)) throw new Error("Invalid earnings feed");
      if (!data.events.length && cache.earnings?.day === day && cache.earnings.data.events.length) {
        if (data.refreshing) return data;
        if (data.warnings.length) throw new Error("Earnings unavailable");
      }
      const entry = { day, data };
      publish(entry);
      cache.earnings = entry;
      return data;
    }
    const initial = await load("/api/earnings");
    if (initial.refreshing) await load("/api/earnings?wait=true");
  })), [cache, revision, updateEarnings]);

  const earnings = { ...status, data: saved?.day === today ? saved.data : null };
  return { releases, earnings, refresh: () => setRevision(value => value + 1) };
}
