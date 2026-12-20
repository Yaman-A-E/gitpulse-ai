"""Fixtures of the opt-in browser tests (``pytest -m e2e``)."""

from __future__ import annotations

import pytest

from app.core.config import Settings, load_settings
from tests.conftest import SettingsFactory
from tests.integration.conftest import ephemeral_db  # noqa: F401 - shared disposable test DB


@pytest.fixture(scope="module")
def make_settings_module() -> SettingsFactory:
    """Settings from an explicit mapping only (no process env, no .env file)."""

    def _make(**values: str) -> Settings:
        return load_settings(environ=values, env_file=None)

    return _make
