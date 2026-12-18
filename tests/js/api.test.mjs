// API client (WP-23; API_CONTRACT §1.3, FR-065, NFR-007). Run with: node --test tests/js
import { test } from "node:test";
import assert from "node:assert/strict";

import { ApiError, apiRequest, isApiPath, parseRetryAfter, withQuery } from "../../app/web/static/js/api.js";

function response(status, body, headers = {}) {
  const text = body === undefined ? "" : typeof body === "string" ? body : JSON.stringify(body);
  const lower = Object.fromEntries(Object.entries(headers).map(([k, v]) => [k.toLowerCase(), v]));
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: (name) => lower[name.toLowerCase()] ?? null },
    text: async () => text,
  };
}

function fakeFetch(reply) {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url, init });
    if (typeof reply === "function") return reply(url, init);
    return reply;
  };
  return { fetchImpl, calls };
}

test("only same-origin /api paths are accepted", async () => {
  for (const ok of ["/api/health", "/api/repositories/7/overview?date_from=2026-11-01"]) {
    assert.equal(isApiPath(ok), true, ok);
  }
  for (const bad of ["https://evil.example/api/x", "//evil.example/api", "/api/../admin", "/static/x",
                     "api/health", "/api//x", "javascript:alert(1)", null]) {
    assert.equal(isApiPath(bad), false, String(bad));
  }
  const { fetchImpl, calls } = fakeFetch(response(200, {}));
  await assert.rejects(apiRequest("https://evil.example/api/x", { fetchImpl }), { code: "INVALID_CLIENT_REQUEST" });
  assert.equal(calls.length, 0); // nothing was sent
});

test("JSON success and request shape", async () => {
  const { fetchImpl, calls } = fakeFetch(response(201, { id: 3 }));
  const data = await apiRequest("/api/repositories", { method: "POST", body: { repository: "a/b" }, fetchImpl });
  assert.deepEqual(data, { id: 3 });
  const { init } = calls[0];
  assert.equal(init.method, "POST");
  assert.equal(init.body, JSON.stringify({ repository: "a/b" }));
  assert.equal(init.headers["Content-Type"], "application/json");
  assert.equal(init.credentials, "same-origin");
  assert.equal(init.redirect, "error");
});

test("uniform error bodies become ApiError with status and Retry-After", async () => {
  const body = { code: "RATE_LIMITED", message: "x", retryable: true, details: { reason: "local_budget" } };
  const { fetchImpl } = fakeFetch(response(429, body, { "Retry-After": "52" }));
  await assert.rejects(apiRequest("/api/repositories/1/chat", { fetchImpl }), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 429);
    assert.equal(error.code, "RATE_LIMITED");
    assert.equal(error.retryable, true);
    assert.equal(error.retryAfter, 52);
    assert.deepEqual(error.details, { reason: "local_budget" });
    return true;
  });
});

test("non-JSON and empty error answers get their own codes", async () => {
  await assert.rejects(apiRequest("/api/health", { fetchImpl: fakeFetch(response(502, "<html>bad gateway</html>")).fetchImpl }),
    { code: "BAD_RESPONSE", status: 502, retryable: true });
  await assert.rejects(apiRequest("/api/health", { fetchImpl: fakeFetch(response(503, undefined)).fetchImpl }),
    { code: "HTTP_503", status: 503 });
  await assert.rejects(apiRequest("/api/health", { fetchImpl: fakeFetch(response(400, { detail: "x" })).fetchImpl }),
    { code: "HTTP_400" });
});

test("network failure, client timeout and caller abort", async () => {
  const down = async () => { throw new TypeError("Failed to fetch"); };
  await assert.rejects(apiRequest("/api/health", { fetchImpl: down }), { code: "NETWORK_ERROR", retryable: true });

  const hang = (url, init) => new Promise((_, reject) => {
    init.signal.addEventListener("abort", () => reject(new Error("aborted")));
  });
  await assert.rejects(apiRequest("/api/health", { fetchImpl: hang, timeoutMs: 5 }), { code: "CLIENT_TIMEOUT" });

  const controller = new AbortController();
  const pending = apiRequest("/api/health", { fetchImpl: hang, signal: controller.signal });
  controller.abort();
  await assert.rejects(pending, { code: "ABORTED" });
});

test("text downloads return the body as text", async () => {
  const { fetchImpl, calls } = fakeFetch(response(200, "# Report\n"));
  assert.equal(await apiRequest("/api/reports/1/export.md", { accept: "text", fetchImpl }), "# Report\n");
  assert.match(calls[0].init.headers.Accept, /text\/markdown/);
});

test("query strings and Retry-After parsing", () => {
  assert.equal(withQuery("/api/x", { a: "1", b: null, c: "", d: "ş ç" }), "/api/x?a=1&d=%C5%9F+%C3%A7");
  assert.equal(withQuery("/api/x", {}), "/api/x");
  assert.equal(parseRetryAfter("7"), 7);
  assert.equal(parseRetryAfter(null), null);
  assert.equal(parseRetryAfter("soon"), null);
  const now = Date.parse("2026-11-20T12:00:00Z");
  assert.equal(parseRetryAfter("Fri, 20 Nov 2026 12:00:30 GMT", now), 30);
});
