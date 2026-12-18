// Shared status components (WP-23; FR-065, ARCHITECTURE §13.2, NFR-008).
// Every state is said in words (never by colour alone) and announced to screen readers.

import { el } from "./dom.js";
import { ageHours, formatDateTime } from "./format.js";
import { describeError, noteText, SYNC_STATUS_TEXT } from "./messages.js";

export const STALE_AFTER_HOURS = 24;

export function loading(text = "Yükleniyor…") {
  return el("div", { class: "state state--loading", role: "status", "aria-live": "polite" },
    el("span", { class: "spinner", "aria-hidden": "true" }), el("span", {}, text));
}

export function emptyState(title, text, action = null) {
  return el("section", { class: "state state--empty", role: "status" },
    el("h2", { class: "state__title" }, title), text ? el("p", {}, text) : null, action);
}

export function errorPanel(error, { onRetry = null } = {}) {
  const info = describeError(error);
  const retry =
    onRetry && (info.retryable || info.code === "RATE_LIMITED")
      ? el("button", { type: "button", class: "button", on: { click: onRetry } }, "Tekrar dene")
      : null;
  return el("section", { class: "state state--error", role: "alert", "data-code": info.code },
    el("h2", { class: "state__title" }, el("span", { class: "badge badge--error" }, "Hata"), " ", info.title),
    el("p", {}, info.text),
    info.hint ? el("p", { class: "state__hint" }, info.hint) : null,
    retry);
}

export function badge(text, kind = "neutral") {
  return el("span", { class: `badge badge--${kind}` }, text);
}

// Whether the data behind a coverage object is older than a day (or the API said so).
export function isStale(coverage, now = Date.now()) {
  if (!coverage) return false;
  if (Array.isArray(coverage.notes) && coverage.notes.includes("sync_data_stale")) return true;
  const age = ageHours(coverage.data_cutoff_at, now);
  return age !== null && age > STALE_AFTER_HOURS;
}

// The data-coverage box of every analysis screen: cut-off, last sync, partial, stale, notes.
export function coverageNotice(coverage, { now = Date.now() } = {}) {
  if (!coverage) return null;
  const partial = Boolean(coverage.data_partial);
  const stale = isStale(coverage, now);
  const notes = Array.isArray(coverage.notes) ? coverage.notes.filter((n) => n !== "sync_data_stale") : [];
  const missing = Array.isArray(coverage.missing_sections) ? coverage.missing_sections : [];
  const flags = [
    partial ? badge("Kısmi veri", "warning") : badge("Tam kapsam", "ok"),
    stale ? badge("Eski veri", "warning") : null,
  ];
  return el("aside", { class: `coverage${partial || stale ? " coverage--attention" : ""}`, "aria-label": "Veri kapsamı" },
    el("p", { class: "coverage__flags" }, flags),
    el("dl", { class: "coverage__facts" },
      el("dt", {}, "Veri kesim anı"), el("dd", {}, formatDateTime(coverage.data_cutoff_at)),
      el("dt", {}, "Son başarılı senkronizasyon"), el("dd", {}, formatDateTime(coverage.last_successful_sync_at)),
      el("dt", {}, "Son senkronizasyon durumu"), el("dd", {}, SYNC_STATUS_TEXT[coverage.sync_status] || String(coverage.sync_status || "")),
      el("dt", {}, "Kapsam"), el("dd", {}, coverage.default_branch_only ? "Yalnız varsayılan dal" : "Tüm dallar")),
    stale ? el("p", { class: "coverage__note" }, noteText("sync_data_stale")) : null,
    missing.length
      ? el("p", { class: "coverage__note" }, `Eksik bölümler: ${missing.join(", ")}. Bu bölümlerdeki sayılar eksik olabilir.`)
      : null,
    notes.length ? el("ul", { class: "coverage__notes" }, notes.map((n) => el("li", {}, noteText(n)))) : null);
}

export function pageHeader(title, subtitle = null, actions = null) {
  return el("div", { class: "page-header" },
    el("div", {}, el("h1", {}, title), subtitle ? el("p", { class: "page-header__subtitle" }, subtitle) : null),
    actions ? el("div", { class: "page-header__actions" }, actions) : null);
}
