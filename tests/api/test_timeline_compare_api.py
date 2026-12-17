"""Timeline and compare API validation without a database (WP-15; API_CONTRACT §5.2, §5.4)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.analytics import CompareResponse, TimelineResponse
from tests.conftest import REPO_ROOT, SettingsFactory, assert_no_secret

pytestmark = pytest.mark.api

BASE = "/api/repositories/7"
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "api"


@pytest.fixture
def api(make_settings: SettingsFactory) -> Iterator[TestClient]:
    with TestClient(create_app(settings=make_settings())) as client:
        yield client


def _assert_error(response: Any, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert set(response.json()) == {"code", "message", "retryable", "details"}
    assert response.json()["code"] == code
    assert_no_secret(response.text)


@pytest.mark.parametrize(
    "query",
    [
        {"type": "pr"},
        {"type": "COMMIT"},
        {"type": ""},
        {"page": "0"},
        {"page": "100001"},
        {"per_page": "0"},
        {"per_page": "101"},
        {"per_page": "x"},
        {"date_from": "2026-11-01", "date_to": "2026-11-31"},
    ],
)
def test_bad_timeline_parameters_are_422(api: TestClient, query: dict[str, str]) -> None:
    _assert_error(api.get(f"{BASE}/timeline", params=query), 422, "VALIDATION_ERROR")


@pytest.mark.parametrize("endpoint", ["timeline", "compare"])
@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({"date_from": "2026-11-01"}, "DATE_RANGE_INCOMPLETE"),
        ({"date_from": "2026-11-02", "date_to": "2026-11-01"}, "INVALID_DATE_RANGE"),
        ({"date_from": "0001-01-01", "date_to": "0001-01-05"}, "INVALID_DATE_RANGE"),
        ({"date_from": "2025-01-01", "date_to": "2026-01-02"}, "DATE_RANGE_TOO_LARGE"),
    ],
)
def test_period_rules_are_shared(
    api: TestClient, endpoint: str, query: dict[str, str], code: str
) -> None:
    _assert_error(api.get(f"{BASE}/{endpoint}", params=query), 422, code)


@pytest.mark.parametrize(
    "url",
    [
        f"{BASE}/timeline?type=issue&page=100000&per_page=100",
        f"{BASE}/timeline",
        f"{BASE}/compare?date_from=1970-01-01&date_to=1970-12-31",
    ],
)
def test_valid_requests_without_a_database_are_503(api: TestClient, url: str) -> None:
    _assert_error(api.get(url), 503, "DATABASE_UNAVAILABLE")


@pytest.mark.parametrize(
    ("name", "model"),
    [
        ("timeline/timeline.json", TimelineResponse),
        ("compare/compare.json", CompareResponse),
        ("compare/previous_period_partial.json", CompareResponse),
    ],
)
def test_example_responses_match_the_contract(name: str, model: Any) -> None:
    data = json.loads((FIXTURES / name).read_text("utf-8"))
    assert model.model_validate(data).model_dump(mode="json") == data
