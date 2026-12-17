import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import App from "../../App";

const spx = {
  id: "spx", as_of: "2024-01-09", value: 95,
  history: [
    {date: "2024-01-02", value: 100}, {date: "2024-01-03", value: 80},
    {date: "2024-01-04", value: 90}, {date: "2024-01-05", value: 100},
    {date: "2024-01-08", value: 90}, {date: "2024-01-09", value: 95},
  ],
};

function openCycles(history?: () => Promise<Response>, url = "/?view=cycles") {
  const summary = {
    as_of: "2024-01-09T21:00:00Z", sectors: [], warnings: [],
    indicators: history ? [{...spx, history: spx.history.slice(-3)}] : [spx],
    partial_history: history ? ["spx"] : [],
  };
  const requests = vi.fn(async (path: string) => {
    if (path === "/api/market/summary") return Response.json(summary);
    if (path === "/api/market/history/spx" && history) return history();
    return Response.json({}, {status: 404});
  });
  vi.stubGlobal("fetch", requests);
  window.history.replaceState({}, "", url);
  render(<App/>);
  return requests;
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  window.history.replaceState({}, "", "/");
});

it("opens old QQQ links on SPX without an asset switch and preserves the search settings", async () => {
  const requests = openCycles(undefined, "/?view=cycles&asset=qqq&period=6M&scope=any&match=2018-11-20");
  expect(await screen.findByRole("heading", {name: "SPX fractals"})).toBeVisible();
  expect(window.location.search).toBe("?view=cycles&period=6M&match=2018-11-20");
  expect(screen.getByRole("button", {name: "6M", pressed: true})).toBeVisible();
  expect(screen.queryByRole("button", {name: /SPX|QQQ|History|Refresh|Retry|Peak comparison/})).toBeNull();
  expect(requests.mock.calls.map(([path]) => path)).not.toContain("/api/market/history/qqq");
});

it("retries an unavailable SPX history", async () => {
  const user = userEvent.setup();
  const history = vi.fn(async () => Response.json(spx))
    .mockResolvedValueOnce(Response.json({}, {status: 404}));
  openCycles(history);
  expect(await screen.findByRole("alert")).toHaveTextContent("Full SPX history is unavailable");
  expect(screen.queryByRole("region", {name: "Historical pattern search"})).toBeNull();
  await user.click(screen.getByRole("button", {name: "Retry"}));
  expect(await screen.findByRole("region", {name: "Historical pattern search"})).toBeVisible();
  expect(history).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("button", {name: /Refresh|Retry/})).toBeNull();
});

it("waits for the full series before searching historical windows", async () => {
  let resolve!: (response: Response) => void;
  const requests = openCycles(() => new Promise<Response>(done => { resolve = done; }));
  await waitFor(() => expect(requests.mock.calls.map(([path]) => path)).toContain("/api/market/history/spx"));
  expect(screen.getByText("Loading market cycles…")).toBeInTheDocument();
  expect(screen.queryByRole("region", {name: "Historical pattern search"})).toBeNull();
  resolve(Response.json(spx));
  const patterns = within(await screen.findByRole("region", {name: "Historical pattern search"}));
  expect(patterns.getByRole("status")).toHaveTextContent("No earlier");
});
