// Safe DOM helpers and status components (WP-23; FR-065, FR-066, SEC-005).
import { test } from "node:test";
import assert from "node:assert/strict";

import { installFakeDocument } from "./fake_dom.mjs";

installFakeDocument();
const { el, githubLink, replaceChildren, safeGithubUrl, safeHref } = await import("../../app/web/static/js/dom.js");
const { coverageNotice, emptyState, errorPanel, isStale, loading } = await import("../../app/web/static/js/components.js");
const { ApiError } = await import("../../app/web/static/js/api.js");

const INJECTION = '<img src=x onerror="alert(1)"><script>alert(2)</script>';

test("text is always a text node, never markup", () => {
  const node = el("p", { class: "x" }, INJECTION, " ", 42, null, false, ["a", ["b"]]);
  assert.equal(node.textContent, `${INJECTION} 42ab`);
  assert.equal(node.children.length, 0); // no <img> or <script> element was created
  assert.equal(node.getAttribute("class"), "x");
});

test("event-handler, style and unknown attributes are refused", () => {
  for (const name of ["onclick", "onerror", "style", "srcdoc", "src", "formaction"]) {
    assert.throws(() => el("a", { [name]: "alert(1)" }), /not allowed/, name);
  }
  const node = el("button", { "aria-label": "Kapat", "data-code": "X", disabled: true, hidden: false });
  assert.equal(node.getAttribute("aria-label"), "Kapat");
  assert.equal(node.getAttribute("disabled"), "");
  assert.equal(node.hasAttribute("hidden"), false);
});

test("links: only in-app routes, API downloads and real GitHub records", () => {
  const good = [
    "#/", "#/repos/7/timeline", "/api/reports/3/export.md",
    "https://github.com/octo-org/hello-world/pull/12",
    "https://github.com/octo-org/hello-world/commit/" + "a".repeat(40),
  ];
  for (const href of good) assert.notEqual(safeHref(href), null, href);
  const bad = [
    "javascript:alert(1)", "data:text/html,x", "http://github.com/a/b", "https://github.com.evil.example/a/b",
    "https://user:pw@github.com/a/b", "https://github.com:8443/a/b", "//evil.example/x", "https://evil.example/",
    "https://github.com/a/b?x=1", "https://github.com/a/b#frag", "/api/../secret", "#/x?<script>", "", 7,
  ];
  for (const href of bad) assert.equal(safeHref(href), null, String(href));

  const unsafe = el("a", { href: "javascript:alert(1)" }, "x");
  assert.equal(unsafe.hasAttribute("href"), false); // left out, never set
  const link = githubLink("https://github.com/o/r/issues/7", "Issue #7");
  assert.equal(link.tagName, "A");
  assert.equal(link.getAttribute("rel"), "noopener noreferrer");
  assert.equal(link.getAttribute("target"), "_blank");
  assert.equal(githubLink("https://evil.example/o/r", "x").tagName, "SPAN");
  assert.equal(safeGithubUrl("https://github.com/o/r"), "https://github.com/o/r");
});

test("replaceChildren empties first", () => {
  const box = el("div", {}, "old", el("span", {}, "x"));
  replaceChildren(box, "new");
  assert.equal(box.textContent, "new");
});

test("loading, empty and error states are announced and worded", () => {
  const spinner = loading();
  assert.equal(spinner.getAttribute("role"), "status");
  assert.equal(spinner.getAttribute("aria-live"), "polite");
  assert.match(spinner.textContent, /Yükleniyor/);

  const empty = emptyState("Henüz repository yok", "Bir repository ekleyin.");
  assert.match(empty.textContent, /Henüz repository yok/);

  let retried = 0;
  const panel = errorPanel(new ApiError({ status: 429, code: "RATE_LIMITED", retryable: true, retryAfter: 30 }),
    { onRetry: () => { retried += 1; } });
  assert.equal(panel.getAttribute("role"), "alert");
  assert.match(panel.textContent, /Hata/); // said in words, not only by colour
  assert.match(panel.textContent, /30 saniye/);
  const [button] = panel.findAll("button");
  button.dispatch("click");
  assert.equal(retried, 1);

  const fatal = errorPanel(new ApiError({ status: 404, code: "REPOSITORY_NOT_FOUND" }), { onRetry: () => {} });
  assert.equal(fatal.findAll("button").length, 0); // not retryable: no retry button
  assert.equal(fatal.getAttribute("data-code"), "REPOSITORY_NOT_FOUND");
});

test("coverage notice shows partial and stale data in words", () => {
  const now = Date.parse("2026-11-22T12:00:00Z");
  const coverage = {
    data_partial: true, data_cutoff_at: "2026-11-20T12:00:00Z", last_successful_sync_at: null,
    sync_status: "partial", default_branch_only: true, missing_sections: ["pull_requests"],
    notes: ["requested_period_outside_sync_window", "pull_requests_failed"],
  };
  const notice = coverageNotice(coverage, { now });
  const text = notice.textContent;
  assert.match(text, /Kısmi veri/);
  assert.match(text, /Eski veri/);
  assert.match(text, /Eksik bölümler: pull_requests/);
  assert.match(text, /senkronize edilen aralığın dışında/);
  assert.match(text, /pull request verisi alınamadı/);
  assert.match(text, /Kısmi tamamlandı/);
  assert.equal(isStale({ ...coverage, data_cutoff_at: "2026-11-22T00:00:00Z" }, now), false);
  assert.equal(isStale({ ...coverage, data_cutoff_at: "2026-11-22T00:00:00Z", notes: ["sync_data_stale"] }, now), true);
  assert.equal(coverageNotice(null), null);
});
