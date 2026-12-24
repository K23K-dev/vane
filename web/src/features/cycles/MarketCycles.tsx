import { useMemo } from "react";
import { LoadingChart } from "../../components/Loading";
import { useHistory } from "../../lib/useHistory";
import MarketPage, { type MarketPageProps } from "../market/MarketPage";
import { hasSessionGap } from "../../charts/equitySessions";
import { formatDate, validDate } from "../../lib/format";
import { fractalStart, fractalYears } from "./fractals";
import FractalStudy from "./FractalStudy";

export default function MarketCycles({data, revision, ...status}: MarketPageProps) {
  const partial = data?.partial_history?.includes("spx");
  const preview = data?.indicators.find(s => s.id === "spx");
  const {entry, failed} = useHistory(partial ? "spx" : undefined, data?.as_of, revision, preview, fractalYears);
  const series = partial ? entry?.snapshot === data?.as_of ? entry?.series : undefined : preview;
  const history = useMemo(() => {
    if (!series?.history.length) return;
    const last = series.history.at(-1)!;
    if (series.as_of !== last.date || series.value !== last.value || !validDate(last.date)) return;
    // Other tabs may already have cached a full century of prices.
    const first = fractalStart(series.history);
    const prices = first ? series.history.slice(first) : series.history;
    const valid = prices.length > 1 && prices.every(({date, value}, i, rows) =>
      validDate(date) && Number.isFinite(value) && value > 0 &&
      (!i || (date > rows[i - 1].date && !hasSessionGap(Date.parse(rows[i - 1].date), Date.parse(date)))));
    return valid ? prices : undefined;
  }, [series]);
  const waiting = !data ? !status.error : partial && !series && !failed;
  const error = status.error || (!waiting && !history ? "SPX history is unavailable." : "");
  return <MarketPage title="Market cycles" {...status} retryOnly error={error}>
    {history && series?.as_of && data?.expected_session && series.as_of < data.expected_session &&
      <p className="chart-notice" role="status">SPX through {formatDate(series.as_of)}. Waiting for the latest close.</p>}
    {history && <FractalStudy history={history}/>}
    {waiting && <div className="market-panel"><LoadingChart label="Loading market cycles…"/></div>}
  </MarketPage>;
}
