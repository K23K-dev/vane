import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import App from "../../App";
import ConditionResults from "../../features/signals/ConditionResults";
import { analyzeConditions, type Rule } from "../../features/signals/conditions";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  window.history.replaceState({}, "", "/");
});

function install(fail = "", waits: Record<string, Promise<void>> = {}) {
  const history = Array.from({length: 1100}, (_,i) => ({
    date:new Date(Date.UTC(2020,0,1 + i + 2 * Math.floor((i+2)/5))).toISOString().slice(0,10),
    value: i === 300 || i === 330 || i === 331 ? 80 : 100,
  }));
  const series = ["spy","spx","vix","cape"].map(id => ({
    id, label:id, unit:id === "spy" ? "usd" : "index", value:100, change:0, change_pct:0, source:"Test",
    as_of:history.at(-1)!.date, source_url:"https://example.com",
    history:id === "spx" ? [{date:"1987-10-19",value:224.84}, ...history] : history,
  }));
  const request = vi.fn(async (url:string) => {
    if (url === "/api/market/summary") return {ok:true,json:async () => ({
      as_of:"2026-12-01", indicators:series.map(s => ({...s,history:s.history.slice(-28)})),
      sectors:[], warnings:[],partial_history:series.map(s => s.id),
    })};
    const wait = waits[url.split("/").at(-1)!];
    if (wait) await wait;
    if (url === "/api/market/history/vxo") return {ok:fail !== "vxo",json:async () => ({
      id:"vxo", history:[{date:"1987-10-19", value:150.19}],
    })};
    const item = series.find(s => url.endsWith("/"+s.id));
    return {ok:!!item && item.id !== fail,json:async () => item};
  });
  vi.stubGlobal("fetch",request);
  return request;
}

it("shares Market data with Signals and keeps filters across tabs and legacy history entries", async () => {
  const request = install();
  render(<App/>);
  await screen.findByRole("img",{name:/spy history/});
  const loaded = () => request.mock.calls.map(([url]) => url).filter(s => s.includes("/history/"));
  expect(loaded()).toEqual(["/api/market/history/spy"]);
  const nav = within(screen.getByRole("navigation",{name:"Primary navigation"}));
  const signals = nav.getByRole("link",{name:"Signals"});
  expect(signals).toHaveAttribute("href","/?view=signals");
  fireEvent.click(signals);
  const summary = within(await screen.findByRole("region",{name:"SPX forward returns"}));
  expect(window.location.search).toBe("?view=signals");
  expect(nav.getByRole("link",{current:"page"})).toHaveAccessibleName("Signals");
  expect(summary.getByText("episodes").parentElement).toHaveTextContent("2 episodes");
  expect(summary.getByText("from 3 matching sessions")).toBeInTheDocument();
  expect(loaded()).toEqual(["/api/market/history/spy","/api/market/history/spx","/api/market/history/vix","/api/market/history/vxo"]);
  expect(screen.getByText("1 overlapping")).toBeVisible();
  fireEvent.click(screen.getByRole("button",{name:"Show all"}));
  expect(screen.getByText("Overlap")).toBeVisible();
  fireEvent.click(screen.getByLabelText("Exclude overlapping periods"));
  expect(screen.getByText("2 included")).toBeVisible();
  fireEvent.click(screen.getByLabelText("Shiller P/E"));
  await screen.findByRole("table",{name:"SPX outcomes by holding period"});
  expect(loaded().at(-1)).toBe("/api/market/history/cape");
  fireEvent.change(screen.getByLabelText("VIX threshold"),{target:{value:"150"}});
  expect(screen.getByText(/No matches/)).toBeVisible();
  fireEvent.click(nav.getByRole("link",{name:"Market"}));
  expect(window.location.search).toBe("");
  expect(nav.getByRole("link",{current:"page"})).toHaveAccessibleName("Market");
  fireEvent.click(signals);
  expect(await screen.findByLabelText("VIX threshold")).toHaveValue(150);
  expect(screen.getByLabelText("Shiller P/E")).toBeChecked();
  expect(screen.getByLabelText("Exclude overlapping periods")).not.toBeChecked();
  fireEvent.change(screen.getByLabelText("SPX drawdown threshold"),{target:{value:"-9"}});
  expect(screen.getByRole("alert")).toHaveTextContent(/decline/);
  fireEvent.click(screen.getByRole("button",{name:"Reset"}));
  fireEvent.click(nav.getByRole("link",{name:"Market"}));
  window.history.pushState({}, "", "/?view=market&study=conditions");
  const length = window.history.length;
  act(() => { window.dispatchEvent(new PopStateEvent("popstate")); });
  expect(await screen.findByRole("region",{name:"SPX forward returns"})).toBeVisible();
  expect(window.history.length).toBe(length);
  expect(window.location.search).toBe("?view=signals");
  expect(nav.getByRole("link",{current:"page"})).toHaveAccessibleName("Signals");
  expect(loaded()).toHaveLength(5);
  expect(request.mock.calls.filter(([url]) => url === "/api/market/summary")).toHaveLength(1);
});

it("applies dip presets to the editable filters and keeps the comparison settings", async () => {
  const fetch = install();
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  await screen.findByRole("region", {name:"SPX historical matches"});
  const menu = screen.getByRole("combobox", {name:"Signal preset"});
  const select = (name:string) => {
    fireEvent.click(menu);
    fireEvent.click(screen.getByRole("option", {name}));
  };
  const drop = screen.getByLabelText("SPX drawdown threshold");
  const overlap = screen.getByLabelText("Exclude overlapping periods");
  expect(menu).toHaveTextContent("10% dip + VIX > 25");
  fireEvent.click(screen.getByRole("button", {name:"6M"}));
  fireEvent.click(overlap);
  for (const size of [5, 10, 15]) {
    select(size + "% dip");
    expect(drop).toHaveValue(size);
    expect(screen.getByLabelText("VIX")).not.toBeChecked();
    expect(screen.queryByLabelText("VIX threshold")).toBeNull();
  }
  select("15% dip + VIX > 30");
  expect(drop).toHaveValue(15);
  expect(screen.getByLabelText("VIX threshold")).toHaveValue(30);
  expect(screen.getByRole("button", {name:"6M"})).toHaveAttribute("aria-pressed","true");
  expect(overlap).not.toBeChecked();
  expect(fetch.mock.calls).toHaveLength(4);
  fireEvent.change(drop, {target:{value:"10"}});
  expect(menu).toHaveTextContent("Custom filters");
  fireEvent.change(screen.getByLabelText("VIX threshold"), {target:{value:"25"}});
  expect(menu).toHaveTextContent("10% dip + VIX > 25");
  fireEvent.click(screen.getByRole("button",{name:"Reset"}));
  expect(overlap).toBeChecked();
});

it("shows sizes on presets and VIX variants and leaves custom filters unlabelled", async () => {
  install();
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  await screen.findByRole("region", {name:"SPX historical matches"});
  const menu = screen.getByRole("combobox", {name:"Signal preset"});
  expect(menu).toHaveAccessibleDescription("Regular add");
  fireEvent.click(menu);
  const sizes = ["Small add", "Regular add", "Regular add", "Larger add", "Larger add"];
  const options = screen.getAllByRole("option");
  expect(options).toHaveLength(sizes.length);
  options.forEach((option,i) => expect(option).toHaveAccessibleDescription(sizes[i]));
  fireEvent.click(options[4]);
  expect(menu).toHaveAccessibleDescription("Larger add");
  fireEvent.change(screen.getByLabelText("SPX drawdown threshold"), {target:{value:"12"}});
  expect(menu).toHaveTextContent("Custom filters");
  expect(menu).not.toHaveAttribute("aria-describedby");
});

it("restores custom conditions after trying presets and switching tabs", async () => {
  const request = install();
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  await screen.findByRole("region", {name:"SPX historical matches"});
  function select(name:string) {
    fireEvent.click(screen.getByRole("combobox", {name:"Signal preset"}));
    fireEvent.click(screen.getByRole("option", {name}));
  }
  fireEvent.click(screen.getByRole("combobox",{name:"SPX drawdown direction"}));
  fireEvent.click(screen.getByRole("option",{name:"Down less than"}));
  fireEvent.click(screen.getByLabelText("Shiller P/E"));
  fireEvent.change(screen.getByLabelText("Shiller P/E threshold"),{target:{value:"150"}});
  await screen.findByText(/No matches/);
  fireEvent.click(screen.getByRole("link",{name:"Market"}));
  const signals = within(await screen.findByRole("region", {name:"SPX dip signals"}));
  fireEvent.click(signals.getByRole("button", {name:/^15% dip \+ VIX > 30/}));
  expect(await screen.findByRole("combobox", {name:"Signal preset"})).toHaveTextContent("15% dip + VIX > 30");
  expect(window.location.search).toBe("?view=signals");
  expect(screen.getByRole("combobox",{name:"SPX drawdown direction"})).toHaveTextContent("Down more than");
  expect(screen.getByLabelText("Shiller P/E")).not.toBeChecked();
  expect(screen.getByRole("region", {name:"SPX historical matches"})).toBeVisible();
  select("5% dip");
  fireEvent.click(screen.getByRole("link",{name:"Market"}));
  fireEvent.click(screen.getByRole("link",{name:"Signals"}));
  expect(await screen.findByRole("combobox", {name:"Signal preset"})).toHaveTextContent("5% dip");
  fireEvent.click(screen.getByRole("button", {name:"6M"}));
  select("15% dip + VIX > 30");
  expect(screen.getByRole("button", {name:"6M"})).toHaveAttribute("aria-pressed","true");
  select("Custom filters");
  expect(screen.getByLabelText("Shiller P/E")).toBeChecked();
  expect(screen.getByLabelText("Shiller P/E threshold")).toHaveValue(150);
  expect(screen.getByRole("combobox",{name:"SPX drawdown direction"})).toHaveTextContent("Down less than");
  expect(request.mock.calls.filter(([url]) => url.includes("/history/"))).toHaveLength(5);
});

it("expresses drawdowns as positive drops, and shows valuation in context", async () => {
  const fetch = install();
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  const controls = within(await screen.findByRole("region",{name:"Market conditions"}));
  expect(screen.getByRole("heading",{name:"Market signals"})).toBeVisible();
  expect(screen.getByRole("link",{name:"Signals",current:"page"})).toBeVisible();
  await screen.findByText("from 3 matching sessions");
  expect(fetch.mock.calls.map(([url]) => url).sort()).toEqual([
    "/api/market/history/spx", "/api/market/history/vix", "/api/market/history/vxo", "/api/market/summary",
  ]);
  const threshold = controls.getByLabelText("SPX drawdown threshold");
  const direction = controls.getByRole("combobox",{name:"SPX drawdown direction"});
  expect(direction).toHaveTextContent("Down more than");
  expect(threshold).toHaveValue(10);
  expect(threshold).toHaveAccessibleDescription(/highest close in 52 weeks/);
  fireEvent.change(threshold,{target:{value:"20"}});
  expect(screen.getByText(/No matches/)).toBeVisible();
  expect(controls.getByText("0% of days")).toBeVisible();
  fireEvent.click(direction);
  fireEvent.click(screen.getByRole("option",{name:"Down less than"}));
  expect(screen.getByText(/from .* matching sessions/)).toBeVisible();
  expect(controls.getByText(/99\.6% of days/)).toBeVisible();
  expect(controls.queryByRole("note")).toBeNull();
  expect(controls.getByText(/SPX’s drop from its highest close/)).not.toBeVisible();
  expect(controls.getByText(/Expected S&P 500 volatility/)).not.toBeVisible();
  fireEvent.click(controls.getByLabelText("Shiller P/E"));
  const valuation = within(await controls.findByLabelText("Shiller P/E historical readings"));
  expect(controls.getByText(/The S&P 500 price divided/)).not.toBeVisible();
  expect(valuation.getByText("Cheaper")).toBeVisible();
  expect(valuation.getByText("Pricier")).toBeVisible();
  fireEvent.change(threshold,{target:{value:""}});
  expect(valuation.getByText("Median")).toBeVisible();
  expect(screen.queryByRole("region",{name:"SPX forward returns"})).toBeNull();
  fireEvent.click(controls.getByRole("button",{name:"Reset"}));
  expect(threshold).toHaveValue(10);
  expect(direction).toHaveTextContent("Down more than");
  expect(screen.getByText("from 3 matching sessions")).toBeVisible();
  expect(fetch.mock.calls.filter(([url]) => url.includes("/history/"))).toHaveLength(4);
});

it("never substitutes summary points for missing full histories and can drop an unavailable filter", async () => {
  install("vix");
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  await screen.findByText(/History unavailable for VIX/);
  expect(screen.queryByRole("table",{name:"SPX outcomes by holding period"})).toBeNull();
  fireEvent.click(screen.getByLabelText("VIX"));
  expect(await screen.findByRole("region",{name:"SPX forward returns"})).toBeVisible();
  fireEvent.click(screen.getByLabelText("SPX drawdown"));
  expect(screen.getByText("Select at least one condition.")).toBeVisible();
});

it("does not fall back to SPY when the SPX history is missing", async () => {
  const request = install("spx");
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  expect(await screen.findByText(/SPX history is unavailable/)).toBeVisible();
  expect(screen.queryByRole("region",{name:"SPX forward returns"})).toBeNull();
  expect(request.mock.calls.some(([url]) => url.endsWith("/spy"))).toBe(false);
});

it("charts modern matches before VXO arrives and adds the older matches without resetting the horizon", async () => {
  let finish!: () => void;
  install("", {vxo:new Promise<void>(resolve => { finish = resolve; })});
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  const chart = await screen.findByRole("region", {name:"SPX historical matches"});
  expect(within(chart).getByText(/Loading 1986/)).toBeVisible();
  expect(screen.getByText("from 3 matching sessions")).toBeVisible();
  fireEvent.click(screen.getByLabelText("SPX drawdown"));
  fireEvent.click(within(chart).getByRole("button", {name:"6M"}));
  expect(screen.getByText("from 1,100 matching sessions")).toBeVisible();
  await act(async () => finish());
  expect(screen.getByText("from 1,101 matching sessions")).toBeVisible();
  expect(within(chart).getByRole("button", {name:"6M"})).toHaveAttribute("aria-pressed","true");
  expect(screen.queryByText(/Loading 1986/)).toBeNull();
});

it("waits for the required VIX history and avoids a premature no-match message while VXO loads", async () => {
  let finishVix!: () => void, finishVxo!: () => void;
  install("", {
    vix:new Promise<void>(resolve => { finishVix = resolve; }),
    vxo:new Promise<void>(resolve => { finishVxo = resolve; }),
  });
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  await screen.findByText("Loading market history…");
  fireEvent.click(screen.getByLabelText("SPX drawdown"));
  fireEvent.change(screen.getByLabelText("VIX threshold"), {target:{value:"120"}});
  expect(screen.queryByRole("region", {name:"SPX historical matches"})).toBeNull();
  await act(async () => finishVix());
  expect(screen.getByText(/Loading 1986/)).toBeVisible();
  expect(screen.queryByText(/No matches/)).toBeNull();
  await act(async () => finishVxo());
  expect(screen.getByRole("cell", {name:"VXO 150.19"})).toBeVisible();
  expect(screen.getByLabelText("Selected SPX episode")).toHaveTextContent("224.84");
});

it("keeps modern VIX samples when VXO is offline and clears the warning for SPX alone", async () => {
  let fail!: () => void;
  install("vxo", {vxo:new Promise<void>(resolve => { fail = resolve; })});
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  const chart = await screen.findByRole("region", {name:"SPX historical matches"});
  await act(async () => fail());
  expect(await screen.findByText("VXO unavailable · VIX only")).toBeVisible();
  expect(chart).toBeVisible();
  expect(screen.getByText("from 3 matching sessions")).toBeVisible();
  fireEvent.click(screen.getByLabelText("VIX"));
  expect(screen.queryByText(/VXO unavailable/)).toBeNull();
});

it("plots the sampled closes for each horizon and distinguishes overlaps and incomplete windows", async () => {
  const request = install();
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  const chart = within(await screen.findByRole("region", {name:"SPX historical matches"}));
  const dots = () => within(chart.getByRole("group", {name:"First matching SPX closes"})).getAllByRole("button");
  const details = chart.getByLabelText("Selected SPX episode");
  const calls = request.mock.calls.length;
  expect(dots()).toHaveLength(1);
  expect(dots()[0]).toHaveAccessibleName("Feb 24, 2021, SPX 80.00, 1Y return +25.00%");
  expect(details).toHaveTextContent("Feb 24, 2022 100.00");
  expect(details).toHaveTextContent("Max drawdown-20.00%");
  expect(chart.getByText("1 gain")).toBeVisible();
  expect(details.querySelector(".hc-holding-line")).toBeInTheDocument();
  fireEvent.click(chart.getByRole("button",{name:"Show all"}));
  expect(dots()).toHaveLength(2);
  expect(dots()[1]).toHaveAttribute("aria-pressed","true");
  expect(chart.getByText("1 excluded")).toBeVisible();
  expect(dots()[0]).toHaveAccessibleName(/Apr 7, 2021.*overlapping/);
  fireEvent.click(dots()[0]);
  expect(details).toHaveTextContent("Overlapping");
  expect(details.querySelector(".hc-holding-line")).toBeNull();
  expect(details).not.toHaveTextContent("+25.00%");
  fireEvent.click(chart.getByRole("button",{name:"Included only"}));
  fireEvent.click(chart.getByRole("button",{name:"1M"}));
  expect(dots()).toHaveLength(2);
  expect(details).toHaveTextContent("May 7, 2021 100.00");
  fireEvent.click(chart.getByRole("button",{name:"5Y"}));
  expect(chart.getByText("0 included")).toBeVisible();
  expect(dots()).toHaveLength(2);
  expect(dots()[0]).toHaveAccessibleName(/incomplete/);
  expect(details).toHaveTextContent("Incomplete");
  expect(details).not.toHaveTextContent("100.00");
  expect(request.mock.calls).toHaveLength(calls);
});

it("links the full set of markers to the paginated table and uses actual closing dates", () => {
  const rules:Rule[] = [{metric:"vix", op:"above", value:25}];
  const spx = Array.from({length:900}, (_,i) => ({
    date:new Date(Date.UTC(2021,0,1+i)).toISOString().slice(0,10), value:i ? 120 : 100,
  })).filter(p => ![0,6].includes(new Date(p.date).getUTCDay()));
  const vix = spx.slice(0,200).filter((_,i) => i % 20 === 0).map(p => ({...p, value:30}));
  const result = analyzeConditions({spx,vix}, rules);
  render(<ConditionResults result={result} rules={rules}/>);
  const markers = within(screen.getByRole("group",{name:"First matching SPX closes"})).getAllByRole("button");
  expect(markers).toHaveLength(10);
  expect(markers[9]).toHaveStyle({left:"0%",top:"94%"});
  fireEvent.click(markers[9]);
  expect(screen.getByText("9–10 of 10")).toBeInTheDocument();
  expect(screen.getByRole("button",{name:"View Jan 1, 2021 on SPX chart"})).toHaveAttribute("aria-pressed","true");
  // The anniversary is a Saturday.
  expect(screen.getByLabelText("Selected SPX episode")).toHaveTextContent("Jan 3, 2022 120.00");
  fireEvent.click(screen.getByRole("button",{name:"View Jan 29, 2021 on SPX chart"}));
  expect(markers[8]).toHaveAttribute("aria-pressed","true");
  fireEvent.keyDown(markers[8],{key:"ArrowRight"});
  expect(markers[7]).toHaveFocus();
  expect(screen.getByText("1–8 of 10")).toBeInTheDocument();
  fireEvent.keyDown(markers[7],{key:"End"});
  expect(markers[0]).toHaveAttribute("aria-pressed","true");
  expect(screen.getByRole("button",{name:"Next episode"})).toBeDisabled();
  fireEvent.click(screen.getByRole("button",{name:"Previous episode"}));
  expect(markers[1]).toHaveAttribute("aria-pressed","true");
});
