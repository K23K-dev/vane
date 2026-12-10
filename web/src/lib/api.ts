type UnknownRecord = Record<string, unknown>;

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

export function requestApi(path: string, init: RequestInit): Promise<Response> {
  return fetch(`${API_BASE}${path}`, init);
}

function record(value: unknown): UnknownRecord {
  return value !== null && typeof value === "object" ? (value as UnknownRecord) : {};
}

function first(source: UnknownRecord, keys: string[]): unknown {
  for (const key of keys) {
    const value = source[key];
    if (value !== undefined && value !== null && value !== "") return value;
  }
  return undefined;
}

function stringValue(value: unknown, fallback = ""): string {
  if (typeof value === "string") return value.trim();
  if (typeof value === "number") return String(value);
  return fallback;
}

export async function fetchJson(path: string, signal?: AbortSignal): Promise<unknown> {
  const response = await requestApi(path, {
    signal,
    headers: { Accept: "application/json" },
  });

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const payload = record(await response.json());
      message = stringValue(first(payload, ["detail", "message", "error"]), message);
    } catch {
      // Keep the status-based message when the response is not JSON.
    }
    throw new Error(message);
  }

  return response.json();
}
