import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { TabCacheProvider } from "../../lib/tabCache";
import Calendar from "../../features/calendar/Calendar";

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2030-10-16T12:00:00Z"));
});

const response = (value: unknown) => ({ ok: true, json: async () => value });
const release = (title: string, date = "2030-10-16", time_et = "08:30") =>
  ({ date, time_et, title, source_url: "https://example.com/" + title });
const earnings = { end_date: "2030-11-14", warnings: [], events: [
  { date: "2030-10-16", symbol: "ABC", company: "Alpha Bank", session: "After close", status: "Estimated" },
] };

it("keeps the last successful schedule and reports when both feeds return an unusable refresh", async () => {
  const user = userEvent.setup();
  let broken = false;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/calendar") return response(broken ? {events:[], unavailable_sources:["BLS"]} : {events:[release("CPI")]});
    return response(broken ? {...earnings, events:[], warnings:["Offline"]} : earnings);
  }));
  render(<Calendar/>);
  await screen.findByText("Alpha Bank");
  broken = true;
  await user.click(screen.getByRole("button", {name:"Refresh calendar"}));
  expect(await screen.findByText(/Showing the last available schedule/)).toBeVisible();
  expect(screen.getByText("CPI")).toBeVisible();
  expect(screen.getByText("Alpha Bank")).toBeVisible();
  broken = false;
  await user.click(screen.getByRole("button", {name:"Refresh calendar"}));
  await waitFor(() => expect(screen.queryByText(/Showing the last available schedule/)).toBeNull());
});

it("shares dates and search across both feeds and retains longer economic coverage", async () => {
  const user = userEvent.setup();
  const calendar = { events: [release("FOMC", undefined, "14:00"), release("GDP"), release("CPI", "2031-01-08")] };
  const load = vi.fn(async (url: string) => response(url === "/api/calendar" ? calendar : earnings));
  vi.stubGlobal("fetch", load);
  render(<Calendar/>);
  const date = await screen.findByRole("button", {name: /October 16, 2030, 1 report · 2 releases/});
  expect(date).toHaveAttribute("aria-pressed", "true");
  const day = within(screen.getByRole("region", {name: /October 16, 2030/}));
  expect(day.getAllByRole("link").map(a => a.querySelector("strong")?.textContent)).toEqual(["GDP", "FOMC", "ABC"]);
  const search = screen.getByRole("searchbox");
  await user.type(search, "alpha");
  expect(screen.getByRole("link")).toHaveTextContent("ABC");
  await user.clear(search);
  await user.type(search, "cpi");
  expect(screen.getByRole("link")).toHaveTextContent("CPI");
  expect(screen.getByRole("button", {name: /January 8, 2031, 1 release/})).toHaveAttribute("aria-pressed", "true");
  await user.click(screen.getByRole("button", {name: "Earnings"}));
  expect(screen.getByRole("link")).toHaveTextContent("ABC");
  await user.click(screen.getByRole("button", {name: "Economic"}));
  expect(screen.getAllByRole("link")).toHaveLength(3);
  expect(screen.queryByText("Alpha Bank")).not.toBeInTheDocument();
  await user.click(screen.getByRole("combobox", {name: "Filter economic releases"}));
  await user.click(screen.getByRole("option", {name: "GDP"}));
  expect(screen.getByRole("link")).toHaveTextContent("GDP");
  await user.click(screen.getByRole("button", {name: "All events"}));
  expect(screen.getByRole("searchbox")).toHaveValue("");
  expect(screen.getAllByRole("link")).toHaveLength(4);
  expect(load).toHaveBeenCalledTimes(2);
});

it.each(["/api/calendar", "/api/earnings"])("keeps the other feed usable when %s fails", async failed => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === failed) throw new Error("offline");
    return response(url === "/api/calendar" ? { events: [release("GDP")] } : earnings);
  }));
  render(<Calendar/>);
  expect(await screen.findByText(/currently unavailable/)).toBeVisible();
  expect(screen.getByRole("link")).toHaveTextContent(failed === "/api/calendar" ? "Alpha Bank" : "GDP");
});

it("reuses recent releases across tab switches, honors refresh and keeps cached dates on failure", async () => {
  const schedule = vi.fn().mockResolvedValueOnce(response({ events: [release("GDP")] }))
    .mockResolvedValueOnce(response({ events: [release("Retail sales")] }))
    .mockRejectedValueOnce(new Error("offline"));
  vi.stubGlobal("fetch", vi.fn((url: string) => url === "/api/calendar" ? schedule() : Promise.resolve(response(earnings))));
  const calendar = <TabCacheProvider><Calendar/></TabCacheProvider>;
  const away = <TabCacheProvider>{null}</TabCacheProvider>;
  const view = render(calendar);
  await screen.findByRole("link", { name: /GDP/ });
  view.rerender(away);
  view.rerender(calendar);
  expect(screen.getByRole("link", { name: /GDP/ })).toBeVisible();
  expect(schedule).toHaveBeenCalledTimes(1);
  const refresh = screen.getByRole("button", { name: "Refresh calendar" });
  await waitFor(() => expect(refresh).toBeEnabled());
  await userEvent.setup().click(refresh);
  expect(await screen.findByRole("link", { name: /Retail sales/ })).toBeVisible();
  view.rerender(away);
  view.rerender(calendar);
  expect(schedule).toHaveBeenCalledTimes(2);
  view.rerender(away);
  vi.setSystemTime(Date.now() + 61_000);
  view.rerender(calendar);
  expect(screen.getByRole("link", { name: /Retail sales/ })).toBeVisible();
  expect(await screen.findByText(/Refresh failed/)).toBeVisible();
  expect(schedule).toHaveBeenCalledTimes(3);
});
