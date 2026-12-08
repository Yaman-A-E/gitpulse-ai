"""Sync API end to end on the disposable test PostgreSQL (``pytest --gitpulse-db``).

WP-12; API_CONTRACT §4 and §9.1 item 3: ``202`` + run id, a second active sync ``409``,
polling reaches a terminal state, the run keeps going after the HTTP request ended, and
a shutdown mid-run leaves ``interrupted`` (TEST_PLAN SYNC-08, SYNC-09). GitHub is the
fake; the real app factory, runner and database are used.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterator
from typing import Any

import httpx2
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.repositories import repository_store
from app.db.session import Database
from app.integrations.github_models import GitHubRepository
from app.main import create_app
from tests.conftest import REPO_ROOT, SettingsFactory
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import (
    FakeGitHub,
    commit_payload,
    issue_payload,
    json_response,
    make_client,
    pr_payload,
    repo_payload,
)

pytestmark = pytest.mark.integration

BASE = "/repos/octo-org/hello-world"
TERMINAL = {"success", "partial", "failed", "interrupted"}
REPO = GitHubRepository(
    github_id=1296269, owner="octo-org", name="hello-world", full_name="octo-org/hello-world",
    default_branch="main", html_url="https://github.com/octo-org/hello-world", is_private=False,
)  # fmt: skip


class GatedGitHub(FakeGitHub):
    """The fake GitHub, but one path can be held open (asynchronously) until released."""

    def __init__(self, gated_path: str | None = None) -> None:
        super().__init__()
        self.gated_path = gated_path
        self.release = threading.Event()
        self.reached = threading.Event()
        if gated_path is None:
            self.release.set()

    async def _async_handler(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.path == self.gated_path and not self.release.is_set():
            self.reached.set()
            while not self.release.is_set():
                await asyncio.sleep(0.01)
        return self.handler(request)

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self._async_handler)


def _github(gated_path: str | None = None, *, open_prs: Any = None) -> GatedGitHub:
    fake = GatedGitHub(gated_path)
    fake.add(BASE, json_response(repo_payload()))
    fake.add(f"{BASE}/commits", json_response([commit_payload(1), commit_payload(2)]))
    fake.add(f"{BASE}/pulls", open_prs or json_response([pr_payload(5)]), state="open")
    fake.add(f"{BASE}/pulls", json_response([]), state="closed")
    fake.add(f"{BASE}/issues", json_response([issue_payload(7)]), state="open")
    fake.add(f"{BASE}/issues", json_response([]), state="closed")
    fake.add(f"{BASE}/pulls/5/commits", json_response([commit_payload(9)]))
    fake.add(f"{BASE}/issues/7/timeline", json_response([]))
    return fake


@pytest.fixture(scope="module")
def api_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = ephemeral_db.target
    command.upgrade(cfg, "head")
    database = Database.connect_to(ephemeral_db.target)
    try:
        yield database
    finally:
        database.dispose()


_TABLES = ("issue_pr_links", "pr_commit_links", "issues", "pull_requests", "commits",
           "sync_runs", "repositories")  # fmt: skip


def _wipe(database: Database) -> None:
    with database.session_scope() as session:
        for table in _TABLES:
            session.execute(text(f"DELETE FROM {table}"))  # noqa: S608 - fixed table names


@pytest.fixture(autouse=True)
def clean(api_db: Database) -> Iterator[None]:
    _wipe(api_db)
    yield
    _wipe(api_db)


@pytest.fixture
def repo_id(api_db: Database) -> int:
    with api_db.session_scope() as session:
        return repository_store.upsert_repository(session, REPO).repository.id


def _client(database: Database, settings: SettingsFactory, fake: FakeGitHub) -> TestClient:
    app = create_app(settings=settings(), database=database, github_client=make_client(fake))
    return TestClient(app)


def _poll(client: TestClient, run_id: int, timeout: float = 15.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        body: dict[str, Any] = client.get(f"/api/sync-runs/{run_id}").json()
        if body["status"] in TERMINAL or time.monotonic() > deadline:
            return body
        time.sleep(0.05)


def _wait(event: threading.Event) -> None:
    assert event.wait(timeout=15), "the sync never reached the held GitHub request"


# ------------------------------------------------------------------ happy path


def test_post_is_202_and_polling_reaches_success(
    api_db: Database, make_settings: SettingsFactory, repo_id: int
) -> None:
    with _client(api_db, make_settings, _github()) as client:
        response = client.post(f"/api/repositories/{repo_id}/sync", json={})
        assert response.status_code == 202, response.text
        accepted = response.json()
        assert (accepted["status"], accepted["stage"]) == ("queued", "queued")
        assert accepted["status_url"] == f"/api/sync-runs/{accepted['sync_run_id']}"

        final = _poll(client, accepted["sync_run_id"])
        assert (final["status"], final["stage"], final["is_partial"]) == (
            "success", "completed", False,
        )  # fmt: skip
        assert final["counts"] == {
            "commits_processed": 2,
            "prs_processed": 1,
            "issues_processed": 1,
        }
        assert final["error_code"] is None and final["coverage_notes"] == []
        assert final["data_cutoff_at"] is not None and final["finished_at"] is not None

        detail = client.get(f"/api/repositories/{repo_id}").json()
        assert detail["sync_status"] == "success" and detail["data_partial"] is False
        assert detail["last_successful_sync_at"] == final["data_cutoff_at"]
        assert detail["latest_sync_run"]["id"] == accepted["sync_run_id"]
        assert detail["coverage"]["missing_sections"] == []


def test_partial_run_reports_its_notes(
    api_db: Database, make_settings: SettingsFactory, repo_id: int
) -> None:
    with _client(api_db, make_settings, _github(open_prs=httpx2.Response(503))) as client:
        run_id = client.post(f"/api/repositories/{repo_id}/sync").json()["sync_run_id"]
        final = _poll(client, run_id)
        assert (final["status"], final["is_partial"], final["error_code"]) == (
            "partial", True, "GITHUB_UPSTREAM_ERROR",
        )  # fmt: skip
        assert "pull_requests_failed" in final["coverage_notes"]
        detail = client.get(f"/api/repositories/{repo_id}").json()
        assert detail["data_partial"] is True and detail["last_successful_sync_at"] is None
        assert detail["coverage"]["missing_sections"] == ["pull_requests"]


def test_unknown_run_and_repository(
    api_db: Database, make_settings: SettingsFactory, repo_id: int
) -> None:
    with _client(api_db, make_settings, _github()) as client:
        assert client.get("/api/sync-runs/987654").json()["code"] == "SYNC_RUN_NOT_FOUND"
        response = client.post(f"/api/repositories/{repo_id + 1000}/sync")
        assert (response.status_code, response.json()["code"]) == (404, "REPOSITORY_NOT_FOUND")


# ------------------------------------------------------------------ FR-021 / FR-023


def test_the_run_continues_without_the_request_and_a_second_post_is_409(
    api_db: Database, make_settings: SettingsFactory, repo_id: int
) -> None:
    fake = _github(gated_path=f"{BASE}/commits")
    with _client(api_db, make_settings, fake) as client:
        started = time.monotonic()
        response = client.post(f"/api/repositories/{repo_id}/sync")
        assert response.status_code == 202
        assert time.monotonic() - started < 5  # answered while GitHub is still being read
        run_id = response.json()["sync_run_id"]

        _wait(fake.reached)
        running = client.get(f"/api/sync-runs/{run_id}").json()
        assert (running["status"], running["stage"], running["finished_at"]) == (
            "running", "commits", None,
        )  # fmt: skip

        second = client.post(f"/api/repositories/{repo_id}/sync")
        assert second.status_code == 409
        assert second.json()["code"] == "SYNC_ALREADY_ACTIVE"
        assert second.json()["details"] == {"sync_run_id": run_id}

        fake.release.set()
        assert _poll(client, run_id)["status"] == "success"
        with api_db.session_scope() as session:
            assert session.execute(text("SELECT count(*) FROM sync_runs")).scalar_one() == 1


# ------------------------------------------------------------------ FR-026 / SYNC-09


def test_shutdown_mid_run_leaves_interrupted_and_a_new_sync_can_start(
    api_db: Database, make_settings: SettingsFactory, repo_id: int
) -> None:
    fake = _github(gated_path=f"{BASE}/pulls")
    with _client(api_db, make_settings, fake) as client:
        run_id = client.post(f"/api/repositories/{repo_id}/sync").json()["sync_run_id"]
        _wait(fake.reached)
    # the application stopped while the pull request read was still waiting

    with _client(api_db, make_settings, _github()) as client:
        stopped = client.get(f"/api/sync-runs/{run_id}").json()
        assert (stopped["status"], stopped["error_code"], stopped["is_partial"]) == (
            "interrupted", "SYNC_INTERRUPTED", True,
        )  # fmt: skip
        assert stopped["stage"] == "pull_requests"
        assert stopped["counts"]["commits_processed"] == 2  # stored before the stop, kept
        assert stopped["finished_at"] is not None

        again = client.post(f"/api/repositories/{repo_id}/sync")
        assert again.status_code == 202
        assert _poll(client, again.json()["sync_run_id"])["status"] == "success"
    with api_db.session_scope() as session:
        assert session.execute(text("SELECT count(*) FROM commits")).scalar_one() == 2
