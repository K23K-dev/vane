import { useEffect, useState } from "react";
import { fetchStream } from "../../lib/api";
import { formatDate, timeEastern, todayEastern, validDate } from "../../lib/format";
import type { Indicator, Observation } from "../../lib/market";
import { pollVisible } from "../../lib/refresh";
import { hasPrices, intradayIntervalMs, type Prices } from "../../charts/candles";

const intradayIds = ["spy", "qqq", "vix", "vxn"] as const;
type IntradayId = typeof intradayIds[number];
type Bar = Prices & { closing_print?: boolean };

export function isIntradayId(id: string): id is IntradayId {
  return intradayIds.some(symbol => symbol === id);
}

type Feed = {
  configured: boolean;
  source?: "Yahoo Finance" | "Tiingo";
  session: string;
  previous_session?: string | null;
  equity_close?: string | null;
  bars: Partial<Record<IntradayId, Bar[]>>;
  // Remember an official print after merging it into a completed candle.
  auctions?: Partial<Record<IntradayId, Bar>>;
  previous_closes?: Record<string, number>;
  sectors: Record<string, number>;
  sector_as_of: string | null;
  sector_at_close?: boolean;
  warning: string | null;
};

export type Intraday = {
  day: string;
  source: NonNullable<Feed["source"]>;
  bars: Bar[];
  previous?: number;
  candle?: Observation;
};

export function isVolatility(id: string): id is "vix" | "vxn" {
  return id === "vix" || id === "vxn";
}

// VXN can have a published quote after the last complete five-minute candle.
export function vxnClosingPrint(id: string, session?: Intraday) {
  const last = session?.bars.at(-1);
  return id === "vxn" && last?.closing_print ? last : undefined;
}

function validBars(bars: Bar[], day: string) {
  return Array.isArray(bars) && bars.every((bar, i) => bar && hasPrices(bar) &&
    typeof bar.date === "string" && bar.date.startsWith(day + "T") && Number.isFinite(Date.parse(bar.date)) &&
    (!i || Date.parse(bar.date) > Date.parse(bars[i - 1].date)));
}

// A candle is stamped at its start, but an auction print is stamped at the bell.
function barEnd(bar: Bar) {
  return Date.parse(bar.date) + (bar.closing_print === true ? 0 : intradayIntervalMs);
}

function withClosingPrice(bar: Bar, value: number): Bar {
  return {...bar, value, high: Math.max(bar.high, value), low: Math.min(bar.low, value)};
}

// A fund's last five-minute trade can differ from its published daily close.
// Bar timestamps here already mark interval ends. Never put a close on an earlier bar.
function settleFund(bars: Bar[], value: number, close: Feed["equity_close"]) {
  const last = bars.at(-1)!;
  const end = Date.parse(last.date);
  // Older feeds do not identify short sessions. Only trust an explicit print or 16:00 ET.
  const bell = close ? Date.parse(close)
    : last.closing_print || timeEastern(new Date(end)) === "16:00" ? end : null;
  if (bell == null || end > bell) return;
  if (end === bell && !last.closing_print) {
    bars[bars.length - 1] = withClosingPrice(last, value);
    return;
  }
  // Missing final intervals stay empty. A closing print is a point, not a candle.
  const print = {date: new Date(bell).toISOString(), open: value, high: value, low: value, value, closing_print: true};
  if (last.closing_print) bars[bars.length - 1] = print;
  else bars.push(print);
}

function previousClose(feed: Feed, id: IntradayId, daily: Indicator) {
  const prior = feed.previous_closes?.[id];
  if (feed.previous_session) {
    // Cboe can publish extra observations on equity holidays, even between
    // the requested baseline and a settled close.
    const close = daily.history.find(p => p.date === feed.previous_session && p.value > 0);
    return close?.value ?? prior;
  }
  // Legacy ETF feeds can still use adjacent weekdays, including Friday to Monday.
  if (prior || isVolatility(id)) return prior;
  return daily.history.slice(-2).reverse().find(p => {
    if (p.value <= 0 || p.date >= feed.session) return false;
    const days = (Date.parse(feed.session) - Date.parse(p.date)) / 86400000;
    return days === 1 || (days === 3 && new Date(feed.session).getUTCDay() === 1);
  })?.value;
}

export function intradaySeries(feed: Feed | undefined, daily: Indicator): Intraday | undefined {
  if (!feed || (daily.as_of && daily.as_of > feed.session)) return;
  const {id} = daily;
  if (!isIntradayId(id)) return;
  const volatility = isVolatility(id);
  const day = feed.session;
  const rows = feed.bars[id];
  if (!rows?.length) return;
  const bars = rows.map(bar => ({...bar, date: new Date(barEnd(bar)).toISOString()}));
  if (!volatility && daily.as_of === day && daily.value != null && Number.isFinite(daily.value) && daily.value > 0) {
    settleFund(bars, daily.value, feed.equity_close);
  }
  // A late or discontinuous feed still establishes the last price, but cannot
  // establish a daily open, high or low. Keep the individual bars on the 1D chart.
  const first = Date.parse(rows[0].date);
  const last = bars.at(-1)!;
  const close = feed.equity_close ? Date.parse(feed.equity_close) + (volatility ? 15 * 60_000 : 0) : undefined;
  const continuous = timeEastern(new Date(first)) === "09:30" && first % intradayIntervalMs === 0 &&
    rows.every((row, i) => !row.closing_print && Date.parse(row.date) === first + i * intradayIntervalMs) &&
    (!close || Date.now() < close || Date.parse(last.date) === close);
  const candle = daily.as_of === day ? undefined : {
    date: day, value: last.value,
    ...(continuous && {open: bars[0].open, high: Math.max(...bars.map(b => b.high)), low: Math.min(...bars.map(b => b.low))}),
  };
  return {
    day, bars, candle, source: volatility ? "Yahoo Finance" : feed.source ?? "Tiingo",
    previous: previousClose(feed, id, daily),
  };
}

// Keep the official close once it arrives, but keep using the 1D chart's
// baseline. A saved daily change may span multiple sessions after a gap.
export function withSession(daily: Indicator, session: Intraday): Indicator {
  const {day, candle, previous} = session;
  const current = candle && (!daily.as_of || daily.as_of < day)
    ? {...daily, history: [...daily.history, candle], value: candle.value, as_of: day}
    : daily;
  if (current.as_of !== day || current.value == null) return current;
  return {...current,
    change: previous ? current.value - previous : null,
    change_pct: previous ? (current.value / previous - 1) * 100 : null};
}

export const barTime = (stamp: string) => timeEastern(new Date(stamp)) + " ET";

export function quoteTime(stamp: string) {
  const today = todayEastern();
  return stamp.startsWith(today) ? barTime(stamp) : formatDate(stamp, today) + " · " + barTime(stamp);
}

type Frame = Partial<Feed> & {done?: boolean; refresh_at?: string};
const incomplete = "Some intraday prices may be delayed or unavailable.";

async function readFrames(response: Response, signal: AbortSignal, receive: (frame: Frame) => void) {
  if (!response.headers?.get?.("content-type")?.includes("text/event-stream")) {
    const feed = await response.json();
    signal.throwIfAborted();
    receive({...feed, done: true});
    return;
  }
  const reader = response.body!.getReader();
  const cancel = () => { void reader.cancel().catch(() => {}); };
  signal.addEventListener("abort", cancel, {once: true});
  const decoder = new TextDecoder();
  let pending = "";
  try {
    for (;;) {
      const {value, done} = await reader.read();
      signal.throwIfAborted();
      if (done) throw new Error("Incomplete intraday stream");
      // A network chunk can span several events or split one anywhere, even inside UTF-8.
      const events = (pending + decoder.decode(value, {stream: true})).split(/\r?\n\r?\n/);
      pending = events.pop()!;
      for (const event of events) {
        if (!event.startsWith("data:")) continue;
        const frame: Frame = JSON.parse(event.slice(5));
        receive(frame);
        if (frame.done === true) return;
      }
    }
  } finally {
    signal.removeEventListener("abort", cancel);
    cancel();
  }
}

function validatedPrices(frame: Frame): Feed {
  const day = frame.session;
  if (frame.configured !== true || typeof day !== "string" || !validDate(day)
    || (frame.source !== undefined && frame.source !== "Tiingo" && frame.source !== "Yahoo Finance")
    || (frame.previous_session != null && (!validDate(frame.previous_session) || frame.previous_session >= day))) {
    throw new Error("Invalid quote session");
  }
  const bars: Feed["bars"] = {};
  const previous_closes: Record<string, number> = {};
  let warning = typeof frame.warning === "string" ? frame.warning : null;
  for (const id of intradayIds) {
    const rows = frame.bars?.[id];
    if (rows === undefined) continue;
    if (!validBars(rows, day)) {
      warning ??= incomplete;
      continue;
    }
    if (!rows.length) continue;
    bars[id] = rows;
    const previous = frame.previous_closes?.[id];
    if (previous && Number.isFinite(previous) && previous > 0) previous_closes[id] = previous;
  }
  const stamp = frame.sector_as_of;
  const sector_as_of = typeof stamp === "string" && stamp.startsWith(day + "T") && Number.isFinite(Date.parse(stamp))
    && frame.sectors && Object.keys(frame.sectors).length && Object.values(frame.sectors).every(Number.isFinite) ? stamp : null;
  // Older hosted responses lack the exchange calendar flag. Only use a
  // standard 16:00 ET close from those versions, never a midday batch.
  const sector_at_close = !!sector_as_of && (frame.sector_at_close === true ||
    (frame.sector_at_close === undefined && timeEastern(new Date(sector_as_of)) === "16:00"
      && Date.parse(sector_as_of) % 60000 === 0));
  const close = frame.equity_close;
  const equity_close = typeof close === "string" && close.startsWith(day + "T") && Number.isFinite(Date.parse(close))
    ? close : undefined;
  return {configured: true, source: frame.source, session: day, previous_session: frame.previous_session, equity_close, sector_at_close,
    bars, previous_closes, sectors: sector_as_of ? frame.sectors! : {}, sector_as_of, warning};
}

function merge(prior: Feed | undefined, next: Feed, completed = false): Feed {
  if (!prior || prior.source !== next.source || prior.session < next.session) return next;
  if (prior.session > next.session) return {...prior, warning: incomplete};
  // Another server may still be catching up after the bell. Never roll back a
  // verified quote, or carry one across trading sessions or providers.
  const bars = {...next.bars};
  const auctions = {...prior.auctions, ...next.auctions};
  let retained = false;
  for (const id of intradayIds) {
    const old = prior.bars[id], fresh = bars[id];
    if (!old) continue;
    const last = old.at(-1)!;
    if (!fresh || barEnd(last) > barEnd(fresh.at(-1)!)) {
      bars[id] = old;
      retained = true;
      continue;
    }
    const incoming = fresh.at(-1)!;
    // A second worker may have only the latest intervals. Union observed
    // bars from the same session, letting fresh corrections win on overlap.
    const intervals = new Map<number, Bar>();
    for (const row of [...old, ...fresh]) {
      if (!row.closing_print) intervals.set(Date.parse(row.date), row);
    }
    const rows = [...intervals.values()].sort((a, b) => barEnd(a) - barEnd(b));
    // The remaining stream frames can repeat a candle without its auction.
    // Keep the official price and expand the candle if the print is outside it.
    const print = incoming.closing_print ? incoming : last.closing_print ? last : auctions[id];
    const bar = rows.at(-1);
    if (print && bar && barEnd(bar) === barEnd(print)) {
      auctions[id] = print;
      rows[rows.length - 1] = withClosingPrice(bar, print.value);
    } else if (incoming.closing_print) rows.push(incoming);
    bars[id] = rows;
  }
  const keepSectors = prior.sector_as_of && (!next.sector_as_of ||
    Date.parse(prior.sector_as_of) > Date.parse(next.sector_as_of));
  const {sectors, sector_as_of, sector_at_close} = keepSectors ? prior : next;
  const fallback = retained || keepSectors ? incomplete : null;
  const warning = next.warning ?? (completed ? fallback : prior.warning);
  return {...next, bars, auctions, previous_closes: {...prior.previous_closes, ...next.previous_closes},
    sectors, sector_as_of, sector_at_close, warning};
}

// The intraday feed stays in the visible dashboard and never enters the daily cache.
export function useIntraday(enabled: boolean, revision?: number) {
  const [session, setSession] = useState<{feed?: Feed; warning?: string | null; settled?: boolean}>({});
  useEffect(() => {
    const {feed} = session;
    if (!enabled || !feed?.sector_as_of || feed.sector_at_close) return;
    // Match the server's two-interval limit, even when a refresh stalls or
    // returns no sectors. Repeated frames must not restart the quote's lifetime.
    const remaining = Date.parse(feed.sector_as_of) + 2 * intradayIntervalMs - Date.now();
    const expire = () => {
      setSession(current => current.feed !== feed ? current : {
        ...current, feed: {...feed, sectors: {}, sector_as_of: null, sector_at_close: false},
      });
    };
    if (remaining <= 0) return expire();
    const timer = window.setTimeout(expire, remaining);
    return () => window.clearTimeout(timer);
  }, [enabled, session]);
  useEffect(() => {
    if (!enabled) {
      setSession({});
      return;
    }
    let refreshAt = 0;
    return pollVisible(async signal => {
      let received: Feed | undefined;
      function receive(frame: Frame) {
        if (frame.configured === false && frame.done === true) {
          setSession({settled: true});
          return;
        }
        const feed = merge(received, validatedPrices(frame));
        received = feed;
        // Only the final frame knows if all quotes reached their closing bars.
        if (frame.done) refreshAt = Date.parse(frame.refresh_at ?? "") || 0;
        setSession(previous => {
          const latest = merge(previous.feed, feed, frame.done);
          return {feed: latest, warning: frame.done ? latest.warning : previous.warning,
            settled: previous.settled || frame.done};
        });
      }
      try {
        await fetchStream("/api/market/intraday?stream=1", signal, (response, request) =>
          readFrames(response, request, receive));
      } catch {
        if (!signal.aborted) setSession(previous => ({...previous, settled: true,
          warning: previous.feed ? incomplete : "Intraday prices unavailable. Showing daily closes."}));
      }
    }, () => Date.now() >= refreshAt);
  }, [enabled, revision]);
  return enabled ? session : {};
}
