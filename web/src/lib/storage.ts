// Browser storage can be blocked or full. Each feature validates its own saved data.
export function readLocal(key: string) {
  try { return localStorage.getItem(key); }
  catch { return null; }
}

export function readLocalJson(key: string): unknown {
  try { return JSON.parse(readLocal(key) ?? "null"); }
  catch { return null; }
}

// Keep existing plain-text preferences compatible. A null value clears the key.
export function saveLocal(key: string, value: string | object | null) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, typeof value === "string" ? value : JSON.stringify(value));
    return true;
  } catch { return false; }
}
