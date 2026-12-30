import { useEffect, useId, useMemo, useRef, useState } from "react";
import { ChevronDown, ListFilter, RotateCcw } from "lucide-react";
import Dropdown from "../../components/Dropdown";
import { LoadingChart } from "../../components/Loading";
import { analysis } from "../../lib/analysis";
import { formatDate } from "../../lib/format";
import { useHistory } from "../../lib/useHistory";
import { useTabCache } from "../../lib/tabCache";
import { analyzeConditions, type Metric, type Rule, type RuleContext } from "./conditions";
import { defaultPreset, matchingPreset, presets, type Filter } from "./signalPresets";
import { AddSize } from "./DipSizing";
import ConditionResults from "./ConditionResults";
import MarketPage, { type MarketPageProps } from "../market/MarketPage";
import "./MarketSignals.css";

const sizedPresets = presets.map(preset => ({...preset, detail:<AddSize tier={preset.tier}/>}));
const study = analysis("analyzeConditions", analyzeConditions);
const fields = {
  drawdown: {
    label:"SPX drawdown", unit:"%", description:"SPX’s drop from its all-time closing high (ATH) as of each session.",
    low:"Near ATH", high:"Deep drop",
  },
  vix: {
    label:"VIX", unit:"pts", description:"Expected S&P 500 volatility over the next 30 days.",
    low:"Calm", high:"Turbulent",
  },
};
type Direction = {value: Rule["op"]; label:string};
const operators: Direction[] = [{value:"above", label:"Above"}, {value:"below", label:"Below"}];
// The engine compares signed returns. The controls express how far SPX fell.
const drops: Direction[] = [{value:"below", label:"Down more than"}, {value:"above", label:"Down less than"}];
const decimal = new Intl.NumberFormat("en-US", {maximumFractionDigits:2});

function filterSummary(rules:Rule[]) {
  if (!rules.length) return "None selected";
  return rules.map(({metric,op,value}) => {
    const above = op === "above";
    if (metric === "drawdown") return "SPX down " + (above ? "< " : "> ") + Math.abs(value) + "%";
    return fields[metric].label + (above ? " > " : " < ") + value;
  }).join(" · ");
}

function frequency({matches,days}: RuleContext) {
  const percent = 100 * matches / days;
  if (percent > 0 && percent < .1) return "<0.1%";
  if (percent < 100 && percent > 99.9) return ">99.9%";
  return decimal.format(Math.round(percent * 10) / 10) + "%";
}

function RuleRange({metric, context}: {metric:Metric; context:RuleContext}) {
  const field = fields[metric];
  const format = (n:number) => decimal.format(n) + (metric === "vix" ? "" : field.unit);
  return <dl className="hc-range" aria-label={field.label + " historical readings"}>
    <div><dt>{field.low}<span className="sr-only">, 10th percentile</span></dt><dd>{format(context.low)}</dd></div>
    <div><dt>Median</dt><dd>{format(context.median)}</dd></div>
    <div><dt>{field.high}<span className="sr-only">, 90th percentile</span></dt><dd>{format(context.high)}</dd></div>
  </dl>;
}

function problem(filter: Filter) {
  const n = Number(filter.value);
  if (!filter.value || !Number.isFinite(n)) return "Enter a threshold.";
  if (filter.metric === "drawdown" && (n < 0 || n > 100)) return "Enter the size of the decline from 0% to 100%.";
  if (filter.metric === "vix" && n < 0) return "Use zero or a positive value.";
}

function RuleEditor({filter, change, context}: {filter:Filter; change:(next: Filter) => void; context?:RuleContext}) {
  const id = useId();
  const {metric} = filter;
  const {label, description} = fields[metric];
  const drawdown = metric === "drawdown";
  const error = filter.enabled && problem(filter);
  return <div className="hc-rule" data-enabled={filter.enabled}>
    <div className="hc-rule-head">
      <label className="hc-enable">
        <input type="checkbox" checked={filter.enabled} aria-label={label}
          onChange={() => change({...filter, enabled:!filter.enabled})}/>
        {label}
      </label>
      {context && !error && <span>{frequency(context)} of days</span>}
    </div>
    {filter.enabled && <>
      <span id={id} hidden>{description}</span>
      <div className="hc-controls">
        <Dropdown label={label + " direction"} hideLabel options={drawdown ? drops : operators}
          value={filter.op} onChange={op => change({...filter, op})}/>
        <label>
          <input type="number" step="any" aria-label={label + " threshold"} aria-describedby={id}
            min={0} max={drawdown ? 100 : undefined}
            value={filter.value} aria-invalid={!!error} onChange={e => change({...filter, value:e.target.value})}/>
          <span aria-hidden="true">{fields[metric].unit}</span>
        </label>
      </div>
      {error && <span role="alert">{error}</span>}
      {context && <RuleRange metric={metric} context={context}/>}
    </>}
  </div>;
}

type Props = Pick<MarketPageProps, "data" | "revision">;

function useObservations(id: "spx" | "vix", active: boolean, {data,revision}: Props) {
  const partial = active && data?.partial_history?.includes(id);
  const preview = data?.indicators.find(s => s.id === id);
  const {entry, failed} = useHistory(partial ? id : undefined, data?.as_of ?? "", revision, preview);
  if (!active) return {};
  if (!data || (partial && !failed && entry?.snapshot !== data.as_of)) return {loading:true};
  const series = partial ? !failed && entry?.series : preview;
  return series && series.history.length ? {points:series.history} : {failed:true};
}

export default function MarketSignals({data, revision, ...status}: MarketPageProps) {
  return <MarketPage title="Market signals" {...status}>
    {(data || !status.error) && <HistoricalConditions data={data} revision={revision} {...status}/>}
  </MarketPage>;
}

function HistoricalConditions(props: MarketPageProps) {
  const cache = useTabCache();
  const [expanded, setExpanded] = useState(false);
  const [filters, setFilters] = useState(cache.study?.filters ?? defaultPreset.filters);
  const [lastCustom, setLastCustom] = useState(cache.study?.lastCustom);
  const [skipOverlaps, setSkip] = useState(cache.study?.skipOverlaps ?? true);
  useEffect(() => { cache.study = {filters, skipOverlaps, lastCustom}; }, [cache, filters, skipOverlaps, lastCustom]);
  const preset = matchingPreset(filters);
  const custom = preset ? lastCustom : filters;
  const choices = custom ? [...sizedPresets, {value:"custom", label:"Custom filters", filters:custom}] : sizedPresets;
  function applyPreset(next:Filter[]) {
    if (!preset) setLastCustom(filters);
    setFilters(next);
  }
  const rules = useMemo(() => filters.filter(f => f.enabled)
    .map(({metric, op, value}) => ({metric, op, value:metric === "drawdown" ? -Number(value) : Number(value)})), [filters]);
  const spx = useObservations("spx", true, props);
  const volatility = rules.some(rule => rule.metric === "vix");
  const vix = useObservations("vix", volatility, props);
  // VXO only extends coverage to 1986–89. Show modern matches while it loads.
  const archive = useHistory(props.data && volatility ? "vxo" : undefined, "1986-1989", props.revision);
  const vxo = archive.entry?.series.history;
  const archiveFailed = volatility && archive.failed;
  const loadingArchive = volatility && !vxo && !archive.failed;
  const archiveNotice = loadingArchive ? "VIX only · Loading 1986–89…"
    : archiveFailed ? "VXO unavailable · VIX only" : undefined;
  const loading = spx.loading || vix.loading;
  const unavailable = spx.failed || vix.failed;
  const invalid = filters.some(f => f.enabled && problem(f));
  const ready = !invalid && !unavailable && !loading && !!rules.length;
  // Skip partial runs as required feeds arrive, but keep reference ranges while editing.
  const query = useMemo(() => !loading && spx.points && rules.length
    ? [{spx: spx.points, vix: vix.points, vxo}, rules, skipOverlaps] as const : undefined,
    [loading, spx.points, vix.points, vxo, rules, skipOverlaps]);
  const computed = study.useResult(query);
  // Never combine fresh SPX data with a previous VIX snapshot.
  const previous = useRef<{rules: Rule[]; skipOverlaps: boolean; result: ReturnType<typeof analyzeConditions>} | null>(null);
  useEffect(() => {
    if (ready && computed) previous.current = {rules, skipOverlaps, result: computed};
  }, [ready, computed, rules, skipOverlaps]);
  const last = previous.current;
  const fallback = (!ready || !computed) && last?.rules === rules && last.skipOverlaps === skipOverlaps && last.result.episodes.length
    ? last.result : null;
  const result = fallback ?? computed;
  const missing = props.data?.indicators.filter(s => (s.id === "spx" || (volatility && s.id === "vix"))
    && s.as_of && props.data?.expected_session && s.as_of < props.data.expected_session);
  const lag = missing?.map(s => s.id.toUpperCase() + " through " + formatDate(s.as_of)).join(" · ");
  const notice = fallback ? (unavailable ? "Refresh failed. Showing previous results." : "Updating history…")
    : lag || archiveNotice;
  const retry = !props.error && (unavailable || archiveFailed) &&
    <button type="button" className="market-retry" onClick={props.onRefresh} disabled={props.loading}>Retry</button>;
  const message = !rules.length ? "Select at least one condition."
      : invalid ? "Check the highlighted thresholds."
      : spx.failed ? "SPX history is unavailable."
      : vix.failed ? "History unavailable for VIX. You can also remove the condition."
      : !ready || !result || loadingArchive ? null
      : !result.sessions ? "No shared history for these conditions."
      : "No matches in " + result.sessions.toLocaleString("en-US") + " sessions. Try a wider threshold.";
  return <div className="hc">
    <section className="panel hc-filters" aria-label="Market conditions" data-open={expanded}>
      <div className="hc-head">
        <h2><ListFilter size={18} aria-hidden="true"/>Filters &amp; presets</h2>
        <button className="hc-toggle" type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          <ListFilter size={16} aria-hidden="true"/>Filters &amp; presets
          {!expanded && !preset && <span>{invalid ? "Check thresholds" : filterSummary(rules)}</span>}
          <ChevronDown size={15} aria-hidden="true"/>
        </button>
        <button className="hc-reset" type="button" onClick={() => { applyPreset(defaultPreset.filters); setSkip(true); }}>
          <RotateCcw size={14} aria-hidden="true"/>Reset
        </button>
        <Dropdown label="Signal preset" hideLabel options={choices} value={preset?.value ?? "custom"}
          onChange={value => applyPreset(choices.find(choice => choice.value === value)!.filters)}/>
      </div>
      {filters.map((filter,i) => <RuleEditor key={filter.metric} filter={filter} context={result?.context[filter.metric]}
        change={next => setFilters(filters.map((f,j) => i === j ? next : f))}/>)}
      <label className="hc-overlap">
        <input type="checkbox" checked={skipOverlaps} onChange={e => setSkip(e.target.checked)}/>
        Exclude overlapping periods
      </label>
    </section>
    {(ready || fallback) && result?.episodes.length ? <ConditionResults result={result}
        archiveNotice={retry && notice ? <>{notice} {retry}</> : notice}/>
      : message ? <section className="panel hc-empty" role="status">
          <div>{ready && archiveFailed && "VXO unavailable. Using VIX only. "}{message} {retry}</div>
        </section>
      : <div className="panel hc-results">
          <LoadingChart label={!props.data ? "Loading market data…" : loading ? "Loading market history…"
            : !computed ? "Checking historical matches…" : "Loading 1986–89 history…"}/>
        </div>}
  </div>;
}
