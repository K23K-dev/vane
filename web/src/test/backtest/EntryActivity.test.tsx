import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { backtest, type EntryPlan } from "../../features/backtest/simulate";
import type { Draft } from "../../features/backtest/useBacktest";
import EntryActivity from "../../features/backtest/components/EntryActivity";

afterEach(cleanup);

function run(plan?: EntryPlan) {
  const settings = {start:"2024-01-30", end:"2024-02-01", rebalance:"never" as const};
  const stock = {name:"Core", holdings:[{symbol:"SPY", weight:100}]};
  const result = backtest({...settings, initial:1000, monthly:0, portfolios:[{...stock, entry:plan}]}, {SPY:[
    {date:"2024-01-30", value:100}, {date:"2024-01-31", value:90}, {date:"2024-02-01", value:96},
  ]}, [{date:"2024-01-30", value:3.66}]);
  const draft: Draft = {...settings, initial:"1000", monthly:"0", portfolios:[{
    name:stock.name, holdings:[{symbol:"SPY", weight:"100"}],
    entry:plan && {mode:plan.mode, reservePct:String(plan.reservePct), months:String(plan.months),
      tiers:plan.tiers.map(tier => ({drop:String(tier.drop), amount:String(tier.amount)}))},
  }]};
  return render(<EntryActivity result={result} draft={draft}/>);
}

it("leaves activity off the page for a lump sum with no reserve", () => {
  run();
  expect(screen.queryByRole("region", {name:"Entry activity"})).toBeNull();
});

it("separates pending buys from a reserve and includes interest in invested amounts", () => {
  run({mode:"hybrid", reservePct:20, months:4, tiers:[{drop:5, amount:100},{drop:15, amount:300}]});
  const panel = screen.getByRole("region", {name:"Entry activity"});
  expect(panel).toHaveTextContent("Orders filled3 / 6");
  expect(panel).toHaveTextContent("Pending$500.00");
  expect(panel).toHaveTextContent("Interest$0.18");
  expect(panel).toHaveTextContent("End cash$700.14");
  fireEvent.click(screen.getByText("Core"));
  const orders = within(screen.getByRole("table", {name:"Core entry orders"}));
  expect(orders.getByRole("row", {name:"Feb 1, 2024 5% dip $100.02"})).toBeVisible();
  expect(orders.getByRole("row", {name:"Feb 1, 2024 DCA $100.02"})).toBeVisible();
  expect(orders.getByRole("row", {name:"Unfilled 15% dip $300.00"})).toBeVisible();
  expect(orders.getByRole("row", {name:"Pending 2 DCA orders $200.00"})).toBeVisible();
});

it("shows interest and cash even when there are no outstanding orders", () => {
  run({mode:"lump", reservePct:30, months:12, tiers:[]});
  expect(screen.getByRole("region", {name:"Entry activity"})).toHaveTextContent("End cash$300.06");
  fireEvent.click(screen.getByText("Core"));
  const orders = within(screen.getByRole("table", {name:"Core entry orders"}));
  expect(orders.getByRole("row", {name:"Jan 30, 2024 Lump sum $700.00"})).toBeVisible();
  expect(orders.getAllByRole("row")).toHaveLength(2);
});
