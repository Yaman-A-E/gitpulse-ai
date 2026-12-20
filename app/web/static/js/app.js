// Entry point of the web interface (WP-23; FR-058, NFR-002).
//
// One page, hash routes, no build step: each screen is a module with
// render(container, ctx). A route change aborts the previous screen's requests, updates the
// menu and the selected repository shown in the header, and moves focus to the content.

import { api } from "./api.js";
import { el, replaceChildren } from "./dom.js";
import { errorPanel, loading } from "./components.js";
import { Router } from "./router.js";
import { getSelectedRepository, onSelectedRepositoryChange, setSelectedRepository } from "./state.js";
import { homePage } from "./pages/home.js";
import { overviewPage } from "./pages/overview.js";
import { timelinePage } from "./pages/timeline.js";
import { healthPage } from "./pages/health.js";
import { comparePage } from "./pages/compare.js";
import { chatPage } from "./pages/chat.js";
import { reportPage, reportsPage } from "./pages/reports.js";
import { noRepositoryPage, notFoundPage } from "./pages/unavailable.js";

export const ROUTES = [
  { pattern: "/", nav: "home", page: homePage },
  { pattern: "/repos/:id", nav: "overview", page: overviewPage },
  { pattern: "/repos/:id/timeline", nav: "timeline", page: timelinePage },
  { pattern: "/repos/:id/health", nav: "health", page: healthPage },
  { pattern: "/repos/:id/compare", nav: "compare", page: comparePage },
  { pattern: "/repos/:id/chat", nav: "chat", page: chatPage },
  { pattern: "/repos/:id/chat/:sessionId", nav: "chat", page: chatPage },
  { pattern: "/repos/:id/reports", nav: "reports", page: reportsPage },
  { pattern: "/reports/:reportId", nav: "reports", page: reportPage },
];

const REPO_PAGE = /^\/repos\/(?:[0-9]+)?/;
let current = { controller: null, cleanup: null, first: true };
let activeNav = null;
let router = null;

function updateNavigation(nav) {
  activeNav = nav;
  const selected = getSelectedRepository();
  for (const link of document.querySelectorAll("[data-nav]")) {
    const suffix = link.getAttribute("data-repo-page");
    if (suffix !== null) {
      if (selected) {
        link.setAttribute("href", `#/repos/${selected.id}${suffix ? `/${suffix}` : ""}`);
        link.removeAttribute("aria-disabled");
      } else {
        link.setAttribute("href", "#/repos/0");
        link.setAttribute("aria-disabled", "true");
      }
    }
    if (link.getAttribute("data-nav") === nav) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

function showSelected(repository) {
  const target = document.getElementById("selected-repo");
  if (!target) return;
  replaceChildren(target, repository
    ? ["Seçili repository: ", el("strong", {}, repository.full_name || `#${repository.id}`)]
    : "Seçili repository yok");
}

async function ensureRepository(id, signal) {
  const selected = getSelectedRepository();
  if (selected && selected.id === id) return selected;
  const repository = await api.get(`/api/repositories/${id}`, { signal });
  setSelectedRepository({ id: repository.id, full_name: repository.full_name });
  return getSelectedRepository();
}

async function onRoute(match) {
  current.controller?.abort();
  if (typeof current.cleanup === "function") current.cleanup();
  const controller = new AbortController();
  current = { controller, cleanup: null, first: current.first };
  const main = document.getElementById("main");
  const { route, params, query, path } = match;

  let page = route ? route.page : notFoundPage;
  if (route === null && REPO_PAGE.test(path)) page = noRepositoryPage;
  updateNavigation(route ? route.nav : null);
  document.title = `${page.title} · GitPulse AI`;

  const ctx = { params, query, signal: controller.signal, navigate: (p, q) => router.navigate(p, q), repository: null };
  if (route && params.id) {
    replaceChildren(main, loading());
    try {
      ctx.repository = await ensureRepository(params.id, controller.signal);
    } catch (error) {
      if (error.code === "ABORTED") return;
      replaceChildren(main, errorPanel(error));
      return;
    }
    if (controller.signal.aborted) return;
    updateNavigation(route.nav);
  }
  replaceChildren(main);
  current.cleanup = page.render(main, ctx) || null;
  if (!current.first) main.focus({ preventScroll: false });
  current.first = false;
}

export function start(win = window) {
  showSelected(getSelectedRepository());
  onSelectedRepositoryChange((repository) => {
    showSelected(repository);
    updateNavigation(activeNav); // menu links follow the selection at once
  });
  router = new Router(ROUTES, onRoute, win);
  router.start();
}

if (typeof window !== "undefined" && typeof document !== "undefined") {
  start(window);
}
