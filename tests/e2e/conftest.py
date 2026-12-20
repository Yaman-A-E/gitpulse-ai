"""Fixtures of the opt-in browser tests (``pytest -m e2e``; with data also ``--gitpulse-db``).

``site`` runs the real app in this process against the disposable test PostgreSQL and a
fake GitHub (no network); ``browser`` is a headless Chrome/Edge driven over the DevTools
protocol. Helpers call the same API the page uses, so the page can be compared with it.
"""

from __future__ import annotations

import json
import time
import urllib.request
from collections.abc import Iterator
from typing import Any

import pytest
from alembic import command
from alembic.config import Config

from app.core.config import Settings, load_settings
from app.db.session import Database
from app.integrations.llm_client import LLMUsage, StructuredResult
from app.main import create_app
from tests.conftest import REPO_ROOT, SettingsFactory
from tests.e2e.browser import find_browser, serve
from tests.e2e.cdp import Browser
from tests.integration.conftest import ephemeral_db  # noqa: F401 - shared disposable test DB
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import (
    FakeGitHub,
    commit_payload,
    issue_payload,
    json_response,
    make_client,
    pr_payload,
    repo_payload,
)

BROWSER = find_browser()
CHAT_ANSWER = {
    "answer": "Bu pull request hâlâ açık.", "evidence_ids": ["pr:5"],
    "uncertainty_notes": ["Açık kalma nedeni kayıtlarda yok."], "insufficient_evidence": False,
}  # fmt: skip
REPORT_ANSWER = {
    "summary": "Dönemde 2 commit var.", "highlights": ["Yeni bir PR açıldı [pr:5]."],
    "signals_commentary": "", "uncertainty_notes": [], "evidence_ids": ["pr:5"],
    "insufficient_evidence": False,
}  # fmt: skip


class FakeModel:
    """Stands in for the language model: a fixed, valid answer per prompt version."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def generate_structured(
        self, *, prompt_version: str, payload: dict[str, Any], output: type[Any],
        max_output_tokens: int | None = None,
    ) -> StructuredResult[Any]:  # fmt: skip
        self.calls.append(prompt_version)
        answer = CHAT_ANSWER if prompt_version == "chat-v1" else REPORT_ANSWER
        return StructuredResult(output.model_validate(answer), "e2e-fake-model", prompt_version,
                                LLMUsage(1, 1, 2))  # fmt: skip

    async def aclose(self) -> None:
        return None


GITHUB_BASE = "/repos/octo-org/hello-world"
HOSTILE_TITLE = '<img src=x onerror="document.title=1">'


@pytest.fixture(scope="module")
def make_settings_module() -> SettingsFactory:
    """Settings from an explicit mapping only (no process env, no .env file)."""

    def _make(**values: str) -> Settings:
        return load_settings(environ=values, env_file=None)

    return _make


def fake_github() -> FakeGitHub:
    fake = FakeGitHub()
    fake.add(GITHUB_BASE, json_response(repo_payload()))
    fake.add(f"{GITHUB_BASE}/commits", json_response([commit_payload(1), commit_payload(2)]))
    fake.add(
        f"{GITHUB_BASE}/pulls", json_response([pr_payload(5, title=HOSTILE_TITLE)]), state="open"
    )
    fake.add(f"{GITHUB_BASE}/pulls", json_response([]), state="closed")
    fake.add(f"{GITHUB_BASE}/issues", json_response([issue_payload(7)]), state="open")
    fake.add(f"{GITHUB_BASE}/issues", json_response([]), state="closed")
    fake.add(f"{GITHUB_BASE}/pulls/5/commits", json_response([commit_payload(9)]))
    fake.add(f"{GITHUB_BASE}/issues/7/timeline", json_response([]))
    fake.add("/repos/octo-org/secret", json_response({"message": "Not Found"}, status=404))
    return fake


@pytest.fixture(scope="module")
def site(ephemeral_db: EphemeralDatabase, make_settings_module: SettingsFactory) -> Iterator[str]:  # noqa: F811
    if BROWSER is None:
        pytest.skip("NOT_RUN: Chrome/Edge bulunamadı (GITPULSE_E2E_BROWSER ile belirtilebilir).")
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = ephemeral_db.target
    command.upgrade(cfg, "head")
    database = Database.connect_to(ephemeral_db.target)
    app = create_app(settings=make_settings_module(), database=database,
                     github_client=make_client(fake_github()), llm_client=FakeModel())  # fmt: skip
    try:
        with serve(app) as url:
            yield url
    finally:
        database.dispose()


@pytest.fixture
def browser() -> Iterator[Browser]:
    assert BROWSER is not None
    driver = Browser(BROWSER)
    try:
        yield driver
    finally:
        driver.close()


def api(site: str, path: str, body: Any = None) -> Any:
    """Call the app's API like a script would (no Origin header)."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(  # noqa: S310 - local test server only
        site + path, data=data, method="POST" if body is not None else "GET",
        headers={"Content-Type": "application/json"},
    )  # fmt: skip
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        return json.loads(response.read())


def synced_repository(site: str) -> int:
    """The fake repository, added and synced through the API; returns its id."""
    repo_id = int(api(site, "/api/repositories", {"repository": "octo-org/hello-world"})["id"])
    run = api(site, f"/api/repositories/{repo_id}/sync", {})["sync_run_id"]
    deadline = time.monotonic() + 30
    while api(site, f"/api/sync-runs/{run}")["status"] not in ("success", "partial", "failed"):
        if time.monotonic() > deadline:
            raise AssertionError("sync did not finish")
        time.sleep(0.2)
    return repo_id


def js_string(value: str) -> str:
    return json.dumps(value)


def type_and_submit(page: Browser, selector: str, value: str) -> None:
    page.evaluate(
        f"(() => {{ const i = document.querySelector({js_string(selector)});"
        f" i.value = {js_string(value)}; i.form.requestSubmit(); }})()"
    )


def click(page: Browser, text: str) -> None:
    page.evaluate(
        "[...document.querySelectorAll('button')]"
        f".find(b => b.textContent.includes({js_string(text)})).click()"
    )
