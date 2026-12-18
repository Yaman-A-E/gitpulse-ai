// Formatting, messages and routing (WP-23; FR-058, FR-065, UNIT-AN-06 "N/A").
import { test } from "node:test";
import assert from "node:assert/strict";

import { ageHours, formatDay, formatNumber, formatPercent, formatSigned, shiftDay, todayUtc } from "../../app/web/static/js/format.js";
import { describeError, noteText } from "../../app/web/static/js/messages.js";
import { buildHash, compile, matchRoute, parseHash } from "../../app/web/static/js/router.js";

test("percentages: null is N/A, never 0 %", () => {
  assert.equal(formatPercent(null), "N/A");
  assert.equal(formatPercent(Number.NaN), "N/A");
  assert.equal(formatPercent(0), "0 %");
  assert.match(formatPercent(566.7), /^\+566,7 %$/);
  assert.match(formatPercent(-25), /^-25 %$/);
  assert.equal(formatSigned(3), "+3");
  assert.equal(formatNumber(undefined), "N/A");
});

test("UTC calendar days stay the same day", () => {
  assert.match(formatDay("2026-11-01"), /1 Kas 2026/);
  assert.equal(formatDay("2026-11-1"), "N/A");
  assert.equal(shiftDay("2026-03-01", -1), "2026-02-28");
  assert.equal(todayUtc(new Date("2026-11-20T23:30:00Z")), "2026-11-20");
  assert.equal(ageHours("2026-11-20T00:00:00Z", Date.parse("2026-11-21T06:00:00Z")), 30);
  assert.equal(ageHours(null), null);
});

test("every API error code has a plain explanation", () => {
  for (const code of ["NETWORK_ERROR", "CLIENT_TIMEOUT", "DATABASE_UNAVAILABLE", "NO_SYNC_DATA", "RATE_LIMITED",
                      "GITHUB_RATE_LIMITED", "LLM_NOT_CONFIGURED", "LLM_UNAVAILABLE", "LLM_BAD_OUTPUT",
                      "UPSTREAM_TIMEOUT", "SYNC_ALREADY_ACTIVE", "STALE_SESSION_CONTEXT", "REPORT_NOT_FOUND",
                      "GITHUB_REPOSITORY_UNAVAILABLE", "INVALID_REPOSITORY_INPUT", "DATE_RANGE_TOO_LARGE"]) {
    const info = describeError({ code });
    assert.notEqual(info.title, "Beklenmeyen bir hata oluştu", code);
    assert.ok(info.text.length > 10, code);
  }
  assert.equal(describeError({ code: "WHATEVER" }).title, "Beklenmeyen bir hata oluştu");
  assert.match(describeError({ code: "RATE_LIMITED", retryAfter: 12 }).hint, /12 saniye/);
  assert.equal(describeError(null).code, "UNKNOWN");
});

test("coverage notes are explained, including per-section sync notes", () => {
  assert.match(noteText("previous_period_outside_sync_window"), /önceki dönem/);
  assert.equal(noteText("issues_cap_reached"), "Senkronizasyonda issue verisi sınıra ulaştı.");
  assert.equal(noteText("relations_incomplete"), "Senkronizasyonda ilişki verisi eksik kaldı.");
  assert.equal(noteText("mystery_note"), "Kapsam notu: mystery_note");
});

test("routes match positive ids only and keep the query", () => {
  const routes = [
    { pattern: "/", name: "home" },
    { pattern: "/repos/:id", name: "overview" },
    { pattern: "/repos/:id/chat/:sessionId", name: "session" },
  ];
  assert.equal(matchRoute(routes, "").route.name, "home");
  assert.equal(matchRoute(routes, "#/").route.name, "home");
  const found = matchRoute(routes, "#/repos/7?date_from=2026-11-01&date_to=2026-11-14");
  assert.equal(found.route.name, "overview");
  assert.deepEqual(found.params, { id: 7 });
  assert.equal(found.query.get("date_from"), "2026-11-01");
  assert.deepEqual(matchRoute(routes, "#/repos/7/chat/12/").params, { id: 7, sessionId: 12 });
  for (const bad of ["#/repos/0", "#/repos/-1", "#/repos/abc", "#/repos/7x", "#/../x", "#/repos/12345678901234567890"]) {
    assert.equal(matchRoute(routes, bad).route, null, bad);
  }
  assert.deepEqual(compile("/repos/:id").keys, ["id"]);
  assert.equal(parseHash("#/a/b/").path, "/a/b");
  assert.equal(buildHash("/repos/7", { date_from: "2026-11-01", empty: "" }), "#/repos/7?date_from=2026-11-01");
});
