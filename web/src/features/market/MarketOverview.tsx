import { useMemo, useRef, useState } from "react";
import {
  Boxes, Cpu, Factory, Fuel, HeartPulse, House, Landmark, RadioTower, ShoppingBag,
  ShoppingBasket, Zap, type LucideIcon,
} from "lucide-react";
import { changeLabel, level, type Sector } from "../../lib/market";
import { openingIndicator } from "../../lib/historyStore";
import { tradingViewChart } from "../../lib/tradingView";
import { signedPct, todayEastern } from "../../lib/format";
import { drawdownSeries } from "../../charts/drawdown";
import FullHistory from "../../charts/FullHistory";
import MarketHighlights from "./MarketHighlights";
import DipSignals from "./DipSignals";
import MarketHistory, { Sparkline } from "../../charts/MarketHistory";
import { debtAmount } from "../../charts/MarginDebt";
import CryptoPanel from "./CryptoPanel";
import MarketPage, { type MarketPageProps } from "./MarketPage";

const metrics = [
  ["spy", "S&P 500", "SPY"], ["qqq", "Nasdaq-100", "QQQ"], ["sector_breadth", "Sector breadth", "Breadth"],
  ["vix", "S&P 500 volatility", "VIX"], ["vxn", "Nasdaq volatility", "VXN"], ["cape", "Shiller P/E", "CAPE"],
  ["margin_debt", "Margin debt", "Margin debt"],
  ["treasury10y", "10-year Treasury", "10Y"], ["yield_curve", "Yield curve", "10Y − 2Y"], ["effr", "Fed funds rate", "EFFR"],
] as const;
const sectorsByTicker: Record<string, LucideIcon> = {
  XLC: RadioTower, XLK: Cpu, XLY: ShoppingBag, XLRE: House, XLI: Factory, XLB: Boxes,
  XLV: HeartPulse, XLF: Landmark, XLP: ShoppingBasket, XLU: Zap, XLE: Fuel,
};
const periods = [["day_pct", "1D"], ["month_pct", "1M"], ["ytd_pct", "YTD"]] as const;

function SectorTable({ sectors }: { sectors: Sector[] }) {
  const [period, setPeriod] = useState<typeof periods[number][0]>("day_pct");
  const sorted = [...sectors].sort((a, b) => (b[period] ?? -Infinity) - (a[period] ?? -Infinity));
  const scale = Math.max(0.01, ...sectors.map(s => Math.abs(s[period] ?? 0)));
  const up = sectors.filter(s => (s[period] ?? 0) > 0).length;
  const down = sectors.filter(s => (s[period] ?? 0) < 0).length;
  const flat = sectors.filter(s => s[period] === 0).length;
  return <section className="market-panel market-sectors">
    <div className="market-panel-head">
      <h2>Sector performance</h2>
      {up + down + flat > 0 && <div className="market-participation" aria-label="Sector direction">
        <span className="market-up">{up} up</span>
        {flat > 0 && <span>{flat} flat</span>}
        <span className="market-down">{down} down</span>
      </div>}
      <div className="market-segment" aria-label="Sector return period">
        {periods.map(([id, label]) =>
          <button key={id} type="button" aria-pressed={period === id} onClick={() => setPeriod(id)}>{label}</button>)}
      </div>
    </div>
    <div className="market-sector-list">{sorted.map(s => {
      const v = s[period];
      const chart = tradingViewChart(s.ticker);
      const Icon = sectorsByTicker[s.ticker];
      return <div key={s.ticker} className="market-sector-row">
        <span>{Icon && <Icon aria-hidden="true"/>}{s.name}</span>
        <small>{chart ? <a href={chart} target="_blank" rel="noreferrer" aria-label={`View ${s.ticker} on TradingView`}>{s.ticker}</a> : s.ticker}</small>
        <i className="market-bar-track" aria-hidden="true">
          <i className={v != null && v < 0 ? "neg" : "pos"} style={{width: (Math.abs(v ?? 0) / scale * 50) + "%"}}/>
        </i>
        <b className={v ? (v < 0 ? "market-down" : "market-up") : undefined}>{signedPct(v)}</b>
      </div>;
    })}</div>
  </section>;
}

type Props = MarketPageProps & {
  onSignals?: () => void;
  cryptoOpen?: boolean;
  onCryptoChange: (open: boolean) => void;
};

export default function MarketOverview({data, revision, onSignals, cryptoOpen = false, onCryptoChange, ...status}: Props) {
  const {loading} = status;
  const dashboard = useRef<HTMLDivElement>(null);
  const [marketFocus, setMarketFocus] = useState<string>(openingIndicator);
  const focus = cryptoOpen ? "" : marketFocus;
  function selectMarket(id: string) {
    if (cryptoOpen) onCryptoChange(false);
    setMarketFocus(id);
    // On narrow screens the selector sits below the chart.
    requestAnimationFrame(() => {
      const chart = dashboard.current?.querySelector(".market-history");
      if (!chart) return;
      const top = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
      if (chart.getBoundingClientRect().top < top) chart.scrollIntoView({ block: "start" });
    });
  }
  const today = todayEastern();
  const { indicators, spy, qqq, spx, marketDate } = useMemo(() => {
    const indicators = new Map(data?.indicators.map(series => [series.id, series]));
    function drawdown(id: string) {
      const priorHigh = data?.prior_highs?.[id];
      // Older cached summaries contain only recent closes, with no earlier peak.
      if (data?.partial_history?.includes(id) && !priorHigh) return;
      return drawdownSeries(indicators.get(id), priorHigh);
    }
    const spx = drawdown("spx")?.history.at(-1);
    const marketDate = ["spy", "qqq", "spx"].map(id => indicators.get(id)?.as_of ?? "").sort()[2];
    // A hosted snapshot can outlive the sentiment feed's seven-day fallback.
    const day = indicators.get("fear_greed")?.as_of;
    if (!day || day > today || Date.parse(today) - Date.parse(day) > 7 * 86_400_000) {
      indicators.delete("fear_greed");
    }
    return { indicators, spy: drawdown("spy"), qqq: drawdown("qqq"), spx, marketDate };
  }, [data, today]);
  const selected = focus === spy?.id ? spy : focus === qqq?.id ? qqq : indicators.get(focus);
  const sourceId = focus === spy?.id ? "spy" : focus === qqq?.id ? "qqq" : focus;
  return <MarketPage title="Market overview" marketDate={marketDate} {...status}>
    <div className="market-columns" ref={dashboard}>
      <MarketHighlights sentiment={indicators.get("fear_greed")} spy={spy} qqq={qqq}
        marketDate={marketDate} today={today}
        focus={focus} onFocusChange={selectMarket}/>
      <CryptoPanel open={cryptoOpen} onToggle={() => onCryptoChange(!cryptoOpen)} revision={revision}/>
      <section className="market-panel market-indicators" aria-label="Market indicators">
        <div className="market-indicator-head">
          <h2>Market indicators</h2><span>Value</span><span>Change</span>
        </div>
        <div className="market-tape">{metrics.map(([id, label, symbol]) => {
          const series = indicators.get(id);
          const isDebt = id === "margin_debt";
          const subtitle = isDebt ? "FINRA · Monthly" : id === "sector_breadth" ? "Above 50-day avg" : label;
          const change = series?.unit === "usd" ? series.change_pct : series?.change;
          return <button key={id} className="market-metric" type="button"
            aria-label={"View " + label + " history"} aria-pressed={focus === id}
            data-trend={change ? (change > 0 ? "up" : "down") : undefined}
            onClick={() => selectMarket(id)}>
            <span className="market-symbol"><b>{symbol}</b><span>{subtitle}</span></span>
            <strong>{!series ? "—" : isDebt ? debtAmount(series.value) : level(series.value, series.unit)}</strong>
            <span className="market-change">{series ? changeLabel(series) : "—"}</span>
            {series && <Sparkline points={series.history}/>}
          </button>;
        })}</div>
      </section>
      {!cryptoOpen && (selected && data?.partial_history?.includes(sourceId) ?
        <FullHistory key={focus} id={sourceId} snapshot={data.as_of} focus={focus} revision={revision}
          preview={indicators.get(sourceId)} comparison={indicators.get("spy")}/> :
        selected && (selected.value !== null || selected.history.length > 0) ? <MarketHistory indicator={selected} key={selected.id}
          spy={focus === "margin_debt" ? indicators.get("spy") : undefined}/> :
        <section className="market-panel market-history market-wait" role="status">
          <h2>Indicator history</h2><p>{loading ? "Loading market history…" : "Market history is unavailable."}</p>
        </section>)}
      {data ? <SectorTable sectors={data.sectors}/> :
        <section className="market-panel market-sectors market-wait" aria-busy={loading}>
          <h2>Sector performance</h2><p>{loading ? "Loading sector returns…" : "Sector returns are unavailable."}</p>
        </section>}
      <DipSignals spx={spx} vix={indicators.get("vix")}
        marketDate={marketDate} today={today} onOpen={onSignals}/>
    </div>
  </MarketPage>;
}
