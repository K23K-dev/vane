export function formatMoney(value: number | undefined, currency = "USD"): string {
  if (value === undefined) return "—";
  const absolute = Math.abs(value);
  const maximumFractionDigits = absolute >= 100 ? 0 : 2;
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    maximumFractionDigits,
  }).format(value);
}

export function formatPrice(value: number | undefined, currency = "USD"): string {
  if (value === undefined) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 4,
  }).format(value);
}

export function formatNumber(value: number | undefined, maximumFractionDigits = 0): string {
  if (value === undefined) return "—";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits }).format(value);
}

export function formatDate(value: string | undefined): string {
  if (!value) return "—";
  const date = new Date(`${value.slice(0, 10)}T12:00:00Z`);
  if (Number.isNaN(date.valueOf())) return value;
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

export function formatDateTime(value: string | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return formatDate(value);
  const hasTime = value.includes("T") || value.includes(" ");
  if (!hasTime) return formatDate(value);
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  }).format(date);
}

export function disclosureLag(transactionDate: string, filingDate: string): string {
  const transaction = new Date(`${transactionDate.slice(0, 10)}T12:00:00Z`);
  const filing = new Date(`${filingDate.slice(0, 10)}T12:00:00Z`);
  const difference = Math.round((filing.valueOf() - transaction.valueOf()) / 86_400_000);
  if (!Number.isFinite(difference) || difference < 0) return "—";
  if (difference === 0) return "Same day";
  return `${difference} calendar day${difference === 1 ? "" : "s"}`;
}
