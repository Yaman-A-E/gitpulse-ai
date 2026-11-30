"""API contract tests for ``GET /api/health`` (API_CONTRACT.md §2.1, TEST_PLAN.md §5 #01)."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.services.system_status import DatabaseStatus
from tests.conftest import ClientFactory, StaticProbe, assert_no_secret

pytestmark = pytest.mark.api

ERROR_KEYS = {"code", "message", "retryable", "details"}


def test_health_reports_database_not_configured_before_db_layer(make_client: ClientFactory) -> None:
    """Without the WP-03 database layer the honest answer is 503, not a fake 'ok'."""
    response = make_client().get("/api/health")
    assert response.status_code == 503
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "DATABASE_UNAVAILABLE"
    assert body["retryable"] is True
    assert body["details"] == {"reason": "not_configured"}
    assert_no_secret(response.text)


def test_health_ok_when_database_probe_is_ok(make_client: ClientFactory) -> None:
    response = make_client(probe=StaticProbe(DatabaseStatus.OK)).get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"status", "database", "service", "timestamp"}
    assert (body["status"], body["database"], body["service"]) == ("ok", "ok", "gitpulse-ai")
    assert body["timestamp"].endswith("Z")
    assert datetime.fromisoformat(body["timestamp"]).tzinfo is not None
    assert_no_secret(response.text)


def test_health_unreachable_database(make_client: ClientFactory) -> None:
    response = make_client(probe=StaticProbe(DatabaseStatus.UNREACHABLE)).get("/api/health")
    assert response.status_code == 503
    assert response.json()["details"] == {"reason": "unreachable"}
    assert_no_secret(response.text)


def test_health_is_documented_in_openapi(make_client: ClientFactory) -> None:
    schema = make_client().get("/openapi.json").json()
    assert "get" in schema["paths"]["/api/health"]
    assert "503" in schema["paths"]["/api/health"]["get"]["responses"]
