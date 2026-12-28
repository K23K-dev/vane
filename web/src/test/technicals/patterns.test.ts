import { expect, it } from "vitest";
import { developing, flagPole, scanPatterns } from "../../features/technicals/patterns";
import type { Pattern } from "../../features/technicals/types";
import { bars } from "./bars";

const bull = [100, 104, 108, 112, 116, 120, 118, 117, 115, 116];
const bear = bull.map(price => 220 - price);
const advance = Array.from({length: 20}, (_, i) => 80 + i);
const bowl = Array.from({length: 41}, (_, i) => 80 + 20 * ((i - 20) / 20) ** 2);
const handle = [98, 97, 96, 95, 96];
const cup = [...advance, ...bowl, ...handle];

it.each([
  {kind: "Bull flag", setup: bull, trigger: 121, breakout: 122, failure: 111},
  {kind: "Bear flag", setup: bear, trigger: 99, breakout: 98, failure: 109},
])("tracks a $kind until the first deciding close, ignoring wicks", ({kind, setup, trigger, breakout, failure}) => {
  expect(scanPatterns(bars(setup.slice(0, 7)))).toEqual([]);
  expect(scanPatterns(bars(setup.slice(0, 8)))[0]).toMatchObject({kind, status: "Early", end: 7});
  const history = bars([...setup, trigger]);
  const forming = scanPatterns(history);
  expect(forming).toHaveLength(1);
  expect(forming[0]).toMatchObject({kind, start: 0, end: 10, status: "Forming", trigger});
  expect(forming[0]).toMatchObject({pivot: 5, invalidation: kind === "Bull flag" ? 112 : 108});

  const confirmed = scanPatterns(bars([...setup, trigger, breakout, failure]));
  expect(confirmed).toHaveLength(1);
  expect(confirmed[0]).toMatchObject({kind, status: "Breakout", end: 11});
  expect(confirmed[0]).toMatchObject({...forming[0], quality: expect.any(Object), status: "Breakout", end: 11});
  expect(confirmed[0].quality?.followUp).toEqual({label: "Failed break", index: 12});
  expect(scanPatterns(bars([...setup, failure, breakout]))[0]).toMatchObject({kind, status: "Failed", end: 10});
});

it("shows a partial handle after two days and locks in its breakout level after five", () => {
  expect(scanPatterns(bars(cup.slice(0, -4)))).toEqual([]);
  expect(scanPatterns(bars(cup.slice(0, -3)))[0]).toMatchObject({kind: "Cup and handle", status: "Early"});
  const forming = scanPatterns(bars(cup));
  expect(forming).toHaveLength(1);
  expect(forming[0]).toMatchObject({kind: "Cup and handle", start: 20, end: 65,
    trigger: 101, status: "Forming", detail: "20% cup · 5% handle"});
  expect(forming[0]).toMatchObject({pivot: 60, invalidation: 91});
  expect(scanPatterns(bars([...cup, 94, 101, 102, 80]))[0]).toMatchObject({
    trigger: 101, end: 68, status: "Breakout", detail: "20% cup · 6% handle",
  });
  expect(scanPatterns(bars([...cup, 90, 105]))[0]).toMatchObject({end: 66, status: "Failed"});
});

it("returns distinct results newest first and never revises confirmed history as bars arrive", () => {
  const atDecision = (p: Pattern) => ({...p, quality: {...p.quality, followUp: undefined}});
  const history = bars([...cup, 103, ...Array(30).fill(100), ...bull, 111, ...Array(30).fill(120), ...bear, 98]);
  const all = scanPatterns(history);
  expect(all.map(p => [p.kind, p.status])).toEqual([
    ["Bear flag", "Breakout"], ["Bull flag", "Failed"], ["Cup and handle", "Breakout"],
  ]);
  for (let i = 0; i < history.length; i++) {
    const seen = scanPatterns(history.slice(0, i + 1));
    expect(seen.filter(p => !developing(p)).map(atDecision)).toEqual(all.filter(p => p.end <= i).map(atDecision));
    for (const p of seen) {
      if (developing(p)) expect(p.end).toBe(i);
      expect(p.start < p.pivot && p.pivot < p.end).toBe(true);
      if (p.kind === "Bull flag" || p.kind === "Bear flag") {
        expect(p.rails.every(s => p.pivot < s.start && s.start < s.end && s.end <= p.end)).toBe(true);
      }
    }
  }
});

it.each([1, -1])("accepts exactly 7%% in direction %i but rejects a smaller pole", direction => {
  const pole = (move: number) => bars([0, 2, 4, 6, move].map(n => 100 + direction * n));
  expect(flagPole(pole(7))).toMatchObject({direction, pole: 7});
  expect(flagPole(pole(6.999999))).toBeUndefined();
});

it("distinguishes a bare pole and drops early candidates that never qualified", () => {
  const pole = bull.slice(0, 6);
  expect(flagPole(bars(pole))).toMatchObject({start: 0, direction: 1});
  expect(scanPatterns(bars(pole))).toEqual([]);
  expect(scanPatterns(bars([...pole, 118, 117, 126]))).toEqual([]);
  expect(scanPatterns(bars([...cup.slice(0, -3), 80]))).toEqual([]);
});

it("drops stale setups and rejects weak, gapped, steeply retraced or rising bull flags", () => {
  const pole = bull.slice(0, 6);
  for (const sequence of [
    [], Array(200).fill(100), [...bull, ...Array(15).fill(116), 125], [...cup, ...Array(25).fill(96), 103],
    [100, 101, 102, 103, 104, 103, 103, 103, 103], [100, 101, 102, 103, 120, 118, 118, 117, 116],
    [...pole, 119, 110, 111, 112], [...pole, 114, 116, 118, 119],
  ]) expect(scanPatterns(bars(sequence))).toEqual([]);
});

it("requires a tight consolidation even if the closes alone look like a flag", () => {
  const wide = bars(bull);
  wide[7].low = 100;
  expect(scanPatterns(wide)).toEqual([]);
});

it("retires a flag that widens after qualification but excludes the deciding candle", () => {
  const history = bars([...bull, 116, 125]);
  history[10].low = 100;
  expect(scanPatterns(history.slice(0, 10))[0].status).toBe("Forming");
  expect(scanPatterns(history.slice(0, 11))).toEqual([]);
  expect(scanPatterns(history)).toEqual([]);
  history[10].low = 115;
  history[11].low = 100;
  expect(scanPatterns(history)[0].status).toBe("Breakout");
});

it("measures setup volume and strength without using the breakout to set its own baseline", () => {
  const history = bars([...Array(60).fill(100), ...bull, 125]);
  history.forEach((b, i) => { b.volume = i < 66 ? 100 : i === 70 ? 150 : 50; });
  expect(scanPatterns(history.slice(0, -1))[0].quality).toMatchObject({
    grade: "Strong", aligned: true, contraction: .5, relativeVolume: .5,
  });
  const result = scanPatterns(history)[0].quality!;
  expect(result).toMatchObject({grade: "Strong", fit: "Clear", relativeVolume: 1.5, contraction: .5});
  // The whole flag fits in 11 bars but its volume baseline needs earlier history.
  expect(scanPatterns(history, 11)[0].quality).toEqual(result);
  expect(scanPatterns(history, 10)).toEqual([]);
  history[70].high = 160;
  expect(scanPatterns(history)[0].quality?.strength).toBe(result.strength);
  for (const v of [0, null, undefined, NaN]) {
    history[70].volume = v;
    expect(scanPatterns(history)[0].quality).toMatchObject({grade: "Mixed", relativeVolume: undefined});
  }
  history[70].volume = 300;
  history[70].short_session = true;
  expect(scanPatterns(history)[0].quality?.relativeVolume).toBeUndefined();
});

it("waits five closes to confirm a retest and never upgrades a failed break", () => {
  const setup = [...bull, 125];
  const follow = (...after: number[]) => scanPatterns(bars([...setup, ...after]))[0].quality?.followUp;
  expect(follow(122, 123, 124, 126)).toEqual({label: "Pending"});
  expect(follow(122, 123, 124, 126, 128)).toEqual({label: "Retest held", index: 11});
  expect(follow(125, 125, 125, 125, 125, 119)).toEqual({label: "Held 5 days", index: 15});
  expect(follow(122, 121, 130, 130, 130)).toEqual({label: "Failed break", index: 12});
});

it("rejects cups without a prior advance, V reversals and deep handles", () => {
  const vee = bowl.map((_, i) => 80 + Math.abs(i - 20));
  for (const sequence of [
    [...Array(20).fill(100), ...bowl, ...handle], [...advance, ...vee, ...handle],
    [...advance, ...bowl, 98, 97, 95, 88, 94],
  ]) expect(scanPatterns(bars(sequence)).some(p => p.kind === "Cup and handle")).toBe(false);
});
