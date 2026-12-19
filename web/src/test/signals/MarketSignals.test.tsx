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
    history:id === "spx" ? [{date:"1987-10-19",value:90}, ...history] : history,
  }));
  const request = vi.fn(async (url:string) => {
    if (url === "/api/market/summary") return {ok:true,json:async () => ({
      as_of:"2026-12-01", indicators:series.map(s => ({...s,history:s.history.slice(s.id === "spx" ? -280 : -28)})),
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
  expect(summary.queryByText(/episodes?|matching sessions?/i)).toBeNull();
  expect(summary.getByRole("rowheader", {name:"Samples"})).toBeVisible();
  expect(loaded()).toEqual(["/api/market/history/spy","/api/market/history/spx","/api/market/history/vix","/api/market/history/vxo"]);
  expect(screen.getByText("1 included")).toBeVisible();
  fireEvent.click(screen.getByRole("button",{name:"Show all"}));
  expect(screen.getByRole("button", {name:/Apr 7, 2021.*overlapping/})).toBeVisible();
  fireEvent.click(screen.getByLabelText("Exclude overlapping periods"));
  expect(screen.getByText("2 included")).toBeVisible();
  fireEvent.click(screen.getByLabelText("Shiller P/E"));
  await screen.findByRole("table",{name:"SPX forward returns"});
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
  select("15% dip + VIX > 30");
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
  await screen.findByRole("table", {name:"SPX forward returns"});
  expect(fetch.mock.calls.map(([url]) => url).sort()).toEqual([
    "/api/market/history/spx", "/api/market/history/vix", "/api/market/history/vxo", "/api/market/summary",
  ]);
  const threshold = controls.getByLabelText("SPX drawdown threshold");
  const direction = controls.getByRole("combobox",{name:"SPX drawdown direction"});
  expect(direction).toHaveTextContent("Down more than");
  expect(threshold).toHaveValue(10);
  expect(threshold).toHaveAccessibleDescription(/all-time closing high/);
  expect(controls.getByText("Near ATH")).toBeVisible();
  fireEvent.change(threshold,{target:{value:"20"}});
  expect(screen.getByText(/No matches/)).toBeVisible();
  expect(controls.getByText("0% of days")).toBeVisible();
  fireEvent.click(direction);
  fireEvent.click(screen.getByRole("option",{name:"Down less than"}));
  expect(screen.getByRole("table", {name:"SPX forward returns"})).toBeVisible();
  expect(controls.getByText(/99\.7% of days/)).toBeVisible();
  expect(controls.getByLabelText("VIX threshold")).toHaveAccessibleDescription(/Expected S&P 500 volatility/);
  fireEvent.click(controls.getByLabelText("Shiller P/E"));
  const valuation = within(await controls.findByLabelText("Shiller P/E historical readings"));
  expect(controls.queryByRole("button", {name:/^About /})).toBeNull();
  expect(controls.getByLabelText("Shiller P/E threshold")).toHaveAccessibleDescription(/The S&P 500 price divided/);
  expect(valuation.getByText("Cheaper")).toBeVisible();
  expect(valuation.getByText("Pricier")).toBeVisible();
  fireEvent.change(threshold,{target:{value:""}});
  expect(valuation.getByText("Median")).toBeVisible();
  expect(screen.queryByRole("region",{name:"SPX forward returns"})).toBeNull();
  fireEvent.click(controls.getByRole("button",{name:"Reset"}));
  expect(threshold).toHaveValue(10);
  expect(direction).toHaveTextContent("Down more than");
  expect(screen.getByText("1 included")).toBeVisible();
  expect(fetch.mock.calls.filter(([url]) => url.includes("/history/"))).toHaveLength(4);
});

it("retains the entire previous study when one history fails without mixing snapshots or filters", async () => {
  const request = install();
  let updated = false;
  vi.stubGlobal("fetch", async (url: string) => {
    const original = await request(url);
    if (!updated) return original;
    if (url.endsWith("/summary")) return {ok:true, json:async () => ({...await original.json(), as_of:"2026-12-02"})};
    if (url.endsWith("/vix")) return {...original, ok:false};
    return original;
  });
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  const chart = await screen.findByRole("region", {name:"SPX historical matches"});
  fireEvent.click(within(chart).getByRole("button", {name:"Show all"}));
  updated = true;
  fireEvent.click(screen.getByRole("button", {name:"Refresh market data"}));
  expect(await screen.findByText("Refresh failed. Showing previous results.")).toBeVisible();
  expect(within(chart).getByRole("button", {name:"Included only", pressed:true})).toBeVisible();
  expect(within(chart).getByRole("button", {name:/Apr 7, 2021.*overlapping/})).toBeVisible();
  fireEvent.change(screen.getByLabelText("VIX threshold"), {target:{value:"40"}});
  expect(screen.queryByRole("region",{name:"SPX forward returns"})).toBeNull();
  expect(screen.getByText(/History unavailable for VIX/)).toBeVisible();
});

it("never substitutes summary points for missing full histories and can drop an unavailable filter", async () => {
  install("vix");
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  await screen.findByText(/History unavailable for VIX/);
  expect(screen.queryByRole("table",{name:"SPX forward returns"})).toBeNull();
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

it("charts modern matches before VXO arrives and adds the older matches when ready", async () => {
  let finish!: () => void;
  install("", {vxo:new Promise<void>(resolve => { finish = resolve; })});
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  const chart = await screen.findByRole("region", {name:"SPX historical matches"});
  expect(within(chart).getByText(/Loading 1986/)).toBeVisible();
  expect(within(chart).getByRole("button", {name:/Feb 24, 2021/})).toBeVisible();
  fireEvent.click(screen.getByLabelText("SPX drawdown"));
  expect(within(chart).getByRole("button", {name:/Jan 1, 2020/})).toBeVisible();
  expect(within(chart).queryByRole("button", {name:"Show all"})).toBeNull();
  await act(async () => finish());
  fireEvent.click(within(chart).getByRole("button", {name:"Show all"}));
  expect(within(chart).getByRole("button", {name:/Oct 19, 1987.*incomplete/})).toBeVisible();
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
  expect(screen.getByLabelText("Selected SPX episode")).toHaveTextContent("Oct 19, 1987 90.00");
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
  expect(within(chart).getByRole("button", {name:/Feb 24, 2021/})).toBeVisible();
  fireEvent.click(screen.getByLabelText("VIX"));
  expect(screen.queryByText(/VXO unavailable/)).toBeNull();
});

it("charts one-year outcomes and compares total returns with median CAGR across years", async () => {
  const request = install();
  window.history.replaceState({}, "", "/?view=signals");
  render(<App/>);
  const chart = within(await screen.findByRole("region", {name:"SPX historical matches"}));
  const dots = () => within(chart.getByRole("group", {name:"First matching SPX closes"})).getAllByRole("button");
  const details = chart.getByLabelText("Selected SPX episode");
  const calls = request.mock.calls.length;
  expect(chart.getByText("1Y returns")).toBeVisible();
  expect(chart.queryByRole("group", {name:"Holding period"})).toBeNull();
  const table = within(screen.getByRole("table", {name:"SPX forward returns"}));
  expect(table.getAllByRole("columnheader").map(h => h.textContent)).toEqual(["Metric", "1Y", "3Y", "5Y", "10Y"]);
  const values = (name:RegExp) => within(table.getByRole("row", {name})).getAllByRole("cell").map(c => c.textContent);
  expect(values(/^Median total return/)).toEqual(["+25.00%", "+25.00%", "—", "—"]);
  expect(values(/^Median CAGR/)).toEqual(["+25.00%", "+7.71%", "—", "—"]);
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
  expect(dots()).toHaveLength(1);
  expect(details).toHaveTextContent("1Y return+25.00%");
  expect(request.mock.calls).toHaveLength(calls);
});

it("keeps recent matches visible while their returns and CAGRs are incomplete", () => {
  const spx = [{date:"2026-11-03",value:100}, {date:"2026-11-04",value:95}];
  const result = analyzeConditions({spx, vix:spx}, [{metric:"vix", op:"above", value:25}]);
  render(<ConditionResults result={result}/>);
  expect(screen.getByText("0 included")).toBeVisible();
  expect(screen.getByRole("button", {name:/Nov 3, 2026.*incomplete/})).toBeVisible();
  expect(screen.getByLabelText("Selected SPX episode")).toHaveTextContent("Incomplete");
  expect(screen.getByRole("row", {name:/Median CAGR/})).toHaveTextContent("Median CAGR————");
});

it("navigates all matches on the chart and uses actual closing dates", () => {
  const rules:Rule[] = [{metric:"vix", op:"above", value:25}];
  const spx = Array.from({length:900}, (_,i) => ({
    date:new Date(Date.UTC(2021,0,1+i)).toISOString().slice(0,10), value:i ? 120 : 100,
  })).filter(p => ![0,6].includes(new Date(p.date).getUTCDay()));
  const vix = spx.slice(0,200).filter((_,i) => i % 20 === 0).map(p => ({...p, value:30}));
  const result = analyzeConditions({spx,vix}, rules);
  render(<ConditionResults result={result}/>);
  expect(screen.getByRole("table")).toHaveAccessibleName("SPX forward returns");
  const markers = within(screen.getByRole("group",{name:"First matching SPX closes"})).getAllByRole("button");
  expect(markers).toHaveLength(10);
  expect(markers[9]).toHaveStyle({left:"0%",top:"94%"});
  fireEvent.click(markers[9]);
  expect(markers[9]).toHaveAttribute("aria-pressed","true");
  // The anniversary is a Saturday.
  expect(screen.getByLabelText("Selected SPX episode")).toHaveTextContent("Jan 3, 2022 120.00");
  fireEvent.keyDown(markers[9],{key:"ArrowRight"});
  expect(markers[8]).toHaveAttribute("aria-pressed","true");
  fireEvent.keyDown(markers[8],{key:"ArrowRight"});
  expect(markers[7]).toHaveFocus();
  expect(markers[7]).toHaveAttribute("aria-pressed","true");
  fireEvent.keyDown(markers[7],{key:"End"});
  expect(markers[0]).toHaveAttribute("aria-pressed","true");
  expect(screen.getByRole("button",{name:"Next episode"})).toBeDisabled();
  fireEvent.click(screen.getByRole("button",{name:"Previous episode"}));
  expect(markers[1]).toHaveAttribute("aria-pressed","true");
});
