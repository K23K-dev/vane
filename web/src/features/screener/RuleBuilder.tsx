import { useLayoutEffect, useRef, useState } from "react";
import { ChartNoAxesCombined, ChevronLeft, CircleDollarSign, CircleHelp, CirclePercent, ChartPie, ChartCandlestick,
  ChartColumn, Info, TrendingUp, Wallet, X, type LucideIcon } from "lucide-react";
import Dropdown from "../../components/Dropdown";
import { Flyout } from "./Flyout";
import { pickerFields as fields, fields as daily, formatValue, matchesRule, pickerMetricsFor, metricValue, observable,
  operators, precision, type Metric, type Operator, type Rule } from "./catalog";
import { comparisonOptions } from "./comparisons";
import type { Asset, StockRow } from "./screen";
import { etfIds } from "./extended";
import { hostedScreener } from "./source";
import "./RuleBuilder.css";

type Props = {
  anchor: HTMLElement;
  columnOnly?: boolean;
  bulk?: string[];
  publishedFields?: ReadonlySet<string>;
  asset: Asset;
  scope: string;
  original?: Rule;
  rows: StockRow[];
  onClose: () => void;
  onApply: (rule: Rule) => void;
};

const units = {price: "$", usd: "$", percent: "%", shares: "shares", number: "", ratio: "×", rating: "score",
  flag: "", text: "", date: "", time: "ET"};
const operatorKeys = Object.keys(operators) as Operator[];

const groups: Record<string, LucideIcon> = {
  "Security info": Info, "Market data": ChartCandlestick, Technicals: ChartNoAxesCombined, Financials: ChartColumn,
  Valuation: ChartPie, Growth: TrendingUp, Margins: CirclePercent, Dividends: CircleDollarSign, Analysis: ChartPie,
  Coupon: Wallet, "Risk and spreads": ChartNoAxesCombined, "Fund holdings": ChartPie,
};

export default function RuleBuilder(props: Props) {
  const { asset, scope, original, rows, onClose, anchor, columnOnly } = props;
  const catalog = pickerMetricsFor(asset, scope).filter(m => !props.publishedFields || props.publishedFields.has(m.id));
  const onDemand = (key: string) => !!props.bulk && !props.bulk.includes(key);
  const sections = [...new Set([...Object.keys(groups), ...catalog.map(m => m.group)])]
    .filter(g => catalog.some(m => m.group === g));
  const [group, setGroup] = useState("");
  const [search, setSearch] = useState("");
  const [metric, setMetric] = useState(original && fields.get(original.key)?.metric);
  const query = search.toLowerCase().trim().split(/\s+/);
  const options = catalog.filter(m => (!group || m.group === group)
    && query.every(q => [m.name, m.short, m.alias, m.id, m.group, asset === "etf" ? etfIds[m.id] : ""].join(" ").toLowerCase().includes(q)));
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const panel = box.current;
    if (!panel) return;
    if (panel.parentElement) panel.parentElement.scrollTop = 0;
    panel.querySelector<HTMLElement>(metric ? '[role="combobox"]' : "input")?.focus({preventScroll: true});
  }, [metric, group]);
  const heading = metric?.name ?? (group || (columnOnly ? "Columns" : "Filters"));
  return <Flyout anchor={anchor} label={heading} close={onClose} className="rule-builder rule-fly">
    <div ref={box}>
      <header>
        {(metric || group) && <button className="fly-back" type="button" aria-label="Back" onClick={() => {
          if (metric) setMetric(undefined);
          else {setGroup(""); setSearch("");}
        }}><ChevronLeft size={18}/></button>}
        <h2>{heading}</h2>
        {metric && <CircleHelp aria-hidden="true" size={14}/>}
        <button type="button" aria-label="Close" className="fly-back" onClick={onClose}><X size={15}/></button>
      </header>
      {metric ? <Configure {...props} catalog={catalog} metric={metric} key={metric.id}/> : <>
        <input type="search" aria-label="Search filters" value={search} placeholder="Search"
          onChange={event => setSearch(event.target.value)} onKeyDown={event => {
            if (event.key === "Enter" && search.trim() && options.length) setMetric(options[0]);
          }}/>
        <div className="rule-list" key={group + search}>
          {!group && !search.trim() ? sections.map(g => {
            const Icon = groups[g] ?? ChartColumn;
            return <button key={g} onClick={() => setGroup(g)}>
              <Icon size={18} strokeWidth={1.45}/>{g}<small>{catalog.filter(m => m.group === g).length}</small>
            </button>;
          }) : options.map(m => {
            const count = rows.filter(row => metricValue(row, m.id) != null).length;
            return <button type="button" key={m.id} onClick={() => setMetric(m)} title={m.hint}
              aria-label={m.name === m.short ? m.name : m.name + " " + m.short}>
              <span>{m.name}</span>
              <small className={count ? "" : "rule-none"}>{onDemand(m.id)
                ? count ? count.toLocaleString("en-US") + " loaded" : hostedScreener() ? "Snapshot" : "On demand"
                : count + "/" + rows.length}</small>
            </button>;
          })}
          {!options.length && <p>No filters found. Try another name.</p>}
        </div>
      </>}
    </div>
  </Flyout>;
}

function Configure({ catalog, bulk, metric, original, rows, onApply, onClose, columnOnly}: Props & {catalog: Metric[]; metric: Metric}) {
  const current = original && fields.get(original.key)?.metric === metric ? original : undefined;
  const flag = metric.unit === "flag";
  const text = metric.unit === "text";
  const date = metric.unit === "date";
  const time = metric.unit === "time";
  const display = (n?: number) => n == null ? "" : date || time ? formatValue(metric.id, n) : String(n);
  const numeric = (v: string) => date ? Date.parse(v) / 86400000
    : time ? v.split(":").reduce((n, segment, i) => n + Number(segment) * 60 ** (2 - i), 0) : Number(v);
  const [key, setKey] = useState(current?.key ?? metric.id);
  const [op, setOp] = useState<Operator>(current?.op ?? (columnOnly ? "show" : flag || text ? "eq" : "gte"));
  const [choices, setChoices] = useState(current?.choices ?? []);
  const [value, setValue] = useState(current && !current.reference && current.op !== "show" ? display(current.value) : flag ? "1" : "");
  const [upper, setUpper] = useState(display(current?.upper));
  const [reference, setReference] = useState(current?.reference ?? "");
  const alternatives = [...fields.values()].filter(f => f.metric === metric);
  const cross = op === "up" || op === "down";
  const others = comparisonOptions(catalog, key, op);
  const between = op === "between";
  const show = op === "show";
  const target = others.some(f => f.key === reference) ? reference : "";
  function changeField(nextKey: string, nextOp: Operator) {
    setKey(nextKey);
    setOp(nextOp);
    if (reference && !comparisonOptions(catalog, nextKey, nextOp).some(f => f.key === reference)) {
      setReference("");
    }
  }
  const valid = (v: string) => {
    const number = numeric(v);
    return v.trim() !== "" && Number.isFinite(number) && Number(number.toFixed(precision(key, number))) === number;
  };
  const reversed = between && valid(value) && valid(upper) && numeric(value) > numeric(upper);
  const [custom, setCustom] = useState("");
  const selected = text && !show && custom.trim() ? [...new Set([...choices, custom.trim()])] : choices;
  const ready = show || Boolean(target) || (text ? selected.length > 0 : valid(value) && (!between || valid(upper)) && !reversed);
  const rule: Rule = {key, op, value: show || target || text ? 0 : numeric(value),
    upper: between ? numeric(upper) : undefined, reference: target || undefined, choices: text && !show ? selected : undefined};
  const available = rows.filter(row => observable(row, rule)).length;
  const scan = bulk && (cross || !bulk.includes(key) || (target && !bulk.includes(target)));
  const patterns = key === "S075" && bulk ? ["Doji", "Flat", "Inside bar", "Outside bar", "Hammer shape", "Shooting star shape", "Bullish engulfing", "Bearish engulfing", "Unclassified"] : [];
  const options = text ? [...new Set([...patterns, ...choices, ...rows.map(row => metricValue(row, key))
    .filter((v): v is string => typeof v === "string")])].sort() : [];
  const count = ready ? rows.filter(row => matchesRule(row, rule)).length : rows.length;
  const unit = units[metric.unit];
  function input(label: string, text: string, change: (s: string) => void) {
    return <label>{label}{unit && " (" + unit + ")"}
      <input type={date ? "date" : time ? "time" : "number"} step={1 / 10 ** precision(key, numeric(text))}
        aria-label={label} placeholder={label === "Value" ? "Enter value" : label} required value={text} onChange={e => change(e.target.value)}/>
    </label>;
  }

  return <form onSubmit={event => { event.preventDefault(); if (ready) onApply(rule); }}>
    <details className="rule-info"><summary>About this filter</summary><p>{metric.hint}</p></details>
    {cross && <p>Compares the two most recent completed daily sessions.</p>}
    <div className="rule-settings">
      {alternatives.length > 1 && <Dropdown label="Period or line" value={key}
        onChange={next => changeField(next, op)}
        options={alternatives.map(f => ({value: f.key, label: f.variant}))}/>}
      <Dropdown label="Condition" value={op} onChange={next => changeField(key, next)}
        options={operatorKeys.filter(id => (flag || text) ? id === "eq" || id === "show"
          : !["up", "down"].includes(id) || daily.has(key))
          .map(id => ({value: id, label: text && id === "eq" ? "Is one of" : operators[id]}))}/>
      {others.length > 0 && <Dropdown label="Compare with" value={target} onChange={setReference}
        options={[{value: "", label: "Value"}, ...others.map(f => ({value: f.key, label: f.label}))]}/>}
      {flag && !show && <Dropdown label="Value" value={value} onChange={setValue}
        options={[{value: "1", label: "Yes"}, {value: "0", label: "No"}]}/>}
      {!show && !target && !flag && !text && input(between ? "Minimum" : "Value", value, setValue)}
      {between && input("Maximum", upper, setUpper)}
    </div>
    {text && !show && <div role="group" aria-label="Matches any" className="rule-choices">
      {options.map(option => <label key={option}><input type="checkbox" checked={choices.includes(option)}
        onChange={e => setChoices(e.target.checked ? choices.concat(option) : choices.filter(s => s !== option))}/>{option}</label>)}
      {scan && !patterns.length ? <label>Exact value
        <input aria-label="Exact value" type="text" placeholder="Enter a value to find" maxLength={120}
          value={custom} onChange={e => setCustom(e.target.value)}/>
      </label> : !options.length && <p>No values in the matching rows.</p>}
    </div>}
    <p className="rule-preview" role="status">
      {reversed ? "Minimum must be at or below maximum."
        : !ready && (value && !valid(value) || between && upper && !valid(upper)) ?
          "Use up to " + precision(key, numeric(!valid(value) ? value : upper)) + " decimal places."
        : scan && hostedScreener() ? <strong>{show ? "Shows published values where available" : "Checks published values when applied"}</strong>
        : scan ? <strong>{show ? "Loads as you scroll" : "Checks all eligible listings when applied"}</strong>
        : <>{ready && !show ? <strong>{count} of {rows.length} match</strong> : <strong>{available} of {rows.length} available</strong>}
          {available < rows.length && " · " + (rows.length - available) + " missing"}
          {show && " · Keeps all rows"}</>}
    </p>
    <footer>
      <button className="stock-control" type="button" onClick={onClose}>Cancel</button>
      <button className="stock-control stock-primary" type="submit" disabled={!ready}>{original ? "Save changes" : columnOnly && show ? "Add column" : "Apply"}</button>
    </footer>
  </form>;
}
