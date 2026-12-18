// Display formatting (WP-23). Values come from the API; nothing is recalculated here.
// Timestamps are UTC in the API and shown in the user's local time zone.

const DATE_TIME = new Intl.DateTimeFormat("tr-TR", { dateStyle: "medium", timeStyle: "short" });
const DATE = new Intl.DateTimeFormat("tr-TR", { dateStyle: "medium", timeZone: "UTC" });
const NUMBER = new Intl.NumberFormat("tr-TR");
const DECIMAL = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 2 });

export const NOT_AVAILABLE = "N/A";

export function formatDateTime(value) {
  if (!value) return NOT_AVAILABLE;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? NOT_AVAILABLE : DATE_TIME.format(date);
}

// "2026-11-14" (a UTC calendar day) shown as a date without shifting it to another day.
export function formatDay(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return NOT_AVAILABLE;
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(date.getTime()) ? NOT_AVAILABLE : DATE.format(date);
}

export function formatNumber(value) {
  return typeof value === "number" && Number.isFinite(value) ? NUMBER.format(value) : NOT_AVAILABLE;
}

export function formatDecimal(value) {
  return typeof value === "number" && Number.isFinite(value) ? DECIMAL.format(value) : NOT_AVAILABLE;
}

// Percentage change as delivered by the API; null (previous value 0) is N/A, never 0 %.
export function formatPercent(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return NOT_AVAILABLE;
  const sign = value > 0 ? "+" : "";
  return `${sign}${DECIMAL.format(value)} %`;
}

export function formatSigned(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return NOT_AVAILABLE;
  return `${value > 0 ? "+" : ""}${NUMBER.format(value)}`;
}

// Whole hours since an ISO timestamp, or null.
export function ageHours(value, now = Date.now()) {
  const time = value ? new Date(value).getTime() : NaN;
  return Number.isNaN(time) ? null : Math.floor((now - time) / 3600000);
}

export function todayUtc(now = new Date()) {
  return now.toISOString().slice(0, 10);
}

export function shiftDay(day, days) {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}
