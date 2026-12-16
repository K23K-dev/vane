import { useMemo } from "react";
import { useHistory } from "../lib/useHistory";
import { drawdownSeries } from "./drawdown";
import type { Indicator } from "../lib/market";
import MarketHistory from "./MarketHistory";

export default function FullHistory({ id, snapshot, focus, revision, crypto, preview, comparison }: {
  id: string; snapshot: string; focus: string; revision?: number; crypto?: Indicator;
  preview?: Indicator; comparison?: Indicator;
}) {
  const { entry, failed } = useHistory(id, snapshot, revision, preview);
  // Reuse the opening chart. A missing comparison must not hide FINRA's own data.
  const spy = useHistory(id === "margin_debt" ? "spy" : undefined, snapshot, revision, comparison);
  const indicator = useMemo(() => {
    let series = entry?.series;
    if (crypto && series && entry?.snapshot === snapshot) {
      // The preview includes today's evolving candle. Reuse the completed days
      // instead of downloading a decade of prices every time the quote changes.
      const last = crypto.history.at(-1);
      if (last && series.history.at(-1)?.date === last.date) {
        series = { ...crypto, history: [...series.history.slice(0, -1), last] };
      }
    }
    return focus === id ? series : drawdownSeries(series);
  }, [entry, focus, id, crypto, snapshot]);
  const missing = !indicator && entry?.snapshot === snapshot;
  if (!indicator) return <section className="market-panel market-history market-wait" role="status">
    <h2>Indicator history</h2>
    <p>{failed || missing ? "History unavailable. Refresh to retry." : "Loading history…"}</p>
  </section>;
  const notice = failed ? "Refresh failed. Showing the previous chart."
    : entry?.snapshot !== snapshot ? "Updating chart…" : undefined;
  return <MarketHistory key={focus} indicator={indicator} notice={notice}
    spy={spy.entry?.snapshot === entry?.snapshot ? spy.entry?.series : undefined}/>;
}
