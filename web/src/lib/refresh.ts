import { useCallback, useState } from "react";

const checks = new Set<() => void>();
let timer: number | undefined;

// Use the same foreground cooldown across refreshes and tab changes.
export function recentlyLoaded(received: number, maxAge = 60_000) {
  const age = Date.now() - received;
  return age >= 0 && age < maxAge;
}

// Keep the last good reading on failure. A feed can publish a preview before its final response.
export function useFeed<T>(initial: T) {
  const [data, setData] = useState(initial);
  const [loading, setLoading] = useState(initial == null);
  const [failed, setFailed] = useState(false);
  const update = useCallback(async (signal: AbortSignal, load: (publish: (next: T) => void) => Promise<void>) => {
    setLoading(true);
    try {
      await load(next => {
        signal.throwIfAborted();
        setData(next);
        setFailed(false);
      });
    } catch {
      if (!signal.aborted) setFailed(true);
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }, []);
  return { data, loading, failed, update };
}

function refreshVisible() {
  if (document.visibilityState === "visible") checks.forEach(check => check());
}

// All mounted data views share one clock and one pair of foreground listeners.
export function pollVisible(update: (signal: AbortSignal, background: boolean) => Promise<void>, due?: () => boolean) {
  const controller = new AbortController();
  let pending = false;
  let lastAttempt: number | undefined;
  function check() {
    // A skipped timer tick must not suppress a foreground check at the next open.
    if (pending || (lastAttempt !== undefined && recentlyLoaded(lastAttempt)) || (due && !due())) return;
    const background = lastAttempt !== undefined;
    lastAttempt = Date.now();
    pending = true;
    void update(controller.signal, background).finally(() => { pending = false; });
  }

  if (!checks.size) {
    timer = window.setInterval(refreshVisible, 5 * 60_000);
    document.addEventListener("visibilitychange", refreshVisible);
    window.addEventListener("focus", refreshVisible);
  }
  checks.add(check);
  if (document.visibilityState === "visible") check();
  return () => {
    controller.abort();
    checks.delete(check);
    if (!checks.size) {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshVisible);
      window.removeEventListener("focus", refreshVisible);
    }
  };
}
