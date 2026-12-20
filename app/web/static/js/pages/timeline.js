// Timeline & Relations (WP-26; FR-033, FR-034, FR-061, API_CONTRACT §5.2).
//
// Real GitHub moments only (committed, opened, merged, closed), newest first, with the
// record's link and its stored relations. Each relation says how certain it is:
// "verified" comes from GitHub itself, "reference_only" is only a mention in a text and
// never means that something was fixed or closed.

import { api, withQuery } from "../api.js";
import { el, githubLink, replaceChildren } from "../dom.js";
import { badge, coverageNotice, emptyState, errorPanel, loading, pageHeader } from "../components.js";
import { evidenceLabel, evidenceUrl, TYPE_TEXT } from "../evidence.js";
import { formatDateTime, formatDay } from "../format.js";
import { periodForm, readPeriod } from "../period.js";

const PER_PAGE = 20;
const TYPES = { all: "Tümü", commit: "Commit", pull_request: "Pull request", issue: "Issue" };
const KIND_TEXT = {
  "commit:committed": "Commit yapıldı",
  "pull_request:opened": "PR açıldı",
  "pull_request:merged": "PR merge edildi",
  "pull_request:closed": "PR merge edilmeden kapandı",
  "issue:opened": "Issue açıldı",
  "issue:closed": "Issue kapandı",
};
const RELATION_TEXT = {
  pr_contains_commit: "PR–commit: commit bu PR'ın commit listesinde",
  issue_pr_verified_reference: "Issue–PR: GitHub'da bağlantılı",
  issue_pr_reference: "Issue–PR: yalnız metinde atıf",
};

function relationItem(relation, fullName) {
  const verified = relation.confidence === "verified";
  const target = relation.target_evidence_id;
  const url = evidenceUrl(fullName, target);
  return el("li", {},
    badge(verified ? "Doğrulanmış" : "Yalnız atıf", verified ? "ok" : "warning"), " ",
    RELATION_TEXT[relation.relation_type] || relation.relation_type, " → ",
    url ? githubLink(url, evidenceLabel(target)) : evidenceLabel(target),
    verified ? null : el("span", { class: "muted" }, " (çözdüğü ya da kapattığı anlamına gelmez)"));
}

function eventItem(item, fullName) {
  const relations = Array.isArray(item.relations) ? item.relations : [];
  return el("li", { class: "event" },
    el("p", { class: "event__meta" },
      badge(TYPE_TEXT[item.type] || item.type, "info"), " ",
      el("strong", {}, KIND_TEXT[`${item.type}:${item.event_kind}`] || item.event_kind), " · ",
      el("time", { datetime: item.event_at }, formatDateTime(item.event_at)), " · ",
      el("code", {}, evidenceLabel(item.evidence_id))),
    el("p", { class: "event__title" }, githubLink(item.html_url, item.title)),
    item.summary ? el("p", { class: "event__summary muted" }, item.summary) : null,
    relations.length ? el("ul", { class: "relations" }, relations.map((r) => relationItem(r, fullName))) : null);
}

export const timelinePage = {
  title: "Zaman çizelgesi",
  render(container, { params, query, signal, navigate, repository }) {
    const period = readPeriod(query);
    const type = Object.hasOwn(TYPES, query.get("type") || "") ? query.get("type") : "all";
    const page = Math.max(1, Number.parseInt(query.get("page") || "1", 10) || 1);
    const typeSelect = el("select", { id: "timeline-type", name: "type" },
      Object.entries(TYPES).map(([value, label]) => el("option", { value, selected: value === type }, label)));
    const body = el("div", { class: "page-body", "aria-live": "polite" });
    const go = (extra) => navigate(`/repos/${params.id}/timeline`, { ...period, type, ...extra });

    replaceChildren(container,
      pageHeader("Zaman çizelgesi ve ilişkiler", repository ? repository.full_name : null),
      periodForm({
        period, idPrefix: "timeline",
        extras: el("div", { class: "field" }, el("label", { for: "timeline-type" }, "Kayıt türü"), typeSelect),
        onApply: (value) => navigate(`/repos/${params.id}/timeline`, { ...value, type: typeSelect.value, page: 1 }),
      }),
      body);

    const load = async () => {
      replaceChildren(body, loading("Olaylar yükleniyor…"));
      let data;
      try {
        data = await api.get(withQuery(`/api/repositories/${params.id}/timeline`,
          { ...period, type, page, per_page: PER_PAGE }), { signal });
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
      const items = Array.isArray(data.items) ? data.items : [];
      const fullName = repository?.full_name;
      const pagination = data.pagination;
      replaceChildren(body,
        coverageNotice(data.coverage),
        el("p", { class: "period-line" }, `Dönem (UTC): ${formatDay(data.period.date_from)} – ${formatDay(data.period.date_to)} · ${TYPES[type]}`),
        items.length
          ? el("ol", { class: "list timeline" }, items.map((item) => eventItem(item, fullName)))
          : emptyState("Olay yok", "Bu dönemde ve seçilen türde GitHub'da kayıtlı bir olay yok."),
        pagination.total_pages > 1
          ? el("div", { class: "pager" },
            el("button", { type: "button", class: "button button--secondary", disabled: page <= 1, on: { click: () => go({ page: page - 1 }) } }, "Daha yeni"),
            el("span", { class: "muted" }, `Sayfa ${pagination.page} / ${pagination.total_pages} · ${pagination.total_items} olay`),
            el("button", { type: "button", class: "button button--secondary", disabled: page >= pagination.total_pages, on: { click: () => go({ page: page + 1 }) } }, "Daha eski"))
          : null);
    };
    load();
  },
};
