"""Overview metrics on the disposable test PostgreSQL (``pytest --gitpulse-db``).

WP-13; FR-028-FR-032, FR-039, TEST_PLAN UNIT-AN-01..08, API 07. A fixed data set with
records exactly on the period boundaries, merged and closed-unmerged pull requests, a
draft, closed and open issues, a second repository with the same numbers and a partial
sync is read through the real API.

Requirements also covered here: NFR-005.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.repositories import repository_store, sync_run_store
from app.db.repositories.commit_store import upsert_commits
from app.db.repositories.issue_store import upsert_issues
from app.db.repositories.pull_request_store import upsert_pull_requests
from app.db.session import Database
from app.domain.enums import SyncStatus
from app.integrations.github_models import (
    GitHubRepository,
    normalize_commit,
    normalize_issue,
    normalize_pull_request,
)
from app.main import create_app
from tests.conftest import REPO_ROOT, SettingsFactory
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import (
    FakeGitHub,
    commit_payload,
    issue_payload,
    make_client,
    pr_payload,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
PERIOD = {"date_from": "2026-11-02", "date_to": "2026-11-15"}  # Monday .. Sunday, 14 days


def _repo(github_id: int, owner: str, name: str) -> GitHubRepository:
    return GitHubRepository(
        github_id=github_id, owner=owner, name=name, full_name=f"{owner}/{name}",
        default_branch="main", html_url=f"https://github.com/{owner}/{name}", is_private=False,
    )  # fmt: skip


REPO = _repo(1296269, "octo-org", "hello-world")
OTHER = _repo(42, "other", "fork")


@pytest.fixture(scope="module")
def an_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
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
def clean(an_db: Database) -> Iterator[None]:
    _wipe(an_db)
    yield
    _wipe(an_db)


def _commit(n: int, when: str, repo: GitHubRepository = REPO) -> dict[str, Any]:
    payload = commit_payload(n, html_url=f"{repo.html_url}/commit/{n:040x}")
    payload["commit"]["committer"]["date"] = when
    payload["commit"]["author"]["date"] = when
    return payload


def _pr(n: int, *, created: str, merged: str | None = None, closed: str | None = None,
        state: str = "open", draft: bool = False) -> dict[str, Any]:  # fmt: skip
    return pr_payload(
        n, state=state, draft=draft, created_at=created, updated_at=merged or closed or created,
        closed_at=closed or merged, merged_at=merged,
    )  # fmt: skip


def _issue(n: int, *, created: str, closed: str | None = None) -> dict[str, Any]:
    return issue_payload(
        n, state="closed" if closed else "open", created_at=created,
        updated_at=closed or created, closed_at=closed,
    )  # fmt: skip


def _seed(
    database: Database,
    repo: GitHubRepository,
    *,
    commits: list[dict[str, Any]],
    prs: list[dict[str, Any]],
    issues: list[dict[str, Any]],
    status: SyncStatus | None = SyncStatus.SUCCESS,
) -> int:
    with database.session_scope() as session:
        repo_id = repository_store.upsert_repository(session, repo).repository.id
        upsert_commits(session, repo_id, [normalize_commit(c, repo.full_name) for c in commits],
                       synced_at=NOW)  # fmt: skip
        upsert_pull_requests(
            session, repo_id, [normalize_pull_request(p, repo.full_name) for p in prs],
            synced_at=NOW,
        )  # fmt: skip
        upsert_issues(session, repo_id, [normalize_issue(i, repo.full_name) for i in issues],
                      synced_at=NOW)  # fmt: skip
        if status is None:
            return repo_id
        run = sync_run_store.create_queued(session, repo_id, now=NOW, checkpoint={})
        sync_run_store.mark_running(session, run.id, now=NOW, stage="commits", checkpoint={})
        partial = status is SyncStatus.PARTIAL
        usable = status is not SyncStatus.FAILED
        sync_run_store.finish_run(
            session, run.id, status=status, now=NOW, counts={}, checkpoint={},
            is_partial=partial, error_code=None if status is SyncStatus.SUCCESS else "X",
            data_cutoff_at=NOW if usable else None,
        )  # fmt: skip
        if not usable:
            return repo_id
        sync_run_store.save_coverage(
            session, repo_id,
            completeness={
                "window_from": "2026-08-23T00:00:00Z", "window_to": "2026-11-20T12:00:00Z",
                "default_branch_only": True, "partial": partial,
                "missing_sections": ["pull_requests"] if partial else [],
                "caps": {"commits": 1000, "pull_requests": 500, "issues": 500},
                "sync_run_id": run.id, "notes": ["pull_requests_failed"] if partial else [],
            },
            last_successful_sync_at=None if partial else NOW,
        )  # fmt: skip
    return repo_id


def _standard(database: Database, repo: GitHubRepository = REPO) -> int:
    commits = [
        _commit(1, "2026-11-01T23:59:59Z"),  # day before the period
        _commit(2, "2026-11-02T00:00:00Z"),  # first instant: counted
        _commit(3, "2026-11-02T10:00:00+03:00"),  # 07:00Z, same day
        _commit(4, "2026-11-09T12:00:00Z"),
        _commit(5, "2026-11-15T23:59:59Z"),  # last second: counted
        _commit(6, "2026-11-16T00:00:00Z"),  # first instant after: not counted
        _commit(7, "2026-11-03T00:30:00+03:00"),  # = 2026-11-02T21:30Z
    ]
    prs = [
        # 1: 48 h and 2: 6 h to merge
        _pr(1, created="2026-11-01T00:00:00Z", merged="2026-11-03T00:00:00Z", state="closed"),
        _pr(2, created="2026-11-10T00:00:00Z", merged="2026-11-10T06:00:00Z", state="closed"),
        _pr(3, created="2026-11-04T00:00:00Z", closed="2026-11-05T00:00:00Z", state="closed"),
        _pr(4, created="2026-10-01T00:00:00Z", merged="2026-11-16T00:00:00Z", state="closed"),
        _pr(5, created="2026-11-12T00:00:00Z", draft=True),
        _pr(6, created="2026-06-01T00:00:00Z"),
    ]
    issues = [
        _issue(10, created="2026-10-01T00:00:00Z", closed="2026-11-15T23:00:00Z"),
        _issue(11, created="2026-10-01T00:00:00Z", closed="2026-11-01T23:00:00Z"),
        _issue(12, created="2026-10-01T00:00:00Z"),
    ]
    return _seed(database, repo, commits=commits, prs=prs, issues=issues)


@pytest.fixture
def api(an_db: Database, make_settings: SettingsFactory) -> Iterator[TestClient]:
    app = create_app(
        settings=make_settings(), database=an_db, github_client=make_client(FakeGitHub())
    )
    with TestClient(app) as client:
        yield client


# ------------------------------------------------------------------ FR-028..031


def test_counts_follow_the_documented_fields_and_utc_boundaries(
    an_db: Database, api: TestClient
) -> None:
    repo_id = _standard(an_db)
    response = api.get(f"/api/repositories/{repo_id}/overview", params=PERIOD)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["repository_id"] == repo_id
    assert body["period"] == {**PERIOD, "timezone": "UTC"}
    assert body["metrics"] == {
        "commit_count": 5,  # 2, 3, 4, 5, 7 (1 before, 6 after the period)
        "merged_pr_count": 2,  # 1 and 2; 3 closed unmerged, 4 merged after the period
        "closed_issue_count": 1,  # 10; 11 closed the day before
        "open_pr_count_current": 2,  # 5 (draft) and 6, current state
        "open_issue_count_current": 1,
        "mean_pr_merge_hours": 27.0,  # (48 + 6) / 2
        "mean_pr_merge_sample_size": 2,
    }
    assert body["activity"] == [
        {"bucket_start": "2026-11-02", "commit_count": 3},
        {"bucket_start": "2026-11-09", "commit_count": 2},
    ]
    coverage = body["coverage"]
    assert (coverage["data_partial"], coverage["sync_status"], coverage["notes"]) == (
        False, "success", [],
    )  # fmt: skip
    assert coverage["data_cutoff_at"] == "2026-11-20T12:00:00Z"


def test_daily_buckets_include_empty_days(an_db: Database, api: TestClient) -> None:
    repo_id = _standard(an_db)
    body = api.get(
        f"/api/repositories/{repo_id}/overview",
        params={"date_from": "2026-11-01", "date_to": "2026-11-04", "interval": "day"},
    ).json()
    assert body["activity"] == [
        {"bucket_start": "2026-11-01", "commit_count": 1},
        {"bucket_start": "2026-11-02", "commit_count": 3},
        {"bucket_start": "2026-11-03", "commit_count": 0},
        {"bucket_start": "2026-11-04", "commit_count": 0},
    ]


def test_same_data_gives_the_same_answer(an_db: Database, api: TestClient) -> None:
    """UNIT-AN-01 / AN-08: re-running a sync (same SHAs) and asking twice changes nothing."""
    repo_id = _standard(an_db)
    first = api.get(f"/api/repositories/{repo_id}/overview", params=PERIOD).json()
    _standard(an_db)  # the same records stored again
    second = api.get(f"/api/repositories/{repo_id}/overview", params=PERIOD).json()
    assert first["metrics"] == second["metrics"] and first["activity"] == second["activity"]


def test_no_merge_gives_no_average(an_db: Database, api: TestClient) -> None:
    prs = [_pr(3, created="2026-11-04T00:00:00Z", closed="2026-11-05T00:00:00Z", state="closed")]
    repo_id = _seed(an_db, REPO, commits=[], prs=prs, issues=[])
    metrics = api.get(f"/api/repositories/{repo_id}/overview", params=PERIOD).json()["metrics"]
    assert (metrics["merged_pr_count"], metrics["mean_pr_merge_hours"]) == (0, None)
    assert metrics["mean_pr_merge_sample_size"] == 0
    assert metrics["commit_count"] == 0


def test_another_repository_with_the_same_numbers_is_not_counted(
    an_db: Database, api: TestClient
) -> None:
    repo_id = _standard(an_db)
    other_prs = [pr_payload(1, html_url="https://github.com/other/fork/pull/1", id=99_001,
                            state="closed", created_at="2026-11-02T00:00:00Z",
                            updated_at="2026-11-03T00:00:00Z", closed_at="2026-11-03T00:00:00Z",
                            merged_at="2026-11-03T00:00:00Z")]  # fmt: skip
    other_issues = [issue_payload(10, html_url="https://github.com/other/fork/issues/10",
                                  id=99_010)]  # fmt: skip
    _seed(an_db, OTHER, commits=[_commit(99, "2026-11-05T00:00:00Z", OTHER)], prs=other_prs,
          issues=other_issues)  # fmt: skip
    metrics = api.get(f"/api/repositories/{repo_id}/overview", params=PERIOD).json()["metrics"]
    assert (metrics["commit_count"], metrics["merged_pr_count"]) == (5, 2)
    assert metrics["open_issue_count_current"] == 1


# ------------------------------------------------------------------ FR-039 / coverage


def test_partial_sync_is_visible(an_db: Database, api: TestClient) -> None:
    repo_id = _seed(an_db, REPO, commits=[], prs=[], issues=[], status=SyncStatus.PARTIAL)
    coverage = api.get(f"/api/repositories/{repo_id}/overview", params=PERIOD).json()["coverage"]
    assert coverage["data_partial"] is True
    assert coverage["sync_status"] == "partial"
    assert coverage["missing_sections"] == ["pull_requests"]
    assert coverage["notes"] == ["pull_requests_failed"]
    assert coverage["last_successful_sync_at"] is None


def test_period_before_the_synced_window_is_flagged(an_db: Database, api: TestClient) -> None:
    repo_id = _standard(an_db)
    body = api.get(
        f"/api/repositories/{repo_id}/overview",
        params={"date_from": "2026-08-01", "date_to": "2026-11-15"},
    ).json()
    assert body["coverage"]["data_partial"] is True
    assert body["coverage"]["notes"] == ["requested_period_outside_sync_window"]


def test_default_period_is_used_without_dates(an_db: Database, api: TestClient) -> None:
    repo_id = _standard(an_db)
    body = api.get(f"/api/repositories/{repo_id}/overview").json()
    today = datetime.now(UTC).date()
    assert body["period"]["date_to"] == today.isoformat()
    assert body["activity"][0]["bucket_start"] <= body["period"]["date_from"]


# ------------------------------------------------------------------ no data / not found


def test_never_synced_repository_is_409_no_sync_data(an_db: Database, api: TestClient) -> None:
    repo_id = _seed(an_db, REPO, commits=[], prs=[], issues=[], status=None)
    response = api.get(f"/api/repositories/{repo_id}/overview", params=PERIOD)
    assert (response.status_code, response.json()["code"]) == (409, "NO_SYNC_DATA")


def test_only_failed_syncs_is_409(an_db: Database, api: TestClient) -> None:
    repo_id = _seed(an_db, REPO, commits=[], prs=[], issues=[], status=SyncStatus.FAILED)
    response = api.get(f"/api/repositories/{repo_id}/overview", params=PERIOD)
    assert (response.status_code, response.json()["code"]) == (409, "NO_SYNC_DATA")


def test_unknown_repository_is_404(api: TestClient) -> None:
    response = api.get("/api/repositories/424242/overview", params=PERIOD)
    assert (response.status_code, response.json()["code"]) == (404, "REPOSITORY_NOT_FOUND")
