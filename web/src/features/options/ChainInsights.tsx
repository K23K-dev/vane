import { useState } from "react";
import { moveCursor, pointerFraction } from "../../charts/interaction";
import { formatDate, money } from "../../lib/format";
import { strikePrice, type ChainAnalytics, type StrikeMetrics } from "./options";

const metrics = { volume: "Volume", oi: "Open interest", iv: "IV skew" };
type Metric = keyof typeof metrics;
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const sides = ["call", "put"] as const;

function closest(rows: StrikeMetrics[], target: number) {
  return rows.reduce((best, row, i) =>
    Math.abs(row.strike - target) < Math.abs(rows[best].strike - target) ? i : best, 0);
}

function ImpliedMove({ move, expiry, spot }: { move: ChainAnalytics["move"]; expiry: string; spot: number }) {
  return <div className="pm-implied">
    <div className="pm-implied-head"><h3>Implied move</h3><span>{formatDate(expiry)}</span></div>
    {move ? <>
      <div className="pm-move-value">
        <strong>±{(100 * move.premium / spot).toFixed(2)}%</strong>
        <span>±{money(move.premium)}</span>
      </div>
      <p>{strikePrice(move.strike)} ATM straddle · Midpoint</p>
      <div className="pm-move-range">
        <span>Break-evens at expiration</span>
        <div aria-hidden="true" className="pm-move-rail"/>
        <div><strong>{money(move.lower)}</strong><strong>{money(move.upper)}</strong></div>
      </div>
    </> : <p>No two-sided ATM straddle quote.</p>}
  </div>;
}

function StrikeChart({ rows, strike }: { rows: StrikeMetrics[]; strike: number }) {
  const [metric, setMetric] = useState<Metric>("volume");
  const [cursor, setCursor] = useState<number | null>(null);
  const selected = closest(rows, cursor ?? strike);
  const row = rows[selected];
  const iv = metric === "iv";
  const callField = `call_${metric}` as const;
  const putField = `put_${metric}` as const;
  const values = rows.flatMap(r => [r[callField], r[putField]]).filter(v => v !== null);
  const format = (value: number | null) => value === null ? "—"
    : iv ? (value * 100).toFixed(1) + "%" : value.toLocaleString("en-US");
  const calls = format(row[callField]);
  const puts = format(row[putField]);

  // Keep irregularly spaced strikes in price coordinates, including the gaps in the wings.
  const first = rows[0].strike;
  const last = rows[rows.length - 1].strike;
  const span = last - first;
  const x = (price: number) => span ? 2 + 96 * (price - first) / span : 50;
  const high = Math.max(iv ? .001 : 1, ...values);
  const low = iv && values.length ? Math.max(0, Math.min(...values) - .01) : 0;
  const top = iv ? high + .01 : Math.ceil(high / 4) * 4;
  const y = (value: number) => 100 * (top - value) / (top - low);
  const levels = [0, 25, 50, 75, 100];
  const prices = span ? levels.map(p => first + span * p / 100) : [first];

  function point(event: React.PointerEvent<HTMLDivElement>) {
    const fraction = pointerFraction(event);
    if (fraction != null) setCursor(first + span * (fraction - .02) / .96);
  }

  function navigate(event: React.KeyboardEvent<HTMLDivElement>) {
    const next = moveCursor(event, selected, { max: rows.length - 1 });
    if (next != null) setCursor(rows[next].strike);
  }

  return <div className="pm-distribution">
    <div className="pm-strike-head">
      <div className="pm-strike-key">
        <strong>{strikePrice(row.strike)} strike</strong>
        <span className="pm-call">Calls <b>{calls}</b></span>
        <span className="pm-put">Puts <b>{puts}</b></span>
      </div>
      <div className="market-segment" role="group" aria-label="Metric by strike">
        {(Object.keys(metrics) as Metric[]).map(key =>
          <button type="button" key={key} aria-pressed={metric === key} onClick={() => setMetric(key)}>{metrics[key]}</button>)}
      </div>
    </div>
    {!values.length ? <p className="pm-strike-empty">{metrics[metric]} unavailable for this expiration.</p> :
      <div className="pm-plot">
        <div className="pm-plot-surface" tabIndex={0} role="slider" aria-label={metrics[metric] + " by strike"}
          aria-valuemin={first} aria-valuemax={last} aria-valuenow={row.strike}
          aria-valuetext={strikePrice(row.strike) + " strike, Calls " + calls + ", Puts " + puts}
          onPointerDown={point} onPointerMove={point} onPointerCancel={() => setCursor(null)}
          onPointerLeave={event => { if (event.pointerType !== "touch") setCursor(null); }}
          onBlur={() => setCursor(null)} onKeyDown={navigate}>
          <svg aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">
            {levels.map(p => <line key={p} x1="0" x2="100" y1={p} y2={p} stroke="var(--line)"/>)}
            <line x1={x(row.strike)} x2={x(row.strike)} y1="0" y2="100" className="pm-crosshair"/>
            {sides.map(side => {
              const field = side === "call" ? callField : putField;
              if (iv) {
                // A missing quote starts a new subpath. Leave isolated prints visible.
                const path = rows.map((r, i) => r[field] === null ? "" :
                  (rows[i - 1]?.[field] == null ? "M" : "L") + x(r.strike) + "," + y(r[field]) + "h0").join("");
                return <path key={side} className={"pm-" + side} d={path} fill="none" stroke="currentColor"/>;
              }
              return <g key={side} className={"pm-" + side} fill="currentColor">
                {rows.map((r, i) => {
                  const value = r[field];
                  if (!value) return null;
                  const center = x(r.strike);
                  const gap = Math.min(center - x(rows[i - 1]?.strike ?? first - span),
                    x(rows[i + 1]?.strike ?? last + span) - center);
                  const width = span ? Math.min(1.7, gap * .38) : 2;
                  return <rect key={r.strike} x={center - width * (side === "call" ? 1.06 : -.06)} y={y(value)}
                    width={width} height={100 - y(value)} opacity={selected === i ? 1 : .8}/>;
                })}
              </g>;
            })}
          </svg>
          {iv && sides.map(side => {
            const value = row[side === "call" ? callField : putField];
            return value !== null && <span key={side} className={"pm-point pm-" + side}
              style={{ left: x(row.strike) + "%", top: y(value) + "%" }}/>;
          })}
        </div>
        <div className="pm-plot-axis" aria-hidden="true">
          {levels.map(p => {
            const value = top - p * (top - low) / 100;
            return <span key={p} style={{ top: p + "%" }}>{iv ? format(value) : compact.format(value)}</span>;
          })}
        </div>
        <div className="pm-plot-prices" aria-hidden="true">
          {prices.map(price => <span key={price}>{strikePrice(price)}</span>)}
        </div>
      </div>}
  </div>;
}

export default function ChainInsights({ analytics, spot, expiry, strike }: {
  analytics: ChainAnalytics; spot: number; expiry: string; strike: number;
}) {
  return <section className="panel pm-insights" aria-label="Chain analytics">
    <ImpliedMove move={analytics.move} expiry={expiry} spot={spot}/>
    <StrikeChart rows={analytics.strikes} strike={strike}/>
  </section>;
}
