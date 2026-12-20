// Starting and following a sync run (WP-24; FR-007, FR-059, NFR-006).
import { test } from "node:test";
import assert from "node:assert/strict";

import { ApiError } from "../../app/web/static/js/api.js";
import { MAX_POLL_FAILURES, pollDelay, startSync, watchSync } from "../../app/web/static/js/sync.js";

function fakeApi({ post, runs }) {
  const calls = [];
  return {
    calls,
    post: async (path, body) => {
      calls.push(["POST", path, body]);
      if (post instanceof Error) throw post;
      return post;
    },
    get: async (path) => {
      calls.push(["GET", path]);
      const next = runs.length > 1 ? runs.shift() : runs[0];
      if (next instanceof Error) throw next;
      return next;
    },
  };
}

const run = (status, stage = "commits") => ({ id: 9, status, stage, counts: {}, coverage_notes: [] });
const noWait = async () => {};

test("a started run is followed until a terminal status", async () => {
  const api = fakeApi({ post: { sync_run_id: 9 }, runs: [run("queued", "queued"), run("running"), run("success", "completed")] });
  const started = await startSync(api, 3);
  assert.deepEqual(started, { runId: 9, alreadyActive: false });
  const seen = [];
  const final = await watchSync(api, 9, { wait: noWait, onUpdate: (r) => seen.push(r.status) });
  assert.equal(final.status, "success");
  assert.deepEqual(seen, ["queued", "running", "success"]);
  assert.deepEqual(api.calls[0], ["POST", "/api/repositories/3/sync", {}]);
});

test("an active run (409) is followed instead of failing", async () => {
  const conflict = new ApiError({ status: 409, code: "SYNC_ALREADY_ACTIVE", details: { sync_run_id: 41 } });
  const api = fakeApi({ post: conflict, runs: [run("partial")] });
  assert.deepEqual(await startSync(api, 3), { runId: 41, alreadyActive: true });
  await assert.rejects(startSync(fakeApi({ post: new ApiError({ code: "REPOSITORY_NOT_FOUND" }), runs: [] }), 3),
    { code: "REPOSITORY_NOT_FOUND" });
  const broken = new ApiError({ status: 409, code: "SYNC_ALREADY_ACTIVE", details: {} });
  await assert.rejects(startSync(fakeApi({ post: broken, runs: [] }), 3), { code: "SYNC_ALREADY_ACTIVE" });
});

test("short network problems are retried, lasting ones end the watch", async () => {
  const flaky = new ApiError({ code: "NETWORK_ERROR", retryable: true });
  const retries = [];
  const api = fakeApi({ post: null, runs: [flaky, flaky, run("failed")] });
  const final = await watchSync(api, 9, { wait: noWait, onRetry: (_, n) => retries.push(n) });
  assert.equal(final.status, "failed");
  assert.deepEqual(retries, [1, 2]);

  const down = fakeApi({ post: null, runs: [flaky] });
  await assert.rejects(watchSync(down, 9, { wait: noWait }), { code: "NETWORK_ERROR" });
  assert.equal(down.calls.length, MAX_POLL_FAILURES);

  const gone = fakeApi({ post: null, runs: [new ApiError({ status: 404, code: "SYNC_RUN_NOT_FOUND" })] });
  await assert.rejects(watchSync(gone, 9, { wait: noWait }), { code: "SYNC_RUN_NOT_FOUND" });
  assert.equal(gone.calls.length, 1); // not retryable: no second request
});

test("polling slows down after a minute and stops when the page is left", async () => {
  assert.equal(pollDelay(0), 2000);
  assert.equal(pollDelay(59999), 2000);
  assert.equal(pollDelay(60000), 5000);
  const controller = new AbortController();
  const api = fakeApi({ post: null, runs: [run("running")] });
  const waiting = watchSync(api, 9, {
    signal: controller.signal,
    wait: (ms, signal) => new Promise((_, reject) => signal.addEventListener("abort", () => reject(new ApiError({ code: "ABORTED" })))),
  });
  controller.abort();
  await assert.rejects(waiting, { code: "ABORTED" });
});
