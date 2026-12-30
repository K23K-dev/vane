import { useEffect, useMemo, useState } from "react";
import { fetchJson } from "../../lib/api";
import { recentlyLoaded } from "../../lib/refresh";
import { useTabCache } from "../../lib/tabCache";
import { loadRates } from "../../lib/treasury";
import { clearFilters, defaultSort, type Asset, type ScreenState, type Snapshot } from "./screen";
import { hostedScreener } from "./source";
import type { Values } from "./catalog";

function initialScreen(asset: Asset, scope = ""): ScreenState {
  return {filters: clearFilters, period: 3, sort: defaultSort(asset),
    rules: [], view: asset === "bond" ? scope ? "Holdings" : "Terms" : "Overview"};
}

type Details = {
  asset: Asset; as_of: string; next: number | null;
  items: Record<string, {metrics: Values; retrieved: string; cached?: boolean; missing: string[]}>;
};

// Retain a failed check's cooldown across tab switches without changing the server timestamp.
const retryAfter = new WeakMap<Snapshot, number>();
const indexes = new Map([["sp500", "S&P 500"], ["nasdaq100", "Nasdaq-100"]]);
function nextCheck(snapshot?: Snapshot) {
  const directory = snapshot?.directory;
  if (!snapshot || snapshot.scope || snapshot.asset === "bond" || !directory || !["neon", "local"].includes(directory.source ?? "")
      || !directory.next_check || !/(Z|[+-]\d\d:\d\d)$/.test(directory.next_check)) return;
  const due = Date.parse(directory.next_check);
  if (Number.isFinite(due)) return Math.max(due, retryAfter.get(snapshot) ?? 0);
}

async function lists(scope: string, signal: AbortSignal) {
  if (!scope) return [""];
  const { symbols } = await fetchJson<{symbols: string[]}>("/api/screener/universe?index=" + scope, signal);
  const chunks: string[] = [];
  for (let i = 0; i < symbols.length; i += 50) chunks.push(symbols.slice(i, i + 50).join(","));
  return chunks;
}

function validate(next: Snapshot, asset: Asset) {
  if ((next.asset ?? "stock") !== asset) throw new Error("Unexpected asset type. Restart Vane and try again.");
  if (!next.rows?.length || !next.as_of) throw new Error("No matching instruments returned.");
  if (asset === "bond") return;
  if (next.directory && (next.rows.length !== next.universe_size ||
      new Set(next.rows.map(row => row.symbol)).size !== next.rows.length)) {
    throw new Error("Incomplete exchange listing directory. Refresh to retry.");
  }
  if (next.dates?.length < 64 || next.dates.at(-1) !== next.as_of
      || next.rows.some(row => !Array.isArray(row.history) || row.history.length > next.dates.length
        || (row.price != null && !Number.isFinite(row.price)) || row.history.some(value => !Number.isFinite(value) || value <= 0))) {
    throw new Error("The screener received incomplete price history.");
  }
}

export function useScreener(asset: Asset) {
  const cache = useTabCache();
  const [screen, setScreen] = useState(cache.screens[asset] ?? initialScreen(asset));
  const [selection, setSelection] = useState(cache.universes[asset] ?? "");
  // Hosted index membership is part of the daily directory. Keep that single
  // publication intact when switching between a subset and the entire market.
  const publishedIndexes = hostedScreener() && asset === "stock";
  const scope = publishedIndexes ? "" : selection;
  const [data, setData] = useState(cache.snapshots[asset]?.data);
  const [rates, setRates] = useState(cache.treasury?.rates);
  const [loading, setLoading] = useState(!data);
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");
  const [request, setRequest] = useState(0);

  useEffect(() => { cache.screens[asset] = screen; }, [asset, cache, screen]);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let timer: number | undefined;
    let pending = false;

    function schedule() {
      window.clearTimeout(timer);
      if (signal.aborted || pending || document.visibilityState !== "visible") return;
      const due = nextCheck(cache.snapshots[asset]?.data);
      if (due == null) return;
      const delay = due - Date.now();
      if (delay > 0) timer = window.setTimeout(schedule, Math.min(delay, 2_147_483_647));
      else void load(false);
    }

    function updateRates() {
      if (asset !== "bond") void loadRates(cache, signal).then(next => {
        if (!signal.aborted) setRates(next);
      });
    }

    async function load(refresh: boolean) {
      pending = true;
      const started = Date.now();
      updateRates();
      setLoading(true);
      setError("");
      setProgress("");
      try {
        const hosted = hostedScreener();
        const chunks = hosted || asset === "bond" ? [""] : await lists(scope, signal);
        const pages: {query: URLSearchParams; snapshot: Snapshot}[] = [];
        const skipped: string[] = [];
        for (const [i, symbols] of chunks.entries()) {
          const query = new URLSearchParams();
          if (hosted || asset !== "stock") query.set("asset", asset);
          if (asset === "bond" && scope) query.set("fund", scope);
          if (symbols) query.set("symbols", symbols);
          if (refresh && !hosted) query.set("refresh", "true");
          if (chunks.length > 1) setProgress("Daily prices · batch " + (i + 1) + " of " + chunks.length);
          try {
            const snapshot = await fetchJson<Snapshot>("/api/screener" + (query.size ? "?" + query : ""), signal);
            signal.throwIfAborted();
            validate(snapshot, asset);
            if (asset === "bond" && (snapshot.scope ?? "") !== scope) throw new Error("The bond list changed. Refresh to retry.");
            if (hosted) {
              const published = asset === "bond"
                ? !snapshot.directory && snapshot.source === (scope ? "sec-nport" : "fiscal-data")
                : snapshot.directory?.source === "neon" && snapshot.directory.version;
              if (snapshot.details || !published) throw new Error("Published screener data unavailable. Refresh to retry.");
            }
            if (pages.length && snapshot.as_of !== pages[0].snapshot.as_of) {
              throw new Error("A price batch used an older session.");
            }
            pages.push({query, snapshot});
          } catch (cause) {
            if (signal.aborted || chunks.length === 1) throw cause;
            skipped.push(...symbols.split(","));
          }
        }
        if (!pages.length) throw new Error("No price batches available. Try refreshing.");
        const first = pages[0].snapshot;
        const warnings = new Set(pages.flatMap(p => p.snapshot.warnings ?? []));
        if (skipped.length) warnings.add("Some price batches were unavailable or had a different date.");
        // Validate the full directory first. Only priced listings enter the UI cache,
        // search and on-demand scans. Bonds use their own price and yield fields.
        const rows = pages.flatMap(({snapshot}) => snapshot.details
          ? snapshot.rows.map(row => ({...row, unavailable: ["details"]})) : snapshot.rows)
          .filter(row => asset === "bond" || (row.price != null && row.price > 0))
          .map(r => r.pattern ? {...r, metrics: {...r.metrics, S075: r.pattern}} : r);
        if (!rows.length) throw new Error("Market prices unavailable. Refresh to retry.");
        const next: Snapshot = {
          ...first, scope, rows, universe_size: first.directory ? rows.length
            : pages.reduce((sum, p) => sum + p.snapshot.universe_size, skipped.length),
          omitted: [...skipped, ...pages.flatMap(p => p.snapshot.omitted ?? [])],
          warnings: [...warnings], stale: pages.some(p => p.snapshot.stale),
          partial: warnings.size > 0 || pages.some(p => p.snapshot.partial),
        };
        const publish = () => {
          signal.throwIfAborted();
          setData({...next, warnings: [...warnings]});
        };
        publish();
        let done = 0, missing = 0, reused = 0;
        for (const {snapshot, query} of pages) {
          if (hosted || !snapshot.details || snapshot.stale) continue;
          query.set("as_of", snapshot.as_of);
          let offset = 0;
          while (offset < snapshot.rows.length) {
            setProgress("Loading details · " + done + " of " + next.rows.length);
            query.set("offset", String(offset));
            try {
              const page = await fetchJson<Details>("/api/screener/details?" + query, signal);
              signal.throwIfAborted();
              if (page.asset !== asset || page.as_of !== next.as_of) throw new Error("Detail dates changed.");
              const end = page.next ?? snapshot.rows.length;
              if (end <= offset || end > snapshot.rows.length) throw new Error("Invalid page.");
              const included = new Set(snapshot.rows.slice(offset, end).map(row => row.symbol));
              next.rows = next.rows.map(row => {
                if (!included.has(row.symbol)) return row;
                const item = page.items[row.symbol];
                if (!item || item.missing.length) missing++;
                if (!item) return row;
                if (item.cached) reused++;
                const sector = row.sector === "Other" ? item.metrics.S018 ?? item.metrics.E003 : row.sector;
                return {...row, sector: String(sector ?? row.sector), retrieved: item.retrieved, cached: item.cached, unavailable: item.missing,
                  pe: row.pe ?? (typeof item.metrics.S168 === "number" ? item.metrics.S168 : null),
                  metrics: {...row.metrics, ...item.metrics}};
              });
              done += end - offset;
              offset = end;
              publish();
            } catch {
              signal.throwIfAborted();
              missing += snapshot.rows.length - offset;
              break;
            }
          }
        }
        if (missing) warnings.add("Some secondary data was unavailable for " + missing + " symbols.");
        if (reused) warnings.add("Reused same-session details for " + reused + " symbols after a feed error.");
        next.warnings = [...warnings];
        next.partial = next.partial || Boolean(missing || reused);
        signal.throwIfAborted();
        // Reuse this exact snapshot when returning to the tab, including the
        // market data already loaded for its rows.
        setData(next);
        cache.snapshots[asset] = {data: next, received: Date.now()};
      } catch (cause) {
        if (!signal.aborted) setError(cause instanceof Error ? cause.message : "Couldn’t load the screener.");
      } finally {
        if (!signal.aborted) {
          pending = false;
          setLoading(false);
          setProgress("");
          // An error can leave the last good snapshot in place. A slow publisher
          // can also return an already-expired deadline even after a successful GET.
          const current = cache.snapshots[asset]?.data;
          const due = nextCheck(current);
          if (current && due != null && due <= started) retryAfter.set(current, Date.now() + 60_000);
          schedule();
        }
      }
    }
    const cached = cache.snapshots[asset];
    const reusable = cached && cached.data.scope === scope && (nextCheck(cached.data) != null ||
      recentlyLoaded(cached.received, cached.data.partial || cached.data.stale ? 300_000 : 900_000));
    if (request || !reusable) void load(!!request);
    else {
      schedule();
      if (!pending) updateRates();
    }
    if (asset !== "bond" && !scope) {
      document.addEventListener("visibilitychange", schedule);
      window.addEventListener("focus", schedule);
    }
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", schedule);
      window.removeEventListener("focus", schedule);
    };
  }, [asset, cache, request, scope]);

  function chooseScope(next: string) {
    if (selection === next) return;
    cache.universes[asset] = next;
    if (!publishedIndexes) {
      delete cache.snapshots[asset];
      setData(undefined);
      setRequest(0);
    }
    setScreen(initialScreen(asset, next));
    setSelection(next);
  }
  const memberships = useMemo(() => {
    if (!hostedScreener() || asset !== "stock") return;
    return new Map([...indexes].map(([id, label]) =>
      [id, data?.rows.filter(row => String(row.metrics?.S009 ?? "").split(" / ").includes(label)) ?? []]));
  }, [asset, data]);
  const subset = useMemo(() => {
    const rows = memberships?.get(selection);
    return data && rows ? {...data, rows, universe_size: rows.length} : data;
  }, [data, memberships, selection]);
  return {screen, setScreen, data: subset, rates, loading, progress, error, scope: selection, chooseScope,
    memberships,
    refresh: () => setRequest(n => n + 1)};
}
