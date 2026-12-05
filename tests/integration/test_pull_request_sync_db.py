"""Pull request sync on the disposable test PostgreSQL (``pytest --gitpulse-db``).

WP-08; TEST_PLAN GH-F05, GH-F07, SYNC-10, SYNC-12, DB-06, DB-07. GitHub is the fake;
every test starts and ends with empty pull_requests/repositories tables.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.db.repositories import repository_store
from app.db.repositories.pull_request_store import upsert_pull_requests
from app.db.session import Database
from app.integrations.github_models import GitHubRepository, normalize_pull_request
from app.services.pull_request_sync import PullRequestSyncResult, PullRequestSyncService
from app.services.sync_common import SyncOutcome
from tests.conftest import REPO_ROOT
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import (
    API,
    FakeGitHub,
    json_response,
    link_next,
    make_client,
    pr_payload,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
PULLS = "/repos/octo-org/hello-world/pulls"


def _repo(
    github_id: int = 1296269, owner: str = "octo-org", name: str = "hello-world"
) -> GitHubRepository:
    return GitHubRepository(
        github_id=github_id, owner=owner, name=name, full_name=f"{owner}/{name}",
        default_branch="main", html_url=f"https://github.com/{owner}/{name}", is_private=False,
    )  # fmt: skip


REPO = _repo()


@pytest.fixture(scope="module")
def pr_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = ephemeral_db.target
    command.upgrade(cfg, "head")
    database = Database.connect_to(ephemeral_db.target)
    try:
        yield database
    finally:
        database.dispose()


def _wipe(database: Database) -> None:
    with database.session_scope() as session:
        for table in ("pull_requests", "commits", "sync_runs", "repositories"):
            session.execute(text(f"DELETE FROM {table}"))  # noqa: S608 - fixed table names


@pytest.fixture(autouse=True)
def clean(pr_db: Database) -> Iterator[None]:
    _wipe(pr_db)
    yield
    _wipe(pr_db)


def _add_repo(database: Database, repo: GitHubRepository = REPO) -> int:
    with database.session_scope() as session:
        return repository_store.upsert_repository(session, repo).repository.id


def _sync(
    database: Database, fake: FakeGitHub, repository_id: int, repo: GitHubRepository = REPO,
    *, now: datetime = NOW,
) -> PullRequestSyncResult:  # fmt: skip
    service = PullRequestSyncService(
        database=database, github=make_client(fake), max_pull_requests=500, sync_days=90,
        clock=lambda: now,
    )  # fmt: skip
    return asyncio.run(service.sync(repository_id, repo))


def _rows(database: Database, repository_id: int) -> dict[int, dict[str, Any]]:
    with database.session_scope() as session:
        result = session.execute(
            text("SELECT * FROM pull_requests WHERE repository_id = :r"), {"r": repository_id}
        )
        return {row.number: dict(row._mapping) for row in result}


def _closed(number: int, updated: str, *, merged: bool, **extra: Any) -> dict[str, Any]:
    return pr_payload(
        number, state="closed", created_at="2026-07-01T00:00:00Z", updated_at=updated,
        closed_at=updated, merged_at=updated if merged else None, **extra,
    )  # fmt: skip


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# ------------------------------------------------------------------ GH-F05 / SYNC-10


def test_lifecycle_states_are_stored_and_a_resync_adds_nothing(pr_db: Database) -> None:
    repo_id = _add_repo(pr_db)
    fake = FakeGitHub()
    fake.add(
        PULLS,
        json_response([
            pr_payload(30, draft=True, body=None),
            pr_payload(2, created_at="2025-03-01T00:00:00Z", updated_at="2025-04-01T00:00:00Z"),
        ]),
        state="open",
    )  # fmt: skip
    fake.add(
        PULLS,
        json_response([
            _closed(20, "2026-11-10T00:00:00Z", merged=True, body="Fixes #3"),
            _closed(19, "2026-10-01T00:00:00Z", merged=False),
        ]),
        state="closed",
    )  # fmt: skip
    first = _sync(pr_db, fake, repo_id)
    assert (first.outcome, first.inserted, first.updated) == (SyncOutcome.COMPLETE, 4, 0)
    rows = _rows(pr_db, repo_id)
    assert set(rows) == {30, 2, 20, 19}
    assert rows[30]["draft"] is True and rows[30]["state"] == "open" and rows[30]["body"] is None
    assert rows[2]["state"] == "open"  # opened 2025, still open: not lost (FR-013)
    assert rows[20]["merged_at"] == _ts("2026-11-10T00:00:00Z") and rows[20]["state"] == "closed"
    assert rows[19]["merged_at"] is None and rows[19]["closed_at"] is not None
    assert rows[20]["html_url"] == "https://github.com/octo-org/hello-world/pull/20"
    assert rows[20]["github_id"] == 10_020

    second = _sync(pr_db, fake, repo_id, now=NOW + timedelta(hours=1))
    assert (second.inserted, second.updated) == (0, 4)
    assert len(_rows(pr_db, repo_id)) == 4
    assert all(r["synced_at"] == NOW + timedelta(hours=1) for r in _rows(pr_db, repo_id).values())


# ------------------------------------------------------------------ GH-F07 / SYNC-12 / DB-06


def test_reopened_pull_request_gets_its_current_state(pr_db: Database) -> None:
    repo_id = _add_repo(pr_db)
    fake = FakeGitHub()
    fake.add(PULLS, json_response([]), state="open")
    fake.add(
        PULLS, json_response([_closed(5, "2026-11-01T00:00:00Z", merged=False)]), state="closed"
    )
    _sync(pr_db, fake, repo_id)
    assert _rows(pr_db, repo_id)[5]["closed_at"] is not None

    fake = FakeGitHub()
    reopened = pr_payload(5, created_at="2026-07-01T00:00:00Z", updated_at="2026-11-12T00:00:00Z")
    fake.add(PULLS, json_response([reopened]), state="open")
    fake.add(PULLS, json_response([]), state="closed")
    result = _sync(pr_db, fake, repo_id)
    assert (result.inserted, result.updated) == (0, 1)
    row = _rows(pr_db, repo_id)[5]
    assert (row["state"], row["closed_at"], row["merged_at"]) == ("open", None, None)
    assert row["updated_at"] == _ts("2026-11-12T00:00:00Z")


def test_older_data_never_rolls_a_pull_request_back(pr_db: Database) -> None:
    repo_id = _add_repo(pr_db)
    newer = normalize_pull_request(_closed(7, "2026-11-15T00:00:00Z", merged=True), REPO.full_name)
    older = normalize_pull_request(
        pr_payload(7, created_at="2026-07-01T00:00:00Z", updated_at="2026-11-01T00:00:00Z"),
        REPO.full_name,
    )
    with pr_db.session_scope() as session:
        upsert_pull_requests(session, repo_id, [newer], synced_at=NOW)
    with pr_db.session_scope() as session:
        result = upsert_pull_requests(session, repo_id, [older], synced_at=NOW)
    assert (result.inserted, result.updated, result.unchanged_newer_in_db) == (0, 0, 1)
    row = _rows(pr_db, repo_id)[7]
    assert row["state"] == "closed" and row["merged_at"] is not None

    with pr_db.session_scope() as session:  # same number twice in one batch: newest wins
        upsert_pull_requests(session, repo_id, [older, newer], synced_at=NOW)
    assert _rows(pr_db, repo_id)[7]["state"] == "closed"


def test_same_number_in_two_repositories_stays_separate(pr_db: Database) -> None:
    """DB-07: pr #1 of one repository is not pr #1 of another."""
    other = _repo(42, "other", "fork")
    a_id, b_id = _add_repo(pr_db), _add_repo(pr_db, other)
    fake = FakeGitHub()
    fake.add(PULLS, json_response([pr_payload(1)]), state="open")
    fake.add(PULLS, json_response([]), state="closed")
    other_pr = pr_payload(1, html_url="https://github.com/other/fork/pull/1", id=99_001)
    fake.add("/repos/other/fork/pulls", json_response([other_pr]), state="open")
    fake.add("/repos/other/fork/pulls", json_response([]), state="closed")
    _sync(pr_db, fake, a_id)
    _sync(pr_db, fake, b_id, other)
    assert _rows(pr_db, a_id)[1]["github_id"] == 10_001
    assert _rows(pr_db, b_id)[1]["github_id"] == 99_001


def test_github_failure_on_a_later_page_keeps_earlier_pages(pr_db: Database) -> None:
    repo_id = _add_repo(pr_db)
    fake = FakeGitHub()
    nxt = f"{API}/repositories/1296269/pulls?state=open&sort=created&direction=desc&per_page=100"
    fake.add(
        PULLS,
        json_response([pr_payload(n) for n in range(1, 101)], headers=link_next(f"{nxt}&page=2")),
        state="open",
    )
    fake.add("/repositories/1296269/pulls", httpx2.Response(503), page="2")
    result = _sync(pr_db, fake, repo_id)
    assert (result.outcome, result.error_code) == (SyncOutcome.PARTIAL, "GITHUB_UPSTREAM_ERROR")
    assert len(_rows(pr_db, repo_id)) == 100
