import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import App from "../../App";

const spx = {
  id: "spx", as_of: "2024-01-09", value: 95,
  history: [
    {date: "2024-01-02", value: 100}, {date: "2024-01-03", value: 80},
    {date: "2024-01-04", value: 90}, {date: "2024-01-05", value: 100},
    {date: "2024-01-08", value: 90}, {date: "2024-01-09", value: 95},
  ],
};

function openCycles(history?: () => Promise<Response>, url = "/?view=cycles", rates?: () => Response) {
  const summary = {
    as_of: "2024-01-09T21:00:00Z", sectors: [], warnings: [],
    indicators: history ? [{...spx, history: spx.history.slice(-3)}] : [spx],
    partial_history: history ? ["spx"] : [],
  };
  const requests = vi.fn(async (path: string) => {
    if (path === "/api/market/summary") return Response.json(summary);
    if (path === "/api/market/history/spx?years=30" && history) return history();
    if (path === "/api/market/history/fedfunds" && rates) return rates();
    return Response.json({}, {status: 404});
  });
  vi.stubGlobal("fetch", requests);
  window.history.replaceState({}, "", url);
  render(<App/>);
  return requests;
}

it("opens old QQQ links on SPX without an asset switch and preserves the search settings", async () => {
  const requests = openCycles(undefined, "/?view=cycles&asset=qqq&period=6M&scope=any&match=2018-11-20");
  expect(await screen.findByRole("heading", {name: "SPX fractals"})).toBeVisible();
  expect(window.location.search).toBe("?view=cycles&period=6M&match=2018-11-20");
  expect(screen.getByRole("button", {name: "6M", pressed: true})).toBeVisible();
  expect(screen.queryByRole("button", {name: /SPX|QQQ|History|Refresh|Retry|Peak comparison/})).toBeNull();
  expect(requests.mock.calls.map(([path]) => path)).not.toContain("/api/market/history/qqq");
});

it.each([
  ["missing", Response.json({}, {status: 404})],
  ["gapped", Response.json({...spx, history: [{date: "2023-12-20", value: 85}, ...spx.history]})],
] as const)("retries a %s SPX history even when the summary timestamp stays the same", async (_, first) => {
  const user = userEvent.setup();
  const history = vi.fn(async () => Response.json(spx))
    .mockResolvedValueOnce(first);
  openCycles(history);
  expect(await screen.findByRole("alert")).toHaveTextContent("SPX history is unavailable");
  expect(screen.queryByRole("region", {name: "Historical pattern search"})).toBeNull();
  await user.click(screen.getByRole("button", {name: "Retry"}));
  expect(await screen.findByRole("region", {name: "Historical pattern search"})).toBeVisible();
  expect(history).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("button", {name: /Refresh|Retry/})).toBeNull();
});

const bars = Array.from({length: 280}, (_, i) => ({
  date: new Date(Date.parse(spx.as_of) - (279 - i) * 86_400_000).toISOString().slice(0, 10),
  value: spx.value, open: 90, low: 85, high: 100,
}));

function currentRates() {
  return Response.json({id: "fedfunds", history: [
    {date: "2023-06-01", value: 5}, {date: "2023-12-01", value: 5.25}, {date: "2024-01-01", value: 4},
  ]});
}

it("reuses current Fed funds on quick visits and refreshes after a market retry", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  const user = userEvent.setup();
  const rates = vi.fn(currentRates);
  const requests = openCycles(async () => Response.json({...spx, history: bars}), undefined, rates);
  expect(await screen.findByRole("button", {name: "Price + rates", pressed: true})).toBeEnabled();
  expect(screen.getByText("Rates rising")).toBeVisible();
  await user.click(screen.getByRole("link", {name: "Market"}));
  await user.click(screen.getByRole("link", {name: "Cycles"}));
  expect(await screen.findByRole("button", {name: "Price + rates", pressed: true})).toBeEnabled();
  expect(rates).toHaveBeenCalledTimes(1);
  await user.click(screen.getByRole("link", {name: "Market"}));
  vi.stubGlobal("fetch", async (path: string) => path === "/api/market/summary" ? Response.json({}, {status: 404}) : requests(path));
  vi.setSystemTime(Date.now() + 5 * 60_000);
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  const retry = await screen.findByRole("button", {name: "Retry"});
  vi.stubGlobal("fetch", requests);
  await user.click(retry);
  await user.click(screen.getByRole("link", {name: "Cycles"}));
  await waitFor(() => expect(rates).toHaveBeenCalledTimes(2));
});

it("rechecks a delayed monthly release while the SPX snapshot stays unchanged", async () => {
  vi.useFakeTimers({toFake: ["Date"]});
  vi.setSystemTime(new Date("2024-01-09T21:00:00Z"));
  const rates = vi.fn(currentRates).mockImplementationOnce(() => Response.json({id: "fedfunds", history: [
    {date: "2023-06-01", value: 5}, {date: "2023-11-01", value: 5.25},
  ]}));
  openCycles(async () => Response.json({...spx, history: bars}), undefined, rates);
  expect(await screen.findByRole("button", {name: "Price only", pressed: true})).toBeEnabled();
  const focusAfter = async (minutes: number) => {
    vi.setSystemTime(Date.now() + minutes * 60_000);
    await act(async () => { window.dispatchEvent(new Event("focus")); });
  };
  await focusAfter(2);
  expect(rates).toHaveBeenCalledTimes(1);
  await focusAfter(3);
  expect(await screen.findByRole("button", {name: "Price + rates", pressed: true})).toBeEnabled();
  await focusAfter(5);
  expect(rates).toHaveBeenCalledTimes(2);
  await focusAfter(10);
  expect(rates).toHaveBeenCalledTimes(3);
});

it("rechecks close-only SPX when returning to Cycles, then reuses the repaired candles", async () => {
  const user = userEvent.setup();
  const closes = bars.map(({date, value}) => ({date, value}));
  const history = vi.fn(async () => Response.json({...spx, history: bars}))
    .mockResolvedValueOnce(Response.json({...spx, history: closes}));
  openCycles(history);
  expect(await screen.findByRole("slider", {name: /matching daily closes only/})).toBeVisible();
  expect(screen.getByRole("button", {name: "Price only", pressed: true})).toBeEnabled();
  expect(screen.getByRole("button", {name: "Price + rates"})).toBeDisabled();
  expect(history).toHaveBeenCalledTimes(1);
  for (let visit = 0; visit < 2; visit++) {
    await user.click(screen.getByRole("link", {name: "Market"}));
    await user.click(screen.getByRole("link", {name: "Cycles"}));
    expect(await screen.findByRole("button", {name: "Compare candlesticks"})).toBeVisible();
    expect(history).toHaveBeenCalledTimes(2);
  }
});

it("requests only the 30-year window and ignores older gaps in an unsliced response", async () => {
  let resolve!: (response: Response) => void;
  const requests = openCycles(() => new Promise<Response>(done => { resolve = done; }));
  await waitFor(() => expect(requests.mock.calls.map(([path]) => path)).toContain("/api/market/history/spx?years=30"));
  expect(screen.getByText("Loading market cycles…")).toBeInTheDocument();
  expect(screen.queryByRole("region", {name: "Historical pattern search"})).toBeNull();
  resolve(Response.json({...spx, history:[{date:"1941-11-13", value:10}, ...spx.history]}));
  const patterns = within(await screen.findByRole("region", {name: "Historical pattern search"}));
  expect(patterns.getByRole("status")).toHaveTextContent("No earlier");
});
