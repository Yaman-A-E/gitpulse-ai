"""Application shell tests: uniform errors (NFR-004, SEC-009), same-origin web hook (FR-058),
fail-closed startup (SAFE-008/015)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.errors import ConfigurationError
from app.main import create_app
from tests.conftest import FAKE_DB_PASSWORD, ClientFactory, assert_no_secret

pytestmark = pytest.mark.api

ERROR_KEYS = {"code", "message", "retryable", "details"}


def test_index_page_is_served_same_origin(make_client: ClientFactory) -> None:
    response = make_client().get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert '<script type="module" src="/static/js/app.js"></script>' in response.text
    assert_no_secret(response.text)


def test_static_assets_are_served(make_client: ClientFactory) -> None:
    response = make_client().get("/static/css/base.css")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")


def test_unknown_route_uses_uniform_error_body(make_client: ClientFactory) -> None:
    response = make_client().get("/api/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "NOT_FOUND"
    assert body["retryable"] is False


def test_wrong_method_uses_uniform_error_body(make_client: ClientFactory) -> None:
    response = make_client().post("/api/health")
    assert response.status_code == 405
    assert set(response.json()) == ERROR_KEYS
    assert response.json()["code"] == "METHOD_NOT_ALLOWED"


def test_validation_error_is_uniform_and_does_not_echo_input(make_client: ClientFactory) -> None:
    client = make_client()

    @client.app.get("/api/_test/validation")  # type: ignore[attr-defined, untyped-decorator]
    def _probe(limit: int) -> dict[str, int]:
        return {"limit": limit}

    response = client.get("/api/_test/validation", params={"limit": FAKE_DB_PASSWORD})
    assert response.status_code == 422
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "VALIDATION_ERROR"
    assert body["details"]["fields"][0]["location"] == ["query", "limit"]
    assert_no_secret(response.text)


def test_unhandled_error_hides_stack_trace_and_message(make_client: ClientFactory) -> None:
    client = make_client(raise_server_exceptions=False)

    @client.app.get("/api/_test/boom")  # type: ignore[attr-defined, untyped-decorator]
    def _boom() -> None:
        raise RuntimeError(f"internal detail {FAKE_DB_PASSWORD}")

    response = client.get("/api/_test/boom")
    assert response.status_code == 500
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "INTERNAL_ERROR"
    assert "Traceback" not in response.text and "RuntimeError" not in response.text
    assert_no_secret(response.text)


def test_app_refuses_to_start_with_database_url(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Real startup path (env + .env lookup) is fail-closed when DATABASE_URL exists."""
    monkeypatch.chdir(tmp_path)  # no GitPulse .env in this directory
    monkeypatch.setenv("DATABASE_URL", "postgresql://x:y@other-host/other")
    with pytest.raises(ConfigurationError) as excinfo:
        create_app()
    assert excinfo.value.code == "FORBIDDEN_ENVIRONMENT_VARIABLE"


def test_app_starts_without_any_optional_secrets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """DB/GitHub/LLM secrets are optional at this stage; startup must not require them."""
    monkeypatch.chdir(tmp_path)
    for name in ("DATABASE_URL", "GROQ_API_KEY", "OPENAI_API_KEY", "GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    with TestClient(create_app()) as client:
        assert client.get("/").status_code == 200
