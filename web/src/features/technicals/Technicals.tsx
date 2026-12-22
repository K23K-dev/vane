import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { hasSessionGap } from "../../charts/equitySessions";
import { revealChart } from "../../charts/interaction";
import Dropdown from "../../components/Dropdown";
import { LoadingChart } from "../../components/Loading";
import { TickerSearch } from "../../components/TickerInput";
import { analysis } from "../../lib/analysis";
import { fetchJson } from "../../lib/api";
import { formatDate, validDate } from "../../lib/format";
import { pollVisible } from "../../lib/refresh";
import { yearsBefore } from "../../lib/returns";
import { useTabCache } from "../../lib/tabCache";
import { displayTicker } from "../../lib/ticker";
import { dailyRanges, scanTimeframes } from "./intervals";
import { developing, flagPole, outcome } from "./patterns";
import TechnicalChart from "./TechnicalChart";
import type { Bar, DailyChart, Interval, Pattern, ScannedChart } from "./types";
import "./Technicals.css";

const scan = analysis("scanTimeframes", scanTimeframes);
const recentLimit = 5;

function chartRanges(prices: Bar[]) {
  const from = yearsBefore(prices.at(-1)!.date, 3);
  const threeYears = prices.length - prices.findIndex(bar => bar.date >= from);
  return { ...dailyRanges, "3Y": threeYears, "5Y": prices.length };
}

const shapes: Record<Pattern["kind"], string> = {
  "Cup and handle": "M2 6 Q3 24 15 8 Q17 16 22 7",
  "Bull flag": "M2 18 L9 4 22 7 M9 10 L22 13",
  "Bear flag": "M2 2 L9 16 22 13 M9 10 L22 7",
  "Double top": "M2 17 L7 4 12 13 17 4 22 17",
  "Double bottom": "M2 3 L7 16 12 7 17 16 22 3",
  "Head and shoulders": "M1 17 L5 8 8 14 12 2 16 14 19 8 23 17",
  "Inverse head and shoulders": "M1 3 L5 12 8 6 12 18 16 6 19 12 23 3",
  "Rising wedge": "M2 10 L22 3 M2 18 L22 6",
  "Falling wedge": "M2 2 L22 14 M2 10 L22 17",
  "Ascending triangle": "M2 4 H22 L2 17",
  "Descending triangle": "M2 16 H22 L2 3",
  "Symmetrical triangle": "M2 3 L22 10 2 17",
};
type Filter = "All patterns" | Pattern["kind"];
const kinds: Filter[] = ["All patterns", ...Object.keys(shapes) as Pattern["kind"][]];

async function loadChart(ticker: string, signal: AbortSignal) {
  const data = await fetchJson<DailyChart>("/api/chart/" + encodeURIComponent(ticker) + "?range=5y", signal);
  if (data?.ticker !== ticker || !Array.isArray(data.prices) || !validDate(data.completed_session)
    || !Number.isFinite(Date.parse(data.refresh_at))) throw new Error("Unexpected price history.");
  // A partial daily candle cannot confirm a breakout. The server knows early closes and holidays.
  const complete = data.prices.filter(bar => bar.date <= data.completed_session);
  if (complete.length < 2) throw new Error("Not enough daily prices for " + displayTicker(ticker) + ".");
  // Adjusted prices can round a wick just inside its body. Restore that
  // boundary before grouping so an otherwise valid period cannot disappear.
  const tolerance = 1e-10;
  const prices = complete.map((bar, i) => {
    const {date, open, high, low, close} = bar;
    const bottom = Math.min(open, close), top = Math.max(open, close);
    const valid = validDate(date) && [open, high, low, close].every(n => Number.isFinite(n) && n > 0)
      && low <= bottom * (1 + tolerance) && high >= top * (1 - tolerance)
      && (!i || (date > complete[i - 1].date && !hasSessionGap(Date.parse(complete[i - 1].date), Date.parse(date))));
    if (!valid) throw new Error("The daily candles for " + displayTicker(ticker) + " have gaps or invalid prices.");
    return {...bar, low: Math.min(low, bottom), high: Math.max(high, top)};
  });
  const scans = await scan.run([prices, data.previous_session, data.next_session], signal);
  return {...data, prices, scans};
}

function patternGroups(patterns: Pattern[], filter: Filter, first: number) {
  const counts = new Map<Pattern["kind"], number>();
  const forming: Pattern[] = [], past: Pattern[] = [];
  for (const pattern of patterns) {
    if (pattern.start < first) continue;
    const {kind} = pattern;
    counts.set(kind, (counts.get(kind) ?? 0) + 1);
    if (filter !== "All patterns" && kind !== filter) continue;
    if (developing(pattern)) forming.push(pattern);
    else if (past.length < recentLimit) past.push(pattern);
  }
  const options = kinds.map(value => ({
    value, label: value, detail: value === "All patterns" ? undefined : String(counts.get(value) ?? 0),
  }));
  return {options, forming, past, first};
}

function PatternList({bars, interval, groups, selected, onSelect, filter, onFilter}: {
  interval: Interval;
  bars: Bar[]; groups: ReturnType<typeof patternGroups>; selected?: Pattern; onSelect: (pattern?: Pattern) => void;
  filter: Filter; onFilter: (kind: Filter) => void;
}) {
  const {options, forming, past} = groups;
  const move = !forming.length && flagPole(bars, bars.length - 1, groups.first);
  const showMove = move && (filter === "All patterns" || filter === (move.direction > 0 ? "Bull flag" : "Bear flag"));
  function row(p: Pattern) {
    const start = bars[p.start].startDate ?? bars[p.start].date, end = bars[p.end].date;
    const grade = p.quality?.fit === "Ambiguous" ? "Tentative" : p.status === "Breakout" ? p.quality?.grade : undefined;
    return <button type="button" key={p.kind + start + end} aria-pressed={p === selected}
      onClick={() => onSelect(p === selected ? undefined : p)}>
      <svg width="21" height="18" viewBox="0 0 24 20" fill="none" stroke="currentColor" strokeWidth="1.8"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={shapes[p.kind]}/></svg>
      <strong>{p.kind}</strong>
      <span data-status={p.status}>{outcome(p)}</span>
      <time dateTime={end}>{formatDate(start, end)} – {formatDate(end)}</time>
      {grade && p.status !== "Failed" && <span data-grade={grade}>{grade}</span>}
    </button>;
  }
  return <aside className="ta-list" aria-label="Chart patterns">
    <header>
      <h2>Patterns</h2>
      <Dropdown label="Filter patterns" hideLabel value={filter} options={options} onChange={onFilter}/>
    </header>
    <h3>Developing setups <span>{interval}</span></h3>
    {forming.length ? <div className="ta-forming">{forming.map(row)}</div> : showMove
      ? <p>{move.direction > 0 ? "Up " : "Down "}{(100 * move.pole / move.base).toFixed(1)}% in {bars.length - 1 - move.start} bars. No consolidation yet.</p>
      : <p>No matching setup at the last {interval.toLowerCase()} close.</p>}
    <h3>Recent setups</h3>
    <div className="ta-past" key={filter}>
      {past.length ? past.map(row) : <p>No matching setups in this history.</p>}
    </div>
  </aside>;
}

function Study({chart}: {chart: ScannedChart}) {
  const {prices, ticker, company_name, scans} = chart;
  const periods = useMemo(() => chartRanges(prices), [prices]);
  const [period, setPeriod] = useState<keyof typeof periods>("6M");
  const [filter, setFilter] = useState<Filter>("All patterns");
  const interval = period === "3Y" || period === "5Y" ? "Weekly" : "Daily";
  const bars = interval === "Daily" ? prices : scans.Weekly.bars;
  const {patterns} = scans[interval];
  // Use earlier bars for baselines and confirmed turns. Every listed shape
  // must fit entirely inside the selected range, even after filtering.
  const from = prices[Math.max(0, prices.length - periods[period])].date;
  const first = bars.findIndex(bar => (bar.startDate ?? bar.date) >= from);
  const groups = useMemo(() => patternGroups(patterns, filter, first < 0 ? bars.length : first),
    [patterns, filter, first, bars.length]);
  const latest = groups.forming.find(p => p.status === "Forming") ?? groups.forming[0];
  const [focus, setFocus] = useState<Pattern | "trendlines">();
  const selected = focus === "trendlines" ? undefined : focus ?? latest;
  const panel = useRef<HTMLElement>(null);
  function select(pattern?: Pattern) {
    setFocus(pattern ?? (selected && developing(selected) ? "trendlines" : undefined));
    revealChart(panel.current);
  }
  return <div className="panel ta-study">
    <section className="ta-chart" aria-label="Price analysis" ref={panel}>
      <header>
        <h2>{displayTicker(ticker)} <span>{company_name}</span></h2>
        {selected && <button className="ta-return" onClick={() => select()}><ArrowLeft size={15}/>
          {developing(selected) ? "Trendlines" : "Latest chart"}</button>}
        <div className="market-segment" role="group" aria-label="Chart range">
          {(Object.keys(periods) as (keyof typeof periods)[]).map(p =>
            <button key={p} aria-pressed={period === p}
              onClick={() => { setPeriod(p); setFocus("trendlines"); }}>{p}</button>)}
        </div>
      </header>
      {prices.at(-1)!.date < chart.completed_session && <p role="status" className="chart-notice">
        Latest available close {formatDate(prices.at(-1)!.date)}. Missing data through {formatDate(chart.completed_session)}.
      </p>}
      <TechnicalChart bars={prices} scanBars={bars} ticker={ticker} pattern={selected}
        interval={interval} visibleBars={periods[period]}
        key={selected ? period + selected.kind + selected.start + "-" + selected.end : period}/>
    </section>
    <PatternList bars={bars} interval={interval} selected={selected} groups={groups} onSelect={select}
      filter={filter} onFilter={kind => { setFilter(kind); setFocus(undefined); }}/>
  </div>;
}

function Analysis({ticker}: {ticker: string}) {
  const cache = useTabCache();
  const [chart, setChart] = useState(() => cache.technicals?.ticker === ticker ? cache.technicals : undefined);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let retryAt = 0;
    let failures = 0;
    return pollVisible(async signal => {
      const saved = cache.technicals?.ticker === ticker ? cache.technicals : undefined;
      if (Date.now() < retryAt || (saved && Date.now() < Date.parse(saved.refresh_at))) return;
      try {
        const chart = await loadChart(ticker, signal);
        if (signal.aborted) return;
        cache.technicals = chart;
        setChart(chart);
        setError("");
        failures = 0;
      } catch (err) {
        if (signal.aborted) return;
        // Unknown symbols and empty histories require a manual retry. For a
        // failed refresh keep the existing chart and back off to hourly checks.
        retryAt = saved ? Date.now() + Math.min(60, 5 * 2 ** failures++) * 60_000 : Infinity;
        setError(err instanceof Error ? err.message : "Could not load daily prices.");
      }
    });
  }, [ticker, cache, attempt]);

  return <>
    {error && <div className="panel view-failure" role="alert"><p>{error}</p>
      <button onClick={() => { setError(""); setAttempt(n => n + 1); }}>Try again</button>
    </div>}
    {chart ? <Study chart={chart} key={chart.prices.at(-1)!.date}/>
      : !error && <div className="panel ta-loading"><LoadingChart label={"Scanning " + displayTicker(ticker) + "…"}/></div>}
  </>;
}

export default function Technicals({symbol, onSymbolChange}: {
  symbol?: string; onSymbolChange: (symbol: string) => void;
}) {
  const cache = useTabCache();
  const ticker = symbol ?? cache.technicals?.ticker ?? "QQQ";
  return <main className="ta-page">
    <header>
      <h1>Technicals</h1>
      <TickerSearch key={ticker} ticker={ticker} onSelect={onSymbolChange} label="Find a stock or ETF" action="Scan ticker"/>
    </header>
    <Analysis key={ticker} ticker={ticker}/>
  </main>;
}
