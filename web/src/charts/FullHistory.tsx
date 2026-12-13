import { useMemo } from "react";
import { useHistory } from "../lib/useHistory";
import { bitcoinAllTime, drawdownSeries } from "./drawdown";
import type { Indicator } from "../lib/market";
import MarketHistory from "./MarketHistory";

export default function FullHistory({ id, snapshot, focus, revision, crypto }: {
  id: string; snapshot: string; focus: string; revision?: number; crypto?: Indicator;
}) {
  const { entry, failed } = useHistory(id, snapshot, revision);
  // Reuse the opening chart. A missing comparison must not hide FINRA's own data.
  const spy = useHistory(id === "margin_debt" ? "spy" : undefined, snapshot, revision);
  const indicator = useMemo(() => {
    let series = entry?.series;
    if (crypto) {
      if (!series || entry?.snapshot !== snapshot) return;
      // The preview includes today's evolving candle. Reuse the completed days
      // instead of downloading a decade of prices every time the quote changes.
      const last = crypto.history.at(-1);
      if (last && series.history.at(-1)?.date === last.date) {
        series = { ...crypto, history: [...series.history.slice(0, -1), last] };
      }
    }
    if (focus === "btc_ath") return bitcoinAllTime(series);
    return focus === id ? series : drawdownSeries(series);
  }, [entry, focus, id, crypto, snapshot]);
  const missing = !indicator && entry?.snapshot === snapshot;
  if (!indicator || failed) return <section className="market-panel market-history market-wait" role="status">
    <h2>Indicator history</h2>
    <p>{failed || missing ? "History unavailable. Refresh to retry." : "Loading history…"}</p>
  </section>;
  return <MarketHistory key={focus} indicator={indicator}
    spy={!spy.failed && spy.entry?.snapshot === snapshot ? spy.entry.series : undefined}/>;
}
