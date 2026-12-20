"""Web shell (WP-23; FR-058, FR-065, FR-066, NFR-002, NFR-008, SEC-005).

The page itself, its security headers and a static check of the JavaScript: text from
GitHub, the model or the user must never be turned into markup or code. The JavaScript
modules have their own tests (``tests/js``, Node's built-in runner), run here when Node
is installed and reported as NOT_RUN otherwise.

Requirements also covered here: SEC-008.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app.core.security_headers import CONTENT_SECURITY_POLICY
from tests.conftest import REPO_ROOT, ClientFactory, assert_no_secret

pytestmark = pytest.mark.api

WEB = REPO_ROOT / "app" / "web"
JS_FILES = sorted((WEB / "static" / "js").rglob("*.js"))
CHARTJS_SHA256 = "aa7281a46b2bee72d57d87f710ff7d4e085b6c44681b0eb79556dd2513c96ea8"
FORBIDDEN_SINKS = (
    r"\.innerHTML\b", r"\.outerHTML\b", r"insertAdjacentHTML", r"document\.write", r"\beval\s*\(",
    r"new\s+Function\b", r"setTimeout\s*\(\s*['\"`]", r"setInterval\s*\(\s*['\"`]",
    r"\.srcdoc\b", r"createContextualFragment", r"DOMParser", r"localStorage",
)  # fmt: skip


class _Shell(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.inline_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data: str) -> None:
        if self.tags and self.tags[-1][0] == "script" and data.strip():
            self.inline_script = True


def _shell(text: str) -> _Shell:
    parser = _Shell()
    parser.feed(text)
    return parser


def test_index_is_the_same_origin_shell_with_navigation(make_client: ClientFactory) -> None:
    response = make_client().get("/")
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    shell = _shell(response.text)
    scripts = [attrs for tag, attrs in shell.tags if tag == "script"]
    assert scripts == [
        {"defer": None, "src": "/static/vendor/chartjs/chart.umd.min.js"},
        {"type": "module", "src": "/static/js/app.js"},
    ]
    assert not shell.inline_script
    nav = [attrs["data-nav"] for tag, attrs in shell.tags if tag == "a" and "data-nav" in attrs]
    assert nav == ["home", "overview", "timeline", "health", "compare", "chat", "reports"]
    for tag, attrs in shell.tags:
        assert not any(name.startswith("on") for name in attrs), tag  # no inline handlers
        assert "style" not in attrs, tag
    assert ("main", {"id": "main", "class": "page", "tabindex": "-1"}) in shell.tags
    assert any(tag == "a" and attrs.get("class") == "skip-link" for tag, attrs in shell.tags)
    assert '<html lang="tr">' in response.text
    assert 'name="viewport"' in response.text
    assert_no_secret(response.text)


def test_every_response_carries_the_browser_security_headers(make_client: ClientFactory) -> None:
    client = make_client()
    for path in ("/", "/static/css/base.css", "/static/js/app.js", "/api/health", "/api/nope"):
        headers = client.get(path).headers
        assert headers["content-security-policy"] == CONTENT_SECURITY_POLICY, path
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
        assert headers["referrer-policy"] == "no-referrer"
    refused = client.post("/api/repositories", json={}, headers={"Origin": "https://evil.example"})
    assert refused.status_code == 403
    assert refused.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert "script-src 'self'" in CONTENT_SECURITY_POLICY
    assert (
        "unsafe-inline" not in CONTENT_SECURITY_POLICY
        and "unsafe-eval" not in CONTENT_SECURITY_POLICY
    )
    assert "connect-src 'self'" in CONTENT_SECURITY_POLICY  # the page can only call this API


def test_static_assets_have_correct_types(make_client: ClientFactory) -> None:
    client = make_client()
    for path in ("/static/js/app.js", "/static/js/api.js", "/static/js/pages/home.js"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["content-type"].startswith("text/javascript"), path
    assert client.get("/static/css/base.css").headers["content-type"].startswith("text/css")
    assert client.get("/static/js/missing.js").status_code == 404
    assert client.get("/static/../app/main.py").status_code == 404


@pytest.mark.parametrize("path", JS_FILES, ids=lambda p: p.relative_to(WEB).as_posix())
def test_javascript_never_turns_text_into_markup_or_code(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    for pattern in FORBIDDEN_SINKS:
        assert re.search(pattern, source) is None, f"{path.name}: {pattern}"
    assert "fetch(" not in source or path.name == "api.js"  # one place talks to the server
    assert re.search(r"https?://", source.replace("https://github.com", "")) is None, path.name


def test_vendored_chartjs_is_the_pinned_unchanged_release(make_client: ClientFactory) -> None:
    vendor = WEB / "static" / "vendor" / "chartjs"
    data = (vendor / "chart.umd.min.js").read_bytes()
    assert hashlib.sha256(data).hexdigest() == CHARTJS_SHA256
    assert data.startswith(b"/*!\n * Chart.js v4.6.3\n")
    assert "MIT" in (vendor / "LICENSE.md").read_text(encoding="utf-8")
    assert CHARTJS_SHA256 in (vendor / "SOURCE.md").read_text(encoding="utf-8")
    response = make_client().get("/static/vendor/chartjs/chart.umd.min.js")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")


def test_stylesheet_has_no_remote_resources() -> None:
    css = (WEB / "static" / "css" / "base.css").read_text(encoding="utf-8")
    assert re.search(r"@import|url\(\s*['\"]?https?:", css) is None
    assert "@media (max-width: 600px)" in css and "prefers-color-scheme: dark" in css
    assert "prefers-reduced-motion" in css and ":focus-visible" in css


def test_javascript_unit_tests_pass_under_node() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("NOT_RUN: Node.js yok; tests/js testleri çalıştırılamadı.")
    completed = subprocess.run(  # noqa: S603 - fixed arguments, repository files only
        [node, "--test", "--test-timeout=20000", "tests/js/"],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120, check=False,
    )  # fmt: skip
    assert completed.returncode == 0, completed.stdout[-3000:] + completed.stderr[-2000:]
    assert re.search(r"^\S fail 0$", completed.stdout, re.M), completed.stdout[-1000:]
    assert re.search(r"^\S tests [1-9][0-9]*$", completed.stdout, re.M)  # tests really ran
