// Hash router (WP-23). Routes look like "#/repos/7/timeline?date_from=...".
// Path parameters are positive integers only; anything else is "not found".

export function compile(pattern) {
  const keys = [];
  const source = pattern
    .split("/")
    .map((part) => {
      if (part.startsWith(":")) {
        keys.push(part.slice(1));
        return "([1-9][0-9]{0,18})";
      }
      return part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    })
    .join("/");
  return { regex: new RegExp(`^${source}$`), keys };
}

export function parseHash(hash) {
  const raw = typeof hash === "string" ? hash.replace(/^#/, "") : "";
  const [pathPart, queryPart = ""] = raw.split("?", 2);
  const path = pathPart && pathPart.startsWith("/") ? pathPart.replace(/\/+$/, "") || "/" : "/";
  return { path, query: new URLSearchParams(queryPart) };
}

export function matchRoute(routes, hash) {
  const { path, query } = parseHash(hash);
  for (const route of routes) {
    route.compiled ||= compile(route.pattern);
    const found = route.compiled.regex.exec(path);
    if (!found) continue;
    const params = {};
    route.compiled.keys.forEach((key, index) => {
      params[key] = Number(found[index + 1]);
    });
    return { route, params, query, path };
  }
  return { route: null, params: {}, query, path };
}

export function buildHash(path, query = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== null && value !== undefined && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return `#${path}${text ? `?${text}` : ""}`;
}

export class Router {
  constructor(routes, onRoute, win = globalThis.window) {
    this.routes = routes;
    this.onRoute = onRoute;
    this.win = win;
    this.handle = () => this.onRoute(matchRoute(this.routes, this.win.location.hash));
  }

  start() {
    this.win.addEventListener("hashchange", this.handle);
    this.handle();
  }

  navigate(path, query = {}) {
    const next = buildHash(path, query);
    if (this.win.location.hash === next) this.handle();
    else this.win.location.hash = next;
  }
}
