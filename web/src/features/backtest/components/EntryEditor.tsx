import { useId, useLayoutEffect, useRef } from "react";
import { ChevronDown, CircleAlert, Plus, X } from "lucide-react";
import Dropdown from "../../../components/Dropdown";
import { money } from "../../../lib/format";
import { entryBudget, validateEntry } from "../entry";
import { entryFrom, sizeOrders, type EntryDraft } from "../useBacktest";
import "./EntryEditor.css";

export const entryLabels = {lump:"Lump sum", dca:"DCA", dip:"Buy the dip", hybrid:"Hybrid"};
const options = (Object.keys(entryLabels) as EntryDraft["mode"][]).map(value => ({value, label:entryLabels[value]}));
const defaultEntry: EntryDraft = {mode:"lump", months:"12", reservePct:"0", tiers:[]};
const cents = (n: number) => Math.round(n * 100);
const isTiered = (mode: EntryDraft["mode"]) => mode === "dip" || mode === "hybrid";

type PlanProps = { entry: EntryDraft; initial: number; prefix: string; change: (next: EntryDraft) => void };

export default function EntryEditor({entry = defaultEntry, initial, prefix, change, expanded, toggle}:
  Omit<PlanProps, "entry"> & {entry?: EntryDraft; expanded: boolean; toggle: () => void}) {
  const id = useId();
  const panel = useRef<HTMLDivElement>(null);
  const { mode, months, reservePct } = entry;
  useLayoutEffect(() => {
    if (expanded) panel.current?.scrollIntoView?.({block:"nearest"});
  }, [expanded, mode]);
  const duration = mode === "dca" || mode === "hybrid" ? " · " + months + " mo" : "";
  const summary = entryLabels[mode] + duration + " · " + Number(reservePct) + "% cash";
  let invalid = false;
  if (!expanded && initial >= 1 && entry !== defaultEntry) {
    try { validateEntry(entryFrom(entry), initial, prefix); }
    catch { invalid = true; }
  }
  return <div className="bt-plan" ref={panel}>
    <button type="button" className="bt-plan-toggle" aria-expanded={expanded} aria-controls={id} onClick={toggle}>
      Entry plan
      {!expanded && (invalid ? <span className="bt-plan-error"><CircleAlert size={13}/>Check plan</span> : <span>{summary}</span>)}
      <ChevronDown size={14} aria-hidden="true"/>
    </button>
    <div id={id} hidden={!expanded}>
      {expanded && <EntryFields entry={entry} initial={initial} prefix={prefix} change={change}/>}
    </div>
  </div>;
}

function EntryFields({entry, initial, prefix, change}: PlanProps) {
  const { mode, reservePct, months, tiers } = entry;
  const tiered = isTiered(mode);
  const scheduled = mode === "dca" || mode === "hybrid";
  const budget = Math.max(0, entryBudget(initial, Number(reservePct)));
  const ordered = tiered ? tiers.reduce((sum, t) => sum + cents(Number(t.amount)), 0) / 100 : 0;
  const remainder = cents(budget - ordered) / 100;
  const monthly = scheduled && Number(months) >= 2 && remainder > 0 ? remainder / Number(months) : null;
  function edit(index: number, patch: Partial<EntryDraft["tiers"][number]>) {
    change({...entry, autoAmounts:entry.autoAmounts && patch.amount === undefined,
      tiers: tiers.map((t,i) => i === index ? {...t, ...patch} : t)});
  }
  function add() {
    const previous = Number(tiers.at(-1)?.drop ?? 0);
    const drop = previous < 95 ? String(Math.min(95, previous + 5)) : "";
    change({...entry, autoAmounts:false, tiers: [...tiers, {drop, amount: mode === "dip" && remainder > 0 ? String(remainder) : ""}]});
  }
  return <div className="bt-entry" role="group" aria-label={prefix + " entry plan"}>
    <div className="bt-entry-grid">
      <Dropdown label="Entry strategy" value={mode} options={options}
        onChange={mode => change(sizeOrders({...entry, mode}, initial))}/>
      <label>Cash reserve
        <span className="bt-percent"><input type="number" min="0" max="99.99" step=".01" inputMode="decimal"
          placeholder="0" value={reservePct} onChange={e => change(sizeOrders({...entry, reservePct:e.target.value}, initial))}/></span>
      </label>
    </div>
    {tiered && <div className="bt-orders">
      <div className="bt-order-head"><span>Drop</span><span>Purchase</span></div>
      {tiers.map((tier,i) => <div className="bt-order" key={i}>
        <span className="bt-percent"><input type="number" min=".01" max="99.99" step=".01" inputMode="decimal"
          aria-label={prefix + " drop " + (i+1)} value={tier.drop} onChange={e => edit(i,{drop:e.target.value})}/></span>
        <span className="bt-money"><input type="number" min=".01" step=".01" inputMode="decimal"
          aria-label={prefix + " purchase " + (i+1)} value={tier.amount} onChange={e => edit(i,{amount:e.target.value})}/></span>
        <button type="button" className="bt-remove" disabled={tiers.length < 2}
          aria-label={"Remove tier " + (i+1) + " from " + prefix}
          onClick={() => change({...entry, autoAmounts:false, tiers:tiers.filter((_,j) => i !== j)})}><X size={15}/></button>
      </div>)}
      <div className="bt-basket-actions">
        <button type="button" onClick={add} disabled={tiers.length >= 10}><Plus size={14}/>Add tier</button>
        {mode === "hybrid" && remainder <= 0 &&
          <button type="button" onClick={() => change(sizeOrders({...entry, tiers:[]}, initial))}>Reset tiers</button>}
        {mode === "dip" && remainder !== 0 && Number(tiers.at(-1)?.amount) + remainder > 0 &&
          <button type="button" onClick={() => edit(tiers.length-1, {
            amount:String(cents(Number(tiers.at(-1)?.amount) + remainder) / 100),
          })}>Balance last tier</button>}
      </div>
    </div>}
    {scheduled && <div className="bt-schedule">
      <label>Months<input type="number" min="2" max="120" step="1" inputMode="numeric" value={months}
        onChange={e => change({...entry, months: e.target.value})}/></label>
      <div>Monthly purchase<strong>{money(monthly)}</strong></div>
    </div>}
    {tiered && (remainder < 0 || (mode === "dip" ? remainder > 0 : remainder === 0)) ?
      <div className="bt-order-gap">{remainder === 0 ? "Leave funds for monthly buys." :
        money(Math.abs(remainder)) + (remainder < 0 ? " over budget" : " left to allocate")}</div> :
      (tiered || Number(reservePct) > 0) && <div className="bt-breakdown">
        {tiered && <span>Dips <b>{money(ordered)}</b></span>}
        {Number(reservePct) > 0 && <span>Reserve <b>{money(initial - budget)}</b></span>}
      </div>}
  </div>;
}
