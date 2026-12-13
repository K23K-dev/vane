import { dateTicks, logPriceTicks, priceTicks } from "../../charts/axes";
import type { Observation } from "../../lib/market";
import { hasSessionGap } from "../../charts/equitySessions";

function timeAxis(start:number, end:number) {
  const first = new Date(start).getUTCFullYear();
  const last = new Date(end).getUTCFullYear();
  const span = last - first;
  if (span < 10) return dateTicks(start, end);
  const step = span > 40 ? 10 : span > 16 ? 5 : 2;
  // Keep the true coverage visible even when the first round year is several years in.
  const dates = [{label:String(first), left:0}];
  for (let year = Math.ceil(first / step) * step; year < last; year += step) {
    const left = 100 * (Date.UTC(year, 0, 1) - start) / (end - start);
    if (left >= 9 && left <= 91) dates.push({label:String(year),left});
  }
  dates.push({label:String(last), left:100});
  return dates;
}

function priceAxis(low:number, high:number) {
  if (high / low < 4) return priceTicks(low, high);
  if (high / low > 64) return logPriceTicks(low, high);
  const ticks = [];
  for (let tick = 100 * 2 ** Math.ceil(Math.log2(low / 100)); tick <= high * 1.045; tick *= 2) {
    ticks.push(tick);
  }
  return ticks;
}

export function pricePlot(prices:Observation[]) {
  const times = prices.map(p => Date.parse(p.date));
  const start = times[0], end = times[times.length - 1];
  const values = prices.map(p => p.value);
  const low = Math.min(...values), high = Math.max(...values);
  const range = Math.log(high / low);
  const y = (v:number) => range ? 94 - 88 * Math.log(v / low) / range : 50;
  const byDate = new Map<string, {x:number; y:number; index:number; date:string; value:number}>();
  const parts:string[] = [], areas:string[] = [];
  let path = "", left = 0;
  // One coordinate system for the line and the clickable closes. Never fill across a gap.
  prices.forEach(({date,value}, index) => {
    const x = end === start ? 50 : 100 * (times[index] - start) / (end - start);
    const top = y(value);
    byDate.set(date, {x, y:top, index, date, value});
    if (!path) left = x;
    path += (path ? "L" : "M") + x.toFixed(4) + "," + top.toFixed(3);
    if (index === prices.length - 1 || hasSessionGap(times[index], times[index + 1])) {
      parts.push(path);
      areas.push(path + "V100H" + left + "Z");
      path = "";
    }
  });
  return {byDate, path:parts.join(""), area:areas.join(""), dates:timeAxis(start,end),
    ticks:priceAxis(low,high).map(value => ({value, top:y(value)}))};
}

// Show the entire holding window at its own scale, including both actual closes.
export function holdingPlot(prices:Observation[], first:number, last:number) {
  const window = prices.slice(first, last + 1);
  const values = window.map(p => p.value);
  const low = Math.min(...values), high = Math.max(...values);
  const y = (value:number) => high === low ? 22 : 40 - 36 * (value - low) / (high - low);
  const start = Date.parse(window[0].date);
  const span = Date.parse(window[window.length - 1].date) - start;
  const path = window.map((p,i) => (i ? "L" : "M")
    + (160 * (Date.parse(p.date) - start) / (span || 1)).toFixed(2) + "," + y(p.value).toFixed(2)).join("");
  return {path, baseline:y(values[0])};
}
