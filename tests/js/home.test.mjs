// Repository Home screen with a fake DOM and a fake API (WP-24; FR-059, FR-065, FR-066).
import { beforeEach, test } from "node:test";
import assert from "node:assert/strict";

import { installFakeDocument, installFakeFetch, installFakeStorage, until } from "./fake_dom.mjs";

installFakeDocument();
installFakeStorage();
const { el } = await import("../../app/web/static/js/dom.js");
const { homePage } = await import("../../app/web/static/js/pages/home.js");
const { timing } = await import("../../app/web/static/js/sync.js");
const { setSelectedRepository, getSelectedRepository } = await import("../../app/web/static/js/state.js");

timing.wait = async () => {};
const LIST = "GET /api/repositories?page=1&per_page=20";
const repo = (id, extra = {}) => ({
  id, github_id: 100 + id, full_name: `octo/repo-${id}`, owner: "octo", name: `repo-${id}`, default_branch: "main",
  html_url: `https://github.com/octo/repo-${id}`, added_at: "2026-11-01T10:00:00Z", last_successful_sync_at: null,
  sync_status: "never_synced", data_partial: false, ...extra,
});
const coverage = {
  data_partial: false, data_cutoff_at: "2026-11-20T12:00:00Z", last_successful_sync_at: "2026-11-20T12:00:00Z",
  sync_status: "success", window_from: null, window_to: null, default_branch_only: true, missing_sections: [],
  caps: { commits: 1000, pull_requests: 500, issues: 500 }, notes: [],
};
const detail = (id, extra = {}) => ({ ...repo(id, extra), coverage, latest_sync_run: null });
const list = (items) => ({ status: 200, body: { items, pagination: { page: 1, per_page: 20, total_items: items.length, total_pages: items.length ? 1 : 0 } } });
const runState = (status, extra = {}) => ({ status: 200, body: {
  id: 9, repository_id: 1, status, stage: status === "running" ? "pull_requests" : "completed", created_at: "2026-11-20T12:00:00Z",
  started_at: "2026-11-20T12:00:01Z", finished_at: null, data_cutoff_at: null, is_partial: status === "partial",
  counts: { commits_processed: 120, prs_processed: 4, issues_processed: 2 }, error_code: null, coverage_notes: [], ...extra } });

function render() {
  const container = el("main");
  const controller = new AbortController();
  const cleanup = homePage.render(container, { signal: controller.signal, params: {}, query: new URLSearchParams() });
  return { container, controller, cleanup };
}
const find = (root, tag, text) => root.findAll(tag).find((node) => node.textContent.includes(text));

beforeEach(() => {
  setSelectedRepository(null);
});

test("empty list explains what to do", async () => {
  installFakeFetch({ [LIST]: list([]) });
  const { container } = render();
  await until(() => container.textContent.includes("Henüz repository yok"));
  assert.match(container.textContent, /Listeden bir repository seçin/);
});

test("names are text, never markup, and selecting loads the details", async () => {
  const hostile = repo(1, { full_name: "octo/<img src=x onerror=alert(1)>", sync_status: "partial", data_partial: true });
  installFakeFetch({ [LIST]: list([hostile]), "GET /api/repositories/1": { status: 200, body: detail(1, { sync_status: "partial", full_name: hostile.full_name }) } });
  const { container } = render();
  await until(() => container.textContent.includes("octo/<img"));
  assert.equal(container.findAll("img").length, 0);
  assert.match(container.textContent, /Kısmi tamamlandı/);
  assert.match(container.textContent, /Kısmi veri/);
  find(container, "button", "octo/<img").dispatch("click");
  await until(() => container.textContent.includes("Yeniden senkronize et"));
  assert.equal(getSelectedRepository().id, 1);
  assert.ok(container.findAll("a").some((a) => a.getAttribute("href") === "#/repos/1/timeline"));
});

test("adding: empty input, a new repository and an unavailable one", async () => {
  const calls = installFakeFetch({
    [LIST]: list([]),
    "POST /api/repositories": [
      { status: 201, body: repo(2) },
      { status: 404, body: { code: "GITHUB_REPOSITORY_UNAVAILABLE", message: "x", retryable: false, details: null } },
    ],
    "GET /api/repositories/2": { status: 200, body: detail(2) },
  });
  const { container } = render();
  const form = container.findAll("form")[0];
  const input = container.findAll("input").find((node) => node.getAttribute("id") === "repo-input");

  input.value = "   ";
  form.dispatch("submit");
  assert.match(container.textContent, /Bir repository adresi yazın/);
  assert.equal(calls.filter((c) => c.method === "POST").length, 0);

  input.value = " https://github.com/octo/repo-2 ";
  assert.equal(form.dispatch("submit").defaultPrevented, true);
  await until(() => container.textContent.includes("octo/repo-2 eklendi"));
  assert.deepEqual(calls.find((c) => c.method === "POST").body, { repository: "https://github.com/octo/repo-2" });
  assert.equal(getSelectedRepository().id, 2);
  await until(() => container.textContent.includes("henüz senkronize edilmedi"));

  input.value = "octo/private";
  form.dispatch("submit");
  await until(() => container.textContent.includes("GitHub'da bulunamadı"));
  assert.match(container.textContent, /Yalnız herkese açık/);
});

test("a sync is started and followed; a partial result is not shown as success", async () => {
  setSelectedRepository({ id: 1, full_name: "octo/repo-1" });
  const calls = installFakeFetch({
    [LIST]: list([repo(1)]),
    "GET /api/repositories/1": [{ status: 200, body: detail(1) }, { status: 200, body: detail(1, { sync_status: "partial", data_partial: true }) }],
    "POST /api/repositories/1/sync": { status: 202, body: { sync_run_id: 9, repository_id: 1, status: "queued", stage: "queued", created_at: "2026-11-20T12:00:00Z", status_url: "/api/sync-runs/9" } },
    "GET /api/sync-runs/9": [runState("running"), runState("partial", { finished_at: "2026-11-20T12:01:00Z", coverage_notes: ["issues_cap_reached"] })],
  });
  const { container } = render();
  await until(() => container.textContent.includes("Senkronizasyonu başlat"));
  find(container, "button", "Senkronizasyonu başlat").dispatch("click");
  await until(() => container.textContent.includes("Son senkronizasyon"));
  const text = container.textContent;
  assert.match(text, /Senkronizasyon kısmi tamamlandı/);
  assert.doesNotMatch(text, /Bütün bölümler eksiksiz alındı/);
  assert.match(text, /issue verisi sınıra ulaştı/);
  assert.match(text, /120 commit, 4 PR, 2 issue/);
  assert.ok(calls.some((c) => c.method === "POST" && c.url === "/api/repositories/1/sync"));
});

test("an already running sync is followed and a failed run is explained", async () => {
  setSelectedRepository({ id: 1, full_name: "octo/repo-1" });
  installFakeFetch({
    [LIST]: list([repo(1)]),
    "GET /api/repositories/1": { status: 200, body: detail(1, { sync_status: "success" }) },
    "POST /api/repositories/1/sync": { status: 409, body: { code: "SYNC_ALREADY_ACTIVE", message: "x", retryable: false, details: { sync_run_id: 9 } } },
    "GET /api/sync-runs/9": runState("failed", { error_code: "GITHUB_RATE_LIMITED", finished_at: "2026-11-20T12:01:00Z" }),
  });
  const { container } = render();
  await until(() => container.textContent.includes("Yeniden senkronize et"));
  find(container, "button", "Yeniden senkronize et").dispatch("click");
  await until(() => container.textContent.includes("Senkronizasyon başarısız oldu"));
  assert.match(container.textContent, /GitHub istek sınırı doldu/);
  assert.match(container.textContent, /Daha önce kaydedilmiş veriler korunuyor/);
});

test("a database outage is explained with a retry button", async () => {
  installFakeFetch({ [LIST]: { status: 503, body: { code: "DATABASE_UNAVAILABLE", message: "x", retryable: true, details: { reason: "unreachable" } } } });
  const { container } = render();
  await until(() => container.textContent.includes("Veritabanına ulaşılamıyor"));
  assert.ok(find(container, "button", "Tekrar dene"));
});
