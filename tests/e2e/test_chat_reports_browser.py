"""AI Assistant and Reports in a real headless browser (WP-27; FR-040-057, FR-063, FR-064,
AT-08, AT-09, AT-10, AT-11). Opt-in: ``pytest -m e2e --gitpulse-db tests/e2e``.

The language model is a fake with fixed, valid answers (no network); evidence selection,
the answer checks, storage, archive and export are the real ones.
"""

from __future__ import annotations

import urllib.request

import pytest

from tests.e2e.cdp import Browser
from tests.e2e.conftest import api, js_string, synced_repository

pytestmark = pytest.mark.e2e

PULL_5 = "https://github.com/octo-org/hello-world/pull/5"


def _ask(page: Browser, question: str) -> None:
    page.evaluate(
        "(() => { document.querySelector('#chat-from').value = '2026-11-01';"
        " document.querySelector('#chat-to').value = '2026-11-30';"
        f" document.querySelector('#chat-question').value = {js_string(question)};"
        " document.querySelector('.chat-form').requestSubmit(); })()"
    )


def test_ask_see_sources_and_reopen_the_session(site: str, browser: Browser) -> None:
    repo_id = synced_repository(site)
    browser.open(f"{site}/#/repos/{repo_id}/chat")
    browser.wait_for("document.querySelector('#chat-question') !== null")
    assert "haricî dil modeli sağlayıcısına gönderilir" in browser.text("main")
    _ask(browser, "PR #5 ne durumda?")
    browser.wait_for("document.body.innerText.includes('Kaynaklı cevap')", timeout=30)
    text = browser.text(".thread")
    assert "Bu pull request hâlâ açık." in text and "Açık kalma nedeni kayıtlarda yok." in text
    assert PULL_5 in browser.evaluate(
        "[...document.querySelectorAll('.sources a')].map(a => a.href)"
    )
    browser.wait_for("/#\\/repos\\/\\d+\\/chat\\/\\d+$/.test(location.hash)")
    session_hash = browser.evaluate("location.hash")

    # Reopen: the stored question, answer and source snapshot come back.
    browser.open(f"{site}/{session_hash}")
    browser.wait_for("document.querySelectorAll('.thread .message').length >= 2")
    reopened = browser.text(".thread")
    assert "PR #5 ne durumda?" in reopened and "Bu pull request hâlâ açık." in reopened
    assert PULL_5 in browser.evaluate(
        "[...document.querySelectorAll('.thread a')].map(a => a.href)"
    )
    assert "PR #5 ne durumda?" in browser.text(".sessions")
    assert browser.problems() == []


def test_create_report_open_archive_and_export(site: str, browser: Browser) -> None:
    repo_id = synced_repository(site)
    browser.open(f"{site}/#/repos/{repo_id}/reports")
    browser.wait_for("document.querySelector('#report-from') !== null")
    browser.evaluate(
        "(() => { document.querySelector('#report-from').value = '2026-11-01';"
        " document.querySelector('#report-to').value = '2026-11-14';"
        " document.querySelector('#report-from').form.requestSubmit(); })()"
    )
    browser.wait_for("/^#\\/reports\\/\\d+$/.test(location.hash)", timeout=30)
    browser.wait_for("document.body.innerText.includes('Değişmez kayıt')")
    report_id = int(browser.evaluate("location.hash.split('/').pop()"))
    page = browser.text("main")
    assert "Hazır" in page and "e2e-fake-model" in page and "Dönemde 2 commit var." in page
    assert PULL_5 in browser.evaluate(
        "[...document.querySelectorAll('.narrative a')].map(a => a.href)"
    )
    href = browser.evaluate("document.querySelector('a[download]').getAttribute('href')")
    assert href == f"/api/reports/{report_id}/export.md"
    # The download link serves the same bytes the API exports.
    in_page = browser.evaluate(f"fetch({js_string(href)}).then(r => r.text())")
    with urllib.request.urlopen(site + href, timeout=30) as response:  # noqa: S310 - local test server
        assert in_page == response.read().decode("utf-8")
    assert in_page.startswith("# GitPulse AI Development Report")

    # A new sync does not change the stored report on screen.
    before = browser.text("main")
    synced_repository(site)
    browser.open(f"{site}/#/reports/{report_id}")
    browser.wait_for("document.body.innerText.includes('Değişmez kayıt')")
    assert browser.text("main") == before
    # The archive lists it.
    browser.open(f"{site}/#/repos/{repo_id}/reports")
    browser.wait_for(f"document.body.innerText.includes('Rapor #{report_id}')")
    assert api(site, f"/api/reports/{report_id}")["status"] == "ready"
    assert browser.problems() == []


@pytest.mark.parametrize("screen", ["chat", "reports"])
def test_chat_and_reports_fit_a_phone(site: str, browser: Browser, screen: str) -> None:
    repo_id = synced_repository(site)
    browser.phone(390, 844)
    browser.open(f"{site}/#/repos/{repo_id}/{screen}")
    browser.wait_for("document.querySelector('form') !== null")
    browser.wait_for("!document.querySelector('.state--loading')")
    assert browser.overflow_x() == 0
