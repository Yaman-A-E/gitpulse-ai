// Repository Dashboard (WP-25; FR-028-FR-032, FR-039, FR-060, ARCHITECTURE §13.1).
//
// Every number is taken from GET /overview as it is; the screen keeps period numbers
// (commits, merged PRs, closed issues, merge time) apart from the current state at the
// last sync (open PRs/issues), shows the coverage of the data and offers the chart's
// numbers as a table too.

import { api, withQuery } from "../api.js";
import { el, replaceChildren } from "../dom.js";
import { coverageNotice, emptyState, errorPanel, loading, pageHeader } from "../components.js";
import { activitySeries, drawActivityChart, seriesSummary } from "../charts.js";
import { formatDay, formatDecimal, formatNumber } from "../format.js";
import { periodForm, readPeriod } from "../period.js";

function kpi(label, value, note = null) {
  return el("div", { class: "kpi" },
    el("p", { class: "kpi__label" }, label),
    el("p", { class: "kpi__value" }, value),
    note ? el("p", { class: "kpi__note" }, note) : null);
}

function bucketTable(activity, interval) {
  return el("details", { class: "chart-data" },
    el("summary", {}, "Grafiğin verileri (tablo)"),
    el("div", { class: "table-wrap" },
      el("table", {},
        el("thead", {}, el("tr", {}, el("th", { scope: "col" }, interval === "week" ? "Hafta başı" : "Gün"),
          el("th", { scope: "col", class: "num" }, "Commit"))),
        el("tbody", {}, activity.map((bucket) => el("tr", {},
          el("td", {}, formatDay(bucket.bucket_start)), el("td", { class: "num" }, formatNumber(bucket.commit_count))))))));
}

export const overviewPage = {
  title: "Genel bakış",
  render(container, ctx) {
    const { params, query, signal, navigate, repository } = ctx;
    const period = readPeriod(query);
    const interval = query.get("interval") === "day" ? "day" : "week";
    const intervalSelect = el("select", { id: "overview-interval", name: "interval" },
      el("option", { value: "week", selected: interval === "week" }, "Haftalık"),
      el("option", { value: "day", selected: interval === "day" }, "Günlük"));
    const body = el("div", { class: "page-body", "aria-live": "polite" });
    let chart = null;

    replaceChildren(container,
      pageHeader("Genel bakış", repository ? repository.full_name : null),
      periodForm({
        period,
        idPrefix: "overview",
        extras: el("div", { class: "field" }, el("label", { for: "overview-interval" }, "Grafik aralığı"), intervalSelect),
        onApply: (value) => navigate(`/repos/${params.id}`, { ...value, interval: intervalSelect.value }),
      }),
      body);

    const load = async () => {
      replaceChildren(body, loading("Metrikler yükleniyor…"));
      let data;
      try {
        data = await api.get(withQuery(`/api/repositories/${params.id}/overview`, { ...period, interval }), { signal });
      } catch (error) {
        if (error.code === "ABORTED") return;
        if (error.code === "NO_SYNC_DATA") {
          replaceChildren(body, emptyState("Henüz analiz edilecek veri yok",
            "Bu repository için kullanılabilir senkronizasyon yok. Repository ekranından senkronizasyonu başlatın.",
            el("a", { href: "#/", class: "button" }, "Repository ekranına git")));
          return;
        }
        replaceChildren(body, errorPanel(error, { onRetry: load }));
        return;
      }
      const m = data.metrics;
      const series = activitySeries(data.activity, interval);
      const canvas = el("canvas", { id: "activity-chart", role: "img", "aria-label": seriesSummary(series, interval) });
      const chartBox = el("div", { class: "chart-box" }, canvas);
      const merge = m.mean_pr_merge_hours === null
        ? kpi("Ortalama merge süresi", "N/A", "Bu dönemde merge edilen PR yok.")
        : kpi("Ortalama merge süresi", `${formatDecimal(m.mean_pr_merge_hours)} saat`, `${formatNumber(m.mean_pr_merge_sample_size)} PR üzerinden`);
      replaceChildren(body,
        coverageNotice(data.coverage),
        el("p", { class: "period-line" },
          `Dönem (UTC): ${formatDay(data.period.date_from)} – ${formatDay(data.period.date_to)}`),
        el("section", { "aria-labelledby": "kpi-title" },
          el("h2", { id: "kpi-title" }, "Bu dönemde"),
          el("div", { class: "kpi-grid" },
            kpi("Commit", formatNumber(m.commit_count), "Varsayılan dal, commit zamanına göre"),
            kpi("Merge edilen PR", formatNumber(m.merged_pr_count), "Merge edilmeden kapananlar sayılmaz"),
            kpi("Kapanan issue", formatNumber(m.closed_issue_count), "Pull request'ler issue sayılmaz"),
            merge)),
        el("section", { "aria-labelledby": "current-title" },
          el("h2", { id: "current-title" }, "Son senkronizasyondaki güncel durum"),
          el("p", { class: "muted" }, "Bu sayılar seçilen dönemin değil, veri kesim anındaki açık kayıtlardır."),
          el("div", { class: "kpi-grid" },
            kpi("Açık PR", formatNumber(m.open_pr_count_current)),
            kpi("Açık issue", formatNumber(m.open_issue_count_current)))),
        el("section", { class: "panel", "aria-labelledby": "chart-title" },
          el("h2", { id: "chart-title" }, interval === "week" ? "Haftalık commit aktivitesi" : "Günlük commit aktivitesi"),
          el("p", { class: "muted" }, seriesSummary(series, interval)),
          series ? chartBox : el("p", { class: "form-error" }, "Grafik verisi okunamadı; bu dönemin serisi gösterilemiyor."),
          series ? bucketTable(data.activity, interval) : null));
      chart?.destroy?.();
      chart = drawActivityChart(canvas, series);
      if (series && chart === null) {
        replaceChildren(chartBox, el("p", { class: "muted" }, "Grafik çizilemedi; aynı veriler aşağıdaki tabloda."));
      }
    };
    load();
    return () => chart?.destroy?.();
  },
};
