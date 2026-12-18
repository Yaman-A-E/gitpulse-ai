"""Report API validation without a database (WP-22; API_CONTRACT §7, §8.1)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import SettingsFactory, assert_no_secret

pytestmark = pytest.mark.api

URL = "/api/repositories/7/reports"


class NeverCalledLLM:
    async def generate_structured(self, **_: Any) -> Any:
        raise AssertionError("the model must not be called in these tests")

    async def aclose(self) -> None:
        return None


@pytest.fixture
def api(make_settings: SettingsFactory) -> Iterator[TestClient]:
    app = create_app(settings=make_settings(), llm_client=cast(Any, NeverCalledLLM()))
    with TestClient(app) as client:
        yield client


def _error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body = cast(dict[str, Any], response.json())
    assert set(body) == {"code", "message", "retryable", "details"} and body["code"] == code
    assert_no_secret(response.text)
    return body


@pytest.mark.parametrize(
    "body",
    [
        {"date_from": "2026-11-1", "date_to": "2026-11-02"},
        {"date_from": "2026-02-30", "date_to": "2026-03-02"},
        {"date_from": 20261101, "date_to": "2026-11-02"},
        {"date_from": "2026-11-01", "date_to": "2026-11-02", "model": "gpt-x"},
        {"narrative": "yazılmış anlatı"},
        [],
    ],
)
def test_invalid_bodies_are_422(api: TestClient, body: Any) -> None:
    _error(api.post(URL, json=body), 422, "VALIDATION_ERROR")


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"date_from": "2026-11-01"}, "DATE_RANGE_INCOMPLETE"),
        ({"date_to": "2026-11-01"}, "DATE_RANGE_INCOMPLETE"),
        ({"date_from": "2026-11-15", "date_to": "2026-11-01"}, "INVALID_DATE_RANGE"),
        ({"date_from": "2025-01-01", "date_to": "2026-11-01"}, "DATE_RANGE_TOO_LARGE"),
    ],
)
def test_period_rules_come_before_the_database(
    api: TestClient, body: dict[str, str], code: str
) -> None:
    _error(api.post(URL, json=body), 422, code)


def test_without_a_database_every_endpoint_is_503(api: TestClient) -> None:
    for response in (
        api.post(URL, json={"date_from": "2026-11-01", "date_to": "2026-11-14"}),
        api.get(URL),
        api.get("/api/reports/1"),
        api.get("/api/reports/1/export.md"),
    ):
        _error(response, 503, "DATABASE_UNAVAILABLE")


@pytest.mark.parametrize(
    "path",
    [
        "/api/repositories/0/reports",
        "/api/repositories/7/reports?page=0",
        "/api/repositories/7/reports?per_page=101",
        "/api/reports/0",
        "/api/reports/abc",
        "/api/reports/9223372036854775808/export.md",
    ],
)
def test_invalid_ids_and_paging_are_422(api: TestClient, path: str) -> None:
    _error(api.get(path), 422, "VALIDATION_ERROR")


def test_cross_site_post_is_403_before_anything_else(api: TestClient) -> None:
    response = api.post(URL, json={}, headers={"Origin": "https://evil.example"})
    _error(response, 403, "ORIGIN_NOT_ALLOWED")


def test_openapi_lists_the_four_report_endpoints(api: TestClient) -> None:
    paths = api.get("/openapi.json").json()["paths"]
    assert set(paths["/api/repositories/{id}/reports"]) == {"get", "post"}
    assert set(paths["/api/reports/{id}"]) == {"get"}
    assert set(paths["/api/reports/{id}/export.md"]) == {"get"}
    created = paths["/api/repositories/{id}/reports"]["post"]["responses"]
    assert {"201", "403", "404", "409", "422", "429", "503"} <= set(created)
