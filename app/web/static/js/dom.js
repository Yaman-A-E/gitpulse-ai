// Safe DOM building (WP-23; FR-066, ARCHITECTURE §13.2, SEC-005).
//
// The interface never turns text into markup: every string becomes a text node, there is
// no innerHTML anywhere, attributes come from a fixed allowlist (no inline event handlers
// or styles) and links are checked before they are set. GitHub, model and user text can
// therefore only ever appear as text.

const ATTRIBUTES = new Set([
  "id", "class", "role", "type", "name", "value", "for", "placeholder", "title", "tabindex",
  "href", "target", "rel", "min", "max", "step", "required", "disabled", "checked", "selected",
  "autocomplete", "inputmode", "pattern", "maxlength", "minlength", "datetime", "colspan",
  "scope", "hidden", "lang", "dir", "download", "rows", "open",
]);

const GITHUB_PATH = /^\/[A-Za-z0-9-]{1,39}\/[A-Za-z0-9._-]{1,100}(\/[A-Za-z0-9._/-]*)?$/;
const INTERNAL = /^#\/[A-Za-z0-9/_-]*$/;
const API_DOWNLOAD = /^\/api\/[A-Za-z0-9/_.-]+$/;

// A GitHub web URL of a repository object, or null. Nothing else is ever an external link.
export function safeGithubUrl(value) {
  if (typeof value !== "string") return null;
  let url;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  const ok =
    url.protocol === "https:" &&
    url.hostname === "github.com" &&
    url.port === "" &&
    url.username === "" &&
    url.password === "" &&
    url.search === "" &&
    url.hash === "" &&
    GITHUB_PATH.test(url.pathname) &&
    !url.pathname.includes("..");
  return ok ? url.href : null;
}

// Allowed link targets: in-app routes, same-origin API downloads and GitHub records.
export function safeHref(value) {
  if (typeof value !== "string") return null;
  if (INTERNAL.test(value) || (API_DOWNLOAD.test(value) && !value.includes(".."))) return value;
  return safeGithubUrl(value);
}

function append(node, child) {
  if (child === null || child === undefined || child === false) return;
  if (Array.isArray(child)) {
    for (const item of child) append(node, item);
    return;
  }
  if (typeof child === "string" || typeof child === "number") {
    node.appendChild(document.createTextNode(String(child)));
    return;
  }
  node.appendChild(child);
}

// el("a", { href: "#/", class: "x", on: { click: fn } }, "text", otherNode)
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key === "on") {
      for (const [event, handler] of Object.entries(value || {})) node.addEventListener(event, handler);
      continue;
    }
    if (value === null || value === undefined || value === false) continue;
    const allowed = ATTRIBUTES.has(key) || key.startsWith("aria-") || key.startsWith("data-");
    if (!allowed) throw new Error(`attribute not allowed: ${key}`);
    if (key === "href") {
      const href = safeHref(String(value));
      if (href === null) continue; // an unsafe link is left out, never set
      node.setAttribute("href", href);
      continue;
    }
    node.setAttribute(key, value === true ? "" : String(value));
  }
  append(node, children);
  return node;
}

// A link that opens a GitHub record in a new tab, or plain text when the URL is not safe.
export function githubLink(url, label) {
  const href = safeGithubUrl(url);
  if (href === null) return el("span", {}, label);
  return el("a", { href, target: "_blank", rel: "noopener noreferrer" }, label);
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
}

export function replaceChildren(node, ...children) {
  clear(node);
  append(node, children);
  return node;
}
