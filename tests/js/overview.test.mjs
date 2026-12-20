// Dashboard: period rules, chart adapter and the screen with a fake API (WP-25; FR-028-032, FR-039, FR-060).
import { test } from "node:test";
import assert from "node:assert/strict";

import { installFakeDocument, installFakeFetch, installFakeStorage, until } from "./fake_dom.mjs";

installFakeDocument();
installFakeStorage();
const { el } = await import("../../app/web/static/js/dom.js");
const { activitySeries, drawActivityChart, seriesSummary } = await import("../../app/web/static/js/charts.js");
const { daysBetween, lastDays, periodProblem, readPeriod } = await import("../../app/web/static/js/period.js");
const { overviewPage } = await import("../../app/web/static/js/pages/overview.js");

class FakeChart {
  static made = [];
  constructor(canvas, config) {
    this.canvas = canvas;
    this.config = config;
    this.destroyed = false;
    FakeChart.made.push(this);
  }
  destroy() {
    this.destroyed = true;
  }
}

const coverage = {
  data_partial: true, data_cutoff_at: "2026-11-20T12:00:00Z", last_successful_sync_at: "2026-11-20T12:00:00Z",
  sync_status: "partial", window_from: "2026-08-23T00:00:00Z", window_to: "2026-11-20T12:00:00Z", default_branch_only: true,
  missing_sections: [], caps: { commits: 1000, pull_requests: 500, issues: 500 }, notes: ["requested_period_outside_sync_window"],
};
const overview = (metrics = {}, activity = null) => ({
  repository_id: 7,
  period: { date_from: "2026-11-02", date_to: "2026-11-15", timezone: "UTC" },
  metrics: { commit_count: 5, merged_pr_count: 2, closed_issue_count: 1, open_pr_count_current: 2,
             open_issue_count_current: 1, mean_pr_merge_hours: 27.0, mean_pr_merge_sample_size: 2, ...metrics },
  activity: activity ?? [{ bucket_start: "2026-11-02", commit_count: 3 }, { bucket_start: "2026-11-09", commit_count: 2 }],
  coverage,
});

function render(query) {
  const container = el("main");
  const navigations = [];
  const cleanup = overviewPage.render(container, {
    params: { id: 7 }, query: new URLSearchParams(query), signal: new AbortController().signal,
    navigate: (path, q) => navigations.push([path, q]), repository: { id: 7, full_name: "octo/repo" },
  });
  return { container, navigations, cleanup };
}

test("period rules match the API and presets are inclusive", () => {
  assert.equal(periodProblem({ date_from: "", date_to: "" }), null);
  assert.match(periodProblem({ date_from: "2026-11-01", date_to: "" }), /birlikte/);
  assert.match(periodProblem({ date_from: "2026-11-15", date_to: "2026-11-01" }), /sonra olamaz/);
  assert.match(periodProblem({ date_from: "2025-01-01", date_to: "2026-11-01" }), /366/);
  assert.equal(periodProblem({ date_from: "2025-11-01", date_to: "2026-11-01" }), null); // 366 days
  assert.equal(daysBetween("2026-11-01", "2026-11-01"), 1);
  assert.deepEqual(lastDays(14, new Date("2026-11-20T23:00:00Z")), { date_from: "2026-11-07", date_to: "2026-11-20" });
  assert.deepEqual(readPeriod(new URLSearchParams("date_from=2026-11-01&date_to=bad")), { date_from: "2026-11-01", date_to: "" });
});

test("the chart shows the API series unchanged; broken series are refused", () => {
  const series = activitySeries(overview().activity, "week");
  assert.deepEqual(series.values, [3, 2]);
  assert.match(series.labels[0], /haftası$/);
  assert.match(seriesSummary(series, "week"), /2 hafta, toplam 5 commit; en yüksek 3 commit/);
  assert.match(seriesSummary(activitySeries([{ bucket_start: "2026-11-02", commit_count: 0 }], "day"), "day"), /commit yok/);
  for (const broken of [[{ bucket_start: "2026-11-02", commit_count: -1 }], [{ bucket_start: "2026-11-02", commit_count: 1.5 }],
                        [{ bucket_start: null, commit_count: 1 }], "x"]) {
    assert.equal(activitySeries(broken, "day"), null);
  }
  const canvas = el("canvas");
  const chart = drawActivityChart(canvas, series, FakeChart);
  assert.deepEqual(chart.config.data.datasets[0].data, [3, 2]);
  assert.equal(chart.config.type, "bar");
  assert.equal(drawActivityChart(canvas, series, undefined), null); // library missing
  assert.equal(drawActivityChart(canvas, series, function Broken() { throw new Error("x"); }), null);
});

test("dashboard asks the API with the chosen period and shows its numbers", async () => {
  globalThis.Chart = FakeChart;
  FakeChart.made = [];
  const calls = installFakeFetch({
    "GET /api/repositories/7/overview?date_from=2026-11-02&date_to=2026-11-15&interval=week": { body: overview() },
  });
  const { container, cleanup } = render("date_from=2026-11-02&date_to=2026-11-15");
  await until(() => container.textContent.includes("Bu dönemde"));
  assert.equal(calls.length, 1);
  const text = container.textContent;
  for (const piece of ["Commit5", "Merge edilen PR2", "Kapanan issue1", "27 saat", "2 PR üzerinden", "Açık PR2", "Açık issue1"]) {
    assert.ok(text.includes(piece), piece);
  }
  assert.match(text, /veri kesim anındaki açık kayıtlardır/); // current state is kept apart
  assert.match(text, /Kısmi veri/);
  assert.match(text, /senkronize edilen aralığın dışında/);
  assert.equal(FakeChart.made.length, 1);
  assert.deepEqual(FakeChart.made[0].config.data.datasets[0].data, [3, 2]);
  assert.ok(container.findAll("table").length === 1); // same numbers as a table
  cleanup();
  assert.equal(FakeChart.made[0].destroyed, true);
});

test("merge time without merges is N/A, not 0", async () => {
  globalThis.Chart = FakeChart;
  installFakeFetch({ "GET /api/repositories/7/overview?interval=week": { body: overview({ mean_pr_merge_hours: null, mean_pr_merge_sample_size: 0, merged_pr_count: 0 }) } });
  const { container } = render("");
  await until(() => container.textContent.includes("Bu dönemde"));
  assert.match(container.textContent, /Ortalama merge süresiN\/A/);
  assert.match(container.textContent, /merge edilen PR yok/);
});

test("filter: invalid input is explained, valid input changes the address", async () => {
  globalThis.Chart = FakeChart;
  installFakeFetch({ "GET /api/repositories/7/overview?interval=day": { body: overview() } });
  const { container, navigations } = render("interval=day");
  await until(() => container.textContent.includes("Bu dönemde"));
  const [form] = container.findAll("form");
  const inputs = container.findAll("input");
  inputs[0].value = "2026-11-10";
  inputs[1].value = "";
  form.dispatch("submit");
  assert.match(container.textContent, /birlikte seçin/);
  assert.equal(navigations.length, 0);
  inputs[1].value = "2026-11-20";
  container.findAll("select")[0].value = "day";
  form.dispatch("submit");
  assert.deepEqual(navigations[0], ["/repos/7", { date_from: "2026-11-10", date_to: "2026-11-20", interval: "day" }]);
});

test("no sync data, missing chart library and API errors", async () => {
  installFakeFetch({ "GET /api/repositories/7/overview?interval=week": { status: 409, body: { code: "NO_SYNC_DATA", message: "x", retryable: false, details: null } } });
  let view = render("");
  await until(() => view.container.textContent.includes("Henüz analiz edilecek veri yok"));

  delete globalThis.Chart;
  installFakeFetch({ "GET /api/repositories/7/overview?interval=week": { body: overview() } });
  view = render("");
  await until(() => view.container.textContent.includes("Grafik çizilemedi"));
  assert.ok(view.container.findAll("table").length === 1);

  installFakeFetch({ "GET /api/repositories/7/overview?interval=week": { body: overview({}, [{ bucket_start: "x", commit_count: -2 }]) } });
  view = render("");
  await until(() => view.container.textContent.includes("Grafik verisi okunamadı"));

  installFakeFetch({ "GET /api/repositories/7/overview?interval=week": { status: 422, body: { code: "DATE_RANGE_TOO_LARGE", message: "x", retryable: false, details: null } } });
  view = render("");
  await until(() => view.container.textContent.includes("Tarih aralığı çok uzun"));
});
