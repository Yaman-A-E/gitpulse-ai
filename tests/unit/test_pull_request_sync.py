"""Pull request sync without a database (WP-08): two reads, shared budget, outcomes.

Requirements also covered here: FR-011.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, cast

import httpx2
import pytest

from app.db.repositories.pull_request_store import PullRequestWriteResult
from app.db.session import Database
from app.domain.enums import ItemState
from app.integrations.github_models import GitHubPullRequest, GitHubRepository
from app.services.pull_request_sync import PullRequestSyncResult, PullRequestSyncService
from app.services.sync_common import SyncOutcome
from tests.support.fake_github import (
    API,
    FULL,
    REPO_ID,
    WEB,
    FakeGitHub,
    json_response,
    link_next,
    make_client,
    pr_payload,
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
PULLS = "/repos/octo-org/hello-world/pulls"
NEXT = f"/repositories/{REPO_ID}/pulls"
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)  # window starts 2026-08-23T00:00Z


def _open(number: int, **extra: Any) -> dict[str, Any]:
    return pr_payload(number, **extra)


def _closed(number: int, updated: str, *, merged: bool = False) -> dict[str, Any]:
    return pr_payload(
        number,
        state="closed",
        created_at="2026-07-01T00:00:00Z",
        updated_at=updated,
        closed_at=updated,
        merged_at=updated if merged else None,
    )


def _closed_next(page: int) -> dict[str, str]:
    return link_next(
        f"{API}{NEXT}?state=closed&sort=updated&direction=desc&per_page=100&page={page}"
    )


class RecordingSync(PullRequestSyncService):
    """Real GitHub reading and rules; the database steps are recorded instead."""

    def __init__(self, fake: FakeGitHub, max_pull_requests: int = 500) -> None:
        super().__init__(
            database=cast(Database, object()),
            github=make_client(fake),
            max_pull_requests=max_pull_requests,
            sync_days=90,
            clock=lambda: NOW,
        )
        self.stored: list[GitHubPullRequest] = []

    def _check_repository(self, repository_id: int, repo: GitHubRepository) -> None:
        assert repository_id == 3 and repo is REPO

    def _write_page(
        self, repository_id: int, page: tuple[GitHubPullRequest, ...], synced_at: datetime
    ) -> PullRequestWriteResult:
        assert synced_at == NOW
        self.stored.extend(page)
        return PullRequestWriteResult(inserted=len(page), updated=0, unchanged_newer_in_db=0)


def _sync(service: RecordingSync) -> PullRequestSyncResult:
    return asyncio.run(service.sync(3, REPO))


def _params(fake: FakeGitHub) -> list[tuple[str, str, str]]:
    return [
        (r.url.params["state"], r.url.params["sort"], r.url.params["direction"])
        for r in fake.requests
    ]


def test_open_pull_requests_of_any_age_and_recently_closed_ones_are_read() -> None:
    """FR-013 / SYNC-10: an open PR from 2025 is kept; closed PRs stop at the window."""
    fake = FakeGitHub()
    fake.add(
        PULLS,
        json_response([_open(9, draft=True), _open(1, created_at="2025-01-05T10:00:00Z")]),
        state="open",
    )
    fake.add(
        PULLS,
        json_response(
            [
                _closed(8, "2026-11-15T00:00:00Z", merged=True),
                _closed(7, "2026-10-01T00:00:00Z"),
                _closed(6, "2026-08-01T00:00:00Z", merged=True),  # before the window
            ],
            headers=_closed_next(2),
        ),
        state="closed",
    )
    service = RecordingSync(fake)
    result = _sync(service)
    assert result.outcome is SyncOutcome.COMPLETE
    assert [p.number for p in service.stored] == [9, 1, 8, 7]
    assert (result.open_seen, result.closed_seen, result.inserted) == (2, 2, 4)
    assert _params(fake) == [("open", "created", "desc"), ("closed", "updated", "desc")]
    assert len(fake.requests) == 2  # the stop at the window avoided page 2

    by_number = {p.number: p for p in service.stored}
    assert by_number[9].draft and by_number[9].state is ItemState.OPEN
    assert by_number[8].is_merged and by_number[8].state is ItemState.CLOSED
    assert not by_number[7].is_merged and by_number[7].state is ItemState.CLOSED


def test_budget_is_shared_and_open_pull_requests_come_first() -> None:
    fake = FakeGitHub()
    fake.add(PULLS, json_response([_open(10), _open(11)]), state="open")
    fake.add(
        PULLS,
        json_response([_closed(n, "2026-11-10T00:00:00Z") for n in range(1, 6)]),
        state="closed",
    )
    service = RecordingSync(fake, max_pull_requests=3)
    result = _sync(service)
    assert (result.outcome, result.cap_reached) == (SyncOutcome.PARTIAL, True)
    assert [p.number for p in service.stored] == [10, 11, 1]


def test_open_pull_requests_filling_the_budget_skip_the_closed_read() -> None:
    fake = FakeGitHub()
    fake.add(PULLS, json_response([_open(10), _open(11)]), state="open")
    service = RecordingSync(fake, max_pull_requests=2)
    result = _sync(service)
    assert (result.outcome, result.cap_reached, result.closed_seen) == (
        SyncOutcome.PARTIAL,
        True,
        0,
    )
    assert _params(fake) == [("open", "created", "desc")]


def test_failure_in_the_closed_read_keeps_open_pull_requests_and_is_partial() -> None:
    fake = FakeGitHub()
    fake.add(PULLS, json_response([_open(10)]), state="open")
    fake.add(PULLS, httpx2.ReadTimeout("slow"), state="closed")
    service = RecordingSync(fake)
    result = _sync(service)
    assert (result.outcome, result.error_code) == (SyncOutcome.PARTIAL, "UPSTREAM_TIMEOUT")
    assert [p.number for p in service.stored] == [10]


def test_failure_before_anything_is_stored_is_failed_and_stops() -> None:
    fake = FakeGitHub()
    fake.add(PULLS, json_response({"message": "Not Found"}, 404), state="open")
    service = RecordingSync(fake)
    result = _sync(service)
    assert (result.outcome, result.error_code) == (
        SyncOutcome.FAILED,
        "GITHUB_REPOSITORY_UNAVAILABLE",
    )
    assert service.stored == [] and len(fake.requests) == 1


def test_inconsistent_pull_requests_are_counted_not_stored() -> None:
    fake = FakeGitHub()
    bad = _open(5, merged_at="2026-11-01T00:00:00Z")  # merged but still open
    fake.add(PULLS, json_response([_open(4), bad]), state="open")
    fake.add(PULLS, json_response([]), state="closed")
    service = RecordingSync(fake)
    result = _sync(service)
    assert result.outcome is SyncOutcome.COMPLETE
    assert dict(result.rejected) == {"merged_but_open": 1}
    assert [p.number for p in service.stored] == [4]
