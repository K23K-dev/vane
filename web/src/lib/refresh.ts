const checks = new Set<() => void>();
let timer: number | undefined;

// Use the same foreground cooldown across refreshes and tab changes.
export function recentlyLoaded(received: number, maxAge = 60_000) {
  const age = Date.now() - received;
  return age >= 0 && age < maxAge;
}

function refreshVisible() {
  if (document.visibilityState === "visible") checks.forEach(check => check());
}

// All mounted data views share one clock and one pair of foreground listeners.
export function pollVisible(update: (signal: AbortSignal, background: boolean) => Promise<void>) {
  const controller = new AbortController();
  let pending = false;
  let lastAttempt: number | undefined;
  function check() {
    if (pending || (lastAttempt !== undefined && recentlyLoaded(lastAttempt))) return;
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
