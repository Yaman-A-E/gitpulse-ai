// Comparison with the previous equal period (WP-26; FR-038, FR-039, FR-062, API_CONTRACT §5.4).
//
// The API's numbers are shown as they are. A percentage the API leaves empty (previous
// value 0) is "N/A" with its reason - never 0 %. If the previous period is not fully
// synced, the difference is marked as unreliable.

import { api, withQuery } from "../api.js";
import { el, replaceChildren } from "../dom.js";
import { badge, coverageNotice, emptyState, errorPanel, loading, pageHeader } from "../components.js";
import { formatDay, formatNumber, formatPercent, formatSigned } from "../format.js";
import { periodForm, readPeriod } from "../period.js";

const LABELS = { commit_count: "Commit", merged_pr_count: "Merge edilen PR", closed_issue_count: "Kapanan issue" };

export const comparePage = {
  title: "Karşılaştırma",
  render(container, { params, query, signal, navigate, repository }) {
    const period = readPeriod(query);
    const body = el("div", { class: "page-body", "aria-live": "polite" });
    replaceChildren(container,
      pageHeader("Dönem karşılaştırması", repository ? repository.full_name : null),
      periodForm({ period, idPrefix: "compare", onApply: (value) => navigate(`/repos/${params.id}/compare`, value) }),
      body);

    const load = async () => {
      replaceChildren(body, loading("Karşılaştırma yükleniyor…"));
      let data;
      try {
        data = await api.get(withQuery(`/api/repositories/${params.id}/compare`, period), { signal });
      } catch (error) {
        if (error.code === "ABORTED") return;
        if (error.code === "NO_SYNC_DATA") {
          replaceChildren(body, emptyState("Henüz veri yok", "Önce repository ekranından senkronizasyonu başlatın.",
            el("a", { href: "#/", class: "button" }, "Repository ekranına git")));
          return;
        }
        replaceChildren(body, errorPanel(error, { onRetry: load }));
        return;
      }
      const current = data.current_period;
      const previous = data.previous_period;
      const unreliable = (data.coverage?.notes || []).includes("previous_period_outside_sync_window");
      const metrics = Array.isArray(data.metrics) ? data.metrics : [];
      const anyNa = metrics.some((m) => m.percentage_change === null);
      replaceChildren(body,
        coverageNotice(data.coverage),
        unreliable
          ? el("p", { class: "notice-text", role: "note" }, badge("Güvenilir değil", "warning"),
            " Önceki dönem senkronize edilen aralığın dışında kalıyor; önceki değerler eksik olabilir. Güvenilir karşılaştırma için en çok 45 günlük bir dönem seçin.")
          : null,
        el("div", { class: "table-wrap" },
          el("table", {},
            el("caption", { class: "visually-hidden" }, "Bu dönem ile önceki eşit dönemin karşılaştırması"),
            el("thead", {}, el("tr", {},
              el("th", { scope: "col" }, "Metrik"),
              el("th", { scope: "col", class: "num" }, `Bu dönem (${formatDay(current.date_from)} – ${formatDay(current.date_to)})`),
              el("th", { scope: "col", class: "num" }, `Önceki dönem (${formatDay(previous.date_from)} – ${formatDay(previous.date_to)})`),
              el("th", { scope: "col", class: "num" }, "Fark"),
              el("th", { scope: "col", class: "num" }, "Değişim"))),
            el("tbody", {}, metrics.map((m) => el("tr", {},
              el("th", { scope: "row" }, LABELS[m.key] || m.key),
              el("td", { class: "num" }, formatNumber(m.current)),
              el("td", { class: "num" }, formatNumber(m.previous)),
              el("td", { class: "num" }, formatSigned(m.absolute_change)),
              el("td", { class: "num" }, formatPercent(m.percentage_change))))))),
        anyNa ? el("p", { class: "muted" }, "N/A: önceki dönemin değeri 0 olduğu için yüzde değişim hesaplanamaz.") : null,
        el("p", { class: "muted" }, "Açık PR ve issue sayıları son senkronizasyonun durumunu gösterdiği için karşılaştırılmaz."));
    };
    load();
  },
};
