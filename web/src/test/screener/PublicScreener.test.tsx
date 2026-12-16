import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import PublicScreener from "../../features/screener/PublicScreener";

const annual = Array.from({length: 4}, (_, i) => ({
  end: (2022 + i) + "-12-31", year: 2022 + i, filed: (2023 + i) + "-03-01",
  accession: "0000123456-2" + (3+i) + "-000001", revenue: 13254000000, net_income: null, fcf: 4321000, roic: 18,
}));
const first = {
  symbol: "AGC", name: "Alpha Group", cik: 123456, sector: "Industry", industry: "Tools",
  quality: 86, roic: 17.1, margin: 12, growth: 8, net_leverage: 1.1, annual,
};
const data = {as_of: "2026-10-04", source: "SEC", stocks: [
  first,
  {...first, symbol: "BET", name: "Beta", sector: "Tech", quality: 29, roic: 19, growth: 25, annual: annual.slice(1)},
  {...first, symbol: "GM", name: "Gamma", quality: null, roic: null, margin: null, annual: []},
]};
const companies = () => screen.getAllByRole("button", {name: /^View .* details/}).map(b => b.querySelector("strong")?.textContent);
const weekly = (count: number) => ({
  as_of: "2026-12-15", source: "SEC EDGAR · Original 10-K filings",
  stocks: Array.from({length: count}, (_, i) => ({...first, symbol: "CO" + i, cik: i+1})),
});

describe("Public SEC screener", () => {
  beforeEach(() => {
    vi.stubEnv("VITE_HOSTED_RESEARCH", "0");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ok: true, json: async () => data}));
  });
  afterEach(() => { cleanup(); localStorage.clear(); vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

  it("loads the weekly snapshot without downloading the backup", async () => {
    vi.stubEnv("VITE_HOSTED_RESEARCH", "1");
    vi.mocked(fetch).mockResolvedValueOnce({ok: true, json: async () => weekly(400)} as Response);
    render(<PublicScreener/>);
    expect(await screen.findByText(/400 stocks/)).toBeVisible();
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch).toHaveBeenCalledWith("https://k23k-dev.github.io/vane/sec-fundamentals.json",
      expect.objectContaining({credentials: "omit", referrerPolicy: "no-referrer"}));
  });

  it.each(["unreachable", "incomplete"])("uses the local snapshot if Pages is %s", async reason => {
    vi.stubEnv("VITE_HOSTED_RESEARCH", "1");
    if (reason === "unreachable") vi.mocked(fetch).mockRejectedValueOnce(new Error("network"));
    else vi.mocked(fetch).mockResolvedValueOnce({ok: true, json: async () => weekly(399)} as Response);
    render(<PublicScreener/>);
    await screen.findByRole("table");
    expect(companies()).toEqual(["AGC", "BET", "GM"]);
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(fetch).toHaveBeenLastCalledWith("/data/sec-fundamentals.json", expect.anything());
  });

  it("sorts missing metrics last, applies presets and keeps filtering in the browser", async () => {
    const user = userEvent.setup();
    render(<PublicScreener/>);
    await screen.findByRole("table");
    expect(companies()).toEqual(["AGC", "BET", "GM"]);
    await user.click(screen.getByRole("button", {name: "3Y ROIC"}));
    expect(companies()).toEqual(["BET", "AGC", "GM"]);
    await user.click(screen.getByRole("button", {name: "3Y ROIC"}));
    expect(companies()).toEqual(["AGC", "BET", "GM"]);
    await user.click(screen.getByRole("button", {name: /^Growth/}));
    expect(companies()).toEqual(["BET"]);
    await user.click(screen.getByRole("button", {name: /^Cash generators/}));
    expect(companies()).toEqual(["AGC"]);
    await user.click(screen.getByRole("button", {name: "Reset"}));
    await user.click(screen.getByRole("button", {name: "Filters"}));
    await user.type(screen.getByLabelText("Min quality"), "70");
    expect(companies()).toEqual(["AGC"]);
    await user.type(screen.getByRole("searchbox"), "beta");
    expect(screen.getByText("No matches for this screen")).toBeVisible();
    await user.click(screen.getByText("Clear criteria"));
    expect(companies()).toEqual(["BET"]);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch).toHaveBeenCalledWith("/data/sec-fundamentals.json", expect.anything());
  });

  it("shows the original SEC filings and persists watchlist edits", async () => {
    const user = userEvent.setup();
    render(<PublicScreener/>);
    await user.click(await screen.findByRole("button", {name: "View AGC details"}));
    const details = within(screen.getByRole("dialog"));
    expect(details.getAllByText("$13,254,000,000")).toHaveLength(4);
    expect(details.getByRole("link", {name: "SEC filing 2026-03-01"})).toHaveAttribute("href",
      "https://www.sec.gov/Archives/edgar/data/123456/000012345626000001/0000123456-26-000001-index.html");
    await user.click(details.getByRole("button", {name: "Add AGC to watchlist"}));
    await user.click(details.getByRole("button", {name: "Close stock details"}));
    await user.click(screen.getByRole("button", {name: /^Watchlist/}));
    expect(companies()).toEqual(["AGC"]);
    expect(localStorage.getItem("vane.watchlist.v1")).toBe('["AGC"]');
    await user.click(screen.getByRole("button", {name: "Remove AGC from watchlist"}));
    expect(screen.getByText("Your watchlist is empty")).toBeVisible();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("retries a missing dataset without substituting another provider", async () => {
    const user = userEvent.setup();
    vi.mocked(fetch).mockRejectedValueOnce(new Error("network"));
    render(<PublicScreener/>);
    await user.click(await screen.findByRole("button", {name: "Try again"}));
    expect(await screen.findByRole("table")).toBeVisible();
    expect(fetch).toHaveBeenCalledTimes(2);
  });
});
