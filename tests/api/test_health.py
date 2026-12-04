"""API contract tests for ``GET /api/health`` (API_CONTRACT.md §2.1, TEST_PLAN.md §5 #01)."""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.identity import DatabaseIdentityError
from app.db.session import DatabaseUnavailableError
from app.main import create_app
from app.services.system_status import DatabaseHealthProbe, DatabaseStatus
from tests.conftest import (
    FAKE_DB_PASSWORD,
    ClientFactory,
    SettingsFactory,
    StaticProbe,
    assert_no_secret,
)

pytestmark = pytest.mark.api

ERROR_KEYS = {"code", "message", "retryable", "details"}


def test_health_reports_database_not_configured_without_password(
    make_client: ClientFactory, make_settings: SettingsFactory
) -> None:
    """No GITPULSE_DB_PASSWORD: no connection is attempted; the honest answer is 503."""
    app_settings = make_settings(GROQ_API_KEY="fake-groq-key-for-tests-0123456789")
    client = make_client(settings=app_settings)
    response = client.get("/api/health")
    assert response.status_code == 503
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "DATABASE_UNAVAILABLE"
    assert body["retryable"] is True
    assert body["details"] == {"reason": "not_configured"}
    assert_no_secret(response.text)


def test_app_without_db_password_uses_no_database(make_settings: SettingsFactory) -> None:
    app = create_app(settings=make_settings())
    assert app.state.database is None
    with TestClient(app) as client:
        body = client.get("/api/health").json()
    assert body["details"] == {"reason": "not_configured"}


def test_app_with_db_password_prepares_guarded_fixed_target(secret_settings: Settings) -> None:
    """SAFE-008/UNIT-CFG-03: the only target is db:5432/gitpulse_db/gitpulse_user.

    Building the app does not connect (no lifespan here); the password never appears in
    the URL's string form.
    """
    app = create_app(settings=secret_settings)
    database = app.state.database
    assert database is not None
    url = database.engine.url
    assert (url.drivername, url.host, url.port, url.database, url.username) == (
        "postgresql+psycopg",
        "db",
        5432,
        "gitpulse_db",
        "gitpulse_user",
    )
    assert url.password == FAKE_DB_PASSWORD  # URL.create keeps @ : / % intact
    assert_no_secret(str(url))
    assert_no_secret(repr(url))
    database.dispose()


def test_health_identity_mismatch_is_reported_without_details(make_client: ClientFactory) -> None:
    """A wrong database is never used; health says why without naming the foreign server."""
    response = make_client(probe=StaticProbe(DatabaseStatus.IDENTITY_MISMATCH)).get("/api/health")
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "DATABASE_UNAVAILABLE"
    assert body["details"] == {"reason": "identity_mismatch"}
    assert_no_secret(response.text)


class _FakeDatabase:
    def __init__(self, error: Exception | None) -> None:
        self.error = error
        self.pings = 0

    def ping(self) -> None:
        self.pings += 1
        if self.error is not None:
            raise self.error


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (None, DatabaseStatus.OK),
        (DatabaseUnavailableError(), DatabaseStatus.UNREACHABLE),
        (DatabaseIdentityError(["current_database"]), DatabaseStatus.IDENTITY_MISMATCH),
    ],
)
def test_database_health_probe_maps_outcomes(
    error: Exception | None, expected: DatabaseStatus
) -> None:
    fake = _FakeDatabase(error)
    probe = DatabaseHealthProbe(fake)  # type: ignore[arg-type]
    assert probe.check() is expected
    assert fake.pings == 1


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
