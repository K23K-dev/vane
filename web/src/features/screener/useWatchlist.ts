import { useEffect, useState } from "react";
import { normalizeTicker } from "../../lib/ticker";
import { useTabCache } from "../../lib/tabCache";

const key = "vane.watchlist.v1";
// Preserve unsaved changes across navigation for the lifetime of this app.
type Draft = { symbols: Set<string>; edits: Map<string, boolean> };
const drafts = new WeakMap<ReturnType<typeof useTabCache>, Draft>();

function parse(raw: string | null) {
  const symbols = new Set<string>();
  try {
    const saved: unknown = JSON.parse(raw ?? "[]");
    if (Array.isArray(saved)) {
      for (const value of saved) {
        const symbol = typeof value === "string" && normalizeTicker(value);
        if (symbol) symbols.add(symbol);
      }
    }
  } catch { /* Ignore malformed lists. */ }
  return symbols;
}

function read() {
  try { return parse(localStorage.getItem(key)); } catch { return null; }
}

export function useWatchlist() {
  const cache = useTabCache();
  const [state, setState] = useState(() => {
    const saved = read();
    const draft = drafts.get(cache);
    return {symbols: draft?.symbols ?? saved ?? new Set<string>(), persistent: !draft && saved != null};
  });

  useEffect(() => {
    function sync(event: StorageEvent) {
      if ((event.key !== key && event.key !== null) || drafts.has(cache)) return;
      try {
        if (event.storageArea && event.storageArea !== window.localStorage) return;
      } catch { return; }
      setState({symbols: parse(event.newValue), persistent: true});
    }
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, [cache]);

  function toggle(value: string) {
    const symbol = normalizeTicker(value);
    if (!symbol) return;
    // Replay only local edits on recovery so an unreadable list is never overwritten.
    const saved = read();
    const draft = drafts.get(cache);
    const edits = draft?.edits ?? new Map<string, boolean>();
    const symbols = saved ?? new Set(draft?.symbols ?? state.symbols);
    edits.set(symbol, !(draft?.symbols ?? symbols).has(symbol));
    for (const [ticker, watched] of edits) {
      if (watched) symbols.add(ticker);
      else symbols.delete(ticker);
    }
    if (saved) {
      try {
        localStorage.setItem(key, JSON.stringify([...symbols]));
        drafts.delete(cache);
        setState({symbols, persistent: true});
        return;
      } catch { /* The storage quota may be exhausted. */ }
    }
    drafts.set(cache, {symbols, edits});
    setState({symbols, persistent: false});
  }

  return {...state, toggle};
}
