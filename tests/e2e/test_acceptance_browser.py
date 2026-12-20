"""End-to-end acceptance path in a real headless browser (WP-28; AT-01, AT-04-AT-11, FR-058,
FR-064, NFR-003). Opt-in: ``pytest -m e2e --gitpulse-db tests/e2e``.

One user journey through every screen: add a public repository, sync it, read the
dashboard, timeline, comparison and health signals, ask the assistant, create a report,
open it from the archive and export it - then stop the application and start a new one on
the same database: the repository, the chat history and the report must still be there,
unchanged. GitHub and the language model are fakes (no network); everything else is real.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config

from app.db.session import Database
from app.main import create_app
from tests.conftest import REPO_ROOT, SettingsFactory
from tests.e2e.browser import serve
from tests.e2e.cdp import Browser
from tests.e2e.conftest import BROWSER, FakeModel, fake_github, js_string
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import make_client

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="module")
def database(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
    if BROWSER is None:
        pytest.skip("NOT_RUN: Chrome/Edge bulunamadı (GITPULSE_E2E_BROWSER ile belirtilebilir).")
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = ephemeral_db.target
    command.upgrade(cfg, "head")
    db = Database.connect_to(ephemeral_db.target)
    try:
        yield db
    finally:
        db.dispose()


def _app(database: Database, settings: SettingsFactory):  # type: ignore[no-untyped-def]
    return create_app(settings=settings(), database=database,
                      github_client=make_client(fake_github()), llm_client=FakeModel())  # fmt: skip


def _go(page: Browser, url: str, ready: str) -> None:
    page.open(url)
    page.wait_for(ready, timeout=30)


def test_the_whole_journey_survives_a_restart(
    database: Database, make_settings_module: SettingsFactory
) -> None:
    assert BROWSER is not None
    page = Browser(BROWSER)
    try:
        with serve(_app(database, make_settings_module)) as site:
            # AT-01 / AT-04: add and sync from the home screen.
            _go(page, f"{site}/#/", "document.querySelector('#repo-input') !== null")
            page.evaluate(
                "(() => { const i = document.querySelector('#repo-input');"
                " i.value = 'octo-org/hello-world'; i.form.requestSubmit(); })()"
            )
            page.wait_for("document.querySelector('.panel-header button') !== null", timeout=30)
            page.evaluate("document.querySelector('.panel-header button').click()")
            page.wait_for("document.querySelector('.sync-progress .result') !== null", timeout=60)
            assert "Senkronizasyon tamamlandı" in page.text(".sync-progress")
            repo_href = page.evaluate(
                "document.querySelector('[data-nav=overview]').getAttribute('href')"
            )
            repo_id = int(repo_href.split("/")[2])
            period = "date_from=2026-11-01&date_to=2026-11-14"

            # AT-05: dashboard with chart.
            chart_drawn = (
                "window.Chart && Chart.getChart(document.querySelector('#activity-chart'))"
            )
            _go(page, f"{site}/#/repos/{repo_id}?{period}&interval=day", chart_drawn)
            assert "Commit" in page.text(".kpi-grid")
            # AT-06: timeline and comparison with N/A.
            _go(page, f"{site}/#/repos/{repo_id}/timeline?{period}",
                "document.querySelectorAll('.timeline > li').length > 0")  # fmt: skip
            _go(page, f"{site}/#/repos/{repo_id}/compare?{period}",
                "document.querySelectorAll('tbody tr').length === 3")  # fmt: skip
            assert "N/A" in page.text("tbody")
            # AT-07: health signal with its record.
            _go(
                page,
                f"{site}/#/repos/{repo_id}/health",
                "document.querySelector('.signals') !== null",
            )
            assert "Uzun süredir açık PR" in page.text(".signals")
            # AT-08 / AT-09: a sourced answer, stored in a session.
            _go(
                page,
                f"{site}/#/repos/{repo_id}/chat",
                "document.querySelector('#chat-question') !== null",
            )
            page.evaluate(
                "(() => { document.querySelector('#chat-from').value = '2026-11-01';"
                " document.querySelector('#chat-to').value = '2026-11-30';"
                " document.querySelector('#chat-question').value ="
                f" {js_string('PR #5 ne durumda?')};"
                " document.querySelector('.chat-form').requestSubmit(); })()"
            )
            page.wait_for("document.body.innerText.includes('Kaynaklı cevap')", timeout=30)
            page.wait_for("/chat\\/\\d+$/.test(location.hash)")
            session_hash = page.evaluate("location.hash")
            # AT-10: report, archive, export.
            _go(
                page,
                f"{site}/#/repos/{repo_id}/reports",
                "document.querySelector('#report-from') !== null",
            )
            page.evaluate(
                "(() => { document.querySelector('#report-from').value = '2026-11-01';"
                " document.querySelector('#report-to').value = '2026-11-14';"
                " document.querySelector('#report-from').form.requestSubmit(); })()"
            )
            page.wait_for("/^#\\/reports\\/\\d+$/.test(location.hash)", timeout=60)
            page.wait_for("document.body.innerText.includes('Değişmez kayıt')")
            report_hash = page.evaluate("location.hash")
            report_text = page.text("main")
            href = page.evaluate("document.querySelector('a[download]').getAttribute('href')")
            export_before = page.evaluate(f"fetch({js_string(href)}).then(r => r.text())")
            assert export_before.startswith("# GitPulse AI Development Report")
            assert page.problems() == []

        # A new application process on the same database (GitPulse-only restart).
        with serve(_app(database, make_settings_module)) as site:
            _go(page, f"{site}/#/", "document.querySelector('.repo-list') !== null")
            assert "octo-org/hello-world" in page.text(".repo-list")
            _go(page, f"{site}/{report_hash}", "document.body.innerText.includes('Değişmez kayıt')")
            assert page.text("main") == report_text
            assert page.evaluate(f"fetch({js_string(href)}).then(r => r.text())") == export_before
            _go(
                page,
                f"{site}/{session_hash}",
                "document.querySelectorAll('.thread .message').length >= 2",
            )
            assert "PR #5 ne durumda?" in page.text(".thread")
            assert page.problems() == []
    finally:
        page.close()
