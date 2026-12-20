"""Repository Home in a real headless browser with a database (WP-24; FR-001, FR-007, FR-059,
FR-065, FR-066, AT-01, AT-04, AT-11).

Opt-in: ``pytest -m e2e --gitpulse-db tests/e2e``. The app runs in this process against the
disposable test PostgreSQL and a fake GitHub (no network). The browser is driven over the
DevTools protocol: it types, clicks and is resized to a real 390px phone viewport.
"""

from __future__ import annotations

import pytest

from tests.e2e.cdp import Browser
from tests.e2e.conftest import click, type_and_submit

pytestmark = pytest.mark.e2e


def _type_and_submit(page: Browser, value: str) -> None:
    type_and_submit(page, "#repo-input", value)


def _click(page: Browser, text: str) -> None:
    click(page, text)


def test_add_sync_and_select_a_repository(site: str, browser: Browser) -> None:
    browser.open(f"{site}/#/")
    browser.wait_for("document.querySelector('#repo-input') !== null")

    _type_and_submit(browser, "   ")
    browser.wait_for("document.body.innerText.includes('Bir repository adresi yazın')")

    # Other browser modules share this test database, so the repository may exist already.
    _type_and_submit(browser, "https://github.com/octo-org/hello-world")
    browser.wait_for(
        "document.body.innerText.includes('octo-org/hello-world eklendi')"
        " || document.body.innerText.includes('octo-org/hello-world zaten kayıtlıydı')"
    )
    assert "Seçili repository: octo-org/hello-world" in browser.text("#selected-repo")
    browser.wait_for("document.querySelector('.panel-header button') !== null")
    browser.evaluate("document.querySelector('.panel-header button').click()")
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
