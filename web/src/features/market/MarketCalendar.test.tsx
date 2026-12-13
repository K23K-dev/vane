import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { TabCacheProvider } from "../../lib/tabCache";
import MarketCalendar from "./MarketCalendar";

afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

it("reuses a recent schedule across tab switches, respects manual revision and revalidates when due", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2030-10-16T12:00:00Z"));
  const schedule = (title: string) => ({ ok: true, json: async () => ({
    events: [{ date: "2030-10-16", time_et: "08:30", title, source_url: "https://example.com" }],
  }) });
  const load = vi.fn().mockResolvedValueOnce(schedule("GDP")).mockResolvedValueOnce(schedule("Retail sales"))
    .mockRejectedValueOnce(new Error("offline"));
  vi.stubGlobal("fetch", load);
  const calendar = (revision: number) => <TabCacheProvider><MarketCalendar revision={revision}/></TabCacheProvider>;
  const away = <TabCacheProvider>{null}</TabCacheProvider>;
  const view = render(calendar(0));
  await screen.findByText("GDP");
  view.rerender(away);
  view.rerender(calendar(0));
  expect(screen.getByText("GDP")).toBeVisible();
  expect(load).toHaveBeenCalledTimes(1);
  view.rerender(calendar(1));
  expect(await screen.findByText("Retail sales")).toBeVisible();
  view.rerender(away);
  vi.setSystemTime(Date.now() + 61_000);
  view.rerender(calendar(1));
  expect(screen.getByText("Retail sales")).toBeVisible();
  expect(await screen.findByText(/Refresh failed/)).toBeVisible();
  expect(load).toHaveBeenCalledTimes(3);
});
