import { expect, it } from "vitest";
import { clearFilters, measure, screenStocks, type Snapshot } from "../features/screener/screen";

const dates = Array.from({length: 64}, (_, i) => new Date(Date.UTC(2026, 0, i + 1)).toISOString().slice(0, 10));
const history = [...Array(42).fill(50), ...Array(19).fill(100), 125, 100, 110];
const stock = {symbol: "ABC", name: "Example", sector: "Energy", history, price: 112, pe: 20, eps_growth: .12};
const snapshot: Snapshot = { dates, as_of: dates.at(-1)!, stale: false, universe_size: 1, rows: [stock] };
const rates = dates.map(date => ({date, value: 3.65}));

it("uses adjusted closes, the starting close and the worst peak-to-trough loss for each window", () => {
  const [row] = measure(snapshot, 1, rates);
  expect(row.price).toBe(112);
  expect(row.history).toHaveLength(22);
  expect(row.change).toBeCloseTo(10);
  expect(row.drawdown).toBeCloseTo(-20);
  expect(row.growth).toBeCloseTo(12);
  expect(measure(snapshot, 2, rates)[0].change).toBeCloseTo(120);
  expect(measure(snapshot, 3, rates)[0].dailyReturns).toHaveLength(63);
});

it("annualizes daily excess returns and leaves Sharpe unavailable without yields", () => {
  const mean = (.25 - .2 + .1) / 21;
  const deviation = Math.sqrt((.25 ** 2 + .2 ** 2 + .1 ** 2 - 21 * mean ** 2) / 20);
  expect(measure(snapshot, 1, rates)[0].sharpe).toBeCloseTo(Math.sqrt(252) * (mean - .0001) / deviation, 9);
  expect(measure(snapshot, 1, [])[0].sharpe).toBeNull();
});

it("combines inclusive limits and uses positive percentages for the maximum loss", () => {
  const rows = measure({...snapshot, rows: [{...stock, price: 112.000003, pe: 20.03}]}, 1, rates);
  const filters = {...clearFilters, price: "112", change: "10", drawdown: "20", growth: "12", pe: "20", sharpe: "0"};
  const run = (patch = {}) => screenStocks(rows, {...filters, ...patch}, {by: "change", ascending: false});
  expect(run()).toHaveLength(1);
  for (const patch of [{price: "111"}, {change: "11"}, {drawdown: "19"}, {growth: "13"}, {pe: "19"}, {sharpe: "99"}]) {
    expect(run(patch)).toEqual([]);
  }
});

it("sorts missing metrics last and excludes them when a corresponding limit is set", () => {
  const [row] = measure(snapshot, 1, rates);
  const rows = [{...row, symbol: "DEF", pe: null, growth: null, sharpe: null}, row];
  for (const by of ["pe", "growth", "sharpe"] as const) {
    for (const ascending of [true, false]) {
      const sort = { by, ascending };
      expect(screenStocks(rows, clearFilters, sort)[0]).toBe(row);
      const filters = {...clearFilters, [by]: by === "pe" ? "50" : "0"};
      expect(screenStocks(rows, filters, sort)).toEqual([row]);
    }
  }
});
