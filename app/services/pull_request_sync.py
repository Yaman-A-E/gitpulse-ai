"""Pull request synchronisation (FR-011, FR-013, FR-015, FR-017).

Two reads, so that no pull request that matters for the period is lost (FR-013):

1. every pull request that is **open now**, however old (``state=open``);
2. closed pull requests (merged or not) **updated within the window**
   (``state=closed``, newest update first, stopping at the window start).

Both reads share ``GITPULSE_MAX_PRS``; open pull requests come first because their
current state matters most. Each GitHub page is stored in its own short transaction as
soon as it arrives. Merged means ``merged_at`` is set; a closed pull request without
``merged_at`` was closed without merging (FR-029 relies on this).

Outcome rules are the same as for commits: ``complete`` (everything in scope read),
``partial`` (budget reached, or GitHub failed after something was stored), ``failed``
(GitHub failed before anything was stored).
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

from starlette.concurrency import run_in_threadpool

from app.db.repositories.pull_request_store import PullRequestWriteResult, upsert_pull_requests
from app.db.session import Database
from app.integrations.github_client import GitHubClient
from app.integrations.github_models import GitHubPullRequest, GitHubRepository
from app.services.sync_common import (
    ProgressCallback,
    StoredPages,
    SyncOutcome,
    check_repository,
    outcome_of,
    store_pages,
    sync_window,
)

logger = logging.getLogger("gitpulse.sync.pull_requests")


@dataclass(frozen=True)
class PullRequestSyncResult:
    repository_id: int
    outcome: SyncOutcome
    window_from: datetime
    window_to: datetime
    pages: int
    inserted: int
    updated: int
    open_seen: int
    closed_seen: int
    cap_reached: bool
    rejected: Mapping[str, int] = field(default_factory=dict)
    error_code: str | None = None
    error_reason: str | None = None

    @property
    def pull_requests_processed(self) -> int:
        return self.inserted + self.updated


def _utc_now() -> datetime:
    return datetime.now(UTC)


class PullRequestSyncService:
    def __init__(
        self,
        *,
        database: Database,
        github: GitHubClient,
        max_pull_requests: int,
        sync_days: int,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._database = database
        self._github = github
        self._max = max_pull_requests
        self._sync_days = sync_days
        self._clock = clock

    async def sync(
        self,
        repository_id: int,
        repo: GitHubRepository,
        *,
        progress: ProgressCallback | None = None,
    ) -> PullRequestSyncResult:
        await run_in_threadpool(self._check_repository, repository_id, repo)
        started = self._clock()
        window_from, window_to = sync_window(started, self._sync_days)

        def write(page: tuple[GitHubPullRequest, ...]) -> PullRequestWriteResult:
            return self._write_page(repository_id, page, started)

        stored = StoredPages()
        rejected: Counter[str] = Counter()
        pages = 0

        open_stream = self._github.stream_pull_requests(
            repo, max_items=self._max, state="open", sort="created", direction="desc"
        )
        await store_pages(open_stream, write, into=stored, progress=progress)
        pages += open_stream.pages
        rejected.update(open_stream.rejected)
        open_seen = open_stream.items_yielded
        cap_reached = open_stream.truncated

        closed_seen = 0
        remaining = self._max - open_seen
        if stored.error is None and not cap_reached:
            if remaining > 0:
                closed_stream = self._github.stream_pull_requests(
                    repo,
                    max_items=remaining,
                    state="closed",
                    sort="updated",
                    direction="desc",
                    updated_since=window_from,
                )
                await store_pages(closed_stream, write, into=stored, progress=progress)
                pages += closed_stream.pages
                rejected.update(closed_stream.rejected)
                closed_seen = closed_stream.items_yielded
                cap_reached = closed_stream.truncated
            else:
                cap_reached = True  # open pull requests used the whole budget

        error = stored.error
        result = PullRequestSyncResult(
            repository_id=repository_id,
            outcome=outcome_of(stored, budget_reached=cap_reached),
            window_from=window_from,
            window_to=window_to,
            pages=pages,
            inserted=stored.inserted,
            updated=stored.updated,
            open_seen=open_seen,
            closed_seen=closed_seen,
            cap_reached=cap_reached,
            rejected=dict(rejected),
            error_code=error.code if error is not None else None,
            error_reason=error.reason if error is not None else None,
        )
        logger.info(
            "pull_request_sync_finished",
            extra={
                "repository_id": repository_id,
                "outcome": result.outcome.value,
                "pages": pages,
                "inserted": result.inserted,
                "updated": result.updated,
                "open_seen": open_seen,
                "closed_seen": closed_seen,
                "rejected": sum(rejected.values()),
                "cap_reached": cap_reached,
                "error_code": result.error_code,
            },
        )
        return result

    def _check_repository(self, repository_id: int, repo: GitHubRepository) -> None:
        check_repository(self._database, repository_id, repo)

    def _write_page(
        self, repository_id: int, page: tuple[GitHubPullRequest, ...], synced_at: datetime
    ) -> PullRequestWriteResult:
        with self._database.session_scope() as session:
            return upsert_pull_requests(session, repository_id, page, synced_at=synced_at)
