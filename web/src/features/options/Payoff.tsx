import { useId, useState } from "react";
import { money, signed } from "../../lib/format";

type PayoffProps = {
  ticker: string;
  spot: number;
  strike: number;
  breakeven: number | null;
  pnlAt: (price: number) => number;
};

export default function Payoff({ ticker, spot, strike, breakeven, pnlAt }: PayoffProps) {
  const [selection, setSelection] = useState<number | null>(null);
  const gradient = useId().replace(/:/g, "");
  const left = Math.min(spot * .8, (breakeven ?? strike) - spot * .04);
  const low = Math.max(0, Math.floor(left * 100) / 100);
  const high = Math.ceil(Math.max(spot, strike) * 1.06 * 100) / 100;
  const boundPrice = (price: number) => Math.max(low, Math.min(high, Math.round(price * 100) / 100));
  const price = boundPrice(selection ?? spot);
  const pnl = pnlAt(price);
  const pnlColor = Math.abs(pnl) < .005 ? "" : pnl > 0 ? "pm-positive" : "pm-negative";

  // Both strategies rise to the strike and then flatten. Keep zero on the
  // scale even when the stock basis leaves the whole chart in profit or loss.
  const cents = (value: number) => Math.sign(value) * Math.round(Math.abs(value) * 100) / 100;
  const bottom = cents(pnlAt(low));
  const cap = cents(pnlAt(strike));
  const max = Math.max(cap, 0);
  const range = max - Math.min(bottom, 0);
  const x = (price: number) => 100 * (price - low) / (high - low);
  const y = (value: number) => range ? 6 + 88 * (max - value) / range : 50;
  const zeroY = y(0);
  const evenX = breakeven !== null && breakeven >= low && breakeven <= strike ? x(breakeven) : null;
  const pointX = x(price);
  const pointY = y(cents(pnl));
  const axisValues = [cap];
  for (const value of [bottom, 0]) {
    if (axisValues.every(tick => Math.abs(y(tick) - y(value)) > 9)) axisValues.push(value);
  }

  const points = [
    { x: 0, value: bottom },
    ...(evenX !== null && bottom < 0 && cap > 0 ? [{ x: evenX, value: 0 }] : []),
    { x: x(strike), value: cap },
    ...(cap !== 0 ? [{ x: 100, value: cap }] : []),
  ];
  function region(kind: "gain" | "loss") {
    const side = points.filter(point => kind === "gain" ? point.value >= 0 : point.value <= 0);
    if (side.length < 2) return null;
    const curve = side.map(point => `${point.x},${y(point.value)}`).join(" ");
    const area = `${side[0].x},${zeroY} ${curve} ${side[side.length - 1].x},${zeroY}`;
    return <>
      <polygon points={area} fill={`url(#${gradient}-${kind})`}/>
      <polyline points={curve} className={kind === "gain" ? "pm-payout-line" : "pm-loss-line"}/>
    </>;
  }

  function selectPointer(event: React.PointerEvent<HTMLDivElement>) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    if (width > 0) setSelection(boundPrice(low + (high - low) * (event.clientX - left) / width));
  }
  function selectKey(event: React.KeyboardEvent<HTMLDivElement>) {
    let next: number;
    switch (event.key) {
      case "Home": next = low; break;
      case "End": next = high; break;
      case "ArrowLeft": case "ArrowDown": next = price - .01; break;
      case "ArrowRight": case "ArrowUp": next = price + .01; break;
      case "PageDown": next = price - 1; break;
      case "PageUp": next = price + 1; break;
      default: return;
    }
    event.preventDefault();
    setSelection(boundPrice(next));
  }
  return <section className="panel pm-payoff" aria-label="Expiration payoff">
    <div className="pm-payoff-head">
      <h3>Expiration P&amp;L</h3>
      <dl className="pm-payoff-reading">
        <div><dt>{ticker} at expiration</dt><dd>{money(price)}</dd></div>
        <div><dt>Profit / loss</dt><dd className={pnlColor}>{signed(pnl)}</dd></div>
      </dl>
    </div>
    <figure>
      <div className="pm-plot">
        <div className="pm-plot-surface" role="slider" tabIndex={0} aria-label={ticker + " price at expiration"}
          aria-valuemin={low} aria-valuemax={high} aria-valuenow={price}
          aria-valuetext={money(price) + ", profit / loss " + signed(pnl)}
          onPointerDown={selectPointer} onPointerMove={selectPointer}
          onPointerLeave={event => { if (event.pointerType === "mouse") setSelection(null); }}
          onBlur={() => setSelection(null)} onKeyDown={selectKey}>
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            <defs>
              <linearGradient id={gradient + "-loss"} x2="0" y1="1" y2="0">
                <stop stopColor="var(--sale)" stopOpacity=".31"/>
                <stop offset="1" stopColor="var(--sale)" stopOpacity=".025"/>
              </linearGradient>
              <linearGradient id={gradient + "-gain"} x2="0" y2="1">
                <stop stopColor="var(--purchase)" stopOpacity=".34"/>
                <stop offset="1" stopColor="var(--purchase)" stopOpacity=".04"/>
              </linearGradient>
            </defs>
            {[6, 28, 50, 72, 94].map(tick => <line key={tick} x1="0" x2="100" y1={tick} y2={tick} className="pm-gridline"/>)}
            <line x1="0" x2="100" y1={zeroY} y2={zeroY} className="pm-zero"/>
            {evenX !== null && <line x1={evenX} x2={evenX} y1="0" y2="100" className="pm-guide"/>}
            <g className="chart-series">
              {cap === 0 && <line x1={x(strike)} x2="100" y1={zeroY} y2={zeroY} className="pm-flat-line"/>}
              {bottom < 0 && region("loss")}
              {cap > 0 && region("gain")}
            </g>
            <line x1={pointX} x2={pointX} y1="0" y2="100" className="pm-crosshair"/>
          </svg>
          {evenX !== null && zeroY < 65 && evenX > 15 && evenX < 85 &&
            <span aria-hidden="true" className="pm-even-label" style={{ left: evenX + "%" }}>Break-even</span>}
          <span aria-hidden="true" className={"pm-point " + pnlColor}
            style={{ left: pointX + "%", top: pointY + "%" }}/>
        </div>
        <div className="pm-plot-axis" aria-hidden="true">
          {axisValues.map(value => <span key={value} style={{ top: y(value) + "%" }}>{signed(value)}</span>)}
        </div>
        <div className="pm-plot-prices" aria-hidden="true">
          {[low, (low + high) / 2, high].map(tick => <span key={tick}>{money(tick, high - low >= 10 ? 0 : 2)}</span>)}
        </div>
      </div>
      <figcaption>{ticker} price at expiration</figcaption>
    </figure>
  </section>;
}
