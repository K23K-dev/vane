import { expect, it } from "vitest";
import { holdingPlot, pricePlot } from "../../features/signals/signalPlot";

it("uses the same date and logarithmic price scale for markers, line and axes", () => {
  const prices = [
    {date:"2024-03-01", value:50},
    {date:"2024-03-04", value:100},
    {date:"2024-03-05", value:200},
  ];
  const plot = pricePlot(prices);
  const monday = plot.pointAt("2024-03-04")!;
  expect(plot.pointAt("2024-03-03")).toBeUndefined();
  expect(monday).toMatchObject({x:75, y:50, index:1, value:100});
  expect(plot.path).toContain("L75.0000,50.000");
  expect(plot.ticks).toContainEqual({value:100, top:monday.y});
});

it("breaks the line and fill across gaps and places years on calendar boundaries", () => {
  const plot = pricePlot([
    {date:"1993-01-29", value:44},
    {date:"2000-01-01", value:140},
    {date:"2000-01-03", value:145},
    {date:"2026-03-19", value:700},
  ]);
  expect(plot.path.match(/M/g)).toHaveLength(3);
  expect(plot.area.match(/Z/g)).toHaveLength(3);
  const tick = plot.dates.find(d => d.label === "2000");
  expect(tick?.left).toBeCloseTo(plot.pointAt("2000-01-01")!.x);
});

it.each(["1928-01-03", "1986-01-02", "1993-01-29", "2020-04-01"])(
  "labels the first and last years of history from %s without crowding the edges", start => {
    const {dates, ticks} = pricePlot([
      {date:start, value:4.4},
      {date:"2026-12-11", value:7000},
    ]);
    expect(dates[0]).toEqual({label:start.slice(0,4), left:0});
    expect(dates.at(-1)).toEqual({label:"2026", left:100});
    expect(dates.slice(1).every((tick,i) => tick.left - dates[i].left >= 9)).toBe(true);
    expect(ticks.some(t => t.value === 1000)).toBe(true);
    expect(ticks.every(t => t.top > 0 && t.top < 100)).toBe(true);
  },
);

it("limits the holding line to the actual closes and marks the starting price", () => {
  const prices = [
    {date:"2024-02-29", value:800},
    {date:"2024-03-01", value:100},
    {date:"2024-03-04", value:90},
    {date:"2024-03-05", value:110},
    {date:"2024-03-06", value:10},
  ];
  expect(holdingPlot(prices, 1, 3)).toEqual({baseline:22, path:"M0.00,22.00L120.00,40.00L160.00,4.00"});
});

it("keeps a single observation centered without invalid coordinates", () => {
  const prices = [{date:"2024-02-29", value:100}];
  const plot = pricePlot(prices);
  expect(plot.pointAt(prices[0].date)).toMatchObject({x:50, y:50});
  expect(plot.area).not.toMatch(/NaN|Infinity/);
  expect(holdingPlot(prices, 0, 0)).toEqual({baseline:22, path:"M0.00,22.00"});
});
