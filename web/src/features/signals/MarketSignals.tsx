import { useEffect, useId, useMemo, useState } from "react";
import { ChevronDown, Info, ListFilter, RotateCcw } from "lucide-react";
import Dropdown from "../../components/Dropdown";
import { formatDate } from "../../lib/format";
import { useHistory } from "../../lib/useHistory";
import type { MarketSnapshot } from "../../lib/market";
import { useTabCache } from "../../lib/tabCache";
import { analyzeConditions, type Metric, type Rule, type RuleContext } from "./conditions";
import { defaultPreset, matchingPreset, presets, type Filter } from "./signalPresets";
import { AddSize } from "./DipSizing";
import ConditionResults from "./ConditionResults";
import MarketPage, { type MarketPageProps } from "../market/MarketPage";
import "./MarketSignals.css";

const sizedPresets = presets.map(preset => ({...preset, detail:<AddSize tier={preset.tier}/>}));
const fields = {
  drawdown: {
    label:"SPX drawdown", unit:"%", category:"Pullback", description:"SPX’s drop from its highest close in 52 weeks.",
    low:"Near high", high:"Deep drop",
    detail:"With a 10% cutoff, a 12% drop matches “Down more than” and a 5% drop matches “Down less than”. Exactly 10% matches neither. SPX history before March 4, 1957 is reconstructed.",
  },
  vix: {
    label:"VIX", unit:"pts", category:"Volatility", description:"Expected S&P 500 volatility over the next 30 days.",
    low:"Calm", high:"Turbulent",
    detail:"Higher readings imply larger swings in either direction. For 1986–89, the same threshold applies to VXO, a proxy based on S&P 100 options. From 1990 onward the study uses VIX.",
  },
  cape: {
    label:"Shiller P/E", unit:"×", category:"Valuation", description:"The S&P 500 price divided by ten years of average inflation-adjusted earnings.",
    low:"Cheaper", high:"Pricier",
    detail:"Higher multiples mean investors pay more per dollar of earnings. The historical median alone can't establish fair value. The study uses the reading from three months earlier.",
  },
};
const operators = [{value:"above", label:"Above"}, {value:"below", label:"Below"}] as const;
// The engine compares signed returns. The controls express how far SPX fell.
const drops = [{value:"below", label:"Down more than"}, {value:"above", label:"Down less than"}] as const;
const decimal = new Intl.NumberFormat("en-US", {maximumFractionDigits:2});

function filterSummary(rules:Rule[]) {
  if (!rules.length) return "None selected";
  return rules.map(({metric,op,value}) => {
    const above = op === "above";
    if (metric === "drawdown") return "SPX down " + (above ? "< " : "> ") + Math.abs(value) + "%";
    const unit = metric === "cape" ? fields[metric].unit : "";
    return fields[metric].label + (above ? " > " : " < ") + value + unit;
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
  if ((filter.metric === "vix" || filter.metric === "cape") && n < 0) return "Use zero or a positive value.";
}

function RuleEditor({filter, change, context}: {filter:Filter; change:(next: Filter) => void; context?:RuleContext}) {
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const {metric} = filter;
  const {label, category, description, detail} = fields[metric];
  const drawdown = metric === "drawdown";
  const error = filter.enabled && problem(filter);
  return <div className="hc-rule" data-enabled={filter.enabled}>
    <div className="hc-rule-head">
      <label className="hc-enable">
        <input type="checkbox" checked={filter.enabled} aria-label={label}
          onChange={() => change({...filter, enabled:!filter.enabled})}/>
        {label}
      </label>
      {filter.enabled && <button type="button" aria-label={"About " + label}
        aria-expanded={expanded} aria-controls={id+"-detail"} onClick={() => setExpanded(!expanded)}>
        <Info size={14} aria-hidden="true"/>
      </button>}
      <span>{context && !error ? frequency(context) + " of days" : category}</span>
    </div>
    {filter.enabled && <>
      <div className="hc-detail" role="note" aria-label={label + " guide"} id={id+"-detail"} hidden={!expanded}>
        <span id={id}>{description}</span>
        <p>{detail}</p>
        {context && !error && <p>This rule alone matched {decimal.format(context.matches)} of {decimal.format(context.days)} trading days
          between {formatDate(context.start)} and {formatDate(context.end)}.
          The three values below mark the 10th, 50th and 90th percentiles.</p>}
      </div>
      <div className="hc-controls">
        <Dropdown<Rule["op"]> label={label + " direction"} hideLabel options={drawdown ? [...drops] : [...operators]}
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

type Props = {data:MarketSnapshot; revision?:number};

function useObservations(id: "spx" | Exclude<Metric,"drawdown">, active: boolean, {data,revision}: Props) {
  const partial = active && data.partial_history?.includes(id);
  const {entry, failed} = useHistory(partial ? id : undefined, data.as_of, revision);
  if (!active) return {};
  if (partial && !failed && entry?.snapshot !== data.as_of) return {loading:true};
  const series = partial ? !failed && entry?.series : data.indicators.find(s => s.id === id);
  return series && series.history.length ? {points:series.history} : {error: id === "spx" ? "SPX" : fields[id].label};
}

export default function MarketSignals({data, revision, ...status}: MarketPageProps) {
  return <MarketPage title="Market signals" {...status}>
    {data ? <HistoricalConditions data={data} revision={revision}/> :
      !status.error && <p role="status">Loading market data…</p>}
  </MarketPage>;
}

function HistoricalConditions(props: Props) {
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
  const checked = (metric:Metric) => filters.some(f => f.enabled && f.metric === metric);
  const rules = useMemo(() => filters.filter(f => f.enabled)
    .map(({metric, op, value}) => ({metric, op, value:metric === "drawdown" ? -Number(value) : Number(value)})), [filters]);
  const spx = useObservations("spx", true, props);
  const cape = useObservations("cape", checked("cape"), props);
  const volatility = checked("vix");
  const vix = useObservations("vix", volatility, props);
  // VXO only extends coverage to 1986–89. Show modern matches while it loads.
  const archive = useHistory(volatility ? "vxo" : undefined, "1986-1989", props.revision);
  const vxo = archive.entry?.series.history;
  const archiveFailed = volatility && archive.failed;
  const loadingArchive = volatility && !vxo && !archive.failed;
  const archiveNotice = loadingArchive ? "VIX only · Loading 1986–89…"
    : archiveFailed ? "VXO unavailable · VIX only" : undefined;
  const histories = [spx, cape, vix];
  const loading = histories.some(s => s.loading);
  const unavailable = histories.map(s => s.error).filter(Boolean);
  const invalid = filters.some(f => f.enabled && problem(f));
  const ready = !invalid && !unavailable.length && !loading && !!rules.length;
  // Skip partial runs as required feeds arrive, but keep reference ranges while editing.
  const result = useMemo(() => !loading && spx.points && rules.length ? analyzeConditions({
    spx: spx.points, cape:cape.points, vix:vix.points, vxo,
  }, rules, skipOverlaps) : null, [loading, spx.points, cape.points, vix.points, vxo, rules, skipOverlaps]);
  const message = !rules.length ? "Select at least one condition."
      : invalid ? "Check the highlighted thresholds."
      : spx.error ? "SPX history is unavailable. Refresh to try again."
      : unavailable.length ? "History unavailable for " + unavailable.join(", ") + ". Refresh or remove the condition."
      : !ready || !result ? "Loading market history…"
      : loadingArchive ? "Loading 1986–89 history…"
      : !result.sessions ? "No shared history for these conditions."
      : "No matches in " + result.sessions.toLocaleString("en-US") + " sessions. Try a wider threshold.";
  return <div className="hc">
    <section className="panel hc-filters" aria-label="Market conditions" data-open={expanded}>
      <div className="hc-head">
        <h2><ListFilter size={16} aria-hidden="true"/>Filters &amp; presets</h2>
        <button className="hc-toggle" type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          <ListFilter size={16} aria-hidden="true"/>Filters &amp; presets
          {!expanded && <span>{invalid ? "Check thresholds" : preset?.label ?? filterSummary(rules)}</span>}
          <ChevronDown size={15} aria-hidden="true"/>
        </button>
        <button className="hc-reset" type="button" onClick={() => { applyPreset(defaultPreset.filters); setSkip(true); }}>
          <RotateCcw size={13} aria-hidden="true"/>Reset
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
    {ready && result?.matches ? <ConditionResults result={result} rules={rules} archiveNotice={archiveNotice}/>
      : <section className="panel hc-empty" role="status">
          {ready && archiveFailed && "VXO unavailable. Using VIX only. "}{message}
        </section>}
  </div>;
}
