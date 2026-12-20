// Development Health (WP-26; FR-035-FR-037, FR-062, API_CONTRACT §5.3).
//
// Every signal shows its rule, threshold, observed value and the GitHub record it is
// about. Signals are measurable rule results, not judgements: there is no score, and "no
// signal" is never presented as "no problem" when a rule could not be evaluated.

import { api, withQuery } from "../api.js";
import { el, githubLink, replaceChildren } from "../dom.js";
import { badge, coverageNotice, emptyState, errorPanel, loading, pageHeader } from "../components.js";
import { evidenceLabel } from "../evidence.js";
import { formatDateTime, formatDay, formatDecimal } from "../format.js";
import { periodForm, readPeriod } from "../period.js";

export const RULES = {
  open_pr_older_than_threshold: ["Uzun süredir açık PR", "Açık bir PR, eşikten uzun süredir açık. Taslak PR'lar da sayılır ve mesajda belirtilir."],
  open_issue_idle_over_threshold: ["Uzun süredir güncellenmeyen issue", "Açık bir issue, eşikten uzun süredir güncellenmedi."],
  commit_activity_drop: ["Commit aktivitesinde düşüş", "Dönemin commit sayısı, hemen önceki eşit uzunluktaki döneme göre en az eşik oranında azaldı."],
  open_prs_without_merge_in_period: ["Dönemde merge yok", "Dönemde hiç PR merge edilmedi ve açık PR var (bilgi amaçlı)."],
};
const DEFAULTS = { pr_wait_days: "7", issue_idle_days: "14", drop_ratio: "0.30" };

export function measure(value) {
  if (!value || typeof value.value !== "number") return "N/A";
  if (value.unit === "days") return `${formatDecimal(value.value)} gün`;
  if (value.unit === "ratio") return `%${formatDecimal(value.value * 100)}`;
  return `${formatDecimal(value.value)} adet`;
}

function numberField(id, name, label, value, attrs) {
  const input = el("input", { id, name, type: "number", value, inputmode: "decimal", ...attrs });
  return { input, field: el("div", { class: "field" }, el("label", { for: id }, label), input) };
}

function signalCard(signal) {
  const [title, rule] = RULES[signal.rule] || [signal.rule, ""];
  const warning = signal.severity === "warning";
  return el("li", { class: "signal" },
    el("p", { class: "signal__head" },
      badge(warning ? "Uyarı" : "Bilgi", warning ? "warning" : "info"), " ", el("strong", {}, title)),
    el("p", {}, signal.message),
    el("dl", { class: "facts" },
      el("dt", {}, "Kural"), el("dd", {}, rule, " ", el("code", {}, signal.rule)),
      el("dt", {}, "Eşik"), el("dd", {}, measure(signal.threshold)),
      el("dt", {}, "Gözlenen"), el("dd", {}, measure(signal.observed)),
      signal.entity_evidence_id
        ? [el("dt", {}, "Kayıt"), el("dd", {}, githubLink(signal.html_url, evidenceLabel(signal.entity_evidence_id)))]
        : null));
}

export const healthPage = {
  title: "Sağlık sinyalleri",
  render(container, { params, query, signal, navigate, repository }) {
    const period = readPeriod(query);
    const values = Object.fromEntries(Object.entries(DEFAULTS).map(([k, v]) => [k, query.get(k) || v]));
    const pr = numberField("health-pr-wait-days", "pr_wait_days", "PR bekleme eşiği (gün)", values.pr_wait_days, { min: "1", max: "365", step: "1" });
    const issue = numberField("health-issue-idle-days", "issue_idle_days", "Issue hareketsizlik eşiği (gün)", values.issue_idle_days, { min: "1", max: "365", step: "1" });
    const drop = numberField("health-drop-ratio", "drop_ratio", "Commit düşüş oranı (0–1)", values.drop_ratio, { min: "0", max: "1", step: "0.05" });
    const body = el("div", { class: "page-body", "aria-live": "polite" });

    replaceChildren(container,
      pageHeader("Geliştirme sağlığı sinyalleri", repository ? repository.full_name : null),
      periodForm({
        period, idPrefix: "health", extras: [pr.field, issue.field, drop.field],
        onApply: (value) => navigate(`/repos/${params.id}/health`, {
          ...value, pr_wait_days: pr.input.value, issue_idle_days: issue.input.value, drop_ratio: drop.input.value,
        }),
      }),
      body);

    const load = async () => {
      replaceChildren(body, loading("Sinyaller hesaplanıyor…"));
      let data;
      try {
        data = await api.get(withQuery(`/api/repositories/${params.id}/health-signals`, { ...period, ...values }), { signal });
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
      const signals = Array.isArray(data.signals) ? data.signals : [];
      const notEvaluated = (data.coverage?.notes || []).filter((n) => n.endsWith("_not_evaluated"));
      replaceChildren(body,
        coverageNotice(data.coverage),
        el("p", { class: "period-line" },
          `Dönem (UTC): ${formatDay(data.period.date_from)} – ${formatDay(data.period.date_to)} · Süreler ${formatDateTime(data.evaluated_at)} (veri kesim anı) itibarıyla ölçüldü.`),
        el("p", { class: "muted" }, "Sinyaller sayısal kural sonuçlarıdır; risk, hata ya da kişi performansı hakkında hüküm değildir."),
        signals.length
          ? el("ul", { class: "list signals" }, signals.map(signalCard))
          : emptyState("Kural sinyali yok", notEvaluated.length
            ? "Bazı kurallar değerlendirilemediği için sinyal olmaması sorun olmadığı anlamına gelmez (kapsam notlarına bakın)."
            : "Bu dönemde ve bu eşiklerle hiçbir kural tetiklenmedi."));
    };
    load();
  },
};
