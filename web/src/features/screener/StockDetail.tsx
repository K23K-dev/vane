import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { ArrowRight, ArrowUpRight, Check, ChevronDown, Minus, Star, TriangleAlert, X } from "lucide-react";
import { fetchJson } from "../../lib/api";
import { formatDate, money } from "../../lib/format";
import type { Observation } from "../../lib/market";
import { multiple, percent, type Durability, type ScorePart, type Stock } from "./screener";
import { tradingViewStockChart } from "../../lib/tradingView";
import MarketHistory, { type LineOverlay } from "../../charts/MarketHistory";
import "./StockDetail.css";

type Props = {
  stock: Stock;
  onClose: () => void;
  onOptions: (symbol: string) => void;
  watched?: boolean;
  onToggleWatch?: () => void;
};
type History = { prices: Observation[]; valuations: Observation[]; high_close?: Observation | null };
const compact = new Intl.NumberFormat("en-US", {
  notation: "compact", style: "currency", currency: "USD", minimumFractionDigits: 0, maximumFractionDigits: 1,
});
const financials = [["revenue", "Revenue"], ["net_income", "Net income"], ["fcf", "FCF"]] as const;

function Valuations({ stock, points }: { stock: Stock; points: Observation[] }) {
  const rows = points.map(point => ({ label: formatDate(point.date), value: point.value, current: false }));
  if (stock.pe != null) rows.push({ label: "Current TTM", value: stock.pe, current: true });
  const max = Math.max(1, ...rows.map(row => row.value));
  return <section className="sd-valuation" aria-label="Historical P/E">
    <div className="sd-reading">
      <strong>{multiple(stock.pe)}</strong>
      <span>Trailing P/E · {formatDate(stock.as_of)}</span>
    </div>
    {points.length ? <dl>
      {rows.map(row => <div key={row.label} data-current={row.current}>
        <dt>{row.label}</dt>
        <dd><i aria-hidden="true"><i style={{ width: row.value / max * 100 + "%" }}/></i>{multiple(row.value)}</dd>
      </div>)}
    </dl> : <p>Historical P/E unavailable</p>}
    {stock.pe_rank != null && <p>Current P/E exceeds {Math.round(stock.pe_rank * stock.pe_count / 100)} of {stock.pe_count} fiscal year-end readings.</p>}
    {stock.peer_pe != null && <p>Peer median {multiple(stock.peer_pe)} · {stock.peer_group}</p>}
  </section>;
}

function PeMarkers({ points, currentIndex, left, top, select, readings, stock }: LineOverlay & {
  readings: Observation[]; stock: Stock;
}) {
  const marks = useMemo(() => {
    const last = points.length - 1;
    const result = [];
    for (const { date, value } of readings) {
      if (date < points[0].date || date > points[last].date || date >= stock.as_of) continue;
      // A fiscal year can end on a weekend or holiday. Never use a later or stale close.
      let index = last;
      while (points[index].date > date) index--;
      if (Date.parse(date) - Date.parse(points[index].date) > 4 * 86_400_000) continue;
      result.push({ index, date, value, ttm: false });
    }
    if (stock.pe != null && points[last].date === stock.as_of) {
      result.push({ index: last, date: stock.as_of, value: stock.pe, ttm: true });
    }
    return result;
  }, [points, readings, stock]);

  if (!marks.length) return <span className="sd-pe-empty">No P/E in this range</span>;
  return <div className="sd-pe" role="group" aria-label="P/E on price chart">
    {marks.map(({ index, date, value, ttm }, order) => {
      const close = points[index];
      const label = ttm ? "TTM P/E " + multiple(value) : "P/E " + multiple(value) + " at fiscal year-end " + formatDate(date);
      const active = index === currentIndex;
      return <div key={date} className="sd-mark" data-ttm={ttm} data-active={active}
        style={{ "--x": left(close) + "%", "--order": order, height: top(close.value) + "%" } as CSSProperties}>
        <button type="button" aria-label={label + ", close " + money(close.value) + " on " + formatDate(close.date)}
          onFocus={() => select(index)} onClick={() => select(index)} onBlur={() => select(null)}
          onPointerEnter={() => select(index)}
          onPointerLeave={event => { if (event.pointerType !== "touch") select(null); }}>
          {ttm && <span>{active ? "TTM P/E" : "Latest P/E"}</span>}{multiple(value)}
        </button>
      </div>;
    })}
  </div>;
}

function StockHistory({ stock, source }: { stock: Stock; source: string }) {
  const [history, setHistory] = useState<History>();
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [mode, setMode] = useState<"Price" | "Price + P/E" | "P/E">("Price");
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setFailed(false);
    fetchJson<History>("/api/screener/" + encodeURIComponent(stock.symbol) + "/history", signal)
      .then(data => {
        if (!signal.aborted) setHistory(data);
      }).catch(() => {
        if (!signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [stock.symbol, retry]);
  const prices = history?.prices ?? [];
  const hasPe = stock.pe != null || (history ? history.valuations.length : stock.pe_count) > 0;
  const view = hasPe ? mode : "Price";
  const close = prices.at(-1);
  const peak = history?.high_close;
  const drawdown = close && close.date === stock.as_of && peak && peak.date <= close.date
    && close.value > 0 && peak.value >= close.value ? (close.value / peak.value - 1) * 100 : null;
  return <>
    <div className="sd-chart">
      <div className="market-segment sd-mode" role="group" aria-label="Stock chart">
        {(["Price", "Price + P/E", "P/E"] as const).map(name =>
          <button key={name} type="button" aria-pressed={view === name} disabled={!hasPe && name !== "Price"}
            onClick={() => setMode(name)}>{name}</button>)}
      </div>
      {history && view === "P/E" ? <Valuations stock={stock} points={history.valuations}/> :
        history && prices.length > 1 ? <MarketHistory indicator={{
          id: "stock-" + stock.symbol, label: stock.symbol + " price", unit: "usd", history: prices,
          value: stock.price, as_of: stock.as_of, change: null, change_pct: null,
          source: "Yahoo Finance", source_url: source, note: null,
        }} renderOverlay={view === "Price + P/E" ? plot =>
          <PeMarkers {...plot} readings={history.valuations} stock={stock}/> : undefined}/> :
        <div className="sd-placeholder" role="status">
          <div className="sd-reading">
            <strong>{money(stock.price)}</strong><span>{formatDate(stock.as_of)}</span>
          </div>
          {failed || history ? <p>{view === "P/E" ? "Historical P/E" : "Price history"} unavailable
            <button type="button" onClick={() => setRetry(n => n + 1)}>Retry</button>
          </p> : <p>Loading history…</p>}
        </div>}
    </div>
    <dl className="sd-metrics" aria-label="Price context">
      <div><dt>52W drawdown</dt><dd>{percent(stock.drawdown)}</dd></div>
      <div><dt>vs. 200D avg.</dt><dd>{percent(stock.vs_200d)}</dd></div>
      <div><dt>Earnings (est.)</dt><dd>{formatDate(stock.earnings)}</dd></div>
      <div className="sd-peak">
        <dt>High close drawdown <span>· Available history</span></dt>
        <dd>{drawdown != null && peak && <span>{money(peak.value)} · {formatDate(peak.date)}</span>}{percent(drawdown)}</dd>
      </div>
    </dl>
  </>;
}

function ScreenChecks({ checks }: { checks: Durability["checks"] }) {
  return <ul className="sd-checks">
    {checks.map(({label, value, passed}) => {
      const Icon = passed == null ? Minus : passed ? Check : X;
      return <li key={label} data-check={passed == null ? "missing" : passed ? "pass" : "fail"}>
        <Icon aria-hidden="true" size={14}/>
        <span><span className="sr-only">{passed == null ? "Unavailable" : passed ? "Pass" : "Fail"} · </span>{label}</span>
        <strong>{value}</strong>
      </li>;
    })}
  </ul>;
}

function ScreenHeading({ title, match, checks }: { title: string; match: boolean; checks: Durability["checks"] }) {
  const incomplete = !checks.length || checks.some(check => check.passed == null);
  return <div className="sd-section-head">
    <h3>{title}</h3>
    <span className="sd-status" data-match={match}>
      {match ? <><Check size={14} aria-hidden="true"/>Qualifies</> : incomplete ? "Incomplete data" : "Outside criteria"}
    </span>
  </div>;
}

function ValuationHistory({ stock, data }: { stock: Stock; data: Durability }) {
  const rows = [
    ["P/E", multiple(stock.pe), multiple(data.median_pe), data.pe_rank],
    ["FCF yield", percent(stock.fcf_yield), percent(data.median_yield), data.yield_rank],
  ] as const;
  return <table className="sd-relative" aria-label="Valuation vs own history">
    <thead><tr>
      <th scope="col">{data.observations ? data.observations + (data.observations === 1 ? " year" : " years") : "History"}</th>
      <th scope="col">Current</th><th scope="col">Median</th><th scope="col">Percentile</th>
    </tr></thead>
    <tbody>{rows.map(([label, value, median, rank]) => <tr key={label}>
      <th scope="row">{label}</th>
      <td>{value}</td>
      <td>{median}</td>
      <td>
        {rank != null && <i className="sd-rank" aria-hidden="true"><i style={{left: rank + "%"}}/></i>}
        {percent(rank, 0)}
      </td>
    </tr>)}</tbody>
  </table>;
}

function ScreenResults({ stock }: { stock: Stock }) {
  const data = stock.durability;
  const risks = data?.risks ?? stock.warnings;
  return <>
    {risks.length > 0 && <ul className="sd-warnings" aria-label="Fundamental risks">
      {risks.map(warning => <li key={warning}><TriangleAlert size={14} aria-hidden="true"/>{warning}</li>)}
    </ul>}
    {data && <>
      <section className="sd-section" aria-label="Compounder">
        <ScreenHeading title="Compounder" match={data.compounder} checks={data.checks}/>
        <ScreenChecks checks={data.checks}/>
      </section>
      <section className="sd-section" aria-label="On Sale">
        <ScreenHeading title="On Sale" match={data.on_sale} checks={data.sale_checks}/>
        <ScreenChecks checks={data.sale_checks}/>
        <ValuationHistory stock={stock} data={data}/>
      </section>
    </>}
  </>;
}

function reading({ value, unit }: ScorePart) {
  if (value == null) return "—";
  switch (unit) {
    case "pct": return percent(value);
    case "x": return multiple(value);
    case "years": return value + " of 4";
    case "pp": return value.toFixed(1) + " pp";
  }
}

function Scores({ stock }: { stock: Stock }) {
  const [selected, setSelected] = useState<"Quality" | "Value">("Quality");
  if (!stock.quality_parts.length && !stock.value_parts.length) {
    return <section className="sd-section"><h3>Unrated</h3><p>No comparable scores for {stock.industry}.</p></section>;
  }
  const quality = selected === "Quality";
  const parts = quality ? stock.quality_parts : stock.value_parts;
  return <section className="sd-section sd-scores">
    <div className="sd-choice" role="group" aria-label="Score breakdown">
      {(["Quality", "Value"] as const).map(name => {
        const score = name === "Quality" ? stock.quality : stock.valuation;
        return <button key={name} type="button" aria-pressed={selected === name} onClick={() => setSelected(name)}>
          {name}<strong>{score == null ? "Unrated" : <>{score}<span> / 100</span></>}</strong>
        </button>;
      })}
    </div>
    {parts.length ? <table aria-label={selected + " factors"}>
      <thead><tr><th>{selected} factor</th><th>Reading</th><th>Points</th></tr></thead>
      <tbody>{parts.map(part => <tr key={part.label}>
        <th scope="row">{part.label}</th>
        <td>{reading(part)}</td>
        <td className="sd-points">
          <i aria-hidden="true">{part.points != null && <i style={{width: 100 * part.points / part.weight + "%"}}/>}</i>
          <b>{part.points ?? "—"}<span> / {part.weight}</span></b>
        </td>
      </tr>)}</tbody>
    </table> : <p>Insufficient data for this score.</p>}
    {!quality && <>
      <dl className="sd-metrics sd-benchmarks" aria-label="EV/EBITDA comparison">
        <div><dt>EV/EBITDA</dt><dd>{multiple(stock.ev_ebitda)}</dd></div>
        <div><dt>Peer median</dt><dd>{multiple(stock.peer_ev_ebitda)}</dd></div>
        <div><dt>Past FY median</dt><dd>{multiple(stock.historical_ev_ebitda)}</dd></div>
      </dl>
      {stock.ev_group && <p>Peer group · {stock.ev_group}</p>}
    </>}
  </section>;
}

function CashFlowValue({ stock }: { stock: Stock }) {
  return <section className="sd-section sd-model" aria-label="Cash flow valuation">
    <dl className="sd-metrics">
      <div><dt>Latest FCF yield</dt><dd>{percent(stock.fcf_yield)}</dd></div>
      <div><dt>Model value</dt><dd>{money(stock.fair_price)}</dd></div>
      <div><dt>Margin of safety</dt><dd>{percent(stock.safety_margin)}</dd></div>
    </dl>
    {stock.fair_price != null &&
      <p>Assumes zero growth, no net borrowing and a 10% required return. Uses the lower of the latest annual FCF and its three-year median.</p>}
  </section>;
}

function AnnualResults({ stock }: { stock: Stock }) {
  const [expanded, setExpanded] = useState(false);
  const filed = stock.durability?.annual;
  const annual = filed?.length ? filed : stock.annual;
  const years = annual.slice(expanded ? -10 : -4).reverse();
  const perShare = annual.some(row => row.fcf_per_share != null);
  return <section className="sd-section">
    <div className="sd-section-head">
      <h3>Annual financials</h3>
      {annual.length > 4 && <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        {expanded ? "Latest 4 years" : "Show " + Math.min(10, annual.length) + " years"}
        <ChevronDown size={14} aria-hidden="true"/>
      </button>}
    </div>
    {years.length ? <table className="sd-annual" aria-label="Annual financials">
      <thead><tr>
        <th scope="col">FY end</th>
        {financials.map(([key, label]) => <th key={key} scope="col">{label}</th>)}
        {perShare && <th scope="col">FCF / share</th>}
      </tr></thead>
      <tbody>{years.map(row => <tr key={row.end}>
        <th scope="row">{row.end.slice(0, 7)}</th>
        {financials.map(([key]) => <td key={key} className="sd-amount" data-loss={(row[key] ?? 0) < 0}>
          {row[key] == null ? "—" : compact.format(row[key])}
        </td>)}
        {perShare && <td className="sd-amount" data-loss={(row.fcf_per_share ?? 0) < 0}>{money(row.fcf_per_share)}</td>}
      </tr>)}</tbody>
    </table> : <p>Annual results unavailable</p>}
  </section>;
}

export default function StockDetail({ stock, onClose, onOptions, watched = false, onToggleWatch }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const source = "https://finance.yahoo.com/quote/" + encodeURIComponent(stock.symbol) + "/";
  useLayoutEffect(() => {
    const element = dialog.current!;
    if (!element.showModal) {
      element.open = true;
      return;
    }
    element.showModal();
    return () => element.close();
  }, []);

  return <dialog ref={dialog} aria-labelledby={title} className="stock-detail"
    onCancel={event => { event.preventDefault(); onClose(); }}
    onClick={event => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="sd-frame">
      <header>
        <div>
          <h2 id={title}>{stock.symbol} <span>{stock.name}</span></h2>
          <p>{[stock.sector, stock.industry !== stock.sector && stock.industry].filter(Boolean).join(" · ")}</p>
        </div>
        <div className="sd-actions">
          {onToggleWatch && <button type="button" onClick={onToggleWatch} aria-pressed={watched}
            aria-label={watched ? "Remove " + stock.symbol + " from watchlist" : "Add " + stock.symbol + " to watchlist"}>
            <Star size={17} fill={watched ? "currentColor" : "none"} aria-hidden="true"/>
          </button>}
          <button type="button" onClick={onClose} aria-label="Close stock details"><X size={19}/></button>
        </div>
      </header>
      <div className="sd-body">
        <StockHistory key={stock.symbol} stock={stock} source={source}/>
        <ScreenResults stock={stock}/>
        <AnnualResults stock={stock}/>
        <details className="sd-deep" open={!stock.durability}>
          <summary>Deep Value<ChevronDown size={16} aria-hidden="true"/></summary>
          <Scores stock={stock}/>
          {stock.value_parts.length > 0 && <CashFlowValue stock={stock}/>}
        </details>
      </div>
      <footer>
        <a href={tradingViewStockChart(stock.symbol, stock.exchange)} target="_blank" rel="noreferrer">
          TradingView<ArrowUpRight size={14} aria-hidden="true"/>
        </a>
        <a href={source} target="_blank" rel="noreferrer">Yahoo Finance<ArrowUpRight size={14} aria-hidden="true"/></a>
        <button type="button" onClick={() => onOptions(stock.symbol)}>Open in Options<ArrowRight size={15} aria-hidden="true"/></button>
      </footer>
    </div>
  </dialog>;
}
