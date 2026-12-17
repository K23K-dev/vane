import { hasPrices } from "../charts/candles";
import type { Indicator } from "./market";
import { recentlyLoaded } from "./refresh";
import { readLocalJson, saveLocal } from "./storage";

// The opening chart loads synchronously from local storage. Other histories use IndexedDB.
export const openingIndicator = "spy";
const openingKey = `vane.market-${openingIndicator}.v1`;
const eligible = new Set([
  "spx", "vix", "cape", "forward_pe", "vxo", "qqq", "sector_breadth", "vxn", "margin_debt",
]);
const store = "histories";
export type HistoryEntry = { snapshot: string; series: Indicator };
type Stored = HistoryEntry & { savedAt: number };

export function recentSnapshot(stamp: string) {
  return recentlyLoaded(Date.parse(stamp), 86_400_000);
}

export function savedOpeningHistory(snapshot: string): HistoryEntry | undefined {
  if (!recentSnapshot(snapshot)) return;
  const saved = readLocalJson(openingKey) as HistoryEntry | null;
  if (saved?.snapshot === snapshot && validSeries(saved.series, openingIndicator)) return saved;
}

function canStore(id: string, snapshot: string) {
  return eligible.has(id) && (id === "vxo" || recentSnapshot(snapshot));
}

// A denied, full or blocked browser database must never hold up the network.
function access(id: string, write?: Stored): Promise<Stored | undefined> {
  return new Promise(resolve => {
    let done = false;
    function finish(value?: Stored) {
      done = true;
      window.clearTimeout(timer);
      resolve(value);
    }
    const timer = window.setTimeout(finish, write ? 2000 : 120);
    try {
      const open = indexedDB.open("vane-charts", 1);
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

export async function readHistory(id: string, snapshot: string) {
  if (!canStore(id, snapshot)) return;
  const saved = await access(id);
  if (!saved || saved.snapshot !== snapshot || !validSeries(saved.series, id) || !reusableHistory(saved.series)) return;
  // Only VXO is a fixed archive. Daily histories must also match the current summary.
  if (recentlyLoaded(saved.savedAt, (id === "vxo" ? 30 : 1) * 86_400_000)) return saved.series;
}

export async function rememberHistory(entry: HistoryEntry) {
  const id = entry.series.id;
  if (id === openingIndicator) {
    saveLocal(openingKey, entry);
  } else if (canStore(id, entry.snapshot)) {
    await access(id, {...entry, savedAt: Date.now()});
  }
}
