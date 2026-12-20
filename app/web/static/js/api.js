// Same-origin API client (WP-23; API_CONTRACT §1.3, FR-065, NFR-004/007).
//
// Every request goes to a relative "/api/..." path of this origin only; absolute URLs are
// refused before anything is sent. Errors always become an ApiError with the uniform
// fields of the API (code, message, retryable, details) plus the HTTP status and a parsed
// Retry-After. Network failures, client timeouts and non-JSON answers get their own codes,
// so the user interface can explain each case instead of showing a raw error.

export const DEFAULT_TIMEOUT_MS = 30000;
const API_PATH = /^\/api\/[A-Za-z0-9._~!$&'()*+,;=:@%/?-]*$/;

export class ApiError extends Error {
  constructor({ status = 0, code, message = "", retryable = false, details = null, retryAfter = null }) {
    super(message || code);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryable = Boolean(retryable);
    this.details = details && typeof details === "object" ? details : null;
    this.retryAfter = retryAfter;
  }
}

export function parseRetryAfter(value, now = Date.now()) {
  if (value === null || value === undefined || value === "") return null;
  const text = String(value).trim();
  if (/^\d+$/.test(text)) return Number(text);
  const when = Date.parse(text);
  if (Number.isNaN(when)) return null;
  return Math.max(0, Math.ceil((when - now) / 1000));
}

export function isApiPath(path) {
  return typeof path === "string" && API_PATH.test(path) && !path.includes("//") && !path.includes("..");
}

export function withQuery(path, params = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === "") continue;
    query.set(key, String(value));
  }
  const text = query.toString();
  return text ? `${path}?${text}` : path;
}

function isErrorBody(data) {
  return (
    data !== null &&
    typeof data === "object" &&
    typeof data.code === "string" &&
    typeof data.message === "string" &&
    typeof data.retryable === "boolean"
  );
}

export async function apiRequest(path, options = {}) {
  const {
    method = "GET",
    body,
    signal,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    accept = "json",
    includeStatus = false,
    fetchImpl = globalThis.fetch,
  } = options;
  if (!isApiPath(path)) {
    throw new ApiError({ code: "INVALID_CLIENT_REQUEST", message: "Geçersiz istek adresi." });
  }
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const forwardAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener("abort", forwardAbort, { once: true });
  }
  const headers = { Accept: accept === "text" ? "text/markdown, text/plain" : "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";

  let response;
  let text;
  try {
    response = await fetchImpl(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
      credentials: "same-origin",
      redirect: "error",
      cache: "no-store",
    });
    text = await response.text();
  } catch (error) {
    if (timedOut) {
      throw new ApiError({ code: "CLIENT_TIMEOUT", retryable: true, message: "İstek zaman aşımına uğradı." });
    }
    if (signal && signal.aborted) {
      throw new ApiError({ code: "ABORTED", message: "İstek iptal edildi." });
    }
    throw new ApiError({ code: "NETWORK_ERROR", retryable: true, message: "Sunucuya ulaşılamadı." });
  } finally {
    clearTimeout(timer);
    if (signal) signal.removeEventListener("abort", forwardAbort);
  }

  const retryAfter = parseRetryAfter(response.headers.get("Retry-After"));
  if (response.ok && accept === "text") return text;

  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      throw new ApiError({
        status: response.status,
        code: "BAD_RESPONSE",
        retryable: response.status >= 500,
        message: "Sunucudan beklenmeyen bir yanıt geldi.",
        retryAfter,
      });
    }
  }
  if (!response.ok) {
    if (isErrorBody(data)) throw new ApiError({ ...data, status: response.status, retryAfter });
    throw new ApiError({
      status: response.status,
      code: `HTTP_${response.status}`,
      retryable: response.status >= 500 || response.status === 429,
      message: "İstek tamamlanamadı.",
      retryAfter,
    });
  }
  return includeStatus ? { status: response.status, data } : data;
}

export const api = {
  get: (path, options) => apiRequest(path, { ...options, method: "GET" }),
  post: (path, body, options) => apiRequest(path, { ...options, method: "POST", body: body ?? {} }),
  text: (path, options) => apiRequest(path, { ...options, method: "GET", accept: "text" }),
};
