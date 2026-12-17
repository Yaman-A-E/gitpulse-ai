"""Overview API validation without a database (WP-13; API_CONTRACT §1.1, §5.1, §8.1).

Period and parameter errors are answered before the database is used, so they are the
same with or without one. Results on real data are covered in
``tests/integration/test_analytics_db.py``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.analytics import OverviewResponse
from tests.conftest import REPO_ROOT, SettingsFactory, assert_no_secret

pytestmark = pytest.mark.api

URL = "/api/repositories/7/overview"
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "api" / "overview"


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
    ("query", "code"),
    [
        ({"date_from": "2026-11-01"}, "DATE_RANGE_INCOMPLETE"),
        ({"date_to": "2026-11-01"}, "DATE_RANGE_INCOMPLETE"),
        ({"date_from": "2026-11-02", "date_to": "2026-11-01"}, "INVALID_DATE_RANGE"),
        ({"date_from": "0001-01-01", "date_to": "0001-01-05"}, "INVALID_DATE_RANGE"),
        ({"date_from": "9999-12-30", "date_to": "9999-12-31"}, "INVALID_DATE_RANGE"),
        ({"date_from": "2025-01-01", "date_to": "2026-01-02"}, "DATE_RANGE_TOO_LARGE"),
    ],
)
def test_period_rules(api: TestClient, query: dict[str, str], code: str) -> None:
    body = _error(api.get(URL, params=query), 422, code)
    assert body["retryable"] is False


@pytest.mark.parametrize(
    "query",
    [
        {"date_from": "2026-11-1", "date_to": "2026-11-02"},
        {"date_from": "20261101", "date_to": "2026-11-02"},
        {"date_from": "1700000000", "date_to": "2026-11-02"},
        {"date_from": "2026-02-30", "date_to": "2026-03-02"},
        {"date_from": "2026-11-01T00:00:00Z", "date_to": "2026-11-02"},
        {"interval": "month"},
        {"interval": "WEEK"},
    ],
)
def test_malformed_parameters_are_422(api: TestClient, query: dict[str, str]) -> None:
    _error(api.get(URL, params=query), 422, "VALIDATION_ERROR")


@pytest.mark.parametrize("bad_id", ["0", "-3", "x", "9223372036854775808"])
def test_invalid_repository_id_is_422(api: TestClient, bad_id: str) -> None:
    _error(api.get(f"/api/repositories/{bad_id}/overview"), 422, "VALIDATION_ERROR")


def test_without_a_database_a_valid_request_is_503(api: TestClient) -> None:
    body = _error(api.get(URL, params={"interval": "day"}), 503, "DATABASE_UNAVAILABLE")
    assert body["details"] == {"reason": "not_configured"}


def test_the_largest_allowed_period_passes_validation(api: TestClient) -> None:
    query = {"date_from": "2025-01-02", "date_to": "2026-01-02"}  # 366 days
    _error(api.get(URL, params=query), 503, "DATABASE_UNAVAILABLE")


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.json")), ids=lambda p: p.name)
def test_example_responses_match_the_contract(path: Path) -> None:
    """Chart.js reads ``activity[].bucket_start`` (x) and ``commit_count`` (y)."""
    data = json.loads(path.read_text("utf-8"))
    assert OverviewResponse.model_validate(data).model_dump(mode="json") == data
    starts = [bucket["bucket_start"] for bucket in data["activity"]]
    assert starts == sorted(starts)
