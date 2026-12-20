// AI Assistant and Reports screens with a fake API (WP-27; FR-040-057, FR-063, FR-064, FR-065).
// Requirements also covered here: SEC-010 (the user is told what goes to the model).
import { test } from "node:test";
import assert from "node:assert/strict";

import { installFakeDocument, installFakeFetch, installFakeStorage, until } from "./fake_dom.mjs";

installFakeDocument();
installFakeStorage();
globalThis.history = { calls: [], replaceState(...args) { this.calls.push(args); } };
const { el } = await import("../../app/web/static/js/dom.js");
const { renderNarrative } = await import("../../app/web/static/js/narrative.js");
const { chatPage } = await import("../../app/web/static/js/pages/chat.js");
const { reportPage, reportsPage } = await import("../../app/web/static/js/pages/reports.js");

const URL = "https://github.com/octo/repo";
const coverage = {
  data_partial: false, data_cutoff_at: "2026-11-20T12:00:00Z", last_successful_sync_at: "2026-11-20T12:00:00Z",
  sync_status: "success", window_from: null, window_to: null, default_branch_only: true, missing_sections: [],
  caps: { commits: 1000, pull_requests: 500, issues: 500 }, notes: [],
};
const NO_SESSIONS = { body: { items: [], pagination: { page: 1, per_page: 50, total_items: 0, total_pages: 0 } } };
const error = (status, code, details = null, headers = {}) => ({ status, headers, body: { code, message: "x", retryable: status >= 500 || status === 429, details } });

function render(page, params, query = "") {
  const container = el("main");
  const navigations = [];
  page.render(container, {
    params, query: new URLSearchParams(query), signal: new AbortController().signal,
    navigate: (path, q) => navigations.push([path, q]), repository: { id: 7, full_name: "octo/repo" },
  });
  return { container, navigations };
}
const form = (container) => container.findAll("form")[0];
const textarea = (container) => container.findAll("textarea")[0];

test("narrative: sections, items and citations only for stored sources", () => {
  const node = renderNarrative(
    "Özet\nDönemde 3 commit var [pr:12].\n\nÖnemli değişiklikler\n- Akış değişti [pr:12].\n- Uydurma [pr:99]\n- <b>kalın</b>",
    [{ evidence_id: "pr:12", html_url: `${URL}/pull/12` }],
  );
  assert.deepEqual(node.findAll("h3").map((h) => h.textContent), ["Özet", "Önemli değişiklikler"]);
  assert.equal(node.findAll("li").length, 3);
  const links = node.findAll("a");
  assert.equal(links.length, 2);
  assert.equal(links[0].getAttribute("href"), `${URL}/pull/12`);
  assert.match(node.textContent, /Uydurma \[pr:99\]/); // no stored source: stays text
  assert.equal(node.findAll("b").length, 0);
});

test("chat: a sourced answer, its notes and the new session address", async () => {
  const calls = installFakeFetch({
    "GET /api/repositories/7/chat-sessions?per_page=50": NO_SESSIONS,
    "POST /api/repositories/7/chat": { body: {
      session_id: 31, user_message_id: 1, assistant_message_id: 2, repository_id: 7,
      answer: "Token akışı PR 12 ile değişti.", insufficient_evidence: false, model_id: "fake-model", coverage,
      sources: [{ evidence_id: "pr:12", type: "pull_request", title: "Improve <b>token</b>", event_at: "2026-11-10T00:00:00Z",
                  html_url: `${URL}/pull/12`, confidence: "verified" }],
      uncertainty_notes: ["Nedeni kayıtlarda yok."] } },
  });
  const { container } = render(chatPage, { id: 7 });
  await until(() => container.textContent.includes("Yeni sohbet"));
  assert.match(container.textContent, /haricî dil modeli sağlayıcısına gönderilir/);
  textarea(container).value = "  Token akışında ne değişti?  ";
  form(container).dispatch("submit");
  await until(() => container.textContent.includes("Kaynaklı cevap"));
  const post = calls.find((c) => c.method === "POST");
  assert.deepEqual(post.body, { question: "Token akışında ne değişti?", types: ["commit", "pull_request", "issue"], include_diff: false });
  assert.match(container.textContent, /Nedeni kayıtlarda yok/);
  assert.match(container.textContent, /PR #12 — Improve <b>token<\/b>/);
  assert.equal(container.findAll("b").length, 0);
  assert.ok(container.findAll("a").some((a) => a.getAttribute("href") === `${URL}/pull/12`));
  assert.deepEqual(globalThis.history.calls.at(-1), [null, "", "#/repos/7/chat/31"]);
});

test("chat: insufficient evidence and model errors look different; the question is kept", async () => {
  installFakeFetch({
    "GET /api/repositories/7/chat-sessions?per_page=50": NO_SESSIONS,
    "POST /api/repositories/7/chat": [
      { body: { session_id: 32, user_message_id: 3, assistant_message_id: 4, repository_id: 7, answer: "Kayıt bulunamadı.",
                insufficient_evidence: true, model_id: null, coverage, sources: [], uncertainty_notes: [] } },
      error(429, "RATE_LIMITED", { session_id: 32, user_message_id: 5 }, { "Retry-After": "40" }),
      error(503, "LLM_NOT_CONFIGURED"),
    ],
  });
  const { container } = render(chatPage, { id: 7 });
  await until(() => container.textContent.includes("Yeni sohbet"));
  textarea(container).value = "kubernetes helm";
  form(container).dispatch("submit");
  await until(() => container.textContent.includes("Kanıt yetersiz"));
  assert.match(container.textContent, /Model kullanılmadı/);
  textarea(container).value = "ikinci soru";
  form(container).dispatch("submit");
  await until(() => container.textContent.includes("Kısa bir bekleme gerekiyor"));
  assert.match(container.textContent, /40 saniye/);
  assert.match(container.textContent, /ikinci soru/); // the question stays visible
  textarea(container).value = "üçüncü";
  form(container).dispatch("submit");
  await until(() => container.textContent.includes("Yapay zekâ yapılandırılmamış"));
});

test("chat: invalid questions are not sent; history of another repository is refused", async () => {
  const calls = installFakeFetch({
    "GET /api/repositories/7/chat-sessions?per_page=50": NO_SESSIONS,
    "GET /api/chat-sessions/40/messages?per_page=100": { body: {
      session: { id: 40, repository_id: 8, title: "x", created_at: "2026-11-20T12:00:00Z", updated_at: "2026-11-20T12:00:00Z" },
      items: [], pagination: { page: 1, per_page: 100, total_items: 0, total_pages: 0 } } },
  });
  const { container } = render(chatPage, { id: 7, sessionId: 40 });
  await until(() => container.textContent.includes("Sohbet başka repository'ye ait"));
  textarea(container).value = "ab";
  form(container).dispatch("submit");
  assert.match(container.textContent, /3–2000 karakter/);
  assert.equal(calls.filter((c) => c.method === "POST").length, 0);
});

test("chat: a stored session is reopened with its source snapshot", async () => {
  installFakeFetch({
    "GET /api/repositories/7/chat-sessions?per_page=50": { body: { items: [
      { id: 41, repository_id: 7, title: "Auth <script>", created_at: "2026-11-20T12:00:00Z", updated_at: "2026-11-20T12:05:00Z", message_count: 2 }],
      pagination: { page: 1, per_page: 50, total_items: 1, total_pages: 1 } } },
    "GET /api/chat-sessions/41/messages?per_page=100": { body: {
      session: { id: 41, repository_id: 7, title: "Auth", created_at: "2026-11-20T12:00:00Z", updated_at: "2026-11-20T12:05:00Z" },
      items: [
        { id: 1, role: "user", content: "Auth ne oldu?", created_at: "2026-11-20T12:00:00Z", evidence: [], model_id: null },
        { id: 2, role: "assistant", content: "PR 12 değiştirdi.", created_at: "2026-11-20T12:00:05Z",
          evidence: [{ evidence_id: "pr:12", type: "pull_request", url: `${URL}/pull/12` }], model_id: "m" }],
      pagination: { page: 1, per_page: 100, total_items: 2, total_pages: 1 } } },
  });
  const { container } = render(chatPage, { id: 7, sessionId: 41 });
  await until(() => container.textContent.includes("PR 12 değiştirdi."));
  assert.match(container.textContent, /Auth <script>/);
  assert.equal(container.findAll("script").length, 0);
  assert.ok(container.findAll("a").some((a) => a.getAttribute("href") === `${URL}/pull/12`));
  assert.match(container.textContent, /2 mesaj/);
});

test("reports: archive list, create and errors", async () => {
  const calls = installFakeFetch({
    "GET /api/repositories/7/reports?page=1&per_page=20": { body: { repository_id: 7, items: [
      { id: 5, status: "partial_without_narrative", period: { date_from: "2026-11-01", date_to: "2026-11-14", timezone: "UTC" },
        generated_at: "2026-11-20T12:00:00Z", data_cutoff_at: "2026-11-20T11:00:00Z", is_partial: true, summary: null },
      { id: 4, status: "ready", period: { date_from: "2026-10-01", date_to: "2026-10-31", timezone: "UTC" },
        generated_at: "2026-11-19T12:00:00Z", data_cutoff_at: "2026-11-19T11:00:00Z", is_partial: false, summary: "Kısa özet" }],
      pagination: { page: 1, per_page: 20, total_items: 2, total_pages: 1 } } },
    "POST /api/repositories/7/reports": [{ status: 201, body: { id: 6 } }, error(429, "RATE_LIMITED", null, { "Retry-After": "52" })],
  });
  const { container, navigations } = render(reportsPage, { id: 7 });
  await until(() => container.textContent.includes("Rapor #5"));
  assert.match(container.textContent, /Anlatısız \(kısmi\)/);
  assert.match(container.textContent, /Hazır/);
  assert.match(container.textContent, /Kısa özet/);
  const [createForm] = container.findAll("form");
  const [from, to] = container.findAll("input");
  from.value = "2026-11-01";
  createForm.dispatch("submit");
  assert.match(container.textContent, /birlikte seçin/);
  to.value = "2026-11-14";
  createForm.dispatch("submit");
  await until(() => navigations.length === 1);
  assert.deepEqual(navigations[0], ["/reports/6", undefined]);
  assert.deepEqual(calls.find((c) => c.method === "POST").body, { date_from: "2026-11-01", date_to: "2026-11-14" });
  createForm.dispatch("submit");
  await until(() => container.textContent.includes("52 saniye"));
});

test("report: stored snapshot, narrative links, partial reason and the Markdown link", async () => {
  const report = {
    id: 6, repository_id: 7, status: "ready", period: { date_from: "2026-11-01", date_to: "2026-11-14", timezone: "UTC" },
    generated_at: "2026-11-20T12:00:00Z", data_cutoff_at: "2026-11-20T11:00:00Z", is_partial: false,
    model_id: "openai/gpt-oss-20b", prompt_version: "report-v1",
    metrics: { schema_version: "report-metrics-v1", repository: { id: 7, full_name: "octo/repo" },
      metrics: { commit_count: 32, merged_pr_count: 4, closed_issue_count: 2, mean_pr_merge_hours: null },
      comparison: { previous_period: { date_from: "2026-10-18", date_to: "2026-10-31" }, data_partial: true,
        metrics: [{ key: "commit_count", current: 32, previous: 0, absolute_change: 32, percentage_change: null }] },
      ai_failure_code: null, report_notes: [] },
    signals: [{ signal_id: "old_open_pr:5", rule: "open_pr_older_than_threshold", severity: "warning", entity_evidence_id: "pr:5",
      threshold: { unit: "days", value: 7 }, observed: { unit: "days", value: 20 }, message: "PR #5 20 gündür açık.", html_url: `${URL}/pull/5` }],
    narrative: "Özet\nDönemde 32 commit var.\n\nÖnemli değişiklikler\n- Akış değişti [pr:12].",
    sources: [{ evidence_id: "pr:12", type: "pull_request", html_url: `${URL}/pull/12` }], notes: ["narrative_sentences_removed"], immutable: true,
  };
  installFakeFetch({ "GET /api/reports/6": { body: report } });
  let view = render(reportPage, { reportId: 6 });
  await until(() => view.container.textContent.includes("Rapor #6"));
  const text = view.container.textContent;
  for (const piece of ["Hazır", "Değişmez kayıt", "openai/gpt-oss-20b", "Commit32", "N/A", "Önceki dönem kısmi", "Uzun süredir açık PR",
                       "Kayıtlarla doğrulanamayan bazı cümleler"]) {
    assert.ok(text.includes(piece), piece);
  }
  const hrefs = view.container.findAll("a").map((a) => a.getAttribute("href"));
  assert.ok(hrefs.includes("/api/reports/6/export.md"));
  assert.ok(hrefs.includes(`${URL}/pull/12`));

  installFakeFetch({ "GET /api/reports/7": { body: { ...report, id: 7, status: "partial_without_narrative", narrative: null, model_id: null,
    is_partial: true, metrics: { ...report.metrics, ai_failure_code: "LLM_NOT_CONFIGURED" } } } });
  view = render(reportPage, { reportId: 7 });
  await until(() => view.container.textContent.includes("Rapor #7"));
  assert.match(view.container.textContent, /Anlatı yok: Yapay zekâ yapılandırılmamış/);
  assert.match(view.container.textContent, /yapay zekâ anlatısı yok; sayılar ve sinyaller yine de geçerlidir/);

  installFakeFetch({ "GET /api/reports/8": error(404, "REPORT_NOT_FOUND") });
  view = render(reportPage, { reportId: 8 });
  await until(() => view.container.textContent.includes("Rapor bulunamadı"));
});
