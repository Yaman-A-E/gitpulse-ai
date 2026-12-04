"""GitHub-related settings, version allowlist parity and app wiring (WP-05)."""

from __future__ import annotations

import logging
import tomllib
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.core.config import (
    DEFAULT_GITHUB_API_VERSION,
    GitHubApiVersion,
    Settings,
    load_settings,
)
from app.core.errors import ConfigurationError
from app.integrations.github_client import USER_AGENT, GitHubClient
from app.main import create_app
from app.services.system_status import UnconfiguredDatabaseProbe
from scripts import check_isolation as iso
from tests.conftest import FAKE_GITHUB_TOKEN, REPO_ROOT, SettingsFactory, assert_no_secret
from tests.support.fake_github import FakeGitHub, make_client

pytestmark = pytest.mark.unit


def test_default_api_version_is_the_tested_one(make_settings: SettingsFactory) -> None:
    s = make_settings()
    assert s.GITHUB_API_VERSION is DEFAULT_GITHUB_API_VERSION
    assert s.GITHUB_API_VERSION.value == "2026-03-10"
    assert make_settings(GITHUB_API_VERSION="2022-11-28").GITHUB_API_VERSION.value == "2022-11-28"


@pytest.mark.parametrize(
    "value", ["SET_VERIFIED_VERSION", "", "latest", "2025-01-01", "2026-03-10 ", "2026/03/10"]
)
def test_unsupported_api_version_stops_startup(value: str) -> None:
    with pytest.raises(ConfigurationError) as info:
        load_settings(environ={"GITHUB_API_VERSION": value}, env_file=None)
    assert info.value.details == {"fields": ["GITHUB_API_VERSION"]}


def test_preflight_and_application_accept_the_same_versions() -> None:
    assert tuple(v.value for v in GitHubApiVersion) == iso.SUPPORTED_GITHUB_API_VERSIONS


def test_version_is_single_sourced() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == __version__
    assert f"GitPulse-AI/{__version__}" == USER_AGENT


@pytest.mark.parametrize("value", ["", "   ", "REPLACE_WITH_UNIQUE_SECRET"])
def test_empty_or_placeholder_token_means_anonymous(
    make_settings: SettingsFactory, value: str
) -> None:
    s = make_settings(GITHUB_TOKEN=value)
    assert s.github_token is None and not s.github_token_configured


def test_token_is_kept_secret_and_trimmed(make_settings: SettingsFactory) -> None:
    s = make_settings(GITHUB_TOKEN=f"  {FAKE_GITHUB_TOKEN}\n")
    assert s.github_token is not None
    assert s.github_token.get_secret_value() == FAKE_GITHUB_TOKEN
    assert_no_secret(repr(s))
    assert FAKE_GITHUB_TOKEN in s.secret_values()


@pytest.mark.parametrize("value", ["abc def", "abc\r\nX-Injected: 1", "tökén", "a\tb"])
def test_token_with_unsafe_characters_is_refused_without_echo(value: str) -> None:
    with pytest.raises(ConfigurationError) as info:
        load_settings(environ={"GITHUB_TOKEN": value}, env_file=None)
    assert info.value.details == {"fields": ["GITHUB_TOKEN"]}
    assert value.strip() not in str(info.value)


# ------------------------------------------------------------------ application wiring


def app_state(test_client: TestClient) -> Any:
    return test_client.app.state  # type: ignore[attr-defined]


def _app(settings: Settings, client: GitHubClient | None = None) -> TestClient:
    app = create_app(
        settings=settings, database_probe=UnconfiguredDatabaseProbe(), github_client=client
    )
    return TestClient(app)


def test_app_opens_and_closes_the_github_client(make_settings: SettingsFactory) -> None:
    injected = make_client(FakeGitHub())
    test_client = _app(make_settings(), injected)
    assert app_state(test_client).github_client is None
    with test_client:
        assert app_state(test_client).github_client is injected
        assert not injected.is_closed
    assert injected.is_closed
    assert app_state(test_client).github_client is None


def test_app_builds_its_client_from_settings(make_settings: SettingsFactory) -> None:
    with _app(make_settings(GITHUB_TOKEN=FAKE_GITHUB_TOKEN)) as test_client:
        client = app_state(test_client).github_client
        assert isinstance(client, GitHubClient) and client.authenticated


def test_missing_token_is_reported_once_at_startup(
    make_settings: SettingsFactory, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="gitpulse.app"):
        _app(make_settings())
    events = [r.msg for r in caplog.records]
    assert events.count("github_token_not_configured") == 1
    configured = next(r for r in caplog.records if r.msg == "application_configured")
    assert vars(configured)["github_token_configured"] is False
    assert vars(configured)["github_api_version"] == "2026-03-10"


def test_configured_token_is_not_logged(
    make_settings: SettingsFactory, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        _app(make_settings(GITHUB_TOKEN=FAKE_GITHUB_TOKEN))
    assert "github_token_not_configured" not in caplog.text
    for record in caplog.records:
        assert FAKE_GITHUB_TOKEN not in str(vars(record))
