"""Chat API validation without a database (WP-19; API_CONTRACT §6, §8.1)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import SettingsFactory, assert_no_secret

pytestmark = pytest.mark.api

URL = "/api/repositories/7/chat"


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


def test_without_a_configured_model_nothing_happens(make_settings: SettingsFactory) -> None:
    with TestClient(create_app(settings=make_settings())) as client:
        _error(client.post(URL, json={"question": "auth ne oldu?"}), 503, "LLM_NOT_CONFIGURED")


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"question": "ab"},
        {"question": "   x   "},
        {"question": "x" * 2001},
        {"question": "auth", "role": "assistant"},
        {"question": "auth", "types": []},
        {"question": "auth", "types": ["pr"]},
        {"question": "auth", "types": "commit"},
        {"question": "auth", "session_id": 0},
        {"question": "auth", "session_id": "abc"},
        {"question": "auth", "date_from": "2026-11-1", "date_to": "2026-11-02"},
        {"question": "auth", "date_from": "2026-02-30", "date_to": "2026-03-02"},
        {"question": "auth", "include_diff": "maybe"},
        {"question": 42},
    ],
)
def test_invalid_bodies_are_422(api: TestClient, body: dict[str, Any]) -> None:
    _error(api.post(URL, json=body), 422, "VALIDATION_ERROR")


@pytest.mark.parametrize(
    ("dates", "code"),
    [
        ({"date_from": "2026-11-01"}, "DATE_RANGE_INCOMPLETE"),
        ({"date_from": "2026-11-02", "date_to": "2026-11-01"}, "INVALID_DATE_RANGE"),
        ({"date_from": "2025-01-01", "date_to": "2026-01-02"}, "DATE_RANGE_TOO_LARGE"),
    ],
)
def test_period_rules_apply_before_anything_is_stored(
    api: TestClient, dates: dict[str, str], code: str
) -> None:
    _error(api.post(URL, json={"question": "auth token", **dates}), 422, code)


def test_valid_question_without_a_database_is_503(api: TestClient) -> None:
    body = _error(api.post(URL, json={"question": "auth token"}), 503, "DATABASE_UNAVAILABLE")
    assert body["details"] == {"reason": "not_configured"}


def test_cross_site_post_is_refused(api: TestClient) -> None:
    response = api.post(URL, json={"question": "auth"}, headers={"Origin": "https://evil.example"})
    _error(response, 403, "ORIGIN_NOT_ALLOWED")


@pytest.mark.parametrize(
    "url",
    [
        "/api/repositories/0/chat-sessions",
        "/api/repositories/7/chat-sessions?per_page=101",
        "/api/repositories/7/chat-sessions?page=0",
        "/api/chat-sessions/abc/messages",
        "/api/chat-sessions/7/messages?per_page=0",
    ],
)
def test_invalid_history_queries_are_422(api: TestClient, url: str) -> None:
    _error(api.get(url), 422, "VALIDATION_ERROR")


@pytest.mark.parametrize(
    "url", ["/api/repositories/7/chat-sessions", "/api/chat-sessions/7/messages"]
)
def test_history_without_a_database_is_503(api: TestClient, url: str) -> None:
    _error(api.get(url), 503, "DATABASE_UNAVAILABLE")
