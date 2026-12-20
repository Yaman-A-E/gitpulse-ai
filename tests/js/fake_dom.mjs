// A tiny DOM stand-in for Node tests of the web modules. It supports only what the
// modules use, and it has no innerHTML on purpose: markup can never be parsed here.

class FakeText {
  constructor(text) {
    this.nodeType = 3;
    this.textContent = String(text);
    this.parentNode = null;
  }
}

export class FakeElement {
  constructor(tag) {
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.attributes = new Map();
    this.childNodes = [];
    this.listeners = new Map();
    this.parentNode = null;
  }

  // Like a browser input: the value property starts as the value attribute.
  get value() {
    return this._value ?? this.getAttribute("value") ?? "";
  }

  set value(next) {
    this._value = String(next);
  }

  get checked() {
    return this._checked ?? this.hasAttribute("checked");
  }

  set checked(next) {
    this._checked = Boolean(next);
  }

  get firstChild() {
    return this.childNodes[0] || null;
  }

  get children() {
    return this.childNodes.filter((node) => node.nodeType === 1);
  }

  get textContent() {
    return this.childNodes.map((node) => node.textContent).join("");
  }

  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }

  getAttribute(name) {
    return this.attributes.has(name) ? this.attributes.get(name) : null;
  }

  hasAttribute(name) {
    return this.attributes.has(name);
  }

  removeAttribute(name) {
    this.attributes.delete(name);
  }

  appendChild(node) {
    node.parentNode = this;
    this.childNodes.push(node);
    return node;
  }

  removeChild(node) {
    this.childNodes = this.childNodes.filter((child) => child !== node);
    node.parentNode = null;
    return node;
  }

  addEventListener(event, handler) {
    if (!this.listeners.has(event)) this.listeners.set(event, []);
    this.listeners.get(event).push(handler);
  }

  dispatch(event) {
    const record = { type: event, target: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
    for (const handler of this.listeners.get(event) || []) handler(record);
    return record;
  }

  focus() {
    this.focused = true;
  }

  // Depth-first search by tag name (upper case) or a predicate.
  findAll(match) {
    const test = typeof match === "string" ? (node) => node.tagName === match.toUpperCase() : match;
    const found = [];
    const walk = (node) => {
      for (const child of node.childNodes) {
        if (child.nodeType !== 1) continue;
        if (test(child)) found.push(child);
        walk(child);
      }
    };
    walk(this);
    return found;
  }
}

export function installFakeStorage() {
  const data = new Map();
  globalThis.sessionStorage = {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
    clear: () => data.clear(),
  };
  return globalThis.sessionStorage;
}

// Routes "METHOD /path" (query string included) to replies: a body + status, a function,
// or an array used in order (the last one repeats). Every call is recorded.
export function installFakeFetch(routes) {
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    const method = init.method || "GET";
    calls.push({ method, url, body: init.body ? JSON.parse(init.body) : undefined });
    let reply = routes[`${method} ${url}`];
    if (Array.isArray(reply)) reply = reply.length > 1 ? reply.shift() : reply[0];
    if (typeof reply === "function") reply = await reply(url, init);
    if (!reply) throw new TypeError(`unexpected request ${method} ${url}`);
    const { status = 200, body, headers = {} } = reply;
    return {
      ok: status >= 200 && status < 300,
      status,
      headers: { get: (name) => headers[name] ?? headers[name.toLowerCase()] ?? null },
      text: async () => (body === undefined ? "" : JSON.stringify(body)),
    };
  };
  return calls;
}

export async function until(condition, { tries = 200 } = {}) {
  for (let i = 0; i < tries; i += 1) {
    if (condition()) return;
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
  throw new Error("condition not reached");
}

export function installFakeDocument() {
  globalThis.document = {
    createElement: (tag) => new FakeElement(tag),
    createTextNode: (text) => new FakeText(text),
  };
  return globalThis.document;
}
