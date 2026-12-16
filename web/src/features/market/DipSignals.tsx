import { ArrowUpRight, Check, CircleDashed, Minus } from "lucide-react";
import type { DrawdownPoint } from "../../charts/drawdown";
import { validDate } from "../../lib/format";
import type { Indicator } from "../../lib/market";
import { useTabCache } from "../../lib/tabCache";
import { matchesThreshold } from "../signals/conditions";
import { matchingPreset, presets } from "../signals/signalPresets";
import { AddSize } from "../signals/DipSizing";
import "./DipSignals.css";

type Preset = typeof presets[number];

type Props = {
  loading?: boolean;
  spx?: DrawdownPoint;
  vix?: Indicator;
  today: string;
  marketDate: string;
  onOpen?: () => void;
};

// Each cutoff is a percentage below the all-time closing high.
// Matching uses unrounded values and the same strict comparisons as the historical study.
function remaining(preset:Preset, spx:DrawdownPoint, vix:number | null) {
  const moves:string[] = [];
  if (!matchesThreshold(spx.value, {metric:"drawdown", op:"below", value:-preset.drop})) {
    const target = spx.peak * (1 - preset.drop / 100);
    const gap = 100 * (spx.close - target) / spx.close;
    moves.push(gap < .005 ? "lower SPX" : "SPX −" + gap.toFixed(2) + "%");
  }
  if (preset.vix != null) {
    if (vix === null) moves.push("VIX unavailable");
    else if (!matchesThreshold(vix, {metric:"vix", op:"above", value:preset.vix})) {
      const gap = preset.vix - vix;
      moves.push(gap < .005 ? "higher VIX" : "VIX +" + gap.toFixed(2) + " pts");
    }
  }
  return moves;
}

export default function DipSignals({spx, vix, today, marketDate, onOpen, loading}:Props) {
  const cache = useTabCache();
  const current = spx && validDate(spx.date) && spx.date === marketDate && spx.date <= today
    && Date.parse(today) - Date.parse(spx.date) <= 4 * 86_400_000 ? spx : undefined;
  const volatility = vix?.as_of === current?.date && vix?.value != null && Number.isFinite(vix.value)
    && vix.value > 0 ? vix.value : null;
  const signals = presets.map(preset => {
    const missing = !current || (preset.vix != null && volatility == null);
    const moves = current ? remaining(preset, current, volatility) : ["—"];
    return {preset, moves, missing, active:!missing && !moves.length};
  });
  // The plain and VIX-filtered versions of each dip share one illustrative size.
  const deepest = signals.filter(s => s.active).at(-1)?.preset.tier;

  function open(preset:Preset) {
    const previous = cache.study;
    cache.study = {
      filters:preset.filters,
      skipOverlaps:previous?.skipOverlaps ?? true,
      lastCustom:previous && !matchingPreset(previous.filters) ? previous.filters : previous?.lastCustom,
    };
    onOpen?.();
  }

  return <section className="market-panel dip-signals" aria-label="SPX dip signals" aria-busy={loading}>
    <div className="dip-summary">
      <h2>SPX dip signals</h2>
      <div className="dip-level" aria-live="polite">
        {loading ? <span className="skeleton"/> : !current ? "Unavailable" : deepest ? <AddSize tier={deepest}/> : "Waiting"}
      </div>
    </div>
    {signals.map(({preset, moves, missing, active}) =>
      <button type="button" key={preset.value} className="dip-preset" disabled={!onOpen}
        data-state={active ? "active" : missing ? "missing" : "waiting"} onClick={() => open(preset)}>
        <span className="dip-icon" aria-hidden="true">
          {active ? <Check/> : missing ? <Minus/> : <CircleDashed/>}
        </span>
        <span className="dip-name">{preset.label}</span>
        <span className="dip-status">
          {loading ? <span className="skeleton"/> : active ? "Triggered" :
            <>{!missing && <span>Needs </span>}{moves.join(" · ")}</>}
        </span>
        <ArrowUpRight size={16} aria-hidden="true"/>
        <span className="sr-only">Open in Signals</span>
      </button>
    )}
  </section>;
}
