import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Result, Series } from "../../features/backtest/simulate";
import PortfolioChart, { seriesColor } from "../../features/backtest/components/PortfolioChart";

function series(name: string, balances: number[], drawdowns: number[]): Series {
  return {
    name, balances, drawdowns, totalReturn: 0, cagr: null, maxDrawdown: Math.min(...drawdowns),
    cashBalances: balances.map(() => 0), entrySummary: {fills: [], interest: 0, pending: 0},
    dailyReturns: [], recoveryDays: 0, annual: [],
  };
}

const result: Result = {
  dates: ["2025-01-02", "2025-01-03", "2025-01-06"],
  series: [
    series("Core", [1000, 950, 1100], [0, -5, 0]),
    series("VOO", [1000, 980, 1070], [0, -2, 0]),
  ],
  invested: 1000, warnings: [],
};

afterEach(cleanup);

it("shows idle cash by session and returns to balances after a fully invested run", () => {
  const data = {...result, series: [
    {...result.series[0], cashBalances: [500, 250, 0]},
    result.series[1],
  ]};
  const {rerender} = render(<PortfolioChart result={data}/>);
  fireEvent.click(screen.getByRole("button", {name:"Cash"}));
  const plot = screen.getByRole("slider", {name:"Cash balances"});
  expect(plot).toHaveAttribute("aria-valuetext", "Jan 6, 2025, Core $0.00, VOO $0.00");
  fireEvent.keyDown(plot, {key:"ArrowLeft"});
  expect(plot).toHaveAttribute("aria-valuetext", "Jan 3, 2025, Core $250.00, VOO $0.00");
  rerender(<PortfolioChart result={{...result, series: [data.series[1]]}}/>);
  expect(screen.queryByRole("button", {name:"Cash"})).toBeNull();
  expect(screen.getByRole("button", {name:"Balance", pressed:true})).toBeVisible();
  expect(screen.getByRole("slider", {name:"Portfolio balances"})).toBeVisible();
});

it("tracks the same session for all portfolio readouts and can switch to percentage drawdowns", () => {
  render(<PortfolioChart result={result}/>);
  const plot = screen.getByRole("slider", { name: "Portfolio balances" });
  expect(screen.queryByText("Jan 6, 2025")).toBeNull();
  expect(plot).toHaveAttribute("aria-valuetext", "Jan 6, 2025, Core $1,100.00, VOO $1,070.00");
  fireEvent.keyDown(plot, { key: "ArrowLeft" });
  expect(screen.getByText("Jan 3, 2025")).toBeVisible();
  expect(plot).toHaveAttribute("aria-valuetext", "Jan 3, 2025, Core $950.00, VOO $980.00");
  const drawdown = screen.getByRole("button", { name: "Drawdown" });
  fireEvent.blur(plot, { relatedTarget: drawdown });
  fireEvent.click(drawdown);
  expect(drawdown).toHaveAttribute("aria-pressed", "true");
  expect(plot).toHaveAttribute("aria-valuetext", "Jan 3, 2025, Core -5.00%, VOO -2.00%");
  fireEvent.keyDown(plot, { key: "Home" });
  fireEvent.keyDown(plot, { key: "ArrowLeft" });
  expect(plot).toHaveAttribute("aria-valuenow", "0");
  fireEvent.blur(plot);
  expect(screen.queryByText("Jan 2, 2025")).toBeNull();
  expect(plot).toHaveAttribute("aria-valuenow", "2");
});

it("scrubs to the nearest real trading day across a weekend and leaves touch readouts visible", () => {
  render(<PortfolioChart result={result}/>);
  const plot = screen.getByRole("slider");
  vi.spyOn(plot, "getBoundingClientRect").mockReturnValue(new DOMRect(10, 0, 400, 250));
  function pointer(type: string, pointerType: string) {
    const event = new MouseEvent(type, { clientX: 240, bubbles: true });
    Object.defineProperty(event, "pointerType", { value: pointerType });
    fireEvent(plot, event);
  }
  pointer("pointerdown", "touch");
  expect(plot).toHaveAttribute("aria-valuenow", "1");
  pointer("pointerout", "touch");
  expect(plot).toHaveAttribute("aria-valuenow", "1");
  pointer("pointerout", "mouse");
  expect(plot).toHaveAttribute("aria-valuenow", "2");
});

it("keeps a single flat series finite and uses distinct colors for each portfolio", () => {
  const flat = series("Flat", [2000, 2000, 2000], [0, 0, 0]);
  render(<PortfolioChart result={{...result, series: [flat]}}/>);
  expect(new Set([0, 1, 2].map(seriesColor)).size).toBe(3);
  expect(screen.getByRole("slider").querySelector("polyline")).toHaveAttribute("stroke", seriesColor(0));
  const plot = screen.getByRole("slider");
  expect(plot.innerHTML).not.toMatch(/NaN|Infinity/);
  fireEvent.click(screen.getByRole("button", {name: "Drawdown"}));
  expect(plot.innerHTML).not.toMatch(/NaN|Infinity/);
  expect(screen.getByText("0%")).toBeVisible();
});

it("pages through annual returns in the chart space and keeps partial years identified", () => {
  const annual = Array.from({length: 30}, (_,i) => ({year:1997+i, value:i-1, partial:i===29}));
  const data = {...result, series: result.series.map(s => ({...s,annual}))};
  const {rerender} = render(<PortfolioChart result={data}/>);
  const click = (name: string) => fireEvent.click(screen.getByRole("button",{name}));
  expect(screen.queryByRole("table")).toBeNull();
  click("Annual returns");
  expect(screen.queryByRole("slider")).toBeNull();
  expect(screen.getByRole("table")).toHaveTextContent("2026Partial+28.00%");
  expect(screen.getAllByRole("row")).toHaveLength(13);
  expect(screen.getByRole("button", {name:"Newer"})).toBeDisabled();
  click("Older");
  expect(screen.getByRole("table")).toHaveTextContent("2014+16.00%");
  click("Older");
  expect(screen.getByRole("button", {name:"Older"})).toBeDisabled();
  expect(screen.getByRole("table")).toHaveTextContent("1997-1.00%");
  click("Newer");
  rerender(<PortfolioChart result={{...data, dates:["2026-01-05","2026-05-04","2026-12-11"],
    series:data.series.map(s=>({...s, annual: annual.slice(-1)}))}}/>);
  expect(screen.queryByRole("button", {name:"Older"})).toBeNull();
  expect(screen.getByRole("table")).toHaveTextContent("2026Partial");
  click("Balance");
  expect(screen.getByRole("slider")).toBeVisible();
});
