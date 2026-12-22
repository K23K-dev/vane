import { backtest } from "../features/backtest/simulate";
import { findFractals } from "../features/cycles/fractals";
import { analyzeConditions } from "../features/signals/conditions";
import { scanTimeframes } from "../features/technicals/intervals";

const analyses = { backtest, findFractals, analyzeConditions, scanTimeframes };
export type Analyses = typeof analyses;

self.onmessage = ({data}: MessageEvent<{name: keyof Analyses; args: unknown[]}>) => {
  try {
    self.postMessage({value: Reflect.apply(analyses[data.name], undefined, data.args)});
  } catch (error) {
    self.postMessage({error: error instanceof Error ? error.message : "Analysis failed."});
  }
};
