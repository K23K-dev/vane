const checks = new Set<() => void>();
let timer: number | undefined;

function refreshVisible() {
  if (document.visibilityState === "visible") checks.forEach(check => check());
}

// All mounted data views share one clock and one pair of foreground listeners.
export function pollVisible(update: (signal: AbortSignal, background: boolean) => Promise<void>) {
  const controller = new AbortController();
  let pending = false;
  let lastAttempt: number | undefined;
  function check() {
    const now = Date.now();
    if (pending || (lastAttempt !== undefined && now - lastAttempt < 60_000)) return;
    const background = lastAttempt !== undefined;
    lastAttempt = now;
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
