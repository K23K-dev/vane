import { useId, useMemo, useState, type KeyboardEvent, type PointerEvent } from "react";
import { priceTicks } from "../../charts/axes";
import { changeLabel, displayValue, metrics, observationMonth, period, type MacroSnapshot, type Metric } from "./macroData";

const peers: Partial<Record<Metric, Metric>> = {
  cpi: "core", core: "cpi", treasury10y: "treasury2y", treasury2y: "treasury10y", fedfunds: "treasury2y",
};

function plotData(data: MacroSnapshot, id: Metric, years: number, peer?: Metric) {
  const {series} = data;
  const end = data.latest[id];
  const history = series[id];
  const step = id === "gdp" ? 3 : 1;
  const start = years ? end - 12 * years : history.keys().next().value!;
  const points = [...history].filter(([month]) => month >= start);
  const comparison = peer ? [...series[peer]].filter(([month]) => month >= start && month <= end) : [];
  const values = points.map(([, value]) => value).sort((a, b) => a - b);
  const middle = Math.floor(values.length / 2);
  const median = values.length ? (values[middle] + values[Math.floor((values.length - 1) / 2)]) / 2 : undefined;
  const bars = id === "payrolls" || id === "gdp";
  const threshold = id === "sahm" ? .5 : id === "spread" ? 0 : undefined;
  const peerValues = comparison.map(([, v]) => v);
  const floor = Math.min(values[0] ?? 0, bars ? 0 : threshold ?? Infinity, ...peerValues);
  const ceiling = Math.max(values.at(-1) ?? 1, bars ? 0 : threshold ?? -Infinity, ...peerValues);
  const pad = Math.max((ceiling - floor) * .09, .05);
  const low = floor - pad, high = ceiling + pad;
  const span = Math.max(1, end - start);
  const x = (month: number) => 100 * (month - start) / span;
  const y = (value: number) => 100 * (high - value) / (high - low);
  const ticks = priceTicks(low, high).map(value => ({value, top: y(value)}));
  const intervals = years === 5 || years === 10 ? 5 : 4;
  const times = Array.from({length: intervals + 1}, (_, i) => {
    const month = Math.round(start + span * i / intervals);
    return {label: years === 1 ? period(month) : String(Math.floor(month / 12)), left: 100 * i / intervals};
  });
  const bands: {left: number; width: number}[] = [];
  for (let t = start; t <= end; t++) {
    if (series.recession.get(t) !== 1) continue;
    const left = Math.max(0, x(t - .5));
    while (t < end && series.recession.get(t + 1) === 1) t++;
    bands.push({left, width: Math.min(100, x(t + .5)) - left});
  }
  let line = "", area = "", positive = "", negative = "";
  points.forEach(([month, value], i) => {
    const px = x(month).toFixed(3), py = y(value).toFixed(3);
    // Two paths keep even a century of bars cheap to redraw as the cursor moves.
    if (bars) {
      const bar = "M" + px + "," + y(0).toFixed(3) + "V" + py;
      if (value < 0) negative += bar;
      else positive += bar;
      return;
    }
    // Break both the line and the fill at missing observations.
    const first = points[i - 1]?.[0] !== month - step;
    const last = points[i + 1]?.[0] !== month + step;
    line += (first ? "M" : "L") + px + "," + py;
    if (first && last) line += "h0";
    area += (first ? "M" + px + ",100" : "") + "L" + px + "," + py;
    if (last) area += "L" + px + ",100Z";
  });
  const peerLine = comparison.map(([month, value], i) =>
    (comparison[i - 1]?.[0] === month - 1 ? "L" : "M") + x(month).toFixed(3) + "," + y(value).toFixed(3) + "h0").join("");
  const barWidth = Math.min(4, 70 * step / span);
  return {history, start, end, step, points, x, y, bars, threshold, ticks, times, bands, line, area, median,
    positive, negative, barWidth, peerLine, min: values[0], max: values.at(-1)!};
}

type Props = {
  data: MacroSnapshot; id: Metric; years: number;
  hover: number | null; select: (month: number | null) => void;
};

export default function MacroChart({data, id, years, hover, select}: Props) {
  const gradient = useId();
  const [shade, setShade] = useState(true);
  const [compare, setCompare] = useState(true);
  const peer = peers[id];
  const plot = useMemo(() => plotData(data, id, years, compare ? peer : undefined), [data, id, years, compare, peer]);
  const {history, start, end, step, points, x, y, bars, threshold} = plot;
  if (!points.length) return <p role="status">No readings for this period.</p>;
  const latest = points[points.length - 1][0];
  const quarterly = step === 3;
  const month = observationMonth(id, hover ?? latest);
  const current = history.get(month);
  const stamp = period(month, quarterly);
  const visible = month >= start && month <= end;
  const label = metrics[id];
  const value = displayValue(id, current);
  const previous = history.get(month - step);
  const delta = changeLabel(id, current, previous);
  const peerValue = peer && data.series[peer].get(month);
  const marker = current != null && plot.max !== plot.min ? (current - plot.min) / (plot.max - plot.min) * 100 : undefined;
  const unit = years ? years + "Y" : "All";

  function point(event: PointerEvent<HTMLDivElement>) {
    const {left, width} = event.currentTarget.getBoundingClientRect();
    if (!width) return;
    const ratio = Math.max(0, Math.min(1, (event.clientX - left) / width));
    select(start + step * Math.round((end - start) * ratio / step));
  }
  function move(event: KeyboardEvent) {
    const first = points[0][0];
    let next: number;
    switch (event.key) {
      case "ArrowLeft": case "ArrowDown": next = month - step; break;
      case "ArrowRight": case "ArrowUp": next = month + step; break;
      case "Home": next = first; break;
      case "End": next = latest; break;
      case "Escape": select(null); return;
      default: return;
    }
    event.preventDefault();
    select(Math.max(first, Math.min(latest, next)));
  }
  return <>
    <div className="macro-reading">
      <strong>{value}</strong>
      {delta && <span className="macro-delta" title={"Change from previous " + (quarterly ? "quarter" : "month")}>
        {delta} {quarterly ? "QoQ" : "MoM"}
      </span>}
      <span>{stamp}</span>
    </div>
    <div className="macro-guides">
      <span><i/>{label[1]}</span>
      {peer && <button type="button" className="macro-peer" aria-label={"Compare with " + metrics[peer][0]}
        aria-pressed={compare} onClick={() => setCompare(!compare)}>
        <i/>{metrics[peer][0]} {compare && <strong>{displayValue(peer, peerValue)}</strong>}
      </button>}
      <button type="button" className="macro-recessions" aria-pressed={shade}
        onClick={() => setShade(!shade)}><i aria-hidden="true"/>Recessions</button>
    </div>
    <div className="macro-plot">
      <div className="macro-surface" role="slider" tabIndex={0} aria-label={label[0] + " history"}
        aria-valuemin={0} aria-valuemax={end - start} aria-valuenow={Math.max(0, month - start)}
        aria-valuetext={stamp + ", " + (current == null ? "no reading" : value)}
        onPointerDown={point} onPointerMove={point} onKeyDown={move} onBlur={() => select(null)}
        onPointerCancel={() => select(null)}
        onPointerLeave={e => { if (e.pointerType !== "touch") select(null); }}>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <defs><linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1">
            <stop stopColor="var(--chart-color)" stopOpacity=".22"/>
            <stop offset="1" stopColor="var(--chart-color)" stopOpacity=".01"/>
          </linearGradient></defs>
          {shade && plot.bands.map(b => <rect className="macro-band" key={b.left} x={b.left} width={b.width} height="100"/>)}
          {plot.ticks.map(tick => <line className="market-chart-grid" key={tick.value} x2="100" y1={tick.top} y2={tick.top}/>)}
          {threshold != null && <line className="macro-threshold" x2="100" y1={y(threshold)} y2={y(threshold)}/>}
          <g key={id + unit} className="chart-series">
            {bars ? <g strokeWidth={plot.barWidth}>
              <path d={plot.positive} stroke="var(--chart-color)"/>
              <path d={plot.negative} stroke="var(--sale)"/>
            </g> :
              <><path fill={`url(#${gradient})`} d={plot.area}/><path className="market-chart-line" d={plot.line}/></>}
            {plot.peerLine && <path className="market-chart-line macro-peer-line" d={plot.peerLine}/>}
          </g>
        </svg>
        {hover != null && visible && <div className="market-cursor" aria-hidden="true">
          <i className="market-crosshair" style={{left: x(month) + "%"}}/>
          <time style={{left: `clamp(7.5ch, ${x(month)}%, 100% - 7.5ch)`}}>{stamp}</time>
        </div>}
        {!bars && visible && current != null && <i className="market-point" style={{left: x(month) + "%", top: y(current) + "%"}}/>}
        {compare && visible && peerValue != null && <i className="market-point macro-peer-dot" style={{left: x(month) + "%", top: y(peerValue) + "%"}}/>}
      </div>
      <div className="market-y-labels" aria-hidden="true">{plot.ticks.map(({value, top}) =>
        <span key={value} style={{top: top + "%"}}>{displayValue(id, value, true)}</span>
      )}</div>
      <div className="macro-times" aria-hidden="true">{plot.times.map(({label, left}) =>
        <span key={left} style={{left: left + "%"}}>{label}</span>
      )}</div>
    </div>
    <dl className="market-context">
      <div><dt>Previous {quarterly ? "quarter" : "month"}</dt><dd>{displayValue(id, previous)}</dd></div>
      <div><dt>Year ago</dt><dd>{displayValue(id, history.get(month - 12))}</dd></div>
      <div>{threshold == null ? <><dt>{years ? unit : "Historical"} median</dt><dd>{displayValue(id, plot.median)}</dd></>
        : <><dt>{id === "sahm" ? "Rule threshold" : "Inversion below"}</dt><dd>{displayValue(id, threshold)}</dd></>}</div>
    </dl>
    <div className="macro-range">
      <span>{years ? unit : "Historical"} range</span>
      <strong>{displayValue(id, plot.min)}</strong>
      <div>{marker != null && <i style={{left: marker + "%"}}/>}</div>
      <strong>{displayValue(id, plot.max)}</strong>
    </div>
  </>;
}
