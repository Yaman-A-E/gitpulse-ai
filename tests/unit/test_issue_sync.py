"""Issue sync without a database (WP-09): PR filtering, two reads, shared budget."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, cast

import httpx2
import pytest

from app.db.repositories.issue_store import IssueWriteResult
from app.db.session import Database
from app.domain.enums import ItemState
from app.integrations.github_models import GitHubIssue, GitHubRepository
from app.services.issue_sync import IssueSyncResult, IssueSyncService
from app.services.sync_common import SyncOutcome
from tests.support.fake_github import (
    API,
    FULL,
    REPO_ID,
    WEB,
    FakeGitHub,
    issue_payload,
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
ISSUES = "/repos/octo-org/hello-world/issues"
NEXT = f"/repositories/{REPO_ID}/issues"
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)  # window starts 2026-08-23T00:00Z


def _open(number: int, **extra: Any) -> dict[str, Any]:
    return issue_payload(number, **extra)


def _closed(number: int, updated: str) -> dict[str, Any]:
    return issue_payload(
        number,
        state="closed",
        created_at="2026-07-01T00:00:00Z",
        updated_at=updated,
        closed_at=updated,
    )


def _pr(number: int, state: str = "open") -> dict[str, Any]:
    """How ``/issues`` returns a pull request: an issue object with a ``pull_request`` key."""
    return issue_payload(
        number,
        state=state,
        closed_at="2026-11-12T00:00:00Z" if state == "closed" else None,
        html_url=f"{WEB}/pull/{number}",
        pull_request={"url": f"{API}/repos/{FULL}/pulls/{number}", "merged_at": None},
    )


class RecordingSync(IssueSyncService):
    """Real GitHub reading and rules; the database steps are recorded instead."""

    def __init__(self, fake: FakeGitHub, max_issues: int = 500) -> None:
        super().__init__(
            database=cast(Database, object()),
            github=make_client(fake),
            max_issues=max_issues,
            sync_days=90,
            clock=lambda: NOW,
        )
        self.stored: list[GitHubIssue] = []

    def _check_repository(self, repository_id: int, repo: GitHubRepository) -> None:
        assert repository_id == 3 and repo is REPO

    def _write_page(
        self, repository_id: int, page: tuple[GitHubIssue, ...], synced_at: datetime
    ) -> IssueWriteResult:
        assert synced_at == NOW
        self.stored.extend(page)
        return IssueWriteResult(inserted=len(page), updated=0, unchanged_newer_in_db=0)


def _sync(service: RecordingSync) -> IssueSyncResult:
    return asyncio.run(service.sync(3, REPO))


def test_old_open_issues_and_recently_closed_ones_are_read_without_pull_requests() -> None:
    """FR-012 / FR-013 / GH-F06: PRs in ``/issues`` are skipped in both reads."""
    fake = FakeGitHub()
    fake.add(
        ISSUES,
        json_response([_open(9), _pr(8), _open(1, created_at="2025-01-05T10:00:00Z")]),
        state="open",
    )
    fake.add(
        ISSUES,
        json_response([_closed(7, "2026-11-15T00:00:00Z"), _pr(6, "closed")]),
        state="closed",
    )
    service = RecordingSync(fake)
    result = _sync(service)
    assert result.outcome is SyncOutcome.COMPLETE
    assert [i.number for i in service.stored] == [9, 1, 7]
    assert (result.open_seen, result.closed_seen, result.pull_requests_skipped) == (2, 1, 2)
    assert (result.inserted, result.issues_processed) == (3, 3)

    first, second = fake.requests
    assert dict(first.url.params) == {
        "state": "open", "sort": "created", "direction": "desc", "per_page": "100",
    }  # fmt: skip
    assert dict(second.url.params) == {
        "state": "closed", "sort": "updated", "direction": "desc",
        "since": "2026-08-23T00:00:00Z", "per_page": "100",
    }  # fmt: skip
    by_number = {i.number: i for i in service.stored}
    assert by_number[1].state is ItemState.OPEN  # opened 2025, still open: not lost
    assert by_number[7].state is ItemState.CLOSED and by_number[7].closed_at is not None
    assert all("/issues/" in i.html_url for i in service.stored)


def test_pull_requests_do_not_use_the_issue_budget() -> None:
    fake = FakeGitHub()
    fake.add(ISSUES, json_response([_pr(20), _pr(19), _open(2), _pr(18), _open(1)]), state="open")
    fake.add(ISSUES, json_response([_pr(17, "closed"), _closed(3, "2026-11-01T00:00:00Z")]),
             state="closed")  # fmt: skip
    service = RecordingSync(fake, max_issues=3)
    result = _sync(service)
    assert (result.outcome, result.cap_reached) == (SyncOutcome.COMPLETE, False)
    assert [i.number for i in service.stored] == [2, 1, 3]
    assert result.pull_requests_skipped == 4


def test_a_page_of_only_pull_requests_does_not_end_the_listing() -> None:
    fake = FakeGitHub()
    link = f"{API}{NEXT}?state=open&sort=created&direction=desc&per_page=100&page=2"
    fake.add(ISSUES, json_response([_pr(n) for n in range(200, 300)], headers=link_next(link)),
             state="open")  # fmt: skip
    fake.add(NEXT, json_response([_open(5)]), page="2")
    fake.add(ISSUES, json_response([]), state="closed")
    service = RecordingSync(fake)
    result = _sync(service)
    assert result.outcome is SyncOutcome.COMPLETE
    assert [i.number for i in service.stored] == [5]
    assert (result.pages, result.pull_requests_skipped) == (3, 100)


def test_budget_is_shared_and_open_issues_come_first() -> None:
    fake = FakeGitHub()
    fake.add(ISSUES, json_response([_open(10), _open(11)]), state="open")
    fake.add(
        ISSUES,
        json_response([_closed(n, "2026-11-10T00:00:00Z") for n in range(1, 6)]),
        state="closed",
    )
    service = RecordingSync(fake, max_issues=3)
    result = _sync(service)
    assert (result.outcome, result.cap_reached) == (SyncOutcome.PARTIAL, True)
    assert [i.number for i in service.stored] == [10, 11, 1]


def test_open_issues_filling_the_budget_skip_the_closed_read() -> None:
    fake = FakeGitHub()
    fake.add(ISSUES, json_response([_open(10), _open(11)]), state="open")
    service = RecordingSync(fake, max_issues=2)
    result = _sync(service)
    assert (result.outcome, result.cap_reached, result.closed_seen) == (
        SyncOutcome.PARTIAL,
        True,
        0,
    )
    assert [r.url.params["state"] for r in fake.requests] == ["open"]


def test_failure_in_the_closed_read_keeps_open_issues_and_is_partial() -> None:
    fake = FakeGitHub()
    fake.add(ISSUES, json_response([_open(10)]), state="open")
    fake.add(ISSUES, httpx2.ReadTimeout("slow"), state="closed")
    service = RecordingSync(fake)
    result = _sync(service)
    assert (result.outcome, result.error_code) == (SyncOutcome.PARTIAL, "UPSTREAM_TIMEOUT")
    assert [i.number for i in service.stored] == [10]


def test_failure_before_anything_is_stored_is_failed_and_stops() -> None:
    fake = FakeGitHub()
    fake.add(ISSUES, json_response({"message": "Not Found"}, 404), state="open")
    service = RecordingSync(fake)
    result = _sync(service)
    assert (result.outcome, result.error_code) == (
        SyncOutcome.FAILED,
        "GITHUB_REPOSITORY_UNAVAILABLE",
    )
    assert service.stored == [] and len(fake.requests) == 1


def test_inconsistent_issues_are_counted_not_stored() -> None:
    fake = FakeGitHub()
    bad = _open(5, html_url="https://github.com/someone/else/issues/5")
    early = _closed(6, "2026-11-01T00:00:00Z") | {"closed_at": "2026-06-01T00:00:00Z"}
    fake.add(ISSUES, json_response([_open(4), bad]), state="open")
    fake.add(ISSUES, json_response([early]), state="closed")
    service = RecordingSync(fake)
    result = _sync(service)
    assert result.outcome is SyncOutcome.COMPLETE
    assert sum(result.rejected.values()) == 2
    assert "closed_before_created" in result.rejected
    assert [i.number for i in service.stored] == [4]
