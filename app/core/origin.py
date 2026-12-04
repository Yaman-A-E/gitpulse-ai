"""Same-origin guard for state-changing requests (API_CONTRACT §1, TEST_PLAN CSRF/origin).

GitPulse is a localhost, single-user application without accounts, so a web page from
another site must not be able to make the user's browser add repositories, start syncs
or create reports. For every ``POST``/``PUT``/``PATCH``/``DELETE``:

* ``Sec-Fetch-Site: cross-site`` or ``same-site`` (another port is another origin) → 403;
* an ``Origin`` header, when present, must be ``http://`` + a loopback host name
  (``127.0.0.1``, ``localhost``, ``[::1]``) + exactly the host:port the request was sent
  to; ``Origin: null`` is refused. The loopback check also defeats DNS rebinding, where
  a foreign name resolves to 127.0.0.1 and Origin and Host would otherwise agree;
* requests without ``Origin`` (curl, scripts, tests) are accepted: browsers always send
  ``Origin`` on cross-origin ``POST`` requests.

Refusals use the uniform error body: ``403 ORIGIN_NOT_ALLOWED``.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.core.errors import error_body

logger = logging.getLogger("gitpulse.security")

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
_REFUSED_FETCH_SITES = frozenset({"cross-site", "same-site"})


def _host_port(netloc: str) -> tuple[str, str] | None:
    """Split ``host[:port]`` (IPv6 in brackets); ``None`` if malformed."""
    netloc = netloc.strip().lower()
    if not netloc or "@" in netloc or "/" in netloc:
        return None
    if netloc.startswith("["):
        end = netloc.find("]")
        if end == -1:
            return None
        host, rest = netloc[: end + 1], netloc[end + 1 :]
        if rest and not rest.startswith(":"):
            return None
        port = rest[1:] if rest else "80"
    else:
        host, _, port = netloc.partition(":")
        port = port or "80"
    if not port.isdigit():
        return None
    return host, str(int(port))


def origin_refusal(method: str, headers: dict[str, str]) -> str | None:
    """Reason code if the request must be refused, else ``None``."""
    if method.upper() not in UNSAFE_METHODS:
        return None
    fetch_site = headers.get("sec-fetch-site", "").strip().lower()
    if fetch_site in _REFUSED_FETCH_SITES:
        return "cross_site_request"
    origin = headers.get("origin")
    if origin is None:
        return None
    origin = origin.strip()
    if origin.lower() == "null":
        return "opaque_origin"
    parts = urlsplit(origin)
    if parts.scheme.lower() != "http" or parts.path not in ("", "/") or parts.query:
        return "origin_mismatch"
    origin_hp = _host_port(parts.netloc)
    request_hp = _host_port(headers.get("host", ""))
    if origin_hp is None or request_hp is None:
        return "origin_mismatch"
    if origin_hp[0] not in LOOPBACK_HOSTS or origin_hp != request_hp:
        return "origin_mismatch"
    return None


def register_origin_guard(app: FastAPI) -> None:
    @app.middleware("http")
    async def same_origin_only(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        reason = origin_refusal(request.method, dict(request.headers))
        if reason is not None:
            logger.warning(
                "origin_refused",
                extra={"reason": reason, "method": request.method, "path": request.url.path},
            )
            return JSONResponse(
                status_code=403,
                content=error_body(
                    "ORIGIN_NOT_ALLOWED",
                    "Bu işlem yalnız GitPulse arayüzünün kendisinden yapılabilir.",
                    False,
                    {"reason": reason},
                ),
            )
        return await call_next(request)
