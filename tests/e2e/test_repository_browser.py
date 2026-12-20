"""Repository Home in a real headless browser with a database (WP-24; FR-001, FR-007, FR-059,
FR-065, FR-066, AT-01, AT-04, AT-11).

Opt-in: ``pytest -m e2e --gitpulse-db tests/e2e``. The app runs in this process against the
disposable test PostgreSQL and a fake GitHub (no network). The browser is driven over the
DevTools protocol: it types, clicks and is resized to a real 390px phone viewport.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config

from app.db.session import Database
from app.main import create_app
from tests.conftest import REPO_ROOT, SettingsFactory
from tests.e2e.browser import find_browser, serve
from tests.e2e.cdp import Browser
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

pytestmark = pytest.mark.e2e

BROWSER = find_browser()
BASE = "/repos/octo-org/hello-world"


def _github() -> FakeGitHub:
    fake = FakeGitHub()
    fake.add(BASE, json_response(repo_payload()))
    fake.add(f"{BASE}/commits", json_response([commit_payload(1), commit_payload(2)]))
    fake.add(f"{BASE}/pulls", json_response([pr_payload(5, title="<img src=x onerror=alert(1)>")]),
             state="open")  # fmt: skip
    fake.add(f"{BASE}/pulls", json_response([]), state="closed")
    fake.add(f"{BASE}/issues", json_response([issue_payload(7)]), state="open")
    fake.add(f"{BASE}/issues", json_response([]), state="closed")
    fake.add(f"{BASE}/pulls/5/commits", json_response([commit_payload(9)]))
    fake.add(f"{BASE}/issues/7/timeline", json_response([]))
    fake.add("/repos/octo-org/secret", json_response({"message": "Not Found"}, status=404))
    return fake


@pytest.fixture(scope="module")
def site(ephemeral_db: EphemeralDatabase, make_settings_module: SettingsFactory) -> Iterator[str]:
    if BROWSER is None:
        pytest.skip("NOT_RUN: Chrome/Edge bulunamadı (GITPULSE_E2E_BROWSER ile belirtilebilir).")
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = ephemeral_db.target
    command.upgrade(cfg, "head")
    database = Database.connect_to(ephemeral_db.target)
    app = create_app(settings=make_settings_module(), database=database,
                     github_client=make_client(_github()))  # fmt: skip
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


def _type_and_submit(page: Browser, value: str) -> None:
    page.evaluate(
        "(() => { const i = document.querySelector('#repo-input'); i.value = "
        + repr(value).replace("'", '"')
        + "; i.form.requestSubmit(); })()"
    )


def _click(page: Browser, text: str) -> None:
    page.evaluate(
        "[...document.querySelectorAll('button')].find(b => b.textContent.includes("
        + repr(text).replace("'", '"')
        + ")).click()"
    )


def test_add_sync_and_select_a_repository(site: str, browser: Browser) -> None:
    browser.open(f"{site}/#/")
    browser.wait_for("document.querySelector('#repo-input') !== null")

    _type_and_submit(browser, "   ")
    browser.wait_for("document.body.innerText.includes('Bir repository adresi yazın')")

    _type_and_submit(browser, "https://github.com/octo-org/hello-world")
    browser.wait_for("document.body.innerText.includes('octo-org/hello-world eklendi')")
    assert "Seçili repository: octo-org/hello-world" in browser.text("#selected-repo")
    browser.wait_for("document.body.innerText.includes('henüz senkronize edilmedi')")

    _click(browser, "Senkronizasyonu başlat")
    browser.wait_for("document.querySelector('.sync-progress .result') !== null", timeout=30)
    text = browser.text("main")
    assert "Senkronizasyon tamamlandı" in text, text
    assert "2 commit, 1 PR, 1 issue" in text
    browser.wait_for("document.querySelector('.coverage') !== null")
    assert "Veri kesim anı" in browser.text(".coverage")
    # The repository pages in the menu now point to the selected repository.
    href = browser.evaluate("document.querySelector('[data-nav=timeline]').getAttribute('href')")
    assert href.startswith("#/repos/") and href.endswith("/timeline")

    _type_and_submit(browser, "octo-org/hello-world")
    browser.wait_for("document.body.innerText.includes('zaten kayıtlıydı')")
    assert browser.evaluate("document.querySelectorAll('.repo-list > li').length") == 1


def test_invalid_and_unavailable_repositories_are_explained(site: str, browser: Browser) -> None:
    browser.open(f"{site}/#/")
    browser.wait_for("document.querySelector('#repo-input') !== null")
    _type_and_submit(browser, "http://evil.example/octo/repo")
    browser.wait_for("document.body.innerText.includes('Geçersiz repository adresi')")
    _type_and_submit(browser, "octo-org/secret")
    browser.wait_for('document.body.innerText.includes("GitHub\'da bulunamadı")')
    assert browser.evaluate("document.querySelectorAll('[role=alert]').length") >= 1


def test_phone_viewport_has_no_horizontal_overflow(site: str, browser: Browser) -> None:
    browser.phone(390, 844)
    browser.open(f"{site}/#/")
    browser.wait_for("document.querySelector('.repo-list') !== null")
    assert browser.evaluate("window.innerWidth") == 390
    assert browser.overflow_x() == 0
    # The menu scrolls inside itself instead of widening the page.
    assert (
        browser.evaluate("getComputedStyle(document.querySelector('.site-nav__list')).overflowX")
        == "auto"
    )
