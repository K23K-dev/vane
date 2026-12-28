import { memo, useEffect, useMemo, useState, type KeyboardEvent, type PointerEvent } from "react";
import { ChartCandlestick, ChartNoAxesCombined } from "lucide-react";
import { priceTicks } from "../../charts/axes";
import { moveCursor, pointerFraction } from "../../charts/interaction";
import { groupCandles } from "../../charts/candles";
import { CandleMarks } from "../../charts/MarketCandles";
import { LoadingChart } from "../../components/Loading";
import { analysis } from "../../lib/analysis";
import { formatDate, signedPct } from "../../lib/format";
import type { Observation } from "../../lib/market";
import { findFractals, laterReturn, lookahead, move, rateDirection } from "./fractals";
import "./Fractals.css";

const periods = [[63, "3M"], [126, "6M"], [252, "1Y"]] as const;
const search = analysis("findFractals", findFractals);
const current = "var(--accent)", past = "var(--comparison)";

function path(series: Observation[], x: (i: number) => number, y: (v: number) => number,
  start = 0, end = series.length - 1) {
  let line = "";
  for (let i = start; i <= end; i++) {
    line += (i === start ? "M" : "L") + x(i).toFixed(2) + "," + y(series[i].value).toFixed(2);
  }
  return line;
}

function Spark({series}: {series: Observation[]}) {
  const prices = series.map(p => p.value);
  const min = Math.min(...prices), max = Math.max(...prices);
  return <svg viewBox="0 0 92 30" preserveAspectRatio="none" aria-hidden="true">
    <path className="market-chart-line" d={path(series, i => 92 * i / (series.length - 1),
      v => 27 - 24 * (v - min) / (max - min || 1))}/>
  </svg>;
}

function makePlot(history: Observation[], end: number, sessions: number, candles: boolean) {
  const start = history.length - 1 - sessions;
  const now = history.slice(start);
  const then = history.slice(end - sessions, Math.min(start, end + lookahead(sessions) + 1));
  const slots = then.length - 1;
  const x = (i: number) => 1000 * (candles && i ? i - .5 : i) / slots;
  const levels = [now, then].flatMap(series => series.flatMap(p =>
    (candles ? [p.low ?? p.value, p.high ?? p.value] : [p.value]).map(v => move(v, series[0].value))));
  const min = Math.min(...levels), max = Math.max(...levels);
  const pad = Math.max(.25, (max - min) * .08);
  const y = (v: number) => 240 * (max + pad - v) / (max - min + 2 * pad);
  const ticks = priceTicks(min - pad, max + pad).map(t => ({top: y(t), label: Number(t.toFixed(2)) + "%"}));
  const tracks = [now, then].map((series, i) => ({
    series, color: i ? past : current, year: series[sessions].date.slice(0, 4),
    bars: candles ? {...groupCandles(series.slice(1), slots), slots} : null,
    y: (v: number) => y(move(v, series[0].value)),
  }));
  return {tracks, ticks, sessions, x, slots, boundary: 100 * sessions / slots};
}

type Chart = ReturnType<typeof makePlot>;

const Traces = memo(function Traces({chart}: {chart: Chart}) {
  const {tracks, ticks, sessions, x, boundary} = chart;
  const rows = tracks[0].bars ? [[tracks[0]], [tracks[1]]] : [tracks];
  return <>{rows.map((row, i) => <div className="fractal-row" key={i}>
    <svg viewBox="0 0 1000 240" preserveAspectRatio="none" aria-hidden="true" className="chart-series">
      {ticks.map(tick => <line key={tick.label} className="market-chart-grid" x2="1000"
        y1={tick.top} y2={tick.top}/>)}
      {row.map(track => track.bars
        ? <CandleMarks key={track.color} chart={track.bars} y={track.y}/>
        : <path key={track.color} className="market-chart-line" style={{stroke: track.color}}
            d={path(track.series, x, track.y, 0, sessions)}/>)}
      {!row[0].bars && <path className="market-chart-line" style={{stroke: past}} strokeDasharray="4 5"
        d={path(tracks[1].series, x, tracks[1].y, sessions)}/>}
    </svg>
    {row.length === 1 && <small style={{color: row[0].color}}>{row[0].year}</small>}
    {boundary < 100 && <div className="fractal-after" style={{left: boundary + "%"}}/>}
    <div className="market-y-labels" aria-hidden="true">{ticks.map(tick =>
      <span key={tick.label} style={{top: tick.top / 2.4 + "%"}}>{tick.label}</span>)}</div>
  </div>)}</>;
});

function reading(series: Observation[], index: number, fedFunds?: ReadonlyMap<number, number>) {
  const point = series[index];
  if (!point) return ["", "—"];
  const labels = [formatDate(point.date), signedPct(move(point.value, series[0].value))];
  if (fedFunds) {
    const direction = rateDirection(point.date, fedFunds);
    labels.push(direction ? "Rates " + direction : "Rates unavailable");
  }
  return labels;
}

function Overlay({history, sessions, end, candles, toggle, fedFunds}: {
  history: Observation[]; sessions: number; end: number; candles: boolean; toggle?: () => void;
  fedFunds?: ReadonlyMap<number, number>;
}) {
  const chart = useMemo(() => makePlot(history, end, sessions, candles), [history, end, sessions, candles]);
  const [hover, setHover] = useState<number>();
  const {tracks, boundary, slots, x} = chart;
  const index = hover ?? sessions;
  const values = tracks.map(track => reading(track.series, index, fedFunds));
  function point(event: PointerEvent<HTMLDivElement>) {
    const fraction = pointerFraction(event);
    if (fraction == null) return;
    event.currentTarget.style.setProperty("--cursor", 100 * fraction + "%");
    setHover(candles ? Math.max(1, Math.ceil(fraction * slots)) : Math.round(fraction * slots));
  }
  function key(event: KeyboardEvent<HTMLDivElement>) {
    event.currentTarget.style.removeProperty("--cursor");
    if (event.key === "Escape") return setHover(undefined);
    const next = moveCursor(event, index, { min: candles ? 1 : 0, max: slots });
    if (next != null) setHover(next);
  }
  return <>
    <div className="fractal-readings">
      {tracks.map(({color}, i) => <div key={color}>
        <span><i style={{background: color}}/>{i ? "Historical" : "Current"}</span>
        <strong style={{color}}>{values[i][1]}</strong>
        <time>{values[i][0]}</time>
        {values[i][2] && <small title="Fed funds over six months through the last completed month at the displayed date">
          {values[i][2]}
        </small>}
      </div>)}
      {toggle && <div className="market-segment" role="group" aria-label="Pattern display">
        {([["Overlay lines", ChartNoAxesCombined], ["Compare candlesticks", ChartCandlestick]] as const).map(([label, Icon], i) =>
          <button key={label} type="button" title={label} aria-label={label} aria-pressed={candles === !!i}
            onClick={() => {if (candles !== !!i) toggle();}}><Icon size={16}/></button>)}
      </div>}
    </div>
    <div className="fractal-plot" data-candles={candles} role="slider"
      aria-label={"Pattern comparison by trading session" + (toggle ? "" : ", matching daily closes only")}
      tabIndex={0} aria-valuemin={candles ? 1 : 0} aria-valuemax={slots} aria-valuenow={index}
      aria-valuetext={values.map(pair => pair.join(" ")).join(", ")}
      onPointerMove={point} onPointerDown={point} onPointerCancel={() => setHover(undefined)}
      onPointerLeave={e => {if (e.pointerType !== "touch") setHover(undefined);}}
      onBlur={() => setHover(undefined)} onKeyDown={key}>
      <Traces chart={chart}/>
      <div className="market-x-labels" aria-hidden="true" hidden={hover != null}>
        <span style={{left: 0}}>−{sessions}</span>
        <span style={{left: 100 * Math.floor(sessions / 2) / slots + "%"}}>−{Math.ceil(sessions / 2)}</span>
        {boundary < 88 && <span style={{left: boundary + "%"}}>Match</span>}
        <span style={{left: "100%"}}>{slots === sessions ? "Match" : "+" + (slots - sessions)}</span>
      </div>
      {hover != null && <div className="market-cursor" aria-hidden="true">
        <i className="market-crosshair" style={{left: "var(--cursor, " + x(index) / 10 + "%)"}}/>
        <time style={{left: "clamp(7.5ch, var(--cursor, " + x(index) / 10 + "%), 100% - 7.5ch)"}}>{values[1][0]}</time>
      </div>}
    </div>
  </>;
}

function initialSearch() {
  const params = new URLSearchParams(window.location.search);
  const sessions = periods.find(([, label]) => label === params.get("period"))?.[0] ?? 63;
  return {sessions, choice: params.get("match") ?? "", preferRates: params.get("rank") !== "price"};
}

export default function FractalStudy({history, fedFunds, ratesPending}: {
  history: Observation[]; fedFunds?: ReadonlyMap<number, number>; ratesPending?: boolean;
}) {
  const [{sessions, choice, preferRates}, setSearch] = useState(initialSearch);
  const [bars, setBars] = useState(true);
  const query = useMemo(() => [history, sessions, fedFunds, preferRates] as const,
    [history, sessions, fedFunds, preferRates]);
  const result = search.useResult(query);
  const {matches = [], candles = false, currentRates} = result ?? {};
  const usingRates = preferRates && !!currentRates;
  const closest = matches.slice(0, 5);
  const rank = Math.max(0, closest.findIndex(m => history[m.end].date === choice));
  const match = closest[rank];
  const shown = match && history[match.end].date;
  const resolving = preferRates && ratesPending && !!choice;
  // An older link can fall outside the top five as new prices arrive. Preserve
  // the requested date until the ranking is ready, then link to the visible match.
  useEffect(() => {
    if (!choice || !shown || resolving) return;
    const url = new URL(window.location.href);
    if (url.searchParams.get("view") !== "cycles" || url.searchParams.get("match") === shown) return;
    url.searchParams.set("match", shown);
    window.history.replaceState(window.history.state, "", url);
  }, [choice, shown, resolving]);
  function select(length: typeof sessions, date = "", rates = preferRates) {
    setSearch({sessions: length, choice: date, preferRates: rates});
    const url = new URL(window.location.href);
    const params = url.searchParams;
    if (rates) params.delete("rank");
    else params.set("rank", "price");
    if (date) params.set("match", date);
    else params.delete("match");
    if (length !== 63) params.set("period", periods.find(([n]) => n === length)![1]);
    else params.delete("period");
    window.history.replaceState(window.history.state, "", url);
  }
  const horizons = sessions === 252 ? [63, 126] : [21, 63];
  return <section className="market-panel fractals" aria-label="Historical pattern search">
    <header>
      <h2 title={result && !candles ? "Incomplete candles. Matching daily closes only." : undefined}>SPX fractals</h2>
      <div className="market-range" role="group" aria-label="Lookback">
        {periods.map(([n, name]) => <button key={n} type="button" aria-pressed={n === sessions}
          onClick={() => {if (n !== sessions) select(n);}}>{name}</button>)}
      </div>
    </header>
    {!result || (resolving && match && choice !== shown) ? <LoadingChart label="Finding matching periods…"/> :
      !match ? <p role="status">No earlier {sessions}-session pattern fits this search.</p> :
      <div className="fractal-columns">
        <div className="fractal-main">
          {choice && choice !== shown && <p className="chart-notice" role="status">
            The requested date is outside the closest five matches. Showing {formatDate(shown)}.
          </p>}
          <Overlay key={history[match.end].date + "-" + sessions + bars} history={history} end={match.end} sessions={sessions}
            fedFunds={fedFunds} candles={candles && bars} toggle={candles ? () => setBars(!bars) : undefined}/>
          <dl className="market-context">
            <div><dt>Match rank</dt><dd>#{rank + 1} <span>of {matches.length}</span></dd></div>
            <div><dt>Pattern gap</dt><dd>{match.gap.toFixed(2)} pp</dd></div>
            {horizons.map(n => {
              const result = laterReturn(history, match.end, sessions, n);
              return <div key={n}><dt>{history[match.end].date.slice(0, 4)} · +{n} sessions</dt>
                <dd className={!result ? "" : result > 0 ? "market-up" : "market-down"}>{signedPct(result)}</dd></div>;
            })}
          </dl>
        </div>
        <aside>
          <header><h2>Closest matches</h2><span>Price gap</span></header>
          <div className="market-segment fractal-ranking" role="group" aria-label="Rank matches by">
            <button type="button" aria-pressed={usingRates} disabled={!currentRates} onClick={() => select(sessions, choice && shown, true)}
              title={currentRates ? "Prioritize the same six-month Fed funds trend, then the smallest price gap" : "Fed funds data unavailable"}>
              Price + rates
            </button>
            <button type="button" aria-pressed={!usingRates} onClick={() => select(sessions, choice && shown, false)}>Price only</button>
          </div>
          {closest.map(({end, gap, rates}, i) =>
            <button key={end} type="button" aria-pressed={i === rank} onClick={() => select(sessions, history[end].date)}>
              <span>{i + 1}</span>
              <div>{formatDate(history[end].date)}{currentRates && rates && <small>Rates {rates}</small>}</div>
              <Spark series={history.slice(end - sessions, end + 1)}/>
              <span>{gap.toFixed(2)} pp</span>
            </button>)}
        </aside>
      </div>}
  </section>;
}
