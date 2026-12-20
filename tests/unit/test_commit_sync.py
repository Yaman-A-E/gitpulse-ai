"""Commit sync without a database (WP-07): window, page stream and outcome rules.

Requirements also covered here: FR-009, FR-010.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, cast

import httpx2
import pytest

from app.db.repositories.commit_store import CommitWriteResult
from app.db.session import Database
from app.integrations.github_models import GitHubCommit, GitHubRepository
from app.services.commit_sync import CommitSyncResult, CommitSyncService
from app.services.sync_common import SyncOutcome, sync_window
from tests.support.fake_github import (
    API,
    FULL,
    REPO_ID,
    WEB,
    FakeGitHub,
    commit_payload,
    json_response,
    link_next,
    make_client,
)

pytestmark = pytest.mark.unit

REPO = GitHubRepository(
    github_id=REPO_ID,
    owner="octo-org",
    name="hello-world",
    full_name=FULL,
    default_branch="main",
    html_url=WEB,
    is_private=False,
)
COMMITS = "/repos/octo-org/hello-world/commits"
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def _page(start: int, count: int) -> list[dict[str, Any]]:
    return [commit_payload(n) for n in range(start, start + count)]


def _next(page: int) -> dict[str, str]:
    return link_next(
        f"{API}/repositories/{REPO_ID}/commits?sha=main&since=2026-08-23T00%3A00%3A00Z"
        f"&until=2026-11-20T12%3A00%3A00Z&per_page=100&page={page}"
    )


def _next_plain(page: int) -> dict[str, str]:
    return link_next(f"{API}/repositories/{REPO_ID}/commits?sha=main&per_page=100&page={page}")


# ------------------------------------------------------------------ window


def test_window_is_the_api_default_period_in_utc_days() -> None:
    since, until = sync_window(NOW, 90)
    assert since == datetime(2026, 8, 23, tzinfo=UTC)
    assert (until - since).days == 89 and until == NOW
    assert (NOW.date() - since.date()).days + 1 == 90  # 90 calendar days, both ends included


def test_window_uses_the_utc_calendar_day() -> None:
    istanbul = timezone(timedelta(hours=3))
    local_after_midnight = datetime(2026, 11, 21, 1, 30, tzinfo=istanbul)  # 2026-11-20 22:30Z
    since, until = sync_window(local_after_midnight, 1)
    assert since == datetime(2026, 11, 20, tzinfo=UTC)
    assert until == datetime(2026, 11, 20, 22, 30, tzinfo=UTC) and until.tzinfo == UTC


@pytest.mark.parametrize(("now", "days"), [(datetime(2026, 11, 20), 90), (NOW, 0)])
def test_window_rejects_naive_time_or_empty_period(now: datetime, days: int) -> None:
    with pytest.raises(ValueError):
        sync_window(now, days)


# ------------------------------------------------------------------ page stream


def test_stream_yields_each_page_before_requesting_the_next() -> None:
    fake = FakeGitHub()
    fake.add(COMMITS, json_response(_page(1, 100), headers=_next_plain(2)))
    fake.add(f"/repositories/{REPO_ID}/commits", json_response(_page(101, 30)), page="2")
    client = make_client(fake)

    async def scenario() -> list[tuple[int, int]]:
        seen: list[tuple[int, int]] = []
        async with client:
            stream = client.stream_commits(REPO, max_items=1000)
            async for page in stream:
                seen.append((len(page), len(fake.requests)))  # requests made so far
            assert (stream.pages, stream.truncated) == (2, False)
        return seen

    assert run(scenario()) == [(100, 1), (30, 2)]


def test_stream_error_after_first_page_keeps_the_first_page() -> None:
    fake = FakeGitHub()
    fake.add(COMMITS, json_response(_page(1, 100), headers=_next_plain(2)))
    fake.add(f"/repositories/{REPO_ID}/commits", httpx2.Response(404), page="2")
    client = make_client(fake)

    async def scenario() -> list[int]:
        sizes: list[int] = []
        async with client:
            with pytest.raises(Exception) as info:
                async for page in client.stream_commits(REPO, max_items=1000):
                    sizes.append(len(page))
            assert getattr(info.value, "code", "") == "GITHUB_REPOSITORY_UNAVAILABLE"
        return sizes

    assert run(scenario()) == [100]


def test_stream_can_be_iterated_only_once() -> None:
    fake = FakeGitHub()
    fake.add(COMMITS, json_response([]))
    client = make_client(fake)

    async def scenario() -> None:
        async with client:
            stream = client.stream_commits(REPO, max_items=10)
            async for _ in stream:
                pass
            with pytest.raises(RuntimeError):
                async for _ in stream:
                    pass

    run(scenario())


# ------------------------------------------------------------------ service outcomes


class RecordingSync(CommitSyncService):
    """Real GitHub reading and outcome rules; the database steps are recorded instead."""

    def __init__(self, fake: FakeGitHub, **kwargs: Any) -> None:
        super().__init__(
            database=cast(Database, object()),
            github=make_client(fake),
            max_commits=kwargs.pop("max_commits", 1000),
            sync_days=90,
            clock=lambda: NOW,
        )
        self.pages: list[tuple[GitHubCommit, ...]] = []
        self.synced_at: list[datetime] = []

    def _check_repository(self, repository_id: int, repo: GitHubRepository) -> None:
        assert repository_id == 7 and repo is REPO

    def _write_page(
        self, repository_id: int, page: tuple[GitHubCommit, ...], synced_at: datetime
    ) -> CommitWriteResult:
        self.pages.append(page)
        self.synced_at.append(synced_at)
        return CommitWriteResult(inserted=len(page), updated=0, duplicates_in_batch=0)


def _sync(service: RecordingSync) -> CommitSyncResult:
    return run(service.sync(7, REPO))


def test_complete_sync_reads_the_window_and_stores_every_page() -> None:
    fake = FakeGitHub()
    fake.add(COMMITS, json_response(_page(1, 100), headers=_next(2)))
    fake.add(f"/repositories/{REPO_ID}/commits", json_response(_page(101, 50)), page="2")
    service = RecordingSync(fake)
    result = _sync(service)
    assert result.outcome is SyncOutcome.COMPLETE
    assert (result.pages, result.inserted, result.commits_processed) == (2, 150, 150)
    assert [len(p) for p in service.pages] == [100, 50]
    assert service.synced_at == [NOW, NOW]
    params = fake.requests[0].url.params
    assert (params["sha"], params["since"], params["until"]) == (
        "main",
        "2026-08-23T00:00:00Z",
        "2026-11-20T12:00:00Z",
    )
    assert (result.window_from, result.window_to) == (datetime(2026, 8, 23, tzinfo=UTC), NOW)


def test_commit_budget_makes_the_result_partial() -> None:
    fake = FakeGitHub()
    fake.add(COMMITS, json_response(_page(1, 100), headers=_next(2)))
    fake.add(f"/repositories/{REPO_ID}/commits", json_response(_page(101, 100)), page="2")
    service = RecordingSync(fake, max_commits=120)
    result = _sync(service)
    assert (result.outcome, result.cap_reached, result.inserted) == (
        SyncOutcome.PARTIAL,
        True,
        120,
    )


def test_github_failure_after_a_stored_page_is_partial() -> None:
    fake = FakeGitHub()
    fake.add(COMMITS, json_response(_page(1, 100), headers=_next(2)))
    fake.add(
        f"/repositories/{REPO_ID}/commits",
        json_response({"message": "rate limit"}, 403, {"x-ratelimit-remaining": "0"}),
        page="2",
    )
    service = RecordingSync(fake)
    result = _sync(service)
    assert result.outcome is SyncOutcome.PARTIAL
    assert (result.error_code, result.error_reason) == ("GITHUB_RATE_LIMITED", "primary")
    assert result.inserted == 100 and not result.cap_reached


def test_github_failure_before_anything_was_stored_is_failed() -> None:
    fake = FakeGitHub()
    fake.add(COMMITS, httpx2.Response(500))
    service = RecordingSync(fake)
    result = _sync(service)
    assert result.outcome is SyncOutcome.FAILED
    assert (result.error_code, result.inserted, service.pages) == ("GITHUB_UPSTREAM_ERROR", 0, [])


def test_empty_repository_is_a_complete_empty_sync() -> None:
    fake = FakeGitHub()
    fake.add(COMMITS, json_response({"message": "Git Repository is empty."}, 409))
    result = _sync(RecordingSync(fake))
    assert (result.outcome, result.repository_empty, result.inserted) == (
        SyncOutcome.COMPLETE,
        True,
        0,
    )


def test_rejected_commits_are_counted_not_stored() -> None:
    fake = FakeGitHub()
    bad = commit_payload(2, html_url="https://evil.example/commit/x")
    fake.add(COMMITS, json_response([commit_payload(1), bad]))
    service = RecordingSync(fake)
    result = _sync(service)
    assert result.outcome is SyncOutcome.COMPLETE
    assert dict(result.rejected) == {"untrusted_html_url": 1}
    assert [c.sha for page in service.pages for c in page] == [commit_payload(1)["sha"]]
