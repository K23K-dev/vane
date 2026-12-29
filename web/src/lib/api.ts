const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

type ReadStream = (response: Response, signal: AbortSignal) => Promise<void>;

async function read(path: string, signal: AbortSignal, stream?: ReadStream) {
  const response = await fetch(`${API_BASE}${path}`, {
    signal,
    headers: stream ? undefined : { Accept: "application/json" },
  });
  signal.throwIfAborted();
  if (response.ok && stream) return { response, data: await stream(response, signal) };
  const data = response.ok ? await response.json() : await response.json().catch(() => null);
  return {response, data};
}

function errorDetail(data: Record<string, unknown> | null) {
  const message = [data?.detail, data?.message, data?.error].find(
    value => (typeof value === "string" && value.trim()) || typeof value === "number",
  );
  return message == null ? undefined : String(message).trim();
}

export function fetchJson<T>(path: string, signal: AbortSignal, inspect?: (response: Response) => void) {
  return request<T>(path, signal, inspect);
}

export function fetchStream(path: string, signal: AbortSignal, stream: ReadStream) {
  return request<void>(path, signal, undefined, stream);
}

async function request<T>(path: string, signal: AbortSignal, inspect?: (response: Response) => void, stream?: ReadStream): Promise<T> {
  signal.throwIfAborted();
  const [route, search] = path.split("?", 2);
  const query = new URLSearchParams(search);
  // Quote requests can spend a provider allowance. Never replay those or force another refresh.
  const retry = !stream && route !== "/api/market/intraday" && !/^\/api\/(puts|calls)\//.test(path)
    && !query.has("refresh") && !query.has("wait");
  const controller = new AbortController();
  const cancel = () => controller.abort(signal.reason);
  signal.addEventListener("abort", cancel, {once: true});
  const stopped = new Promise<never>((_, reject) => {
    controller.signal.addEventListener("abort", () => reject(controller.signal.reason), {once: true});
  });
  // One deadline covers connection, body, and retry. A cold earnings refresh can wait on a backend lock.
  const deadline = window.setTimeout(() => controller.abort(new Error("Request timed out. Please try again.")),
    path.startsWith("/api/earnings") || path.startsWith("/api/screener") ? 45_000 : 20_000);
  let pause: number | undefined;
  let detail: string | undefined;
  try {
    for (let attempt = 0; ; attempt++) {
      const mayRetry = retry && attempt === 0;
      let result;
      try {
        result = await Promise.race([read(path, controller.signal, stream), stopped]);
      } catch (error) {
        // Fetch reports transport failures as TypeError. Invalid JSON and cancellations are final.
        if (!mayRetry || !(error instanceof TypeError) || controller.signal.aborted) throw error;
      }
      if (result) {
        controller.signal.throwIfAborted();
        const {response, data} = result;
        if (response.ok) {
          inspect?.(response);
          return data;
        }
        const transient = [502, 503, 504].includes(response.status);
        detail = errorDetail(data) ?? (transient ? detail : undefined);
        if (!mayRetry || !transient || response.headers?.get("Retry-After") != null) {
          throw new Error(detail ?? `Request failed (${response.status})`);
        }
      }
      await Promise.race([
        new Promise<void>(resolve => { pause = window.setTimeout(resolve, 300); }),
        stopped,
      ]);
      controller.signal.throwIfAborted();
    }
  } finally {
    window.clearTimeout(deadline);
    window.clearTimeout(pause);
    signal.removeEventListener("abort", cancel);
  }
}
