// Repository Home (WP-24; FR-001-FR-007, FR-059, FR-065, ARCHITECTURE §13.1).
//
// Add a public repository, find and select one, see how current its data is and start or
// follow a sync. Every state - never synced, running, partial, failed, interrupted, stale -
// is explained in words; a sync is never shown as successful unless the API says so.

import { api, withQuery } from "../api.js";
import { el, githubLink, replaceChildren } from "../dom.js";
import { badge, coverageNotice, emptyState, errorPanel, loading, pageHeader } from "../components.js";
import { formatDateTime, formatNumber } from "../format.js";
import { describeError, noteText, SYNC_STATUS_TEXT } from "../messages.js";
import { getSelectedRepository, setSelectedRepository } from "../state.js";
import { RESULT_TEXT, STAGE_TEXT, TERMINAL, startSync, watchSync } from "../sync.js";

const PER_PAGE = 20;
const STATUS_KIND = { success: "ok", partial: "warning", failed: "error", interrupted: "warning", running: "info", queued: "info", never_synced: "neutral" };

function statusBadge(status) {
  return badge(SYNC_STATUS_TEXT[status] || String(status), STATUS_KIND[status] || "neutral");
}

function analysisLinks(id) {
  return el("p", { class: "link-row" },
    el("a", { href: `#/repos/${id}` }, "Genel bakış"), " · ",
    el("a", { href: `#/repos/${id}/timeline` }, "Zaman çizelgesi"), " · ",
    el("a", { href: `#/repos/${id}/health` }, "Sağlık sinyalleri"), " · ",
    el("a", { href: `#/repos/${id}/chat` }, "AI asistan"), " · ",
    el("a", { href: `#/repos/${id}/reports` }, "Raporlar"));
}

function runFacts(run) {
  const counts = run.counts || {};
  return el("dl", { class: "facts" },
    el("dt", {}, "Durum"), el("dd", {}, statusBadge(run.status)),
    el("dt", {}, "Aşama"), el("dd", {}, STAGE_TEXT[run.stage] || String(run.stage)),
    el("dt", {}, "İşlenen"), el("dd", {},
      `${formatNumber(counts.commits_processed)} commit, ${formatNumber(counts.prs_processed)} PR, ${formatNumber(counts.issues_processed)} issue`),
    el("dt", {}, "Başlangıç"), el("dd", {}, formatDateTime(run.started_at || run.created_at)),
    run.finished_at ? [el("dt", {}, "Bitiş"), el("dd", {}, formatDateTime(run.finished_at))] : null);
}

function runResult(run) {
  const kind = run.status === "success" ? "ok" : run.status === "failed" ? "error" : "warning";
  const notes = Array.isArray(run.coverage_notes) ? run.coverage_notes : [];
  const error = run.error_code ? describeError({ code: run.error_code }) : null;
  return el("div", { class: `result result--${kind}`, role: run.status === "success" ? "status" : "alert" },
    el("p", {}, badge(SYNC_STATUS_TEXT[run.status] || run.status, kind), " ", RESULT_TEXT[run.status] || ""),
    error ? el("p", {}, `Neden: ${error.title}. ${error.text}`) : null,
    notes.length ? el("ul", { class: "coverage__notes" }, notes.map((n) => el("li", {}, noteText(n)))) : null);
}

export const homePage = {
  title: "Repository'ler",
  render(container, { signal }) {
    let page = 1;
    let query = "";
    let searchTimer = null;
    let detailController = null;
    let lastList = null;

    // ------------------------------------------------------------ add form
    const input = el("input", {
      id: "repo-input", name: "repository", type: "text", maxlength: "300", autocomplete: "off",
      placeholder: "owner/repo ya da https://github.com/owner/repo", required: true,
      "aria-describedby": "repo-help",
    });
    const submit = el("button", { type: "submit" }, "Ekle");
    const addMessage = el("div", { class: "form-message", "aria-live": "polite" });
    const form = el("form", { class: "panel", "aria-labelledby": "add-title", on: { submit: onAdd } },
      el("h2", { id: "add-title" }, "Repository ekle"),
      el("div", { class: "form-row" },
        el("div", { class: "field" },
          el("label", { for: "repo-input" }, "GitHub repository"),
          input,
          el("p", { id: "repo-help", class: "field__help" },
            "Yalnız herkese açık repository'ler eklenebilir. Bilgiler GitHub'ın resmî API'sinden doğrulanır; GitHub'a hiçbir şey yazılmaz.")),
        submit),
      addMessage);

    // ------------------------------------------------------------ list
    const search = el("input", { id: "repo-search", name: "q", type: "search", maxlength: "100", autocomplete: "off",
      placeholder: "Ada göre ara", on: { input: onSearch } });
    const listBody = el("div", { class: "list-body" });
    const listSection = el("section", { class: "panel", "aria-labelledby": "list-title" },
      el("div", { class: "panel-header" },
        el("h2", { id: "list-title" }, "Kayıtlı repository'ler"),
        el("div", { class: "field field--inline" }, el("label", { for: "repo-search", class: "visually-hidden" }, "Repository ara"), search)),
      listBody);

    // ------------------------------------------------------------ selected repository
    const detail = el("section", { class: "panel", "aria-labelledby": "detail-title", "aria-live": "polite" });

    replaceChildren(container,
      pageHeader("Repository'ler", "Herkese açık GitHub repository'lerini ekleyin, senkronize edin ve analiz için seçin."),
      form, detail, listSection);

    async function onAdd(event) {
      event.preventDefault();
      const value = input.value.trim();
      if (!value) {
        replaceChildren(addMessage, el("p", { class: "form-error" }, "Bir repository adresi yazın."));
        input.focus();
        return;
      }
      submit.disabled = true;
      replaceChildren(addMessage, loading("GitHub'da doğrulanıyor…"));
      try {
        const { status, data } = await api.post("/api/repositories", { repository: value }, { signal, includeStatus: true });
        replaceChildren(addMessage, el("p", { class: "form-success", role: "status" },
          status === 201 ? `${data.full_name} eklendi.` : `${data.full_name} zaten kayıtlıydı; bilgileri güncellendi.`,
          data.sync_status === "never_synced" ? " Analiz için senkronizasyonu başlatın." : ""));
        input.value = "";
        select({ id: data.id, full_name: data.full_name });
        loadList();
      } catch (error) {
        if (error.code === "ABORTED") return;
        replaceChildren(addMessage, errorPanel(error));
      } finally {
        submit.disabled = false;
      }
    }

    function onSearch() {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        query = search.value.trim();
        page = 1;
        loadList();
      }, 300);
    }

    async function loadList() {
      replaceChildren(listBody, loading("Repository listesi yükleniyor…"));
      try {
        const data = await api.get(withQuery("/api/repositories", { page, per_page: PER_PAGE, q: query }), { signal });
        lastList = data;
        renderList(data);
      } catch (error) {
        if (error.code === "ABORTED") return;
        replaceChildren(listBody, errorPanel(error, { onRetry: loadList }));
      }
    }

    function renderList(data) {
      const items = Array.isArray(data.items) ? data.items : [];
      if (!items.length) {
        replaceChildren(listBody, query
          ? emptyState("Sonuç yok", `"${query}" aramasına uyan repository yok.`)
          : emptyState("Henüz repository yok", "Yukarıdaki formdan herkese açık bir GitHub repository'si ekleyin."));
        return;
      }
      const selectedId = getSelectedRepository()?.id;
      const list = el("ul", { class: "list repo-list" }, items.map((repo) => el("li", { class: repo.id === selectedId ? "is-selected" : null },
        el("div", { class: "repo-list__main" },
          el("button", { type: "button", class: "link-button", "aria-pressed": String(repo.id === selectedId),
            on: { click: () => select(repo) } }, repo.full_name),
          " ", statusBadge(repo.sync_status), repo.data_partial ? [" ", badge("Kısmi veri", "warning")] : null),
        el("p", { class: "muted" },
          `Son başarılı senkronizasyon: ${formatDateTime(repo.last_successful_sync_at)} · Varsayılan dal: ${repo.default_branch} · `,
          githubLink(repo.html_url, "GitHub'da aç")))));
      const pagination = data.pagination || { page: 1, total_pages: 1, total_items: items.length };
      const pager = el("div", { class: "pager" },
        el("button", { type: "button", class: "button button--secondary", disabled: pagination.page <= 1,
          on: { click: () => { page -= 1; loadList(); } } }, "Önceki"),
        el("span", { class: "muted" }, `Sayfa ${pagination.page} / ${Math.max(1, pagination.total_pages)} · ${pagination.total_items} repository`),
        el("button", { type: "button", class: "button button--secondary", disabled: pagination.page >= pagination.total_pages,
          on: { click: () => { page += 1; loadList(); } } }, "Sonraki"));
      replaceChildren(listBody, list, pager);
    }

    function select(repo) {
      setSelectedRepository({ id: repo.id, full_name: repo.full_name });
      loadDetail();
      if (lastList) renderList(lastList);
    }

    // lastRun: the run that just ended; its result stays visible above the fresh data.
    async function loadDetail(lastRun = null) {
      detailController?.abort();
      detailController = new AbortController();
      const local = detailController.signal;
      signal.addEventListener("abort", () => detailController?.abort(), { once: true });
      const selected = getSelectedRepository();
      if (!selected) {
        replaceChildren(detail, el("h2", { id: "detail-title" }, "Seçili repository"),
          el("p", { class: "muted" }, "Listeden bir repository seçin ya da yeni bir tane ekleyin."));
        return;
      }
      replaceChildren(detail, el("h2", { id: "detail-title" }, selected.full_name), loading());
      let repo;
      try {
        repo = await api.get(`/api/repositories/${selected.id}`, { signal: local });
      } catch (error) {
        if (error.code === "ABORTED") return;
        if (error.code === "REPOSITORY_NOT_FOUND") setSelectedRepository(null);
        replaceChildren(detail, el("h2", { id: "detail-title" }, selected.full_name), errorPanel(error, { onRetry: loadDetail }));
        return;
      }
      const progress = el("div", { class: "sync-progress", "aria-live": "polite" });
      const never = repo.sync_status === "never_synced";
      const syncButton = el("button", { type: "button", on: { click: () => runSync(repo, progress, syncButton, local) } },
        never ? "Senkronizasyonu başlat" : "Yeniden senkronize et");
      replaceChildren(detail,
        el("div", { class: "panel-header" },
          el("h2", { id: "detail-title" }, repo.full_name, " ", statusBadge(repo.sync_status)),
          syncButton),
        el("dl", { class: "facts" },
          el("dt", {}, "GitHub"), el("dd", {}, githubLink(repo.html_url, repo.html_url)),
          el("dt", {}, "Varsayılan dal"), el("dd", {}, repo.default_branch),
          el("dt", {}, "Eklendiği an"), el("dd", {}, formatDateTime(repo.added_at))),
        never
          ? el("p", { class: "notice-text" }, "Bu repository henüz senkronize edilmedi. Analiz, sohbet ve rapor için önce senkronizasyonu başlatın.")
          : coverageNotice(repo.coverage),
        progress,
        never ? null : analysisLinks(repo.id));
      if (lastRun) replaceChildren(progress, el("h3", {}, "Son senkronizasyon"), runResult(lastRun), runFacts(lastRun));
      const latest = repo.latest_sync_run;
      if (latest && !TERMINAL.has(latest.status)) follow(latest.id, progress, syncButton, local, true);
    }

    async function runSync(repo, progress, button, local) {
      button.disabled = true;
      replaceChildren(progress, loading("Senkronizasyon başlatılıyor…"));
      let started;
      try {
        started = await startSync(api, repo.id, { signal: local });
      } catch (error) {
        button.disabled = false;
        if (error.code === "ABORTED") return;
        replaceChildren(progress, errorPanel(error));
        return;
      }
      follow(started.runId, progress, button, local, started.alreadyActive);
    }

    async function follow(runId, progress, button, local, alreadyActive) {
      button.disabled = true;
      const intro = alreadyActive ? el("p", { class: "muted" }, "Bu repository için zaten çalışan bir senkronizasyon var; onun ilerlemesi gösteriliyor.") : null;
      replaceChildren(progress, intro, loading("Senkronizasyon sürüyor…"));
      try {
        const run = await watchSync(api, runId, {
          signal: local,
          onUpdate: (current) => {
            if (TERMINAL.has(current.status)) return;
            replaceChildren(progress, intro, el("h3", {}, "Senkronizasyon sürüyor"), runFacts(current),
              el("p", { class: "muted" }, "Sayfadan ayrılabilirsiniz; senkronizasyon sunucuda devam eder."));
          },
          onRetry: () => {
            replaceChildren(progress, intro, loading("Bağlantı sorunu; ilerleme yeniden soruluyor…"));
          },
        });
        button.disabled = false;
        loadList();
        loadDetail(run);
      } catch (error) {
        button.disabled = false;
        if (error.code === "ABORTED") return;
        replaceChildren(progress, errorPanel(error));
      }
    }

    loadDetail();
    loadList();
    return () => {
      clearTimeout(searchTimer);
      detailController?.abort();
    };
  },
};
