"""Commit sync on the disposable test PostgreSQL (``pytest --gitpulse-db``).

WP-07; TEST_PLAN SYNC-02, SYNC-04, SYNC-06, SYNC-14, GH-F03, GH-F04, DB-16. GitHub is the
network-free fake; every test starts and ends with empty commits/repositories tables.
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

from app.core.errors import AppError
from app.db.repositories import repository_store
from app.db.session import Database
from app.integrations.github_models import GitHubRepository
from app.services.commit_sync import (
    CommitSyncOutcome,
    CommitSyncResult,
    CommitSyncService,
    RepositoryMismatchError,
)
from tests.conftest import REPO_ROOT
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import (
    API,
    FakeGitHub,
    commit_payload,
    json_response,
    link_next,
    make_client,
    sha,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
COMMITS = "/repos/octo-org/hello-world/commits"
NEXT_PATH = "/repositories/1296269/commits"


def _repo(
    github_id: int = 1296269, owner: str = "octo-org", name: str = "hello-world"
) -> GitHubRepository:
    return GitHubRepository(
        github_id=github_id,
        owner=owner,
        name=name,
        full_name=f"{owner}/{name}",
        default_branch="main",
        html_url=f"https://github.com/{owner}/{name}",
        is_private=False,
    )


REPO = _repo()


@pytest.fixture(scope="module")
def sync_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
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
        session.execute(text("DELETE FROM commits"))
        session.execute(text("DELETE FROM sync_runs"))
        session.execute(text("DELETE FROM repositories"))


@pytest.fixture(autouse=True)
def clean(sync_db: Database) -> Iterator[None]:
    _wipe(sync_db)
    yield
    _wipe(sync_db)


def _add_repo(database: Database, repo: GitHubRepository = REPO) -> int:
    with database.session_scope() as session:
        return repository_store.upsert_repository(session, repo).repository.id


def _sync(
    database: Database,
    fake: FakeGitHub,
    repository_id: int,
    repo: GitHubRepository = REPO,
    *,
    max_commits: int = 1000,
    now: datetime = NOW,
) -> CommitSyncResult:
    service = CommitSyncService(
        database=database,
        github=make_client(fake),
        max_commits=max_commits,
        sync_days=90,
        clock=lambda: now,
    )
    return asyncio.run(service.sync(repository_id, repo))


def _rows(database: Database, repository_id: int | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM commits"
    params: dict[str, Any] = {}
    if repository_id is not None:
        query += " WHERE repository_id = :r"
        params["r"] = repository_id
    with database.session_scope() as session:
        return [
            dict(row._mapping) for row in session.execute(text(query + " ORDER BY sha"), params)
        ]


def _page(start: int, count: int, **extra: Any) -> list[dict[str, Any]]:
    return [commit_payload(n, **extra) for n in range(start, start + count)]


def _two_pages(fake: FakeGitHub, second: Any = None) -> None:
    query = "sha=main&since=2026-08-23T00%3A00%3A00Z&until=2026-11-20T12%3A00%3A00Z&per_page=100"
    fake.add(
        COMMITS, json_response(_page(1, 100), headers=link_next(f"{API}{NEXT_PATH}?{query}&page=2"))
    )
    fake.add(NEXT_PATH, second if second is not None else json_response(_page(101, 50)), page="2")


# ------------------------------------------------------------------ SYNC-02 / SYNC-04 / FR-017


def test_two_pages_are_stored_once_and_a_resync_adds_no_rows(sync_db: Database) -> None:
    repo_id = _add_repo(sync_db)
    fake = FakeGitHub()
    _two_pages(fake)
    first = _sync(sync_db, fake, repo_id)
    assert (first.outcome, first.inserted, first.updated, first.pages) == (
        CommitSyncOutcome.COMPLETE, 150, 0, 2,
    )  # fmt: skip
    rows = _rows(sync_db, repo_id)
    assert len(rows) == 150 and len({r["sha"] for r in rows}) == 150

    later = NOW + timedelta(hours=1)
    fake2 = FakeGitHub()
    query = "sha=main&since=2026-08-23T00%3A00%3A00Z&until=2026-11-20T13%3A00%3A00Z&per_page=100"
    changed = commit_payload(1)
    changed["commit"]["message"] = "Commit 1 (reworded upstream)"
    fake2.add(
        COMMITS,
        json_response(
            [changed, *_page(2, 99)], headers=link_next(f"{API}{NEXT_PATH}?{query}&page=2")
        ),
    )
    fake2.add(NEXT_PATH, json_response(_page(101, 50)), page="2")
    second = _sync(sync_db, fake2, repo_id, now=later)
    assert (second.inserted, second.updated) == (0, 150)
    by_sha = {r["sha"]: r for r in _rows(sync_db, repo_id)}
    assert len(by_sha) == 150
    assert by_sha[sha(1)]["message"] == "Commit 1 (reworded upstream)"
    assert all(r["synced_at"] == later for r in by_sha.values())


def test_commit_fields_are_normalised_and_unknown_values_stay_null(sync_db: Database) -> None:
    """GH-F03 + DB-16: null author, offset time zone, empty message, stats never fetched."""
    repo_id = _add_repo(sync_db)
    odd = commit_payload(5, author=None)
    odd["commit"]["message"] = ""
    odd["commit"]["committer"]["date"] = "2026-11-02T13:00:00+03:00"
    odd["commit"]["author"] = None
    fake = FakeGitHub()
    fake.add(COMMITS, json_response([odd, commit_payload(6)]))
    assert _sync(sync_db, fake, repo_id).outcome is CommitSyncOutcome.COMPLETE
    rows = {r["sha"]: r for r in _rows(sync_db, repo_id)}
    stored = rows[sha(5)]
    assert stored["author_login"] is None and stored["authored_at"] is None
    assert stored["message"] == ""
    assert stored["committed_at"] == datetime(2026, 11, 2, 10, 0, tzinfo=UTC)
    assert stored["stats_json"] is None and rows[sha(6)]["stats_json"] is None
    assert rows[sha(6)]["author_login"] == "octocat"
    assert stored["html_url"] == f"https://github.com/octo-org/hello-world/commit/{sha(5)}"


def test_same_sha_twice_in_one_page_is_one_row(sync_db: Database) -> None:
    repo_id = _add_repo(sync_db)
    fake = FakeGitHub()
    fake.add(COMMITS, json_response([commit_payload(1), commit_payload(1), commit_payload(2)]))
    result = _sync(sync_db, fake, repo_id)
    assert (result.inserted, result.updated) == (2, 0)
    assert len(_rows(sync_db, repo_id)) == 2


def test_same_sha_in_two_repositories_stays_separate(sync_db: Database) -> None:
    """FR-006: commits are scoped by repository; a shared SHA (e.g. a fork) is two rows."""
    other = _repo(42, "other", "fork")
    a_id, b_id = _add_repo(sync_db), _add_repo(sync_db, other)
    fake = FakeGitHub()
    fake.add(COMMITS, json_response(_page(1, 3)))
    fork_page = [
        commit_payload(n, html_url=f"https://github.com/other/fork/commit/{sha(n)}")
        for n in range(1, 3)
    ]
    fake.add("/repos/other/fork/commits", json_response(fork_page))
    _sync(sync_db, fake, a_id)
    _sync(sync_db, fake, b_id, other)
    assert len(_rows(sync_db, a_id)) == 3 and len(_rows(sync_db, b_id)) == 2
    assert {r["repository_id"] for r in _rows(sync_db)} == {a_id, b_id}


# ------------------------------------------------------------------ failures and budgets


def test_github_failure_on_page_two_keeps_page_one(sync_db: Database) -> None:
    """SYNC-06: earlier data is never deleted; the outcome is honest about the gap."""
    repo_id = _add_repo(sync_db)
    fake = FakeGitHub()
    _two_pages(fake, second=httpx2.Response(502))
    result = _sync(sync_db, fake, repo_id)
    assert result.outcome is CommitSyncOutcome.PARTIAL
    assert (result.error_code, result.error_reason) == ("GITHUB_UPSTREAM_ERROR", "server_error")
    assert len(_rows(sync_db, repo_id)) == 100

    fake = FakeGitHub()
    _two_pages(fake)
    assert _sync(sync_db, fake, repo_id).outcome is CommitSyncOutcome.COMPLETE
    assert len(_rows(sync_db, repo_id)) == 150


def test_github_failure_on_page_one_stores_nothing(sync_db: Database) -> None:
    repo_id = _add_repo(sync_db)
    fake = FakeGitHub()
    fake.add(COMMITS, json_response({"message": "Not Found"}, 404))
    result = _sync(sync_db, fake, repo_id)
    assert (result.outcome, result.error_code) == (
        CommitSyncOutcome.FAILED, "GITHUB_REPOSITORY_UNAVAILABLE",
    )  # fmt: skip
    assert _rows(sync_db, repo_id) == []


def test_commit_budget_stops_at_the_cap_and_reports_partial(sync_db: Database) -> None:
    """SYNC-14 / FR-015: the cap is applied and not hidden."""
    repo_id = _add_repo(sync_db)
    fake = FakeGitHub()
    _two_pages(fake)
    result = _sync(sync_db, fake, repo_id, max_commits=120)
    assert (result.outcome, result.cap_reached, result.inserted) == (
        CommitSyncOutcome.PARTIAL, True, 120,
    )  # fmt: skip
    assert len(_rows(sync_db, repo_id)) == 120


def test_commits_missing_from_a_later_sync_are_not_deleted(sync_db: Database) -> None:
    repo_id = _add_repo(sync_db)
    fake = FakeGitHub()
    fake.add(COMMITS, json_response(_page(1, 5)))
    _sync(sync_db, fake, repo_id)
    fake = FakeGitHub()
    fake.add(COMMITS, json_response(_page(4, 3)))  # 1-3 left the window / were rewritten
    result = _sync(sync_db, fake, repo_id)
    assert (result.inserted, result.updated) == (1, 2)  # 6 is new, 4 and 5 known
    assert [r["sha"] for r in _rows(sync_db, repo_id)] == [sha(n) for n in range(1, 7)]


def test_github_repository_must_match_the_local_row(sync_db: Database) -> None:
    repo_id = _add_repo(sync_db)
    fake = FakeGitHub()
    with pytest.raises(RepositoryMismatchError):
        _sync(sync_db, fake, repo_id, _repo(999, "someone", "else"))
    assert fake.requests == [] and _rows(sync_db) == []

    with pytest.raises(AppError) as info:
        _sync(sync_db, fake, repo_id + 1000)
    assert info.value.code == "REPOSITORY_NOT_FOUND"
