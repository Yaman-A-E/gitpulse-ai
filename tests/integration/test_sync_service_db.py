"""Sync orchestration on the disposable test PostgreSQL (``pytest --gitpulse-db``).

WP-10; TEST_PLAN SYNC-07, SYNC-08, SYNC-09, SYNC-14, SYNC-15 and the state machine test
(queued -> running -> success|partial|failed; queued|running -> interrupted). GitHub is
the fake; every test starts and ends with empty tables.

Requirements also covered here: AT-02, FR-022.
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
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.db.repositories import repository_store, sync_run_store
from app.db.session import Database
from app.domain.enums import SyncStatus
from app.integrations.github_models import GitHubRepository
from app.main import create_app
from app.services.sync_service import SyncLimits, SyncRunner, SyncService
from tests.conftest import REPO_ROOT, SettingsFactory
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import (
    API,
    FakeGitHub,
    commit_payload,
    issue_payload,
    json_response,
    link_next,
    make_client,
    pr_payload,
    repo_payload,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)  # window 2026-08-23T00:00Z .. NOW
BASE = "/repos/octo-org/hello-world"
LIMITS = SyncLimits(max_commits=1000, max_pull_requests=500, max_issues=500, sync_days=90)
RATE_LIMITED = json_response({"message": "rate limit"}, 403, {"x-ratelimit-remaining": "0"})

REPO = GitHubRepository(
    github_id=1296269, owner="octo-org", name="hello-world", full_name="octo-org/hello-world",
    default_branch="main", html_url="https://github.com/octo-org/hello-world", is_private=False,
)  # fmt: skip


@pytest.fixture(scope="module")
def sync_service_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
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
        for table in ("issue_pr_links", "pr_commit_links", "issues", "pull_requests", "commits",
                      "sync_runs", "repositories"):  # fmt: skip
            session.execute(text(f"DELETE FROM {table}"))  # noqa: S608 - fixed table names


@pytest.fixture(autouse=True)
def clean(sync_service_db: Database) -> Iterator[None]:
    _wipe(sync_service_db)
    yield
    _wipe(sync_service_db)


def _add_repo(database: Database, repo: GitHubRepository = REPO) -> int:
    with database.session_scope() as session:
        return repository_store.upsert_repository(session, repo).repository.id


def _service(
    database: Database, fake: FakeGitHub, *, now: datetime = NOW, limits: SyncLimits = LIMITS
) -> SyncService:
    return SyncService(
        database=database, github=make_client(fake), limits=limits, clock=lambda: now
    )


def _github(
    *,
    commits: Any = None,
    open_prs: Any = None,
    closed_prs: Any = None,
    open_issues: Any = None,
    closed_issues: Any = None,
    repo: dict[str, Any] | None = None,
) -> FakeGitHub:
    fake = FakeGitHub()
    fake.add(BASE, json_response(repo or repo_payload()))
    fake.add(f"{BASE}/commits", commits or json_response([commit_payload(1), commit_payload(2)]))
    fake.add(f"{BASE}/pulls", open_prs or json_response([pr_payload(5)]), state="open")
    fake.add(
        f"{BASE}/pulls",
        closed_prs
        or json_response([
            pr_payload(4, state="closed", created_at="2026-10-01T00:00:00Z",
                       updated_at="2026-11-05T00:00:00Z", closed_at="2026-11-05T00:00:00Z",
                       merged_at="2026-11-05T00:00:00Z"),
        ]),
        state="closed",
    )  # fmt: skip
    fake.add(f"{BASE}/issues", open_issues or json_response([issue_payload(7)]), state="open")
    fake.add(f"{BASE}/issues", closed_issues or json_response([]), state="closed")
    # relations: every pull request has one commit; issues have no GitHub link
    for number in range(1, 300):
        fake.add(f"{BASE}/pulls/{number}/commits", json_response([commit_payload(number)]))
        fake.add(f"{BASE}/issues/{number}/timeline", json_response([]))
    return fake


def _run_once(service: SyncService, repository_id: int) -> tuple[int, SyncStatus | None]:
    queued = service.enqueue(repository_id, owned_run_ids=())
    return queued.id, asyncio.run(service.run(queued.id))


def _run_row(database: Database, run_id: int) -> dict[str, Any]:
    with database.session_scope() as session:
        row = session.execute(text("SELECT * FROM sync_runs WHERE id = :i"), {"i": run_id}).one()
        return dict(row._mapping)


def _repo_row(database: Database, repository_id: int) -> dict[str, Any]:
    with database.session_scope() as session:
        row = session.execute(
            text("SELECT * FROM repositories WHERE id = :i"), {"i": repository_id}
        ).one()
        return dict(row._mapping)


def _count(database: Database, table: str) -> int:
    with database.session_scope() as session:
        return int(session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())  # noqa: S608


# ------------------------------------------------------------------ state machine / success


def test_successful_run_goes_queued_running_success_and_records_coverage(
    sync_service_db: Database,
) -> None:
    repo_id = _add_repo(sync_service_db)
    service = _service(sync_service_db, _github())
    queued = service.enqueue(repo_id, owned_run_ids=())
    assert (queued.status, queued.stage, queued.created_at) == ("queued", "queued", NOW)

    status = asyncio.run(service.run(queued.id))
    assert status is SyncStatus.SUCCESS
    run = _run_row(sync_service_db, queued.id)
    assert (run["status"], run["stage"], run["is_partial"], run["error_code"]) == (
        "success", "completed", False, None,
    )  # fmt: skip
    assert run["started_at"] == NOW and run["finished_at"] == NOW
    assert run["data_cutoff_at"] == NOW
    assert run["counts_json"] == {"commits_processed": 2, "prs_processed": 2, "issues_processed": 1}
    sections = run["checkpoint_json"]["sections"]
    assert {k: v["outcome"] for k, v in sections.items()} == {
        "commits": "complete", "pull_requests": "complete", "issues": "complete",
        "relations": "complete",
    }  # fmt: skip
    assert sections["relations"]["processed"] == 3  # PRs 5 and 4, issue 7
    assert run["checkpoint_json"]["window_start"] == "2026-08-23T00:00:00Z"

    repo = _repo_row(sync_service_db, repo_id)
    assert repo["last_successful_sync_at"] == NOW
    assert repo["sync_completeness"] == {
        "window_from": "2026-08-23T00:00:00Z",
        "window_to": "2026-11-20T12:00:00Z",
        "default_branch_only": True,
        "partial": False,
        "missing_sections": [],
        "caps": {"commits": 1000, "pull_requests": 500, "issues": 500},
        "sync_run_id": queued.id,
        "notes": [],
    }
    assert (_count(sync_service_db, "commits"), _count(sync_service_db, "pull_requests")) == (2, 2)
    assert _count(sync_service_db, "issues") == 1
    assert _count(sync_service_db, "pr_commit_links") == 2


def test_progress_is_visible_while_the_run_is_running(sync_service_db: Database) -> None:
    """FR-024: stage and counts are recorded during the run, not only at the end."""
    repo_id = _add_repo(sync_service_db)
    seen: list[dict[str, Any]] = []

    def open_prs(request: httpx2.Request) -> httpx2.Response:
        with sync_service_db.session_scope() as session:
            row = session.execute(text("SELECT status, stage, counts_json FROM sync_runs")).one()
            seen.append(dict(row._mapping))
        return json_response([])

    _, status = _run_once(_service(sync_service_db, _github(open_prs=open_prs)), repo_id)
    assert status is SyncStatus.SUCCESS
    assert seen == [
        {
            "status": "running",
            "stage": "pull_requests",
            "counts_json": {"commits_processed": 2, "prs_processed": 0, "issues_processed": 0},
        }
    ]


# ------------------------------------------------------------------ SYNC-07 / SYNC-14 / FR-025


def test_one_failed_section_makes_the_run_partial_and_later_sections_still_run(
    sync_service_db: Database,
) -> None:
    repo_id = _add_repo(sync_service_db)
    _, first = _run_once(_service(sync_service_db, _github()), repo_id)
    assert first is SyncStatus.SUCCESS

    later = NOW + timedelta(days=1)
    fake = _github(open_prs=httpx2.Response(503))
    run_id, status = _run_once(_service(sync_service_db, fake, now=later), repo_id)
    assert status is SyncStatus.PARTIAL
    run = _run_row(sync_service_db, run_id)
    assert (run["is_partial"], run["error_code"]) == (True, "GITHUB_UPSTREAM_ERROR")
    assert run["data_cutoff_at"] == later
    assert run["checkpoint_json"]["sections"]["issues"]["outcome"] == "complete"
    assert run["checkpoint_json"]["partial_reason"] == "github_error"
    repo = _repo_row(sync_service_db, repo_id)
    assert repo["sync_completeness"]["missing_sections"] == ["pull_requests"]
    assert repo["sync_completeness"]["partial"] is True
    assert "pull_requests_failed" in repo["sync_completeness"]["notes"]
    assert repo["last_successful_sync_at"] == NOW  # not moved by a partial run
    assert _count(sync_service_db, "pull_requests") == 2  # earlier data kept


def test_reaching_a_cap_is_partial_without_an_error(sync_service_db: Database) -> None:
    repo_id = _add_repo(sync_service_db)
    fake = _github(commits=json_response([commit_payload(n) for n in range(1, 6)]))
    limits = SyncLimits(max_commits=3, max_pull_requests=500, max_issues=500, sync_days=90)
    run_id, status = _run_once(_service(sync_service_db, fake, limits=limits), repo_id)
    assert status is SyncStatus.PARTIAL
    run = _run_row(sync_service_db, run_id)
    assert (run["error_code"], run["checkpoint_json"]["partial_reason"]) == (None, "cap_reached")
    completeness = _repo_row(sync_service_db, repo_id)["sync_completeness"]
    assert completeness["notes"] == ["commits_cap_reached"]
    assert completeness["caps"]["commits"] == 3
    assert completeness["missing_sections"] == ["commits"]


def test_rate_limit_stops_the_remaining_sections_and_a_run_without_data_fails(
    sync_service_db: Database,
) -> None:
    repo_id = _add_repo(sync_service_db)
    _run_once(_service(sync_service_db, _github()), repo_id)
    coverage_before = _repo_row(sync_service_db, repo_id)["sync_completeness"]

    fake = _github(commits=RATE_LIMITED)
    run_id, status = _run_once(_service(sync_service_db, fake, now=NOW + timedelta(1)), repo_id)
    assert status is SyncStatus.FAILED
    run = _run_row(sync_service_db, run_id)
    assert (run["error_code"], run["is_partial"], run["data_cutoff_at"]) == (
        "GITHUB_RATE_LIMITED", False, None,
    )  # fmt: skip
    outcomes = {k: v["outcome"] for k, v in run["checkpoint_json"]["sections"].items()}
    assert outcomes == {
        "commits": "failed", "pull_requests": "skipped", "issues": "skipped",
        "relations": "skipped",
    }  # fmt: skip
    assert not [r for r in fake.requests if "/pulls" in r.url.path or "/issues" in r.url.path]
    repo = _repo_row(sync_service_db, repo_id)
    assert repo["sync_completeness"] == coverage_before  # failed run keeps old coverage
    assert repo["last_successful_sync_at"] == NOW
    assert _count(sync_service_db, "commits") == 2


def test_unavailable_repository_metadata_fails_before_any_section(
    sync_service_db: Database,
) -> None:
    repo_id = _add_repo(sync_service_db)
    fake = FakeGitHub()
    fake.add(BASE, json_response({"message": "Not Found"}, 404))
    run_id, status = _run_once(_service(sync_service_db, fake), repo_id)
    assert status is SyncStatus.FAILED
    run = _run_row(sync_service_db, run_id)
    assert (run["error_code"], run["stage"]) == ("GITHUB_REPOSITORY_UNAVAILABLE", "completed")
    assert len(fake.requests) == 1


def test_a_different_repository_behind_the_same_name_is_refused(
    sync_service_db: Database,
) -> None:
    repo_id = _add_repo(sync_service_db)
    fake = _github(repo=repo_payload(id=999_999))
    run_id, status = _run_once(_service(sync_service_db, fake), repo_id)
    assert status is SyncStatus.FAILED
    assert _run_row(sync_service_db, run_id)["error_code"] == "REPOSITORY_MISMATCH"
    assert _count(sync_service_db, "commits") == 0
    assert _repo_row(sync_service_db, repo_id)["github_id"] == 1296269


def test_metadata_is_refreshed_from_github(sync_service_db: Database) -> None:
    repo_id = _add_repo(sync_service_db)
    _run_once(
        _service(sync_service_db, _github(repo=repo_payload(default_branch="trunk"))), repo_id
    )
    assert _repo_row(sync_service_db, repo_id)["default_branch"] == "trunk"


# ------------------------------------------------------------------ SYNC-08 / FR-023


def test_second_sync_while_one_is_active_is_refused(sync_service_db: Database) -> None:
    repo_id = _add_repo(sync_service_db)
    service = _service(sync_service_db, _github())
    first = service.enqueue(repo_id, owned_run_ids=())
    with pytest.raises(AppError) as caught:
        service.enqueue(repo_id, owned_run_ids={first.id})
    error = caught.value
    assert (error.status_code, error.code) == (409, "SYNC_ALREADY_ACTIVE")
    assert error.details == {"sync_run_id": first.id}
    assert _count(sync_service_db, "sync_runs") == 1


def test_database_index_allows_only_one_active_run_per_repository(
    sync_service_db: Database,
) -> None:
    repo_id = _add_repo(sync_service_db)
    with sync_service_db.session_scope() as session:
        sync_run_store.create_queued(session, repo_id, now=NOW, checkpoint={})
    with pytest.raises(IntegrityError), sync_service_db.session_scope() as session:
        sync_run_store.create_queued(session, repo_id, now=NOW, checkpoint={})


def test_unknown_repository_is_404(sync_service_db: Database) -> None:
    service = _service(sync_service_db, _github())
    with pytest.raises(AppError) as caught:
        service.enqueue(424242, owned_run_ids=())
    assert (caught.value.status_code, caught.value.code) == (404, "REPOSITORY_NOT_FOUND")


# ------------------------------------------------------------------ SYNC-09 / FR-026


def test_runs_left_active_by_a_stopped_process_become_interrupted(
    sync_service_db: Database,
) -> None:
    a_id = _add_repo(sync_service_db)
    b_id = _add_repo(sync_service_db, GitHubRepository(
        github_id=42, owner="other", name="fork", full_name="other/fork", default_branch="main",
        html_url="https://github.com/other/fork", is_private=False,
    ))  # fmt: skip
    with sync_service_db.session_scope() as session:
        queued = sync_run_store.create_queued(session, a_id, now=NOW, checkpoint={}).id
        running = sync_run_store.create_queued(session, b_id, now=NOW, checkpoint={}).id
        sync_run_store.mark_running(session, running, now=NOW, stage="pull_requests",
                                    checkpoint={})  # fmt: skip

    later = NOW + timedelta(minutes=5)
    ids = _service(sync_service_db, _github(), now=later).recover_orphans()
    assert ids == sorted([queued, running])
    q, r = _run_row(sync_service_db, queued), _run_row(sync_service_db, running)
    assert (q["status"], q["is_partial"], q["error_code"]) == (
        "interrupted",
        False,
        "SYNC_INTERRUPTED",
    )
    assert (r["status"], r["is_partial"], r["stage"]) == ("interrupted", True, "pull_requests")
    assert q["finished_at"] == later and r["finished_at"] == later

    # a new run can be started afterwards
    _, status = _run_once(_service(sync_service_db, _github()), a_id)
    assert status is SyncStatus.SUCCESS


def test_a_leftover_active_run_does_not_block_a_new_sync(sync_service_db: Database) -> None:
    """If start-up recovery could not run, the next sync request interrupts the leftover."""
    repo_id = _add_repo(sync_service_db)
    with sync_service_db.session_scope() as session:
        stale = sync_run_store.create_queued(session, repo_id, now=NOW, checkpoint={}).id
    service = _service(sync_service_db, _github(), now=NOW + timedelta(hours=1))
    fresh = service.enqueue(repo_id, owned_run_ids=())
    assert fresh.id != stale
    assert _run_row(sync_service_db, stale)["status"] == "interrupted"


def test_a_run_ended_elsewhere_is_not_executed(sync_service_db: Database) -> None:
    repo_id = _add_repo(sync_service_db)
    fake = _github()
    service = _service(sync_service_db, fake)
    queued = service.enqueue(repo_id, owned_run_ids=())
    assert service.interrupt(queued.id) is True
    assert asyncio.run(service.run(queued.id)) is None
    assert fake.requests == []
    assert _run_row(sync_service_db, queued.id)["status"] == "interrupted"


def test_only_allowed_transitions_change_a_run(sync_service_db: Database) -> None:
    repo_id = _add_repo(sync_service_db)
    with sync_service_db.session_scope() as session:
        run_id = sync_run_store.create_queued(session, repo_id, now=NOW, checkpoint={}).id
        # queued -> success is not allowed (must be running first)
        assert not sync_run_store.finish_run(
            session, run_id, status=SyncStatus.SUCCESS, now=NOW, counts={}, checkpoint={},
            is_partial=False, error_code=None, data_cutoff_at=NOW,
        )  # fmt: skip
        assert sync_run_store.mark_running(session, run_id, now=NOW, stage="commits", checkpoint={})
        assert not sync_run_store.mark_running(
            session, run_id, now=NOW, stage="commits", checkpoint={}
        )
        with pytest.raises(ValueError, match="success, partial or failed"):
            sync_run_store.finish_run(
                session, run_id, status=SyncStatus.INTERRUPTED, now=NOW, counts={},
                checkpoint={}, is_partial=False, error_code=None, data_cutoff_at=None,
            )  # fmt: skip
        assert sync_run_store.finish_run(
            session, run_id, status=SyncStatus.FAILED, now=NOW - timedelta(days=1), counts={},
            checkpoint={}, is_partial=False, error_code="X", data_cutoff_at=None,
        )  # fmt: skip
        # a finished run cannot be interrupted or restarted
        assert sync_run_store.interrupt_active(session, now=NOW, error_code="X") == []
        assert not sync_run_store.mark_running(
            session, run_id, now=NOW, stage="commits", checkpoint={}
        )
    row = _run_row(sync_service_db, run_id)
    assert row["status"] == "failed"
    assert row["finished_at"] == NOW  # never before created_at/started_at


# ------------------------------------------------------------------ SYNC-15


def test_failure_then_success_keeps_history_and_ties_counts_to_each_run(
    sync_service_db: Database,
) -> None:
    repo_id = _add_repo(sync_service_db)
    failed_id, failed = _run_once(_service(sync_service_db, _github(commits=RATE_LIMITED)), repo_id)
    ok_id, ok = _run_once(_service(sync_service_db, _github(), now=NOW + timedelta(1)), repo_id)
    assert (failed, ok) == (SyncStatus.FAILED, SyncStatus.SUCCESS)
    assert _run_row(sync_service_db, failed_id)["counts_json"]["commits_processed"] == 0
    assert _run_row(sync_service_db, ok_id)["counts_json"]["commits_processed"] == 2
    assert _count(sync_service_db, "sync_runs") == 2
    with sync_service_db.session_scope() as session:
        latest = repository_store.latest_sync_runs(session, [repo_id])[repo_id]
        assert latest.id == ok_id


# ------------------------------------------------------------------ runner (FR-021 / FR-027)


def test_runner_executes_runs_in_the_background_one_at_a_time(
    sync_service_db: Database,
) -> None:
    a_id = _add_repo(sync_service_db)
    b_id = _add_repo(sync_service_db, GitHubRepository(
        github_id=42, owner="other", name="fork", full_name="other/fork", default_branch="main",
        html_url="https://github.com/other/fork", is_private=False,
    ))  # fmt: skip
    fake = _github()
    other = "/repos/other/fork"
    other_repo = repo_payload(
        id=42,
        name="fork",
        full_name="other/fork",
        owner={"login": "other", "id": 3},
        html_url="https://github.com/other/fork",
    )
    fake.add(other, json_response(other_repo))
    fake.add(f"{other}/commits", json_response([]))
    for kind in ("pulls", "issues"):
        fake.add(f"{other}/{kind}", json_response([]))
    active_paths: list[int] = []

    async def scenario() -> list[Any]:
        runner = SyncRunner(_service(sync_service_db, fake))
        first = await runner.start(a_id)
        second = await runner.start(b_id)
        assert first.status == second.status == "queued"  # returned before any GitHub call
        with pytest.raises(AppError) as caught:
            await runner.start(a_id)
        assert caught.value.code == "SYNC_ALREADY_ACTIVE"
        active_paths.append(len(runner.active_run_ids))
        await runner.wait_idle()
        await runner.aclose()
        return [first.id, second.id]

    first_id, second_id = asyncio.run(scenario())
    assert active_paths == [2]
    a, b = _run_row(sync_service_db, first_id), _run_row(sync_service_db, second_id)
    assert (a["status"], b["status"]) == ("success", "success")
    assert a["finished_at"] <= b["started_at"]  # one sync at a time
    repo_calls = [r.url.path for r in fake.requests if r.url.path in (BASE, other)]
    assert repo_calls == [BASE, other]


def test_runner_shutdown_interrupts_the_running_sync(sync_service_db: Database) -> None:
    repo_id = _add_repo(sync_service_db)
    reached = asyncio.Event()

    fake = _github()
    service = _service(sync_service_db, fake)
    original = service._run_section

    async def blocking_section(*args: Any, **kwargs: Any) -> Any:
        reached.set()
        await asyncio.sleep(3600)
        return await original(*args, **kwargs)  # pragma: no cover

    service._run_section = blocking_section  # type: ignore[method-assign]

    async def scenario() -> int:
        runner = SyncRunner(service)
        queued = await runner.start(repo_id)
        await asyncio.wait_for(reached.wait(), timeout=10)
        await runner.aclose()
        with pytest.raises(RuntimeError, match="closed"):
            await runner.start(repo_id)
        return queued.id

    run_id = asyncio.run(scenario())
    row = _run_row(sync_service_db, run_id)
    assert (row["status"], row["is_partial"], row["error_code"]) == (
        "interrupted", True, "SYNC_INTERRUPTED",
    )  # fmt: skip
    assert row["stage"] == "commits"
    assert row["finished_at"] is not None


def test_runner_recovery_skips_its_own_runs(sync_service_db: Database) -> None:
    repo_id = _add_repo(sync_service_db)
    with sync_service_db.session_scope() as session:
        stale = sync_run_store.create_queued(session, repo_id, now=NOW, checkpoint={}).id

    async def scenario() -> list[int]:
        runner = SyncRunner(_service(sync_service_db, _github()))
        recovered = await runner.recover()
        await runner.aclose()
        return recovered

    assert asyncio.run(scenario()) == [stale]


def test_counts_add_up_over_pages_and_both_reads(sync_service_db: Database) -> None:
    repo_id = _add_repo(sync_service_db)
    nxt = f"{API}/repositories/1296269/pulls?state=open&sort=created&direction=desc&per_page=100"
    open_prs = json_response(
        [pr_payload(n) for n in range(10, 110)], headers=link_next(f"{nxt}&page=2")
    )
    fake = _github(open_prs=open_prs)
    fake.add("/repositories/1296269/pulls", json_response([pr_payload(200)]), page="2")
    run_id, status = _run_once(_service(sync_service_db, fake), repo_id)
    assert status is SyncStatus.SUCCESS
    assert _run_row(sync_service_db, run_id)["counts_json"]["prs_processed"] == 102


def test_unexpected_error_fails_the_run_and_keeps_stored_data(sync_service_db: Database) -> None:
    repo_id = _add_repo(sync_service_db)
    service = _service(sync_service_db, _github())
    original = service._run_section

    async def crash_in_issues(state: Any, stage: Any, *args: Any) -> Any:
        if stage.value == "issues":
            raise RuntimeError("boom")
        return await original(state, stage, *args)

    service._run_section = crash_in_issues  # type: ignore[method-assign,assignment]
    run_id, status = _run_once(service, repo_id)
    assert status is SyncStatus.FAILED
    row = _run_row(sync_service_db, run_id)
    assert (row["status"], row["error_code"]) == ("failed", "INTERNAL_ERROR")
    assert row["counts_json"]["commits_processed"] == 2
    assert _count(sync_service_db, "commits") == 2  # nothing deleted


def test_app_startup_interrupts_leftover_runs_and_shutdown_closes_the_runner(
    sync_service_db: Database, make_settings: SettingsFactory
) -> None:
    repo_id = _add_repo(sync_service_db)
    with sync_service_db.session_scope() as session:
        stale = sync_run_store.create_queued(session, repo_id, now=NOW, checkpoint={}).id
    app = create_app(
        settings=make_settings(), database=sync_service_db, github_client=make_client(FakeGitHub())
    )
    with TestClient(app):
        assert isinstance(app.state.sync_runner, SyncRunner)
        assert _run_row(sync_service_db, stale)["status"] == "interrupted"
    assert app.state.sync_runner is None
