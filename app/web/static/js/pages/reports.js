// Reports: create, archive, stored report and Markdown download (WP-27; FR-050-FR-057, FR-064).
//
// A report is created only by an explicit click (it may call the language model). The
// archive and a stored report show the saved snapshot exactly; nothing is recalculated and
// the model is never called again. Partial reports say why they have no narrative.

import { api, withQuery } from "../api.js";
import { el, githubLink, replaceChildren } from "../dom.js";
import { badge, emptyState, errorPanel, loading, pageHeader } from "../components.js";
import { evidenceLabel } from "../evidence.js";
import { formatDateTime, formatDay, formatDecimal, formatNumber, formatPercent, formatSigned } from "../format.js";
import { describeError, noteText } from "../messages.js";
import { renderNarrative } from "../narrative.js";
import { periodProblem } from "../period.js";
import { getSelectedRepository, setSelectedRepository } from "../state.js";
import { measure, RULES } from "./health.js";
import { PRIVACY_NOTE } from "./chat.js";

const PER_PAGE = 20;
export const STATUS = {
  ready: ["Hazır", "ok"],
  partial_without_narrative: ["Anlatısız (kısmi)", "warning"],
  failed: ["Başarısız", "error"],
};
const METRIC_LABELS = { commit_count: "Commit", merged_pr_count: "Merge edilen PR", closed_issue_count: "Kapanan issue" };

function statusBadge(status) {
  const [text, kind] = STATUS[status] || [status, "neutral"];
  return badge(text, kind);
}

export const reportsPage = {
  title: "Raporlar",
  render(container, { params, query, signal, navigate, repository }) {
    const repoId = params.id;
    const page = Math.max(1, Number.parseInt(query.get("page") || "1", 10) || 1);
    const from = el("input", { id: "report-from", name: "date_from", type: "date" });
    const to = el("input", { id: "report-to", name: "date_to", type: "date" });
    const create = el("button", { type: "submit" }, "Rapor oluştur");
    const message = el("div", { class: "form-message", "aria-live": "polite" });
    const form = el("form", { class: "panel", "aria-labelledby": "create-title", on: { submit: onCreate } },
      el("h2", { id: "create-title" }, "Yeni rapor"),
      el("div", { class: "form-row" },
        el("div", { class: "field" }, el("label", { for: "report-from" }, "Başlangıç (UTC)"), from),
        el("div", { class: "field" }, el("label", { for: "report-to" }, "Bitiş (UTC)"), to),
        create),
      el("p", { class: "field__help" }, "Tarihler boş bırakılırsa son 90 gün kullanılır. Rapor oluşturulduğu anın değişmez kaydıdır; sonraki senkronizasyonlar onu değiştirmez."),
      el("p", { class: "field__help" }, PRIVACY_NOTE),
      message);
    const archive = el("section", { class: "panel", "aria-labelledby": "archive-title" });
    replaceChildren(container, pageHeader("Raporlar", repository ? repository.full_name : null), form, archive);

    async function onCreate(event) {
      event.preventDefault();
      const period = { date_from: from.value, date_to: to.value };
      const problem = periodProblem(period);
      if (problem) {
        replaceChildren(message, el("p", { class: "form-error" }, problem));
        return;
      }
      create.disabled = true;
      replaceChildren(message, loading("Rapor hazırlanıyor: sayılar, kanıt ve anlatı…"));
      try {
        const report = await api.post(`/api/repositories/${repoId}/reports`, period.date_from ? period : {},
          { signal, timeoutMs: 120000 });
        navigate(`/reports/${report.id}`);
      } catch (error) {
        if (error.code === "ABORTED") return;
        replaceChildren(message, errorPanel(error));
      } finally {
        create.disabled = false;
      }
    }

    async function loadArchive() {
      replaceChildren(archive, el("h2", { id: "archive-title" }, "Arşiv"), loading());
      try {
        const data = await api.get(withQuery(`/api/repositories/${repoId}/reports`, { page, per_page: PER_PAGE }), { signal });
        const items = data.items || [];
        const pagination = data.pagination;
        replaceChildren(archive, el("h2", { id: "archive-title" }, "Arşiv"),
          items.length
            ? el("ul", { class: "list reports" }, items.map((r) => el("li", {},
              el("p", { class: "report-row__head" },
                el("a", { href: `#/reports/${r.id}` }, `Rapor #${r.id}`), " ", statusBadge(r.status),
                r.is_partial ? [" ", badge("Kısmi veri", "warning")] : null),
              el("p", { class: "muted" },
                `Dönem: ${formatDay(r.period.date_from)} – ${formatDay(r.period.date_to)} · Oluşturulma: ${formatDateTime(r.generated_at)} · Veri kesimi: ${formatDateTime(r.data_cutoff_at)}`),
              r.summary ? el("p", {}, r.summary) : null)))
            : emptyState("Henüz rapor yok", "Yukarıdan bir dönem seçip rapor oluşturun."),
          pagination && pagination.total_pages > 1
            ? el("div", { class: "pager" },
              el("button", { type: "button", class: "button button--secondary", disabled: page <= 1,
                on: { click: () => navigate(`/repos/${repoId}/reports`, { page: page - 1 }) } }, "Daha yeni"),
              el("span", { class: "muted" }, `Sayfa ${pagination.page} / ${pagination.total_pages}`),
              el("button", { type: "button", class: "button button--secondary", disabled: page >= pagination.total_pages,
                on: { click: () => navigate(`/repos/${repoId}/reports`, { page: page + 1 }) } }, "Daha eski"))
            : null);
      } catch (error) {
        if (error.code === "ABORTED") return;
        replaceChildren(archive, el("h2", { id: "archive-title" }, "Arşiv"), errorPanel(error, { onRetry: loadArchive }));
      }
    }
    loadArchive();
  },
};

function comparisonTable(comparison) {
  if (!comparison || !Array.isArray(comparison.metrics)) return null;
  const previous = comparison.previous_period || {};
  return el("section", { "aria-labelledby": "report-compare" },
    el("h2", { id: "report-compare" }, "Önceki dönemle karşılaştırma"),
    el("p", { class: "muted" }, `Önceki dönem: ${formatDay(previous.date_from)} – ${formatDay(previous.date_to)}`,
      comparison.data_partial ? [" ", badge("Önceki dönem kısmi", "warning")] : null),
    el("div", { class: "table-wrap" }, el("table", {},
      el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Metrik"), el("th", { scope: "col", class: "num" }, "Bu dönem"),
        el("th", { scope: "col", class: "num" }, "Önceki"), el("th", { scope: "col", class: "num" }, "Fark"),
        el("th", { scope: "col", class: "num" }, "Değişim"))),
      el("tbody", {}, comparison.metrics.map((m) => el("tr", {},
        el("th", { scope: "row" }, METRIC_LABELS[m.key] || m.key), el("td", { class: "num" }, formatNumber(m.current)),
        el("td", { class: "num" }, formatNumber(m.previous)), el("td", { class: "num" }, formatSigned(m.absolute_change)),
        el("td", { class: "num" }, formatPercent(m.percentage_change))))))));
}

export const reportPage = {
  title: "Rapor",
  render(container, { params, signal }) {
    const id = params.reportId;
    replaceChildren(container, loading("Rapor yükleniyor…"));

    const load = async () => {
      let report;
      try {
        report = await api.get(`/api/reports/${id}`, { signal });
      } catch (error) {
        if (error.code === "ABORTED") return;
        replaceChildren(container, errorPanel(error, { onRetry: load }));
        return;
      }
      const snapshot = report.metrics || {};
      const metrics = snapshot.metrics || {};
      const fullName = snapshot.repository?.full_name || "";
      if (getSelectedRepository()?.id !== report.repository_id && fullName) {
        setSelectedRepository({ id: report.repository_id, full_name: fullName });
      }
      const failure = snapshot.ai_failure_code ? describeError({ code: snapshot.ai_failure_code }) : null;
      const sources = Array.isArray(report.sources) ? report.sources : [];
      const signals = Array.isArray(report.signals) ? report.signals : [];
      replaceChildren(container,
        pageHeader(`Rapor #${report.id}`, fullName || null,
          el("a", { class: "button", href: `/api/reports/${report.id}/export.md`, download: `gitpulse-report-${report.id}.md` }, "Markdown indir")),
        el("section", { class: "panel" },
          el("p", {}, statusBadge(report.status), report.is_partial ? [" ", badge("Kısmi", "warning")] : null,
            " ", badge("Değişmez kayıt", "info")),
          el("dl", { class: "facts" },
            el("dt", {}, "Dönem (UTC)"), el("dd", {}, `${formatDay(report.period.date_from)} – ${formatDay(report.period.date_to)}`),
            el("dt", {}, "Veri kesim anı"), el("dd", {}, formatDateTime(report.data_cutoff_at)),
            el("dt", {}, "Oluşturulma"), el("dd", {}, formatDateTime(report.generated_at)),
            el("dt", {}, "Model"), el("dd", {}, report.model_id || "Kullanılmadı"),
            el("dt", {}, "İstem sürümü"), el("dd", {}, report.prompt_version || "—")),
          el("p", { class: "muted" }, "Bu rapor kaydedildiği anın görüntüsüdür; sonraki senkronizasyonlar ve değişen PR durumları onu değiştirmez."),
          failure ? el("p", { class: "notice-text", role: "note" }, `Anlatı yok: ${failure.title}. ${failure.text}`) : null,
          report.notes?.length ? el("ul", { class: "coverage__notes" }, report.notes.map((n) => el("li", {}, noteText(n)))) : null),
        el("section", { "aria-labelledby": "report-metrics" },
          el("h2", { id: "report-metrics" }, "Metrikler"),
          el("div", { class: "kpi-grid" },
            ["commit_count", "merged_pr_count", "closed_issue_count"].map((key) =>
              el("div", { class: "kpi" }, el("p", { class: "kpi__label" }, METRIC_LABELS[key]), el("p", { class: "kpi__value" }, formatNumber(metrics[key])))),
            el("div", { class: "kpi" }, el("p", { class: "kpi__label" }, "Ortalama merge süresi"),
              el("p", { class: "kpi__value" }, metrics.mean_pr_merge_hours === null || metrics.mean_pr_merge_hours === undefined
                ? "N/A" : `${formatDecimal(metrics.mean_pr_merge_hours)} saat`)))),
        comparisonTable(snapshot.comparison),
        el("section", { class: "panel", "aria-labelledby": "report-narrative" },
          el("h2", { id: "report-narrative" }, "AI anlatısı"),
          report.narrative ? renderNarrative(report.narrative, sources)
            : el("p", { class: "muted" }, "Bu raporda yapay zekâ anlatısı yok; sayılar ve sinyaller yine de geçerlidir.")),
        el("section", { class: "panel", "aria-labelledby": "report-signals" },
          el("h2", { id: "report-signals" }, "Sinyaller"),
          signals.length ? el("ul", { class: "list" }, signals.map((s) => el("li", {},
            el("strong", {}, (RULES[s.rule] || [s.rule])[0]), ": ", s.message,
            el("span", { class: "muted" }, ` (eşik ${measure(s.threshold)}, gözlenen ${measure(s.observed)})`),
            s.html_url ? [" ", githubLink(s.html_url, evidenceLabel(s.entity_evidence_id))] : null)))
            : el("p", { class: "muted" }, "Bu kayıtta kural sinyali yok.")),
        el("section", { class: "panel", "aria-labelledby": "report-sources" },
          el("h2", { id: "report-sources" }, "Kaynaklar"),
          sources.length ? el("ul", {}, sources.map((s) => el("li", {}, githubLink(s.html_url, evidenceLabel(s.evidence_id)))))
            : el("p", { class: "muted" }, "Kaynak yok.")));
    };
    load();
  },
};
