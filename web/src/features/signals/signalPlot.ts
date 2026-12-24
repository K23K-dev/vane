import { firstAtOrAfter, timeAxis, priceAxis } from "../../charts/axes";
import type { Observation } from "../../lib/market";
import { hasSessionGap } from "../../charts/equitySessions";

export function pricePlot(prices:Observation[]) {
  const times = prices.map(p => Date.parse(p.date));
  const start = times[0], end = times[times.length - 1];
  const values = prices.map(p => p.value);
  const low = Math.min(...values), high = Math.max(...values);
  const range = Math.log(high / low);
  const y = (v:number) => range ? 94 - 88 * Math.log(v / low) / range : 50;
  const x = (index:number) => end === start ? 50 : 100 * (times[index] - start) / (end - start);
  // Only matching sessions and their exits need marker coordinates.
  function pointAt(date:string) {
    const index = firstAtOrAfter(times, Date.parse(date));
    if (prices[index]?.date !== date) return;
    const {value} = prices[index];
    return {x:x(index), y:y(value), index, date, value};
  }
  const parts:string[] = [], areas:string[] = [];
  let path = "", left = 0;
  // One coordinate system for the line and the clickable closes. Never fill across a gap.
  prices.forEach(({value}, index) => {
    const position = x(index);
    if (!path) left = position;
    path += (path ? "L" : "M") + position.toFixed(4) + "," + y(value).toFixed(3);
    if (index === prices.length - 1 || hasSessionGap(times[index], times[index + 1])) {
      parts.push(path);
      areas.push(path + "V100H" + left + "Z");
      path = "";
    }
  });
  return {pointAt, path:parts.join(""), area:areas.join(""), dates:timeAxis(start,end),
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
