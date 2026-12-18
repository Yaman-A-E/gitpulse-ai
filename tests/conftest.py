"""Shared fixtures. Tests never read the developer's real environment or .env file."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, load_settings
from app.main import create_app
from app.services.system_status import DatabaseProbe, DatabaseStatus, UnconfiguredDatabaseProbe

REPO_ROOT = Path(__file__).resolve().parent.parent


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--gitpulse-db",
        action="store_true",
        default=False,
        help=(
            "Run DB integration tests on a disposable, isolated test PostgreSQL container "
            "(requires Docker Desktop and a PASS from scripts/check_isolation.py)."
        ),
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Live GitHub/LLM tests and browser tests run only when selected (``-m live``/``-m e2e``)."""
    selected = config.option.markexpr or ""
    reasons = {
        "live": "NOT_RUN: canlı test istenmedi (pytest -m live).",
        "e2e": "NOT_RUN: tarayıcı testi istenmedi (pytest -m e2e).",
    }
    for marker, reason in reasons.items():
        if marker in selected:
            continue
        skip = pytest.mark.skip(reason=reason)
        for item in items:
            if item.get_closest_marker(marker) is not None:
                item.add_marker(skip)


# Clearly fake values used to prove that secrets never leak.
FAKE_DB_PASSWORD = "fake-db-p@ss:w/rd%for-tests"
FAKE_GITHUB_TOKEN = "fake-token-for-tests-ghtoken"
FAKE_GROQ_KEY = "fake-groq-key-for-tests-0123456789"
FAKE_OPENAI_KEY = "fake-openai-key-for-tests-0123456789"


class StaticProbe:
    def __init__(self, status: DatabaseStatus) -> None:
        self.status = status

    def check(self) -> DatabaseStatus:
        return self.status


SettingsFactory = Callable[..., Settings]


@pytest.fixture
def make_settings() -> SettingsFactory:
    """Build settings from an explicit mapping only (no process env, no .env file)."""

    def _make(**values: str) -> Settings:
        return load_settings(environ=values, env_file=None)

    return _make


@pytest.fixture
def secret_settings(make_settings: SettingsFactory) -> Settings:
    return make_settings(
        GITPULSE_DB_PASSWORD=FAKE_DB_PASSWORD,
        GITHUB_TOKEN=FAKE_GITHUB_TOKEN,
        GROQ_API_KEY=FAKE_GROQ_KEY,
        OPENAI_API_KEY=FAKE_OPENAI_KEY,
    )


ClientFactory = Callable[..., TestClient]


@pytest.fixture
def make_client(secret_settings: Settings) -> Iterator[ClientFactory]:
    clients: list[TestClient] = []

    def _make(
        probe: DatabaseProbe | None = None,
        settings: Settings | None = None,
        raise_server_exceptions: bool = True,
    ) -> TestClient:
        # API tests never open a real database connection: without an explicit probe
        # the honest "not configured" probe is used.
        app = create_app(
            settings=settings or secret_settings,
            database_probe=probe if probe is not None else UnconfiguredDatabaseProbe(),
        )
        client = TestClient(app, raise_server_exceptions=raise_server_exceptions)
        clients.append(client)
        return client

    yield _make
    for client in clients:
        client.close()


ALL_FAKE_SECRETS = (FAKE_DB_PASSWORD, FAKE_GITHUB_TOKEN, FAKE_GROQ_KEY, FAKE_OPENAI_KEY)


def assert_no_secret(text: str) -> None:
    for secret in ALL_FAKE_SECRETS:
        assert secret not in text, "a configured secret leaked into output"
