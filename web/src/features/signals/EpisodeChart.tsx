import { useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { ArrowRight, ChevronLeft, ChevronRight } from "lucide-react";
import { holdingPlot, pricePlot } from "./signalPlot";
import { formatDate, signedPct } from "../../lib/format";
import { level, type Observation } from "../../lib/market";
import type { Episode, Outcome } from "./conditions";
import "./EpisodeChart.css";

export const chartYears = 1;
const label = chartYears + "Y";

function HoldingLine({prices, first, last, color}: {
  prices:Observation[]; first:number; last:number; color:string;
}) {
  const {path, baseline} = useMemo(() => holdingPlot(prices, first, last), [prices,first,last]);
  return <svg aria-hidden="true" className={"hc-holding-line " + color} viewBox="0 0 160 44" preserveAspectRatio="none">
    <line x2="160" y1={baseline} y2={baseline} stroke="var(--line-strong)" strokeDasharray="3 3"/>
    <path d={path} stroke="currentColor" fill="none" strokeWidth="1.6" strokeLinejoin="round"
      vectorEffect="non-scaling-stroke"/>
  </svg>;
}

function tone(outcome:Outcome | null) {
  if (!outcome || outcome.excluded) return "hc-omitted";
  return outcome.returnPct > 0 ? "market-up" : outcome.returnPct < 0 ? "market-down" : "hc-flat";
}

type Props = {
  prices:Observation[]; rows:Episode[]; archiveNotice?:ReactNode;
  selected:number; select:(index:number) => void;
};

export default function EpisodeChart({prices, rows, selected, select, archiveNotice}:Props) {
  const id = useId();
  const {pointAt, path, area, ticks, dates} = useMemo(() => pricePlot(prices), [prices]);
  const [preview, setPreview] = useState<Episode>();
  const pressed = useRef<number | undefined>(undefined);
  const active = preview && rows.includes(preview) ? preview : rows[selected];
  const outcome = active.forward[chartYears];
  const activeColor = tone(outcome);
  const entry = pointAt(active.date)!;
  const exit = outcome && pointAt(outcome.date);
  const omitted = !outcome || outcome.excluded;
  const {markers, counts} = useMemo(() => {
    const counts = {"market-up":0, "market-down":0, "hc-flat":0, "hc-omitted":0};
    const markers = rows.map(({date, forward}) => {
      const point = pointAt(date)!;
      const f = forward[chartYears];
      const color = tone(f);
      counts[color]++;
      const status = !f ? "incomplete" : f.excluded ? "overlapping" : label + " return " + signedPct(f.returnPct);
      return {point, color, name:formatDate(date) + ", SPX " + level(point.value, "index") + ", " + status};
    });
    return {markers, counts};
  }, [rows, pointAt]);
  const {"market-up":gains, "market-down":losses, "hc-flat":flat, "hc-omitted":skipped} = counts;

  // Select the nearest point when marker hit boxes overlap.
  function closest(plot:HTMLElement, clientX:number, clientY:number) {
    const {left, top, width, height} = plot.getBoundingClientRect();
    let distance = 13 ** 2, nearest:number | undefined;
    markers.forEach(({point},i) => {
      const dx = clientX - left - point.x * width / 100;
      const dy = clientY - top - point.y * height / 100;
      const squared = dx * dx + dy * dy;
      if (squared < distance) {
        distance = squared;
        nearest = i;
      }
    });
    return nearest;
  }

  // Rows are newest first. Left always moves back in time on the chart.
  function navigate(event:KeyboardEvent<HTMLButtonElement>, index:number) {
    const next = event.key === "ArrowLeft" ? index+1 : event.key === "ArrowRight" ? index-1
      : event.key === "Home" ? rows.length-1 : event.key === "End" ? 0 : null;
    if (next === null) return;
    event.preventDefault();
    if (!rows[next]) return;
    setPreview(undefined);
    select(next);
    const buttons = event.currentTarget.parentElement!.children;
    (buttons[next] as HTMLButtonElement).focus({preventScroll:true});
  }

  return <>
    <div className="hc-chart-meta">
      <div className="hc-legend">
        <span>{label} returns</span>
        <div className="hc-split" aria-hidden="true">
          {gains > 0 && <i className="market-up" style={{flex:gains}}/>}
          {losses > 0 && <i className="market-down" style={{flex:losses}}/>}
          {flat > 0 && <i className="hc-flat" style={{flex:flat}}/>}
          {skipped > 0 && <i className="hc-omitted" style={{flex:skipped}}/>}
        </div>
        <span><i className="market-up"/>{gains} {gains === 1 ? "gain" : "gains"}</span>
        <span><i className="market-down"/>{losses} {losses === 1 ? "loss" : "losses"}</span>
        {!!flat && <span><i className="hc-flat"/>{flat} flat</span>}
        {!!skipped && <span><i className="hc-omitted"/>{skipped} excluded</span>}
      </div>
      {archiveNotice && <span role="status">{archiveNotice}</span>}
    </div>
    <div className="hc-plot">
      <div className="market-chart-layout">
        <div className="market-plot">
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" className={activeColor}>
            <defs>
              <linearGradient id={id+"-fill"} x1="0" x2="0" y1="0" y2="1">
                <stop stopColor="var(--accent)" stopOpacity=".22"/>
                <stop offset="1" stopColor="var(--accent)" stopOpacity=".01"/>
              </linearGradient>
              <path id={id} d={path} className="market-chart-line"/>
              {exit && <clipPath id={id+"-window"}>
                <rect x={entry.x} width={exit.x-entry.x} height="100"/>
              </clipPath>}
            </defs>
            {ticks.map(t => <line key={t.value} x2="100" y1={t.top} y2={t.top} className="market-chart-grid"/>)}
            {dates.map(d => <line key={d.left} y2="100" x1={d.left} x2={d.left} className="market-chart-grid hc-vertical"/>)}
            <g className="chart-series">
              <path d={area} fill={"url(#"+id+"-fill)"}/>
              <line x1={entry.x} x2={entry.x} y1={entry.y} y2="100" stroke="currentColor" opacity=".65"
                vectorEffect="non-scaling-stroke" strokeDasharray="3 3"/>
              <use href={"#"+id}/>
              {exit && <use href={"#"+id} clipPath={"url(#"+id+"-window)"} className="hc-window"/>}
            </g>
          </svg>
          {exit && <i aria-hidden="true" className={"hc-exit " + activeColor}
            style={{left:exit.x+"%", top:exit.y+"%"}}/>}
          <div role="group" aria-label="First matching SPX closes" className="hc-markers"
            data-dense={rows.length > 25}
            onPointerDown={e => {
              // A click rounds coordinates to whole pixels. Preserve the precise hit for nearby dates.
              pressed.current = closest(e.currentTarget, e.clientX, e.clientY);
            }}
            onPointerMove={e => {
              if (e.pointerType !== "mouse" || e.buttons) return;
              const i = closest(e.currentTarget, e.clientX, e.clientY);
              setPreview(i == null ? undefined : rows[i]);
            }}
            onPointerLeave={() => setPreview(undefined)}>
            {markers.map(({point, name, color},i) => <button key={point.date} type="button"
              className={"hc-marker " + color} aria-label={name} aria-pressed={i === selected}
              data-active={rows[i] === active} tabIndex={i === selected ? 0 : -1}
              style={{left:point.x+"%", top:point.y+"%"}}
              onKeyDown={e => navigate(e,i)}
              onClick={e => {
                const hit = e.detail ? pressed.current ?? i : i;
                select(hit);
                if (hit !== i) (e.currentTarget.parentElement!.children[hit] as HTMLButtonElement).focus({preventScroll:true});
              }}/>)}
          </div>
        </div>
        <div className="market-y-labels" aria-hidden="true">
          {ticks.map(t => <span key={t.value} style={{top:t.top+"%"}}>{t.value.toLocaleString("en-US", {maximumFractionDigits:2})}</span>)}
        </div>
      </div>
      <div className="hc-time-axis" aria-hidden="true" data-months={dates[0]?.label.length > 4}>
        {dates.map(d => <span key={d.left} style={{left:d.left+"%"}}>{d.label}</span>)}
        <em>Log</em>
      </div>
    </div>
    <div className="hc-readout">
      <dl aria-label="Selected SPX episode" aria-live="polite" aria-atomic="true">
        <div className="hc-entry">
          <dt><span className="sr-only">First match </span>{formatDate(entry.date)}</dt>
          <dd> {level(entry.value, "index")}</dd>
        </div>
        <div className="hc-close">
          <dt><ArrowRight aria-hidden="true" size={15}/><span className="sr-only">{label} close </span>{exit ? formatDate(exit.date) : "—"}</dt>
          <dd> {level(exit?.value ?? null, "index")}</dd>
        </div>
        <div className="hc-performance">
          <dt>{label} return</dt>
          <dd className={activeColor}>{!outcome ? "Incomplete" : outcome.excluded ? "Overlapping" : signedPct(outcome.returnPct)}
            {exit && !omitted && <HoldingLine prices={prices} first={entry.index} last={exit.index} color={activeColor}/>}
          </dd>
        </div>
        <div><dt>Max drawdown</dt><dd>{omitted ? "—" : signedPct(outcome.drawdown)}</dd></div>
      </dl>
      <div className="hc-step">
        <button type="button" aria-label="Previous episode" disabled={selected === rows.length-1}
          onClick={() => select(selected+1)}><ChevronLeft size={16}/></button>
        <button type="button" aria-label="Next episode" disabled={!selected}
          onClick={() => select(selected-1)}><ChevronRight size={16}/></button>
      </div>
    </div>
  </>;
}
