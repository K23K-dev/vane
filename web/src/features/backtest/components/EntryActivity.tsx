import { ChevronDown, ListChecks } from "lucide-react";
import { formatDate, money } from "../../../lib/format";
import { seriesColor } from "./PortfolioChart";
import { entryLabels } from "./EntryEditor";
import type { Result, Series } from "../simulate";
import type { Draft, EntryDraft } from "../useBacktest";
import "./EntryActivity.css";

function PortfolioOrders({series, plan, index}: {series: Series; plan?: EntryDraft; index: number}) {
  if (!series.entrySummary) return null;
  const {fills, interest, pending} = series.entrySummary;
  const mode = plan?.mode ?? "lump";
  const scheduled = mode === "lump" ? 1 : mode === "dip" ? 0 : Number(plan?.months);
  const tiers = plan && (mode === "dip" || mode === "hybrid") ? plan.tiers : [];
  const unfilled = tiers.filter(tier => !fills.some(fill => fill.drop === Number(tier.drop)));
  const remaining = scheduled - fills.filter(fill => fill.drop == null).length;
  const scheduledPending = pending - unfilled.reduce((sum,tier) => sum + Number(tier.amount), 0);

  return <details>
    <summary className="ea-grid">
      <span className="ea-name">
        <i className="bt-dot" style={{background:seriesColor(index)}} aria-hidden="true"/>
        <span>{series.name}<small>{entryLabels[mode]}</small></span>
      </span>
      <span><small>Orders filled</small>{fills.length} / {scheduled + tiers.length}</span>
      <span><small>Pending</small>{money(pending)}</span>
      <span><small>Interest</small>{money(interest)}</span>
      <span><small>End cash</small>{money(series.cashBalances?.at(-1))}</span>
      <ChevronDown size={15} aria-hidden="true"/>
    </summary>
    <div className="ea-log">
      <table aria-label={series.name + " entry orders"}>
        <thead><tr><th>Trade date</th><th>Order</th><th>Amount</th></tr></thead>
        <tbody>
          {fills.map(({date,amount,drop}, i) => <tr key={i}>
            <td>{formatDate(date)}</td>
            <td>{drop != null ? drop + "% dip" : mode === "lump" ? entryLabels.lump : entryLabels.dca}</td>
            <td>{money(amount)}</td>
          </tr>)}
          {remaining > 0 && <tr className="ea-waiting">
            <td>Pending</td><td>{remaining} DCA {remaining === 1 ? "order" : "orders"}</td><td>{money(scheduledPending)}</td>
          </tr>}
          {unfilled.map(tier => <tr key={tier.drop} className="ea-waiting">
            <td>Unfilled</td><td>{tier.drop}% dip</td><td>{money(Number(tier.amount))}</td>
          </tr>)}
        </tbody>
      </table>
    </div>
  </details>;
}

export default function EntryActivity({result, draft}: {result: Result; draft: Draft}) {
  const active = draft.portfolios.some(({entry}) => entry && (entry.mode !== "lump" || Number(entry.reservePct) > 0));
  if (!active) return null;
  return <section className="panel bt-activity" aria-label="Entry activity">
    <h2><ListChecks size={17} aria-hidden="true"/>Entry activity</h2>
    <div className="ea-grid ea-head" aria-hidden="true">
      <span>Portfolio</span><span>Orders filled</span><span>Pending</span><span>Interest</span><span>End cash</span>
    </div>
    {result.series.map((series, index) => <PortfolioOrders key={series.name}
      series={series} plan={draft.portfolios[index].entry} index={index}/>)}
  </section>;
}
