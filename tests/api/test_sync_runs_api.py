"""Sync API without a database (WP-12; API_CONTRACT §4, FR-021, FR-023, FR-024).

The runner and the run reader are replaced by fakes, so these tests check HTTP behaviour
only: status codes, bodies, headers, validation and the same-origin guard. The real
runner on the disposable test database is covered in
``tests/integration/test_sync_runs_api_db.py``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from app.api.sync_runs import get_sync_run_reader
from app.db.models import SyncRunRow
from app.main import create_app
from app.schemas.sync_runs import (
    RECOMMENDED_POLL_INTERVAL_SECONDS,
    TERMINAL_SYNC_STATUSES,
    SyncRunAccepted,
    SyncRunResponse,
)
from app.services.repository_service import repository_not_found
from app.services.sync_service import (
    QueuedRun,
    SyncRunReader,
    sync_already_active,
    sync_run_not_found,
    to_sync_run_response,
)
from tests.conftest import REPO_ROOT, SettingsFactory, assert_no_secret

pytestmark = pytest.mark.api

NOW = datetime(2026, 11, 20, 16, 45, tzinfo=UTC)
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "api" / "sync_runs"


class FakeRunner:
    def __init__(self) -> None:
        self.started: list[int] = []
        self.error: Exception | None = None

    async def start(self, repository_id: int) -> QueuedRun:
        if self.error is not None:
            raise self.error
        self.started.append(repository_id)
        return QueuedRun(42, repository_id, "queued", "queued", NOW)

    async def aclose(self) -> None:
        return None


class FakeReader:
    def __init__(self, runs: dict[int, SyncRunResponse]) -> None:
        self.runs = runs

    def get(self, run_id: int) -> SyncRunResponse:
        if run_id not in self.runs:
            raise sync_run_not_found()
        return self.runs[run_id]


def _fixture(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((FIXTURES / name).read_text("utf-8")))


@pytest.fixture
def runner() -> FakeRunner:
    return FakeRunner()


@pytest.fixture
def api(make_settings: SettingsFactory, runner: FakeRunner) -> Iterator[TestClient]:
    app = create_app(settings=make_settings())
    running = SyncRunResponse.model_validate(_fixture("running.json"))
    app.dependency_overrides[get_sync_run_reader] = lambda: FakeReader({42: running})
    with TestClient(app) as client:
        app.state.sync_runner = runner
        yield client


def _assert_error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body = cast(dict[str, Any], response.json())
    assert set(body) == {"code", "message", "retryable", "details"}
    assert body["code"] == code
    assert_no_secret(response.text)
    return body


# ------------------------------------------------------------------ POST /sync


@pytest.mark.parametrize("payload", [None, {}])
def test_sync_is_accepted_at_once_with_the_status_url(
    api: TestClient, runner: FakeRunner, payload: dict[str, Any] | None
) -> None:
    kwargs: dict[str, Any] = {} if payload is None else {"json": payload}
    response = api.post("/api/repositories/7/sync", **kwargs)
    assert response.status_code == 202, response.text
    assert response.json() == {
        "sync_run_id": 42, "repository_id": 7, "status": "queued", "stage": "queued",
        "created_at": "2026-11-20T16:45:00Z", "status_url": "/api/sync-runs/42",
    }  # fmt: skip
    assert response.headers["location"] == "/api/sync-runs/42"
    assert runner.started == [7]


@pytest.mark.parametrize(
    "payload",
    [{"days": 365}, {"github_url": "https://example.com"}, [], "x", 1],
)
def test_a_sync_body_cannot_change_the_policy(
    api: TestClient, runner: FakeRunner, payload: Any
) -> None:
    _assert_error(api.post("/api/repositories/7/sync", json=payload), 422, "VALIDATION_ERROR")
    assert runner.started == []


@pytest.mark.parametrize("bad_id", ["0", "-1", "abc", "9223372036854775808"])
def test_invalid_repository_id_is_422(api: TestClient, runner: FakeRunner, bad_id: str) -> None:
    _assert_error(api.post(f"/api/repositories/{bad_id}/sync"), 422, "VALIDATION_ERROR")
    assert runner.started == []


def test_active_sync_is_409_with_the_active_run(api: TestClient, runner: FakeRunner) -> None:
    runner.error = sync_already_active(41)
    body = _assert_error(api.post("/api/repositories/7/sync"), 409, "SYNC_ALREADY_ACTIVE")
    assert body["details"] == {"sync_run_id": 41} and body["retryable"] is True


def test_unknown_repository_is_404(api: TestClient, runner: FakeRunner) -> None:
    runner.error = repository_not_found()
    _assert_error(api.post("/api/repositories/7/sync"), 404, "REPOSITORY_NOT_FOUND")


def test_shutting_down_is_503(api: TestClient, runner: FakeRunner) -> None:
    runner.error = RuntimeError("the sync runner is closed")
    body = _assert_error(api.post("/api/repositories/7/sync"), 503, "SYNC_UNAVAILABLE")
    assert body["retryable"] is True


def test_cross_site_post_is_refused_before_anything_starts(
    api: TestClient, runner: FakeRunner
) -> None:
    response = api.post("/api/repositories/7/sync", headers={"Origin": "https://evil.example"})
    _assert_error(response, 403, "ORIGIN_NOT_ALLOWED")
    assert runner.started == []


def test_without_a_database_nothing_can_be_synced(make_settings: SettingsFactory) -> None:
    app = create_app(settings=make_settings())
    with TestClient(app) as client:
        body = _assert_error(client.post("/api/repositories/7/sync"), 503, "DATABASE_UNAVAILABLE")
        assert body["details"] == {"reason": "not_configured"}
        body = _assert_error(client.get("/api/sync-runs/1"), 503, "DATABASE_UNAVAILABLE")
        assert body["details"] == {"reason": "not_configured"}


# ------------------------------------------------------------------ GET /sync-runs/{id}


def test_run_state_is_returned(api: TestClient) -> None:
    response = api.get("/api/sync-runs/42")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json; charset=utf-8"
    assert response.json() == _fixture("running.json")


def test_unknown_run_is_404(api: TestClient) -> None:
    _assert_error(api.get("/api/sync-runs/43"), 404, "SYNC_RUN_NOT_FOUND")


@pytest.mark.parametrize("bad_id", ["0", "x", "9223372036854775808"])
def test_invalid_run_id_is_422(api: TestClient, bad_id: str) -> None:
    _assert_error(api.get(f"/api/sync-runs/{bad_id}"), 422, "VALIDATION_ERROR")


def test_reader_is_built_from_the_app_database(make_settings: SettingsFactory) -> None:
    app = create_app(settings=make_settings())
    request = cast(Any, type("R", (), {"app": app}))
    assert isinstance(get_sync_run_reader(request), SyncRunReader)


# ------------------------------------------------------------------ response mapping


def _row(**values: Any) -> SyncRunRow:
    defaults: dict[str, Any] = {
        "id": 9, "repository_id": 3, "status": "partial", "stage": "completed", "created_at": NOW,
        "started_at": NOW, "finished_at": NOW, "data_cutoff_at": NOW, "is_partial": True,
        "counts_json": {}, "checkpoint_json": {}, "error_code": "UPSTREAM_TIMEOUT",
    }  # fmt: skip
    defaults.update(values)
    return SyncRunRow(**defaults)


def test_counts_default_to_zero_and_reject_odd_values() -> None:
    view = to_sync_run_response(
        _row(counts_json={"commits_processed": 5, "prs_processed": -1, "issues_processed": True})
    )
    assert view.counts.model_dump() == {
        "commits_processed": 5, "prs_processed": 0, "issues_processed": 0,
    }  # fmt: skip


def test_only_fixed_note_codes_reach_the_browser() -> None:
    notes = [
        "pull_requests_failed",
        "<script>",
        "GitHub said: secret",
        7,
        "x" * 80,
        "relations_skipped",
    ]
    view = to_sync_run_response(_row(checkpoint_json={"notes": notes}))
    assert view.coverage_notes == ["pull_requests_failed", "relations_skipped"]
    assert to_sync_run_response(_row(checkpoint_json={"notes": "nope"})).coverage_notes == []


# ------------------------------------------------------------------ fixtures for the UI


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.json")), ids=lambda p: p.name)
def test_example_responses_match_the_contract(path: Path) -> None:
    data = json.loads(path.read_text("utf-8"))
    model = SyncRunAccepted if path.name == "accepted.json" else SyncRunResponse
    assert model.model_validate(data).model_dump(mode="json") == data


def test_examples_cover_every_status_and_the_poll_interval_is_short() -> None:
    statuses = {
        json.loads(p.read_text("utf-8"))["status"]
        for p in FIXTURES.glob("*.json")
        if p.name != "accepted.json"
    }
    assert statuses == {"queued", "running", *TERMINAL_SYNC_STATUSES}
    assert 1 <= RECOMMENDED_POLL_INTERVAL_SECONDS <= 5


@pytest.mark.parametrize(
    ("method", "url", "headers", "status"),
    [
        ("get", "/api/sync-runs/0", {}, 422),
        ("post", "/api/repositories/7/sync", {"Origin": "https://evil.example"}, 403),
        ("get", "/api/no-such-endpoint", {}, 404),
    ],
)
def test_every_json_answer_declares_utf8(
    api: TestClient, method: str, url: str, headers: dict[str, str], status: int
) -> None:
    """API_CONTRACT §1: ``application/json; charset=utf-8`` (Turkish text must not be read
    as Latin-1 by clients that only trust the header)."""
    response = getattr(api, method)(url, headers=headers)
    assert response.status_code == status
    assert response.headers["content-type"] == "application/json; charset=utf-8"
