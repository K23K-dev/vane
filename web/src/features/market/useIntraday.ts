import { useEffect, useState } from "react";
import { fetchStream } from "../../lib/api";
import { formatDate, timeEastern, todayEastern, validDate } from "../../lib/format";
import type { Indicator } from "../../lib/market";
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
  bars: Partial<Record<IntradayId, Bar[]>>;
  previous_closes?: Record<string, number>;
  sectors: Record<string, number>;
  sector_as_of: string | null;
  warning: string | null;
};

export type Intraday = {
  day: string;
  source: NonNullable<Feed["source"]>;
  bars: Bar[];
  previous?: number;
  candle?: Bar;
};

export function isVolatility(id: string): id is "vix" | "vxn" {
  return id === "vix" || id === "vxn";
}

function validBars(bars: Bar[], day: string) {
  return Array.isArray(bars) && bars.every((bar, i) => bar && hasPrices(bar) &&
    typeof bar.date === "string" && bar.date.startsWith(day + "T") && Number.isFinite(Date.parse(bar.date)) &&
    (!i || Date.parse(bar.date) > Date.parse(bars[i - 1].date)));
}

export function intradaySeries(feed: Feed | undefined, daily: Indicator): Intraday | undefined {
  if (!feed || (daily.as_of && daily.as_of > feed.session)) return;
  const {id} = daily;
  if (!isIntradayId(id)) return;
  const volatility = isVolatility(id);
  const day = feed.session;
  const rows = feed.bars[id];
  if (!rows?.length) return;
  // Bars are dated at the interval start. A separate closing print already
  // carries its actual time, even when it replaces a missing final bar.
  const bars = rows.map(bar => ({
    ...bar, date: new Date(Date.parse(bar.date) + (bar.closing_print === true ? 0 : intradayIntervalMs)).toISOString(),
  }));
  // An old daily snapshot must not turn a multi-session gain into a 1D move.
  const previous = daily.history.slice(-2).reverse().find(p => p.value > 0 && p.date < day &&
    (feed.previous_session ? p.date === feed.previous_session :
      !volatility && Date.parse(day) - Date.parse(p.date) <= 7 * 86400000));
  const candle = daily.as_of === day ? undefined : {
    date: day, open: bars[0].open, high: Math.max(...bars.map(b => b.high)),
    low: Math.min(...bars.map(b => b.low)), value: bars.at(-1)!.value,
  };
  return {
    day, bars, candle, source: volatility ? "Yahoo Finance" : feed.source ?? "Tiingo",
    previous: previous?.value ?? feed.previous_closes?.[id],
  };
}

// Overlay a single provisional session after loading the daily history. An
// official close always wins, and no cached indicator or price is mutated.
export function withSession(daily: Indicator, session: Intraday): Indicator {
  const {day, candle, previous} = session;
  if (!candle || (daily.as_of && daily.as_of >= day)) return daily;
  return {...daily, history: [...daily.history, candle], value: candle.value, as_of: day,
    change: previous ? candle.value - previous : null,
    change_pct: previous ? (candle.value / previous - 1) * 100 : null};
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
  return {configured: true, source: frame.source, session: day, previous_session: frame.previous_session,
    bars, previous_closes, sectors: sector_as_of ? frame.sectors! : {}, sector_as_of, warning};
}

function merge(prior: Feed | undefined, next: Feed, completed = false): Feed {
  if (!prior || prior.source !== next.source || prior.session < next.session) return next;
  if (prior.session > next.session) return {...prior, warning: incomplete};
  // Another server may still be catching up after the bell. Never roll back a
  // verified quote, or carry one across trading sessions or providers.
  const bars = {...next.bars};
  let retained = false;
  for (const id of intradayIds) {
    const old = prior.bars[id], fresh = bars[id];
    if (old && (!fresh || Date.parse(old.at(-1)!.date) > Date.parse(fresh.at(-1)!.date))) {
      bars[id] = old;
      retained = true;
    }
  }
  const keepSectors = prior.sector_as_of && (!next.sector_as_of ||
    Date.parse(prior.sector_as_of) > Date.parse(next.sector_as_of));
  const {sectors, sector_as_of} = keepSectors ? prior : next;
  const fallback = retained || keepSectors ? incomplete : null;
  const warning = next.warning ?? (completed ? fallback : prior.warning);
  return {...next, bars, previous_closes: {...prior.previous_closes, ...next.previous_closes},
    sectors, sector_as_of, warning};
}

// The intraday feed stays in the visible dashboard and never enters the daily cache.
export function useIntraday(enabled: boolean, revision?: number) {
  const [session, setSession] = useState<{feed?: Feed; warning?: string | null; settled?: boolean}>({});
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
