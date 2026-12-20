"""Web shell in a real headless browser (WP-23; FR-058, FR-065, FR-066, AT-11). Opt-in:
``pytest -m e2e``. Without an installed Chrome/Edge the tests report NOT_RUN."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from app.main import create_app
from tests.conftest import SettingsFactory
from tests.e2e.browser import dump_dom, find_browser, serve

pytestmark = pytest.mark.e2e

BROWSER = find_browser()


@pytest.fixture(scope="module")
def base_url(make_settings_module: SettingsFactory) -> Iterator[str]:
    if BROWSER is None:
        pytest.skip("NOT_RUN: Chrome/Edge bulunamadı (GITPULSE_E2E_BROWSER ile belirtilebilir).")
    app = create_app(settings=make_settings_module())  # no database: the API answers 503
    with serve(app) as url:
        yield url


def test_shell_renders_navigation_and_explains_a_missing_database(base_url: str) -> None:
    assert BROWSER is not None
    dom = dump_dom(BROWSER, f"{base_url}/#/")
    assert 'data-nav="home" aria-current="page"' in dom
    assert "Repository ekle" in dom and "Listeden bir repository seçin" in dom
    assert "Veritabanına ulaşılamıyor" in dom  # the 503 is explained, not shown raw
    assert 'role="alert"' in dom and 'data-code="DATABASE_UNAVAILABLE"' in dom
    assert "Seçili repository yok" in dom
    assert 'aria-disabled="true"' in dom  # repository pages need a selection first


def test_unknown_and_repository_routes_show_guided_states(base_url: str) -> None:
    assert BROWSER is not None
    assert "Sayfa bulunamadı" in dump_dom(BROWSER, f"{base_url}/#/does-not-exist")
    assert "Önce bir repository seçin" in dump_dom(BROWSER, f"{base_url}/#/repos/0")
    repo = dump_dom(BROWSER, f"{base_url}/#/repos/7")
    assert 'data-code="DATABASE_UNAVAILABLE"' in repo


def test_markup_in_the_address_is_never_rendered(base_url: str) -> None:
    assert BROWSER is not None
    dom = dump_dom(BROWSER, f"{base_url}/#/%3Cimg%20src=x%20onerror=alert(1)%3E")
    assert "Sayfa bulunamadı" in dom
    assert "<img" not in dom
