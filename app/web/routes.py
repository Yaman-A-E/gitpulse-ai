"""Same-origin web interface: the HTML shell and its static files (WP-23; FR-058, NFR-002).

``/`` serves one HTML page; the screens are vanilla JavaScript modules under
``/static/js`` that talk only to ``/api`` of the same origin. No template is rendered
with data on the server, so pages never receive secrets or unescaped text. The browser
security headers (Content Security Policy and others) are added for every response by
:mod:`app.core.security_headers`.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

# Module scripts need a JavaScript type (with nosniff); some Windows registries map .js
# to text/plain, so the types are set explicitly.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

router = APIRouter(include_in_schema=False)


@router.get("/")
def index() -> FileResponse:
    return FileResponse(
        TEMPLATES_DIR / "index.html",
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-cache"},
    )


def mount_web(app: FastAPI) -> None:
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(router)
