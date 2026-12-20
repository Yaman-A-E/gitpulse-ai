// Timeline, Health and Compare screens with a fake API (WP-26; FR-033-039, FR-061, FR-062).
import { test } from "node:test";
import assert from "node:assert/strict";

import { installFakeDocument, installFakeFetch, installFakeStorage, until } from "./fake_dom.mjs";

installFakeDocument();
installFakeStorage();
const { el } = await import("../../app/web/static/js/dom.js");
const { evidenceLabel, evidenceUrl } = await import("../../app/web/static/js/evidence.js");
const { timelinePage } = await import("../../app/web/static/js/pages/timeline.js");
const { healthPage, measure } = await import("../../app/web/static/js/pages/health.js");
const { comparePage } = await import("../../app/web/static/js/pages/compare.js");

const URL = "https://github.com/octo/repo";
const coverage = (notes = [], partial = false) => ({
  data_partial: partial, data_cutoff_at: "2026-11-20T12:00:00Z", last_successful_sync_at: "2026-11-20T12:00:00Z",
  sync_status: "success", window_from: "2026-08-23T00:00:00Z", window_to: "2026-11-20T12:00:00Z", default_branch_only: true,
  missing_sections: [], caps: { commits: 1000, pull_requests: 500, issues: 500 }, notes,
});
const period = { date_from: "2026-11-02", date_to: "2026-11-15", timezone: "UTC" };

function render(page, query = "") {
  const container = el("main");
  const navigations = [];
  page.render(container, {
    params: { id: 7 }, query: new URLSearchParams(query), signal: new AbortController().signal,
    navigate: (path, q) => navigations.push([path, q]), repository: { id: 7, full_name: "octo/repo" },
  });
  return { container, navigations };
}

test("evidence labels and GitHub addresses are built from canonical ids only", () => {
  assert.equal(evidenceLabel("pr:12"), "PR #12");
  assert.equal(evidenceLabel("issue:7"), "Issue #7");
  assert.equal(evidenceLabel(`commit:${"a".repeat(40)}`), "Commit aaaaaaa");
  assert.equal(evidenceUrl("octo/repo", "pr:12"), `${URL}/pull/12`);
  assert.equal(evidenceUrl("octo/repo", "issue:7"), `${URL}/issues/7`);
  assert.equal(evidenceUrl("octo/repo", "pr:0012"), null);
  assert.equal(evidenceUrl("octo/repo", "pr:1/../../x"), null);
  assert.equal(evidenceUrl("evil.example/x/y", "pr:1"), null);
  assert.equal(measure({ unit: "ratio", value: 0.3 }), "%30");
  assert.equal(measure({ unit: "days", value: 20 }), "20 gün");
  assert.equal(measure(null), "N/A");
});

test("timeline: events, kinds, relation certainty and untrusted titles as text", async () => {
  const items = [
    { event_id: "pr:12:merged", type: "pull_request", event_kind: "merged", event_at: "2026-11-10T00:00:00Z",
      title: "<script>alert(1)</script> Token akışı", summary: "Ayrıntı", evidence_id: "pr:12", html_url: `${URL}/pull/12`,
      relations: [{ target_evidence_id: `commit:${"b".repeat(40)}`, relation_type: "pr_contains_commit", confidence: "verified" },
                  { target_evidence_id: "issue:7", relation_type: "issue_pr_reference", confidence: "reference_only" }] },
    { event_id: "pr:13:closed", type: "pull_request", event_kind: "closed", event_at: "2026-11-09T00:00:00Z",
      title: "Vazgeçilen", summary: null, evidence_id: "pr:13", html_url: "javascript:alert(1)", relations: [] },
  ];
  const calls = installFakeFetch({
    "GET /api/repositories/7/timeline?date_from=2026-11-02&date_to=2026-11-15&type=pull_request&page=2&per_page=20": {
      body: { repository_id: 7, period, items, pagination: { page: 2, per_page: 20, total_items: 22, total_pages: 2 }, coverage: coverage() },
    },
  });
  const { container, navigations } = render(timelinePage, "date_from=2026-11-02&date_to=2026-11-15&type=pull_request&page=2");
  await until(() => container.textContent.includes("Token akışı"));
  assert.equal(calls.length, 1);
  const text = container.textContent;
  assert.match(text, /PR merge edildi/);
  assert.match(text, /PR merge edilmeden kapandı/);
  assert.match(text, /Doğrulanmış/);
  assert.match(text, /Yalnız atıf/);
  assert.match(text, /çözdüğü ya da kapattığı anlamına gelmez/);
  assert.equal(container.findAll("script").length, 0);
  const links = container.findAll("a").map((a) => a.getAttribute("href"));
  assert.ok(links.includes(`${URL}/pull/12`));
  assert.ok(links.includes(`${URL}/issues/7`));
  assert.ok(!links.some((href) => href && href.startsWith("javascript")));
  container.findAll("button").find((b) => b.textContent === "Daha yeni").dispatch("click");
  assert.deepEqual(navigations[0], ["/repos/7/timeline", { date_from: "2026-11-02", date_to: "2026-11-15", type: "pull_request", page: 1 }]);
});

test("timeline: empty period is explained", async () => {
  installFakeFetch({ "GET /api/repositories/7/timeline?type=all&page=1&per_page=20": {
    body: { repository_id: 7, period, items: [], pagination: { page: 1, per_page: 20, total_items: 0, total_pages: 0 }, coverage: coverage() } } });
  const { container } = render(timelinePage);
  await until(() => container.textContent.includes("Olay yok"));
});

test("health: rule, threshold, observed value and record are shown; no score", async () => {
  const signals = [
    { signal_id: "old_open_pr:2", rule: "open_pr_older_than_threshold", severity: "warning", entity_evidence_id: "pr:2",
      threshold: { unit: "days", value: 7 }, observed: { unit: "days", value: 20 }, message: "PR #2 20 gündür açık.", html_url: `${URL}/pull/2` },
    { signal_id: "commit_drop", rule: "commit_activity_drop", severity: "warning", entity_evidence_id: null,
      threshold: { unit: "ratio", value: 0.3 }, observed: { unit: "ratio", value: 0.5 }, message: "Düşüş", html_url: null },
  ];
  const calls = installFakeFetch({
    "GET /api/repositories/7/health-signals?pr_wait_days=10&issue_idle_days=14&drop_ratio=0.30": {
      body: { repository_id: 7, period, evaluated_at: "2026-11-20T12:00:00Z", signals, coverage: coverage() } },
  });
  const { container, navigations } = render(healthPage, "pr_wait_days=10");
  await until(() => container.textContent.includes("Uzun süredir açık PR"));
  assert.equal(calls.length, 1);
  const text = container.textContent;
  assert.match(text, /Uyarı/);
  assert.match(text, /Eşik7 gün/);
  assert.match(text, /Gözlenen20 gün/);
  assert.match(text, /%50/);
  assert.match(text, /hüküm değildir/);
  assert.doesNotMatch(text, /risk skoru|yüksek risk/i);
  assert.ok(container.findAll("a").some((a) => a.getAttribute("href") === `${URL}/pull/2`));
  const [form] = container.findAll("form");
  form.dispatch("submit");
  assert.equal(navigations[0][1].pr_wait_days, "10");
});

test("health: no signal with rules not evaluated is not presented as 'no problem'", async () => {
  installFakeFetch({ "GET /api/repositories/7/health-signals?pr_wait_days=7&issue_idle_days=14&drop_ratio=0.30": {
    body: { repository_id: 7, period, evaluated_at: "2026-11-20T12:00:00Z", signals: [],
      coverage: coverage(["insufficient_data_for_signal", "commit_activity_drop_not_evaluated"]) } } });
  const { container } = render(healthPage);
  await until(() => container.textContent.includes("Kural sinyali yok"));
  assert.match(container.textContent, /sorun olmadığı anlamına gelmez/);
  assert.match(container.textContent, /Commit düşüşü kuralı değerlendirilemedi/);
});

test("compare: values, differences and N/A instead of 0 %; partial previous period is flagged", async () => {
  const metrics = [
    { key: "commit_count", current: 5, previous: 0, absolute_change: 5, percentage_change: null },
    { key: "merged_pr_count", current: 2, previous: 4, absolute_change: -2, percentage_change: -50.0 },
    { key: "closed_issue_count", current: 1, previous: 1, absolute_change: 0, percentage_change: 0.0 },
  ];
  installFakeFetch({ "GET /api/repositories/7/compare": { body: {
    repository_id: 7, current_period: period, previous_period: { date_from: "2026-10-19", date_to: "2026-11-01", timezone: "UTC" },
    metrics, coverage: coverage(["previous_period_outside_sync_window"], true) } } });
  const { container } = render(comparePage);
  await until(() => container.textContent.includes("Merge edilen PR"));
  const rows = container.findAll("tr").map((row) => row.textContent);
  assert.ok(rows.some((r) => r.startsWith("Commit50+5N/A")), rows.join(" | "));
  assert.ok(rows.some((r) => r.includes("-2") && r.includes("-50 %")));
  assert.ok(rows.some((r) => r.startsWith("Kapanan issue") && r.endsWith("0 %")));
  assert.match(container.textContent, /Güvenilir değil/);
  assert.match(container.textContent, /önceki dönemin değeri 0 olduğu için/);
});
