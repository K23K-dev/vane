import { hasPrices } from "../charts/candles";
import type { Indicator } from "./market";
import { recentlyLoaded } from "./refresh";
import { chartDatabase, saveLocal, storageKeys } from "./storage";

const eligible = new Set([
  "spy", "spx", "vix", "cape", "vxo", "qqq", "sector_breadth", "vxn", "margin_debt", "put_call",
]);
const {store} = chartDatabase;
export type HistoryCheck = (series: Indicator) => boolean;
export type HistoryEntry = { snapshot: string; series: Indicator; years?: number };
type Stored = HistoryEntry & { savedAt: number };

// A short window must never stand in for full history in Signals or CTA.
export const historyKey = (id: string, years?: number) => years ? id + "?years=" + years : id;

export function recentSnapshot(stamp: string) {
  return recentlyLoaded(Date.parse(stamp), 86_400_000);
}

function canStore(id: string, snapshot: string) {
  return eligible.has(id) && (id === "vxo" || recentSnapshot(snapshot));
}

// A denied, full or blocked browser database must never hold up the network.
function access(id: string, write?: Stored, timeout = 2000): Promise<Stored | undefined> {
  return new Promise(resolve => {
    let done = false;
    function finish(value?: Stored) {
      done = true;
      window.clearTimeout(timer);
      resolve(value);
    }
    const timer = window.setTimeout(finish, timeout);
    try {
      const open = indexedDB.open(chartDatabase.name, chartDatabase.version);
      open.onerror = open.onblocked = () => finish();
      open.onupgradeneeded = () => open.result.createObjectStore(store);
      open.onsuccess = () => {
        const db = open.result;
        try {
          if (done) return;
          const tx = db.transaction(store, write ? "readwrite" : "readonly");
          const data = tx.objectStore(store);
          const request = write ? data.put(write, id) : data.get(id);
          tx.oncomplete = () => finish(write ? undefined : request.result);
          tx.onabort = () => finish();
        } catch { finish(); }
        finally { db.close(); }
      };
    } catch { finish(); }
  });
}

export function validSeries(series: Indicator | undefined, id: string): series is Indicator {
  if (!series || series.id !== id || !Array.isArray(series.history) || !series.history.length) return false;
  return series.history.every(p => typeof p?.date === "string" && Number.isFinite(p.value));
}

// An older SPX snapshot can gain candles without a new closing price or timestamp.
// A close-only response is still useful for Signals, but retry it on the next visit.
export function reusableHistory(series: Indicator) {
  return series.id !== "spx" || series.history.slice(-252).every(hasPrices);
}

export async function readHistory(id: string, snapshot: string, years?: number, accept?: HistoryCheck) {
  if (!canStore(id, snapshot)) return;
  // Share one lookup deadline across the window and full-history fallback.
  const deadline = performance.now() + 120;
  for (const key of years ? [historyKey(id, years), id] : [id]) {
    const remaining = deadline - performance.now();
    if (remaining <= 0) return;
    const saved = await access(key, undefined, remaining);
    if (!saved || saved.snapshot !== snapshot || !validSeries(saved.series, id) || !reusableHistory(saved.series)) continue;
    // Only VXO is a fixed archive. Daily histories must also match the current summary.
    if (!recentlyLoaded(saved.savedAt, (id === "vxo" ? 30 : 1) * 86_400_000)) continue;
    if (!accept || accept(saved.series)) return saved.series;
  }
}

export async function rememberHistory(entry: HistoryEntry) {
  const id = entry.series.id;
  if (canStore(id, entry.snapshot) && reusableHistory(entry.series)) {
    await access(historyKey(id, entry.years), {...entry, savedAt: Date.now()});
    // Reclaim the old synchronous cache without reading it on startup.
    if (id === "spy") saveLocal(storageKeys.legacySpy, null);
  }
}
