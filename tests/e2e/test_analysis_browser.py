"""Timeline, Health and Compare in a real headless browser (WP-26; FR-033-039, FR-061,
FR-062, AT-06, AT-07, AT-11). Opt-in: ``pytest -m e2e --gitpulse-db tests/e2e``.

The fake GitHub gives an open pull request whose title is an HTML injection; it must stay
text in a real browser under the real Content Security Policy.
"""

from __future__ import annotations

import pytest

from tests.e2e.cdp import Browser
from tests.e2e.conftest import HOSTILE_TITLE, api, synced_repository

pytestmark = pytest.mark.e2e

WIDE = "date_from=2026-10-01&date_to=2026-12-31"


def test_timeline_shows_events_relations_and_untrusted_titles_as_text(
    site: str, browser: Browser
) -> None:
    repo_id = synced_repository(site)
    expected = api(site, f"/api/repositories/{repo_id}/timeline?{WIDE}&type=all&page=1&per_page=20")
    browser.open(f"{site}/#/repos/{repo_id}/timeline?{WIDE}")
    browser.wait_for("document.querySelectorAll('.timeline > li').length > 0")
    assert browser.evaluate("document.querySelectorAll('.timeline > li').length") == len(
        expected["items"]
    )
    # The injected title is visible as text and created no element.
    assert HOSTILE_TITLE in browser.text(".timeline")
    assert browser.evaluate("document.querySelectorAll('main img').length") == 0
    assert browser.evaluate("document.title") != "1"
    # The pull request lists its commit as a verified relation with a GitHub link.
    text = browser.text(".timeline")
    assert "Doğrulanmış" in text and "commit bu PR'ın commit listesinde" in text
    hrefs = browser.evaluate("[...document.querySelectorAll('.timeline a')].map(a => a.href)")
    assert all(href.startswith("https://github.com/octo-org/hello-world/") for href in hrefs)
    # Type filter changes the address and the list.
    browser.evaluate(
        "(() => { document.querySelector('#timeline-type').value = 'issue';"
        " document.querySelector('.period-form').requestSubmit(); })()"
    )
    browser.wait_for("location.hash.includes('type=issue')")
    browser.wait_for("document.querySelector('.period-line')?.innerText.includes('Issue')")
    assert all("Issue" in line for line in browser.evaluate(
        "[...document.querySelectorAll('.event__meta')].map(e => e.innerText)"
    ))  # fmt: skip
    assert browser.problems() == []


def test_health_shows_rules_thresholds_and_records(site: str, browser: Browser) -> None:
    repo_id = synced_repository(site)
    expected = api(site, f"/api/repositories/{repo_id}/health-signals")
    browser.open(f"{site}/#/repos/{repo_id}/health")
    browser.wait_for(
        "document.querySelector('.signals')"
        " || document.body.innerText.includes('Kural sinyali yok')"
    )
    assert browser.evaluate("document.querySelectorAll('.signals > li').length") == len(
        expected["signals"]
    )
    text = browser.text("main")
    assert "Uzun süredir açık PR" in text  # the fake pull request is open since 2026-11-01
    assert "Eşik" in text and "Gözlenen" in text and "hüküm değildir" in text
    assert "https://github.com/octo-org/hello-world/pull/5" in browser.evaluate(
        "[...document.querySelectorAll('.signals a')].map(a => a.href)"
    )
    assert browser.problems() == []


def test_compare_shows_na_instead_of_zero_percent(site: str, browser: Browser) -> None:
    repo_id = synced_repository(site)
    query = "date_from=2026-11-01&date_to=2026-11-14"
    expected = api(site, f"/api/repositories/{repo_id}/compare?{query}")
    browser.open(f"{site}/#/repos/{repo_id}/compare?{query}")
    browser.wait_for("document.querySelectorAll('tbody tr').length === 3")
    rows = browser.evaluate("[...document.querySelectorAll('tbody tr')].map(r => r.innerText)")
    commit = next(m for m in expected["metrics"] if m["key"] == "commit_count")
    assert commit["previous"] == 0 and commit["percentage_change"] is None
    commit_row = next(r for r in rows if r.startswith("Commit"))
    assert "N/A" in commit_row and "0 %" not in commit_row
    assert "önceki dönemin değeri 0 olduğu için" in browser.text("main")
    assert browser.problems() == []


@pytest.mark.parametrize("screen", ["timeline", "health", "compare"])
def test_analysis_screens_fit_a_phone(site: str, browser: Browser, screen: str) -> None:
    repo_id = synced_repository(site)
    browser.phone(390, 844)
    browser.open(f"{site}/#/repos/{repo_id}/{screen}?{WIDE}")
    browser.wait_for("document.querySelector('.coverage') !== null")
    assert browser.overflow_x() == 0
