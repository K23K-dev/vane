const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

export async function fetchJson<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    signal,
    headers: { Accept: "application/json" },
  });

  if (response.ok) return response.json();

  const error = await response.json().catch(() => null);
  const message = [error?.detail, error?.message, error?.error].find(
    value => (typeof value === "string" && value.trim()) || typeof value === "number",
  );
  throw new Error(message == null ? `Request failed (${response.status})` : String(message).trim());
}
