"""Headless browser helper for opt-in end-to-end tests (``pytest -m e2e``).

The test app runs in this process on a free ``127.0.0.1`` port (no Docker). An installed
Chrome or Edge renders the page headless with a throw-away profile and prints the final
DOM (``--dump-dom``), so the real JavaScript, CSP and module loading are exercised.
``GITPULSE_E2E_BROWSER`` may point to another Chromium-based browser.
Headless Chrome keeps windows at least ~500px wide, so phone widths are not checked here.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import uvicorn

CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)


def find_browser() -> str | None:
    configured = os.environ.get("GITPULSE_E2E_BROWSER")
    if configured:
        return configured if Path(configured).is_file() else None
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    return next((path for path in CANDIDATES if Path(path).is_file()), None)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def serve(app: Any) -> Iterator[str]:
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("test server did not start")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=15)


def dump_dom(browser: str, url: str, *, width: int = 1280, height: int = 900) -> str:
    with tempfile.TemporaryDirectory(prefix="gitpulse-e2e-") as profile:
        completed = subprocess.run(  # noqa: S603 - fixed arguments, local test URL only
            [
                browser, "--headless=new", "--disable-gpu", "--no-first-run",
                "--no-default-browser-check", "--disable-extensions", "--disable-sync",
                f"--user-data-dir={profile}", f"--window-size={width},{height}",
                "--virtual-time-budget=8000", "--dump-dom", url,
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
            check=False,
        )  # fmt: skip
    return completed.stdout
