import { useEffect, useState } from "react";
import { validDate } from "../lib/format";
import type { Observation } from "../lib/market";

const url = "https://historyofmarket.com/api/sp500/forward-pe.json";

// Display only. Keep this separate from the daily estimates in Vane's API,
// snapshot, chart cache and browser storage.
async function loadArchive(firstEstimate: string, signal: AbortSignal): Promise<Observation[]> {
  const response = await fetch(url, {
    signal, cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer",
  });
  if (!response.ok) throw new Error("Forward P/E archive unavailable");
  const data = await response.json();
  if (data?._canonical !== url || !data._license_exceptions?.forward?.includes("display only")
      || !Array.isArray(data.forward)) return [];

  // The two methods can report different values on the same date. Keep both
  // endpoints, but never use consensus readings to fill gaps in daily estimates.
  const points: Observation[] = [];
  for (const row of data.forward) {
    if (!validDate(row?.date) || !Number.isFinite(row.value) || row.value <= 0
        || row.date <= (points.at(-1)?.date ?? "")) return [];
    if (row.date > firstEstimate) break;
    points.push({ date: row.date, value: row.value });
  }
  return points.length > 1 ? points : [];
}

export function useForwardArchive(firstEstimate?: string) {
  const [archive, setArchive] = useState<Observation[] | null>(null);
  useEffect(() => {
    if (!firstEstimate) return;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    let active = true;
    loadArchive(firstEstimate, controller.signal).catch(() => []).then(points => {
      window.clearTimeout(timeout);
      if (active) setArchive(points);
    });
    return () => {
      active = false;
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [firstEstimate]);
  return firstEstimate ? archive : null;
}
