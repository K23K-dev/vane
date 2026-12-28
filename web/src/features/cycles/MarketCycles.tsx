import { useEffect, useMemo } from "react";
import { LoadingChart } from "../../components/Loading";
import { fetchJson } from "../../lib/api";
import { validSeries } from "../../lib/historyStore";
import { pollVisible, recentlyLoaded, useFeed } from "../../lib/refresh";
import { useTabCache } from "../../lib/tabCache";
import { useHistory } from "../../lib/useHistory";
import type { Indicator } from "../../lib/market";
import MarketPage, { type MarketPageProps } from "../market/MarketPage";
import { hasSessionGap } from "../../charts/equitySessions";
import { formatDate, monthIndex, validDate } from "../../lib/format";
import { fractalStart, fractalYears, rateDirection } from "./fractals";
import FractalStudy from "./FractalStudy";

// Validate only the study window, before saving a response or using a cached archive.
function validWindow(series: Indicator) {
  const last = series.history.at(-1);
  if (!last || series.as_of !== last.date || series.value !== last.value || !validDate(last.date)) return false;
  const first = fractalStart(series.history);
  if (series.history.length - first < 2) return false;
  let previous = 0;
  for (let i = first; i < series.history.length; i++) {
    const {date, value} = series.history[i];
    if (!validDate(date) || !Number.isFinite(value) || value <= 0) return false;
    const time = Date.parse(date);
    if (i > first && (time <= previous || hasSessionGap(previous, time))) return false;
    previous = time;
  }
  return true;
}

// A new monthly rate can arrive between equity snapshots. Retry a late release
// on the next visit or after five minutes while Cycles stays visible.
function useFedFunds(day?: string | null, revision = 0) {
  const cache = useTabCache();
  const {data, loading, update} = useFeed(cache.fedFunds?.rates);
  useEffect(() => {
    if (!day) return;
    return pollVisible(async (signal, background) => {
      const saved = cache.fedFunds;
      if (saved && saved.revision === revision) {
        if (rateDirection(day, saved.rates) && recentlyLoaded(saved.received, 900_000)) return;
        if (background && recentlyLoaded(saved.received, 300_000)) return;
      }
      return update(signal, async publish => {
        const series = await fetchJson<Indicator>("/api/market/history/fedfunds", signal);
        if (!validSeries(series, "fedfunds") || !series.history.every(({date}, i) =>
          validDate(date) && date.endsWith("-01") && (!i || date > series.history[i - 1].date)
        )) throw new Error("Invalid Fed funds history");
        const rates = new Map(series.history.map(({date, value}) => [monthIndex(date), value]));
        publish(rates);
        cache.fedFunds = {rates, received: Date.now(), revision};
      });
    });
  }, [cache, day, revision, update]);
  return {fedFunds: data, ratesPending: loading && !!day && !rateDirection(day, data)};
}

export default function MarketCycles({data, revision, ...status}: MarketPageProps) {
  const partial = data?.partial_history?.includes("spx");
  const preview = data?.indicators.find(s => s.id === "spx");
  const {entry, failed} = useHistory(partial ? "spx" : undefined, data?.as_of, revision, preview, fractalYears, validWindow);
  const series = partial ? entry?.snapshot === data?.as_of ? entry?.series : undefined : preview;
  const rates = useFedFunds(series?.as_of ?? preview?.as_of, revision);
  const history = useMemo(() => {
    if (!series || (!partial && !validWindow(series))) return;
    const first = fractalStart(series.history);
    return first ? series.history.slice(first) : series.history;
  }, [series, partial]);
  const waiting = !data ? !status.error : partial && !series && !failed;
  const error = status.error || (!waiting && !history ? "SPX history is unavailable." : "");
  return <MarketPage title="Market cycles" {...status} retryOnly error={error}>
    {history && series?.as_of && data?.expected_session && series.as_of < data.expected_session &&
      <p className="chart-notice" role="status">SPX through {formatDate(series.as_of)}. Waiting for the latest close.</p>}
    {history && <FractalStudy history={history} {...rates}/>}
    {waiting && <div className="market-panel"><LoadingChart label="Loading market cycles…"/></div>}
  </MarketPage>;
}
