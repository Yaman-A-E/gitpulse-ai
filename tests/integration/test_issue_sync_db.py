"""Issue sync on the disposable test PostgreSQL (``pytest --gitpulse-db``).

WP-09; TEST_PLAN GH-F06, GH-F07, SYNC-12, DB-06, DB-07, DB-09, DB-12. GitHub is the fake;
every test starts and ends with empty issues/repositories tables.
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
from app.db.repositories.issue_store import upsert_issues
from app.db.session import Database
from app.integrations.github_models import GitHubRepository, normalize_issue
from app.services.issue_sync import IssueSyncResult, IssueSyncService
from app.services.sync_common import SyncOutcome
from tests.conftest import REPO_ROOT
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import (
    API,
    FakeGitHub,
    issue_payload,
    json_response,
    link_next,
    make_client,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
ISSUES = "/repos/octo-org/hello-world/issues"


def _repo(
    github_id: int = 1296269, owner: str = "octo-org", name: str = "hello-world"
) -> GitHubRepository:
    return GitHubRepository(
        github_id=github_id, owner=owner, name=name, full_name=f"{owner}/{name}",
        default_branch="main", html_url=f"https://github.com/{owner}/{name}", is_private=False,
    )  # fmt: skip


REPO = _repo()


@pytest.fixture(scope="module")
def issue_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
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
        for table in ("issues", "pull_requests", "commits", "sync_runs", "repositories"):
            session.execute(text(f"DELETE FROM {table}"))  # noqa: S608 - fixed table names


@pytest.fixture(autouse=True)
def clean(issue_db: Database) -> Iterator[None]:
    _wipe(issue_db)
    yield
    _wipe(issue_db)


def _add_repo(database: Database, repo: GitHubRepository = REPO) -> int:
    with database.session_scope() as session:
        return repository_store.upsert_repository(session, repo).repository.id


def _sync(
    database: Database, fake: FakeGitHub, repository_id: int, repo: GitHubRepository = REPO,
    *, now: datetime = NOW,
) -> IssueSyncResult:  # fmt: skip
    service = IssueSyncService(
        database=database, github=make_client(fake), max_issues=500, sync_days=90,
        clock=lambda: now,
    )  # fmt: skip
    return asyncio.run(service.sync(repository_id, repo))


def _rows(database: Database, repository_id: int) -> dict[int, dict[str, Any]]:
    with database.session_scope() as session:
        result = session.execute(
            text("SELECT * FROM issues WHERE repository_id = :r"), {"r": repository_id}
        )
        return {row.number: dict(row._mapping) for row in result}


def _closed(number: int, updated: str, **extra: Any) -> dict[str, Any]:
    return issue_payload(
        number, state="closed", created_at="2026-07-01T00:00:00Z", updated_at=updated,
        closed_at=updated, **extra,
    )  # fmt: skip


def _pr(number: int) -> dict[str, Any]:
    return issue_payload(
        number,
        html_url=f"https://github.com/octo-org/hello-world/pull/{number}",
        pull_request={"url": f"{API}/repos/octo-org/hello-world/pulls/{number}"},
    )


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# ------------------------------------------------------------------ GH-F06 / DB-09 / DB-06


def test_real_issues_are_stored_pull_requests_never_and_a_resync_adds_nothing(
    issue_db: Database,
) -> None:
    repo_id = _add_repo(issue_db)
    fake = FakeGitHub()
    fake.add(
        ISSUES,
        json_response([
            issue_payload(30, body=None),
            _pr(29),
            issue_payload(2, created_at="2025-03-01T00:00:00Z", updated_at="2025-04-01T00:00:00Z"),
        ]),
        state="open",
    )  # fmt: skip
    fake.add(
        ISSUES,
        json_response([_closed(20, "2026-11-10T00:00:00Z"), _pr(21)]),
        state="closed",
    )
    first = _sync(issue_db, fake, repo_id)
    assert (first.outcome, first.inserted, first.updated) == (SyncOutcome.COMPLETE, 3, 0)
    assert first.pull_requests_skipped == 2
    rows = _rows(issue_db, repo_id)
    assert set(rows) == {30, 2, 20}  # 29 and 21 are pull requests
    assert rows[30]["body"] is None and rows[30]["state"] == "open"
    assert rows[2]["state"] == "open"  # opened 2025, still open: not lost (FR-013)
    assert rows[20]["closed_at"] == _ts("2026-11-10T00:00:00Z") and rows[20]["state"] == "closed"
    assert rows[20]["html_url"] == "https://github.com/octo-org/hello-world/issues/20"
    assert rows[20]["github_id"] == 20_020

    second = _sync(issue_db, fake, repo_id, now=NOW + timedelta(hours=1))
    assert (second.inserted, second.updated) == (0, 3)
    assert len(_rows(issue_db, repo_id)) == 3
    assert all(
        r["synced_at"] == NOW + timedelta(hours=1) for r in _rows(issue_db, repo_id).values()
    )
    with issue_db.session_scope() as session:
        assert session.execute(text("SELECT count(*) FROM pull_requests")).scalar_one() == 0


# ------------------------------------------------------------------ GH-F07 / SYNC-12 / DB-12


def test_reopened_issue_gets_its_current_state(issue_db: Database) -> None:
    repo_id = _add_repo(issue_db)
    fake = FakeGitHub()
    fake.add(ISSUES, json_response([]), state="open")
    fake.add(ISSUES, json_response([_closed(5, "2026-11-01T00:00:00Z")]), state="closed")
    _sync(issue_db, fake, repo_id)
    assert _rows(issue_db, repo_id)[5]["closed_at"] is not None

    fake = FakeGitHub()
    reopened = issue_payload(
        5, created_at="2026-07-01T00:00:00Z", updated_at="2026-11-12T00:00:00Z", title="Again"
    )
    fake.add(ISSUES, json_response([reopened]), state="open")
    fake.add(ISSUES, json_response([]), state="closed")
    result = _sync(issue_db, fake, repo_id)
    assert (result.inserted, result.updated) == (0, 1)
    row = _rows(issue_db, repo_id)[5]
    assert (row["state"], row["closed_at"], row["title"]) == ("open", None, "Again")
    assert row["updated_at"] == _ts("2026-11-12T00:00:00Z")


def test_older_data_never_rolls_an_issue_back(issue_db: Database) -> None:
    repo_id = _add_repo(issue_db)
    newer = normalize_issue(_closed(7, "2026-11-15T00:00:00Z"), REPO.full_name)
    older = normalize_issue(
        issue_payload(7, created_at="2026-07-01T00:00:00Z", updated_at="2026-11-01T00:00:00Z"),
        REPO.full_name,
    )
    with issue_db.session_scope() as session:
        upsert_issues(session, repo_id, [newer], synced_at=NOW)
    with issue_db.session_scope() as session:
        result = upsert_issues(session, repo_id, [older], synced_at=NOW)
    assert (result.inserted, result.updated, result.unchanged_newer_in_db) == (0, 0, 1)
    assert _rows(issue_db, repo_id)[7]["state"] == "closed"

    with issue_db.session_scope() as session:  # same number twice in one batch: newest wins
        upsert_issues(session, repo_id, [older, newer], synced_at=NOW)
    assert _rows(issue_db, repo_id)[7]["state"] == "closed"


def test_same_number_in_two_repositories_stays_separate(issue_db: Database) -> None:
    """DB-07: issue #1 of one repository is not issue #1 of another."""
    other = _repo(42, "other", "fork")
    a_id, b_id = _add_repo(issue_db), _add_repo(issue_db, other)
    fake = FakeGitHub()
    fake.add(ISSUES, json_response([issue_payload(1)]), state="open")
    fake.add(ISSUES, json_response([]), state="closed")
    other_issue = issue_payload(1, html_url="https://github.com/other/fork/issues/1", id=99_001)
    fake.add("/repos/other/fork/issues", json_response([other_issue]), state="open")
    fake.add("/repos/other/fork/issues", json_response([]), state="closed")
    _sync(issue_db, fake, a_id)
    _sync(issue_db, fake, b_id, other)
    assert _rows(issue_db, a_id)[1]["github_id"] == 20_001
    assert _rows(issue_db, b_id)[1]["github_id"] == 99_001


def test_github_failure_on_a_later_page_keeps_earlier_pages(issue_db: Database) -> None:
    repo_id = _add_repo(issue_db)
    fake = FakeGitHub()
    nxt = f"{API}/repositories/1296269/issues?state=open&sort=created&direction=desc&per_page=100"
    fake.add(
        ISSUES,
        json_response(
            [issue_payload(n) for n in range(1, 101)], headers=link_next(f"{nxt}&page=2")
        ),
        state="open",
    )
    fake.add("/repositories/1296269/issues", httpx2.Response(503), page="2")
    result = _sync(issue_db, fake, repo_id)
    assert (result.outcome, result.error_code) == (SyncOutcome.PARTIAL, "GITHUB_UPSTREAM_ERROR")
    assert len(_rows(issue_db, repo_id)) == 100
