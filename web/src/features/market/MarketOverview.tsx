import { useMemo, useRef, useState } from "react";
import { ArrowUpRight, Bitcoin, ChartCandlestick } from "lucide-react";
import { changeLabel, level, observationDate, type Indicator, type Sector } from "../../lib/market";
import { useHistory } from "../../lib/useHistory";
import { tradingViewStockChart } from "../../lib/tradingView";
import { formatDate, signedPct, todayEastern } from "../../lib/format";
import { drawdownSeries } from "../../charts/drawdown";
import { revealChart } from "../../charts/interaction";
import { ctaPreviewCloses, ctaSeries } from "../../charts/cta";
import FullHistory, { LoadingHistory } from "../../charts/FullHistory";
import MarketHighlights from "./MarketHighlights";
import DipSignals from "./DipSignals";
import MarketHistory, { Sparkline } from "../../charts/MarketHistory";
import { debtAmount } from "../../charts/MarginDebt";
import CryptoPanel from "./CryptoPanel";
import { useCrypto } from "./useCrypto";
import { intradaySeries, isIntradayId, isVolatility, quoteTime, useIntraday, withSession, type Intraday } from "./useIntraday";
import MarketPage, { type MarketPageProps } from "./MarketPage";

const metrics = [
  ["spy", "S&P 500", "SPY"], ["qqq", "Nasdaq-100", "QQQ"],
  ["vix", "S&P 500 volatility", "VIX"], ["vxn", "Nasdaq volatility", "VXN"],
  ["cape", "Shiller P/E", "CAPE"],
  ["sector_breadth", "Sector breadth", "Breadth", "Above 50-day avg"],
  ["margin_debt", "Margin debt", "Margin debt", "FINRA · Monthly"],
  ["cta", "CTA positioning", "CTA model", "S&P 500 · Daily"],
  ["put_call", "Put/call ratio", "Put/call ratio", "Cboe total · Daily"],
] as const;

const periods = [["day_pct", "1D"], ["month_pct", "1M"], ["ytd_pct", "YTD"]] as const;

// Only the hosted feed can arrive before the summary. These labels let its
// bars stand alone without supplying any daily closes or historical peaks.
const sessionLabels: Indicator[] = metrics.flatMap(([id, name, symbol]) => {
  if (!isIntradayId(id)) return [];
  return [{
    id, label: isVolatility(id) ? name : name + " · " + symbol, unit: isVolatility(id) ? "index" : "usd",
    value: null, as_of: null, change: null, change_pct: null, history: [], note: null,
    source: "Yahoo Finance", source_url: "https://finance.yahoo.com/",
  }];
});

function SectorPerformance({ sectors = [], loading, feed, expected }: {
  sectors?: Sector[]; loading: boolean; feed: ReturnType<typeof useIntraday>["feed"]; expected?: string;
}) {
  const [period, setPeriod] = useState<typeof periods[number][0]>("day_pct");
  const day = feed?.session;
  const useQuote = (s: Sector) => s.as_of !== day || (feed?.sector_at_close && feed.previous_session &&
    (s.day_pct == null || s.previous_session !== feed.previous_session));
  const intraday = period === "day_pct" && day && feed.sector_as_of && sectors.length === 11 &&
    sectors.some(useQuote) &&
    sectors.every(s => (!s.as_of || s.as_of <= day) && Number.isFinite(feed.sectors[s.ticker])) ? feed : undefined;
  const lagging = expected && !intraday && sectors.some(s => s.as_of && s.as_of < expected);
  const ranked = sectors.map(s => ({ ticker: s.ticker, name: s.name,
    change: intraday && useQuote(s) ? intraday.sectors[s.ticker] : s[period] }))
    .sort((a, b) => (b.change ?? -Infinity) - (a.change ?? -Infinity));
  const scale = Math.max(0.01, ...ranked.map(s => Math.abs(s.change ?? 0)));
  const up = ranked.filter(s => (s.change ?? 0) > 0).length;
  const down = ranked.filter(s => (s.change ?? 0) < 0).length;
  const flat = ranked.filter(s => s.change === 0).length;

  return <section className="market-panel market-sectors" aria-label="Sector performance">
    <div className="market-panel-head">
      <h2>Sector performance{intraday?.sector_as_of ? <small>{quoteTime(intraday.sector_as_of)}</small>
        : lagging && <small role="status">Awaiting {formatDate(expected, todayEastern())} close</small>}</h2>
      <div className="market-segment" role="group" aria-label="Sector return period">
        {periods.map(([id, label]) =>
          <button key={id} type="button" aria-pressed={period === id} onClick={() => setPeriod(id)}>{label}</button>)}
      </div>
    </div>
    {loading ? <div className="sector-grid" aria-busy="true">
      {Array.from({length: 12}, (_, i) => <span key={i} className="skeleton"/>)}
    </div> : ranked.length ? <div className="sector-grid">
      {ranked.map(({ ticker, name, change }) => {
        const value = signedPct(change);
        const tint = change ? 5 + 16 * Math.abs(change) / scale : 0;
        return <a key={ticker} className="sector-tile" href={tradingViewStockChart(ticker, "AMEX")} target="_blank" rel="noreferrer"
          aria-label={`View ${ticker} on TradingView`} aria-description={`${name} ${value}`}
          data-direction={change ? (change > 0 ? "up" : "down") : undefined}
          style={{backgroundColor: `color-mix(in srgb, var(--move) ${tint}%, var(--surface))`}}>
          <span>{name}</span>
          <small>{ticker}<ArrowUpRight size={13} aria-hidden="true"/></small>
          <strong>{value}</strong>
        </a>;
      })}
      <div className="sector-totals" aria-live="polite">
        {up + down + flat > 0 ? <>
          <div>
            <span className="market-up">{up} up</span>
            {flat > 0 && <span>{flat} flat</span>}
            <span className="market-down">{down} down</span>
          </div>
          <div className="sector-distribution" aria-hidden="true">{ranked.map(({ticker, change}) =>
            <i key={ticker} className={change ? (change > 0 ? "market-up" : "market-down") : undefined}/>
          )}</div>
        </> : "Returns unavailable"}
      </div>
    </div> : <p className="sector-empty">Sector returns are unavailable.</p>}
  </section>;
}

type OverviewProps = MarketPageProps & {
  onSignals?: () => void;
};

type Props = OverviewProps & {
  cryptoOpen?: boolean;
  onCryptoChange: (open: boolean) => void;
};

export default function MarketOverview({cryptoOpen = false, onCryptoChange, ...stocks}: Props) {
  const [focus, setFocus] = useState("spy");
  const bitcoin = useCrypto("btc", cryptoOpen, stocks.revision);
  const sentiment = useCrypto("crypto_fear_greed", cryptoOpen, stocks.revision);
  const selector = <div className="market-segment market-view" role="group" aria-label="Market view">
    <button type="button" aria-pressed={!cryptoOpen} onClick={() => onCryptoChange(false)}>
      <ChartCandlestick size={16} aria-hidden="true"/>Stocks
    </button>
    <button type="button" aria-pressed={cryptoOpen} onClick={() => onCryptoChange(true)}>
      <Bitcoin size={16} aria-hidden="true"/>Crypto
    </button>
  </div>;
  const page = cryptoOpen ? {loading: bitcoin.loading || sentiment.loading, onRefresh: stocks.onRefresh, error: ""}
    : stocks;
  return <MarketPage title="Market overview" selector={selector} {...page}>
    {cryptoOpen ? <CryptoPanel bitcoin={bitcoin} sentiment={sentiment} revision={stocks.revision}/> :
      <StockOverview {...stocks} focus={focus} setFocus={setFocus}/>}
  </MarketPage>;
}

function drawdown(data: MarketPageProps["data"], series?: Indicator) {
  if (!data || !series) return;
  const priorHigh = data.prior_highs?.[series.id];
  // Older cached summaries contain only recent closes, with no earlier peak.
  if (data.partial_history?.includes(series.id) && !priorHigh) return;
  return drawdownSeries(series, priorHigh);
}

function StockOverview({data, revision, onSignals, focus, setFocus, ...status}: OverviewProps & {
  focus: string; setFocus: (id: string) => void;
}) {
  const initial = status.loading && !data;
  const dashboard = useRef<HTMLDivElement>(null);
  // Hosted stock pages always have a feed. Start it alongside the summary,
  // but never overlay new bars on an unverified, saved overview.
  const enabled = !status.saved && !!data?.intraday_enabled;
  const opening = import.meta.env.VITE_HOSTED_RESEARCH === "1" && (!data || (!!status.saved && !status.error));
  const quotes = useIntraday(enabled || opening, revision);
  const quotePending = opening || (enabled && !quotes.settled)
    || (!!status.saved && !status.error && !!data?.intraday_enabled);
  const {feed, warning} = enabled || !data ? quotes : {};
  const sessionDay = feed?.session;
  const sectorsCovered = warning === "Intraday sector prices unavailable." && sessionDay
    && data?.sectors.length === 11 && data.sectors.every(s => s.as_of && s.as_of >= sessionDay && s.day_pct != null);
  function selectMarket(id: string) {
    setFocus(id);
    requestAnimationFrame(() => revealChart(dashboard.current?.querySelector(".market-history")));
  }
  const today = todayEastern();
  // Intraday frames never change the daily SPX close or its running peak.
  const { daily, spx, marketDate } = useMemo(() => {
    const daily = new Map(data?.indicators.map(series => [series.id, series]));
    const spx = drawdown(data, daily.get("spx"))?.history.at(-1);
    const closes = ["spy", "qqq", "spx"].map(id => daily.get(id)?.as_of ?? "");
    const marketDate = [...closes, data?.expected_session ?? ""].sort().at(-1)!;
    return { daily, spx, marketDate };
  }, [data]);
  // Older summaries can be too short for 12M momentum. Reuse the chart cache
  // for those responses only. A normal overview needs no SPX history request.
  const spxPreview = daily.get("spx");
  const shortPreview = !status.saved && data?.partial_history?.includes("spx")
    && spxPreview && spxPreview.history.length < ctaPreviewCloses;
  const {entry: spxHistory, failed: spxFailed} = useHistory(shortPreview ? "spx" : undefined, data?.as_of, revision, spxPreview);
  const cta = useMemo(() => {
    if (spxHistory && spxHistory.snapshot === data?.as_of) {
      return ctaSeries({...spxHistory.series, history: spxHistory.series.history.slice(-ctaPreviewCloses)});
    }
    return ctaSeries(spxPreview);
  }, [spxPreview, spxHistory, data?.as_of]);
  const { indicators, sessions, spy, qqq } = useMemo(() => {
    const indicators = new Map(daily);
    if (cta) indicators.set("cta", cta);
    const sessions = new Map<string, Intraday>();
    for (const series of data?.indicators ?? sessionLabels) {
      const {id} = series;
      const session = intradaySeries(feed, series);
      if (session) {
        sessions.set(id, session);
        indicators.set(id, withSession(series, session));
      }
    }
    // A hosted snapshot can outlive these feeds' seven-day fallback.
    for (const id of ["fear_greed", "put_call"]) {
      const day = indicators.get(id)?.as_of;
      if (!day || day > today || Date.parse(today) - Date.parse(day) > 7 * 86_400_000) {
        indicators.delete(id);
      }
    }
    return { indicators, sessions, spy: drawdown(data, indicators.get("spy")), qqq: drawdown(data, indicators.get("qqq")) };
  }, [data, daily, today, feed, cta]);
  const selected = focus === spy?.id ? spy : focus === qqq?.id ? qqq : indicators.get(focus);
  const sourceId = focus === "cta" ? "spx" : focus === spy?.id ? "spy" : focus === qqq?.id ? "qqq" : focus;
  const intraday = sessions.get(sourceId);
  return <>
    {warning && !sectorsCovered && <p className="chart-notice" role="status">{warning}</p>}
    <div className="market-columns" ref={dashboard}>
      <MarketHighlights sentiment={indicators.get("fear_greed")} spy={spy} qqq={qqq}
        marketDate={marketDate} today={today} loading={initial}
        focus={focus} onFocusChange={selectMarket}/>
      <section className="market-panel market-indicators" aria-label="Market indicators" aria-busy={initial}>
        <div className="market-indicator-head">
          <h2>Market indicators</h2><span>Value</span><span>Change</span>
        </div>
        <div className="market-tape">{metrics.map(([id, label, symbol, subtitle = label]) => {
          const series = indicators.get(id);
          const session = sessions.get(id);
          const bars = session?.candle && session.bars;
          const monthly = id === "cape" || id === "margin_debt";
          const stale = series?.as_of && (monthly ? data?.stale_monthly?.includes(id)
            : data?.expected_session && series.as_of < data.expected_session);
          const stamp = bars ? quoteTime(bars.at(-1)!.date)
            : stale ? "As of " + (monthly ? observationDate(series.as_of, true) : formatDate(series.as_of, today))
            : isVolatility(id) && series?.as_of ? formatDate(series.as_of, today) : undefined;
          const detail = stamp ?? subtitle;
          const change = series?.unit === "usd" ? series.change_pct : series?.change;
          return <button key={id} className="market-metric" type="button" data-indicator={id}
            aria-label={"View " + label + " history"} aria-pressed={focus === id}
            aria-description={stale ? detail : undefined}
            data-trend={change ? (change > 0 ? "up" : "down") : undefined}
            onClick={() => selectMarket(id)}>
            <span className="market-symbol" data-timed={stamp ? true : undefined} data-stale={stale || undefined}>
              <b>{symbol}</b><span>{detail}</span>
            </span>
            <strong>{initial && !series ? <span className="skeleton"/> : !series ? "—" : id === "margin_debt" ? debtAmount(series.value) : level(series.value, series.unit)}</strong>
            <span className="market-change">{initial && series?.change == null ? <span className="skeleton"/> : series ? changeLabel(series) : "—"}</span>
            {series && <Sparkline points={bars ?? series.history}/>}
          </button>;
        })}</div>
      </section>
      {focus === "cta" && shortPreview && !spxHistory && !spxFailed ? <LoadingHistory focus={focus}/> :
        (selected || (focus === "cta" && daily.has("spx"))) && (!data || data.partial_history?.includes(sourceId)) ?
        <FullHistory key={focus} id={sourceId} snapshot={data?.as_of} focus={focus} revision={revision}
          quotePending={quotePending} historyStart={data?.history_start?.[sourceId]}
          preview={daily.get(sourceId) ?? indicators.get(sourceId)} comparison={daily.get("spy")} intraday={intraday}/> :
        initial ? <LoadingHistory focus={focus} label="Loading market history…"/> :
        selected && (selected.value !== null || selected.history.length > 0) ? <MarketHistory indicator={selected} key={selected.id}
          spy={focus === "margin_debt" ? daily.get("spy") : undefined} intraday={intraday}/> :
        <section className="market-panel market-history market-wait" role="status">
          <h2>Indicator history</h2><p>Market history is unavailable.</p>
        </section>}
      <SectorPerformance sectors={data?.sectors} loading={initial} feed={feed} expected={data?.expected_session}/>
      <DipSignals spx={spx} vix={daily.get("vix")} loading={initial}
        marketDate={marketDate} today={today} onOpen={onSignals}/>
    </div>
  </>;
}
