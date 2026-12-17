"""Health signals API validation without a database (WP-14; API_CONTRACT §5.3, §8.1)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.analytics import HealthSignalsResponse
from tests.conftest import REPO_ROOT, SettingsFactory, assert_no_secret

pytestmark = pytest.mark.api

URL = "/api/repositories/7/health-signals"
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "api" / "health_signals"


@pytest.fixture
def api(make_settings: SettingsFactory) -> Iterator[TestClient]:
    with TestClient(create_app(settings=make_settings())) as client:
        yield client


def _error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body = cast(dict[str, Any], response.json())
    assert set(body) == {"code", "message", "retryable", "details"}
    assert body["code"] == code
    assert_no_secret(response.text)
    return body


@pytest.mark.parametrize(
    "query",
    [
        {"pr_wait_days": "0"},
        {"pr_wait_days": "366"},
        {"pr_wait_days": "7.5"},
        {"issue_idle_days": "0"},
        {"issue_idle_days": "x"},
        {"drop_ratio": "-0.1"},
        {"drop_ratio": "1.01"},
        {"drop_ratio": "nan"},
        {"drop_ratio": "inf"},
        {"date_from": "2026-11-01", "date_to": "2026-11-31"},
    ],
)
def test_bad_thresholds_are_422(api: TestClient, query: dict[str, str]) -> None:
    _error(api.get(URL, params=query), 422, "VALIDATION_ERROR")


@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({"date_from": "2026-11-01"}, "DATE_RANGE_INCOMPLETE"),
        ({"date_from": "2026-11-02", "date_to": "2026-11-01"}, "INVALID_DATE_RANGE"),
        ({"date_from": "0001-01-01", "date_to": "0001-01-05"}, "INVALID_DATE_RANGE"),
        ({"date_from": "9999-12-30", "date_to": "9999-12-31"}, "INVALID_DATE_RANGE"),
        ({"date_from": "2025-01-01", "date_to": "2026-01-02"}, "DATE_RANGE_TOO_LARGE"),
    ],
)
def test_period_rules_are_shared_with_the_overview(
    api: TestClient, query: dict[str, str], code: str
) -> None:
    _error(api.get(URL, params=query), 422, code)


@pytest.mark.parametrize(
    "query",
    [{}, {"pr_wait_days": "1", "issue_idle_days": "365", "drop_ratio": "0"}, {"drop_ratio": "1"}],
)
def test_limits_are_inclusive(api: TestClient, query: dict[str, str]) -> None:
    body = _error(api.get(URL, params=query), 503, "DATABASE_UNAVAILABLE")  # valid, no database
    assert body["details"] == {"reason": "not_configured"}


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.json")), ids=lambda p: p.name)
def test_example_responses_match_the_contract(path: Path) -> None:
    data = json.loads(path.read_text("utf-8"))
    assert HealthSignalsResponse.model_validate(data).model_dump(mode="json") == data
    if not data["signals"]:
        assert "insufficient_data_for_signal" in data["coverage"]["notes"]
