import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Indicator } from "../../lib/market";
import DipSignals from "./DipSignals";

afterEach(cleanup);

const day = "2026-12-11";
function readings(close:number, value:number | null, as_of = day) {
  const spy = {date:day, peak:100, peakDate:"2026-11-04", close, value:close-100};
  const vix:Indicator = {
    id:"vix", label:"VIX", value, unit:"index", as_of, change:null, change_pct:null,
    source:"Cboe", source_url:"", note:null, history:[],
  };
  return {spy, vix, today:"2026-12-12", marketDate:day};
}
const preset = (name:RegExp) => screen.getByRole("button", {name});

it("shows the move from the latest close, not percentage points from the high", () => {
  const onOpen = vi.fn();
  render(<DipSignals {...readings(92, 23.25)} onOpen={onOpen}/>);
  expect(screen.getAllByText("Triggered")).toHaveLength(1);
  expect(screen.queryByText(/\d+ active|Dec 11/)).toBeNull();
  expect(screen.queryByRole("button", {name:"About example buy sizes"})).toBeNull();
  expect(preset(/^5% dip/)).toHaveTextContent("Triggered");
  expect(preset(/^10% dip Needs/)).toHaveTextContent("SPY −2.17%");
  expect(preset(/^10% dip \+/)).toHaveTextContent("SPY −2.17% · VIX +1.75");
  expect(preset(/^15% dip \+/)).toHaveTextContent("SPY −7.61% · VIX +6.75");
  fireEvent.click(preset(/^15% dip \+/));
  expect(onOpen).toHaveBeenCalledOnce();
});

it("requires strict thresholds and only shows unmet conditions as readings change", () => {
  const view = render(<DipSignals {...readings(90, 25)}/>);
  expect(screen.getAllByText("Triggered")).toHaveLength(1);
  expect(preset(/^10% dip \+/)).toHaveTextContent("lower SPY · higher VIX");
  view.rerender(<DipSignals {...readings(89, 25.1)}/>);
  expect(screen.getAllByText("Triggered")).toHaveLength(3);
  expect(preset(/^10% dip \+/)).toHaveTextContent("Triggered");
  view.rerender(<DipSignals {...readings(84, 28)}/>);
  expect(preset(/^15% dip \+/)).toHaveTextContent("Needs VIX +2.00");
  view.rerender(<DipSignals {...readings(89, 31)}/>);
  expect(preset(/^15% dip \+/)).toHaveTextContent("Needs SPY −4.49%");
  expect(preset(/^15% dip \+/)).not.toHaveTextContent("VIX +");
  view.rerender(<DipSignals {...readings(84, 31)}/>);
  expect(screen.getAllByText("Triggered")).toHaveLength(5);
});

it("shows only the deepest active example size as overlapping presets trigger", () => {
  const view = render(<DipSignals {...readings(100, 32)}/>);
  expect(screen.getByText("Waiting")).toBeVisible();
  expect(screen.queryByText(/ add$/)).toBeNull();
  view.rerender(<DipSignals {...readings(94, 32)}/>);
  expect(screen.getByText("Small add")).toBeVisible();
  view.rerender(<DipSignals {...readings(87, 32)}/>);
  expect(screen.getByText("Regular add")).toBeVisible();
  expect(screen.queryByText("Small add")).toBeNull();
  view.rerender(<DipSignals {...readings(83, 32)}/>);
  expect(screen.getAllByText("Triggered")).toHaveLength(5);
  expect(screen.getAllByText(/ add$/)).toHaveLength(1);
  expect(screen.getByText("Larger add")).toBeVisible();
  view.rerender(<DipSignals {...readings(83, null)}/>);
  expect(screen.getByText("Larger add")).toBeVisible();
  view.rerender(<DipSignals {...readings(83, 32)} today="2026-12-25"/>);
  expect(screen.queryByText(/ add$/)).toBeNull();
});

it("keeps SPY-only signals available if VIX is missing or from another session", () => {
  const view = render(<DipSignals {...readings(84, 31, "2026-12-10")}/>);
  expect(screen.getAllByText("Triggered")).toHaveLength(3);
  expect(preset(/^10% dip \+/)).toHaveTextContent("VIX unavailable");
  view.rerender(<DipSignals {...readings(84, null)}/>);
  expect(screen.getAllByText("Triggered")).toHaveLength(3);
  expect(preset(/^15% dip \+/)).toHaveTextContent("VIX unavailable");
});

it("does not treat a missing, lagging, future or outdated SPY close as a current signal", () => {
  const samples = readings(80, 35);
  for (const patch of [{spy:undefined}, {marketDate:"2026-12-12"}, {today:"2026-12-10"}, {today:"2026-12-17"}]) {
    const view = render(<DipSignals {...samples} {...patch}/>);
    expect(screen.queryByText("Triggered")).toBeNull();
    expect(screen.getByText("Unavailable")).toBeVisible();
    view.unmount();
  }
});
