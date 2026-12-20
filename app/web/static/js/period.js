// Shared period filter (WP-25; API_CONTRACT §1.1). Used by every analysis screen.
//
// Both dates or none (the API then uses the last 90 UTC days); start not after end; at most
// 366 days. The API checks the same rules again - this only explains them early. The
// chosen period lives in the address (#/repos/7?date_from=...&date_to=...), so a screen
// can be reloaded or shared with the same filter.

import { el, replaceChildren } from "./dom.js";
import { shiftDay, todayUtc } from "./format.js";

export const MAX_DAYS = 366;
const DAY = /^\d{4}-\d{2}-\d{2}$/;

export function readPeriod(query) {
  const from = query?.get?.("date_from") || "";
  const to = query?.get?.("date_to") || "";
  return { date_from: DAY.test(from) ? from : "", date_to: DAY.test(to) ? to : "" };
}

export function daysBetween(from, to) {
  return Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86400000) + 1;
}

// null when the period is acceptable, otherwise a Turkish explanation.
export function periodProblem({ date_from: from, date_to: to }) {
  if (!from && !to) return null;
  if (!from || !to) return "Başlangıç ve bitiş tarihini birlikte seçin ya da ikisini de boş bırakın.";
  if (!DAY.test(from) || !DAY.test(to) || Number.isNaN(Date.parse(from)) || Number.isNaN(Date.parse(to))) {
    return "Tarihleri YYYY-AA-GG biçiminde girin.";
  }
  if (from > to) return "Başlangıç tarihi bitiş tarihinden sonra olamaz.";
  if (daysBetween(from, to) > MAX_DAYS) return `En çok ${MAX_DAYS} günlük bir dönem seçin.`;
  return null;
}

export function lastDays(days, now = new Date()) {
  const to = todayUtc(now);
  return { date_from: shiftDay(to, -(days - 1)), date_to: to };
}

// A filter form; onApply(period, extra) is called with a valid period.
export function periodForm({ period, extras = [], onApply, idPrefix = "period" }) {
  const from = el("input", { id: `${idPrefix}-from`, name: "date_from", type: "date", value: period.date_from || null });
  const to = el("input", { id: `${idPrefix}-to`, name: "date_to", type: "date", value: period.date_to || null });
  const message = el("p", { class: "form-error", role: "alert", hidden: true });
  const apply = (value) => {
    const problem = periodProblem(value);
    if (problem) {
      replaceChildren(message, problem);
      message.removeAttribute("hidden");
      return;
    }
    message.setAttribute("hidden", "");
    onApply(value);
  };
  const preset = (days, label) =>
    el("button", { type: "button", class: "button button--secondary", on: { click: () => apply(lastDays(days)) } }, label);
  return el("form", { class: "panel period-form", "aria-label": "Dönem seçimi",
    on: { submit: (event) => { event.preventDefault(); apply({ date_from: from.value, date_to: to.value }); } } },
    el("div", { class: "form-row" },
      el("div", { class: "field" }, el("label", { for: `${idPrefix}-from` }, "Başlangıç (UTC)"), from),
      el("div", { class: "field" }, el("label", { for: `${idPrefix}-to` }, "Bitiş (UTC)"), to),
      extras,
      el("button", { type: "submit" }, "Uygula")),
    el("div", { class: "preset-row" },
      el("span", { class: "muted" }, "Hızlı seçim:"), preset(14, "Son 14 gün"), preset(30, "Son 30 gün"), preset(90, "Son 90 gün"),
      el("button", { type: "button", class: "button button--secondary", on: { click: () => apply({ date_from: "", date_to: "" }) } }, "Varsayılan")),
    el("p", { class: "field__help" }, "Tarihler UTC takvim günüdür, iki uç dahil. Boş bırakılırsa son 90 gün kullanılır; en çok 366 gün."),
    message);
}
