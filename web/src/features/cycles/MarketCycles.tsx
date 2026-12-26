import { useMemo } from "react";
import { LoadingChart } from "../../components/Loading";
import { useHistory } from "../../lib/useHistory";
import type { Indicator } from "../../lib/market";
import MarketPage, { type MarketPageProps } from "../market/MarketPage";
import { hasSessionGap } from "../../charts/equitySessions";
import { formatDate, monthIndex, validDate } from "../../lib/format";
import { fractalStart, fractalYears } from "./fractals";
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

function validRates({history}: Indicator) {
  return history.every(({date}, i) => validDate(date) && date.endsWith("-01") && (!i || date > history[i - 1].date));
}

export default function MarketCycles({data, revision, ...status}: MarketPageProps) {
  const partial = data?.partial_history?.includes("spx");
  const preview = data?.indicators.find(s => s.id === "spx");
  const {entry, failed} = useHistory(partial ? "spx" : undefined, data?.as_of, revision, preview, fractalYears, validWindow);
  const {entry: rates} = useHistory("fedfunds", data?.as_of, revision, undefined, undefined, validRates);
  const fedFunds = useMemo(() => {
    if (!rates || rates.snapshot !== data?.as_of) return;
    return new Map(rates.series.history.map(({date, value}) => [monthIndex(date), value]));
  }, [rates, data?.as_of]);
  const series = partial ? entry?.snapshot === data?.as_of ? entry?.series : undefined : preview;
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
    {history && <FractalStudy history={history} fedFunds={fedFunds}/>}
    {waiting && <div className="market-panel"><LoadingChart label="Loading market cycles…"/></div>}
  </MarketPage>;
}
