"""Dashboard in a real headless browser (WP-25; FR-028-FR-032, FR-039, FR-060, AT-05, AT-11).

Opt-in: ``pytest -m e2e --gitpulse-db tests/e2e``. The page's numbers are compared with the
API's answer for the same period; the vendored Chart.js must load under the Content
Security Policy and draw the series; a 390px phone viewport must not overflow.
"""

from __future__ import annotations

import pytest

from tests.e2e.cdp import Browser
from tests.e2e.conftest import api, synced_repository

pytestmark = pytest.mark.e2e


def _kpis(page: Browser) -> dict[str, str]:
    value = page.evaluate(
        "Object.fromEntries([...document.querySelectorAll('.kpi')].map(k => "
        "[k.querySelector('.kpi__label').innerText, k.querySelector('.kpi__value').innerText]))"
    )
    assert isinstance(value, dict)
    return value


def test_numbers_match_the_api_and_the_chart_is_drawn(site: str, browser: Browser) -> None:
    repo_id = synced_repository(site)
    query = "date_from=2026-11-01&date_to=2026-11-14&interval=day"
    expected = api(site, f"/api/repositories/{repo_id}/overview?{query}")
    browser.open(f"{site}/#/repos/{repo_id}?{query}")
    browser.wait_for("document.querySelectorAll('.kpi').length === 6")
    metrics = expected["metrics"]
    shown = _kpis(browser)
    assert shown["Commit"] == str(metrics["commit_count"])
    assert shown["Merge edilen PR"] == str(metrics["merged_pr_count"])
    assert shown["Kapanan issue"] == str(metrics["closed_issue_count"])
    assert shown["Açık PR"] == str(metrics["open_pr_count_current"])
    assert shown["Açık issue"] == str(metrics["open_issue_count_current"])
    assert shown["Ortalama merge süresi"] == "N/A"  # no merged PR in the fixture
    # Chart.js loaded from this origin and drew exactly the API series.
    browser.wait_for("window.Chart && Chart.getChart(document.querySelector('#activity-chart'))")
    data = browser.evaluate(
        "Chart.getChart(document.querySelector('#activity-chart')).data.datasets[0].data"
    )
    assert data == [b["commit_count"] for b in expected["activity"]]
    assert browser.evaluate("document.querySelector('#activity-chart').width") > 0
    assert browser.evaluate("document.querySelectorAll('.chart-data tbody tr').length") == len(
        expected["activity"]
    )
    assert browser.problems() == []  # no CSP violation, script error or console error


def test_the_filter_changes_the_address_and_the_query(site: str, browser: Browser) -> None:
    repo_id = synced_repository(site)
    browser.open(f"{site}/#/repos/{repo_id}")
    browser.wait_for("document.querySelectorAll('.kpi').length === 6")
    browser.evaluate(
        "(() => { document.querySelector('#overview-from').value = '2026-11-02';"
        " document.querySelector('#overview-to').value = '2026-11-02';"
        " document.querySelector('#overview-interval').value = 'day';"
        " document.querySelector('.period-form').requestSubmit(); })()"
    )
    browser.wait_for("location.hash.includes('date_from=2026-11-02')")
    browser.wait_for("document.querySelector('.period-line')?.innerText.includes('2 Kas 2026')")
    expected = api(
        site,
        f"/api/repositories/{repo_id}/overview?date_from=2026-11-02&date_to=2026-11-02&interval=day",
    )
    assert _kpis(browser)["Commit"] == str(expected["metrics"]["commit_count"])
    # A wrong range is explained before any request.
    browser.evaluate(
        "(() => { document.querySelector('#overview-from').value = '2026-11-05';"
        " document.querySelector('#overview-to').value = '2026-11-01';"
        " document.querySelector('.period-form').requestSubmit(); })()"
    )
    browser.wait_for("document.body.innerText.includes('sonra olamaz')")


def test_dashboard_fits_a_phone(site: str, browser: Browser) -> None:
    repo_id = synced_repository(site)
    browser.phone(390, 844)
    browser.open(f"{site}/#/repos/{repo_id}")
    browser.wait_for("document.querySelectorAll('.kpi').length === 6")
    browser.wait_for("window.Chart && Chart.getChart(document.querySelector('#activity-chart'))")
    assert browser.overflow_x() == 0
    assert browser.problems() == []
