import { useEffect, useState } from "react";
import { fetchJson } from "../../lib/api";
import { pollVisible, recentlyLoaded } from "../../lib/refresh";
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

// Keep each feed on its own refresh cycle so a slow earnings update doesn't delay releases.
function useReleases(revision: number) {
  const cache = useTabCache();
  const [data, setData] = useState(() => cache.calendar?.day === todayEastern() ? cache.calendar.data : null);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(false);
  useEffect(() => pollVisible(async signal => {
    const saved = cache.calendar;
    if (!revision && saved?.day === todayEastern() && recentlyLoaded(saved.received)) return;
    setLoading(true);
    try {
      const schedule = await fetchJson<Schedule>("/api/calendar", signal);
      if (signal.aborted) return;
      if (!Array.isArray(schedule?.events) || (schedule.unavailable_sources?.length && !schedule.events.length
          && saved?.day === todayEastern() && saved.data.events.length)) throw new Error("Calendar unavailable");
      cache.calendar = { data: schedule, received: Date.now(), day: todayEastern() };
      setData(schedule);
      setFailed(false);
    } catch {
      if (!signal.aborted) setFailed(true);
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }), [cache, revision]);
  return { data, failed, loading };
}

function useEarnings(revision: number) {
  const cache = useTabCache();
  const [saved, setSaved] = useState(cache.earnings);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(false);
  useEffect(() => pollVisible(async signal => {
    async function load(path: string) {
      const data = await fetchJson<Earnings>(path, signal);
      if (!signal.aborted) {
        if (!Array.isArray(data?.events) || !Array.isArray(data.warnings)) throw new Error("Invalid earnings feed");
        if (!data.events.length && cache.earnings?.day === todayEastern() && cache.earnings.data.events.length) {
          if (data.refreshing) return data;
          if (data.warnings.length) throw new Error("Earnings unavailable");
        }
        cache.earnings = { day: todayEastern(), data };
        setSaved(cache.earnings);
        setFailed(false);
      }
      return data;
    }
    setLoading(true);
    try {
      const initial = await load("/api/earnings");
      if (!signal.aborted && initial.refreshing) await load("/api/earnings?wait=true");
    } catch {
      if (!signal.aborted) setFailed(true);
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }), [cache, revision]);
  return { data: saved?.day === todayEastern() ? saved.data : null, failed, loading };
}

export function useCalendar() {
  const [revision, setRevision] = useState(0);
  const releases = useReleases(revision);
  const earnings = useEarnings(revision);
  return { releases, earnings, refresh: () => setRevision(value => value + 1) };
}
