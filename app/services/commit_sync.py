"""Default-branch commit synchronisation (FR-009, FR-010, FR-015, FR-017).

Commits of the repository's default branch are read from GitHub for the configured
window (``GITPULSE_SYNC_DAYS`` UTC calendar days, the same period the API uses by
default) up to ``GITPULSE_MAX_COMMITS``. Every GitHub page is stored in its own short
transaction right after it arrives, so no transaction stays open while GitHub is
contacted, and pages that were already stored survive a later GitHub failure.

The result tells the caller (the sync orchestrator) what happened:

* ``complete``: every commit of the window was read;
* ``partial``: the commit budget/page budget was reached, or GitHub failed after at
  least one page was stored;
* ``failed``: GitHub failed before anything was stored.

Commits are never deleted; other branches are not read.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from enum import StrEnum

from starlette.concurrency import run_in_threadpool

from app.db.models import RepositoryRow
from app.db.repositories.commit_store import CommitWriteResult, upsert_commits
from app.db.session import Database
from app.integrations.github_client import GitHubClient, GitHubError
from app.integrations.github_models import GitHubCommit, GitHubRepository
from app.services.repository_service import repository_not_found

logger = logging.getLogger("gitpulse.sync.commits")


class CommitSyncOutcome(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"


class RepositoryMismatchError(ValueError):
    """The GitHub repository does not belong to the local repository row."""


@dataclass(frozen=True)
class CommitSyncResult:
    repository_id: int
    outcome: CommitSyncOutcome
    window_from: datetime
    window_to: datetime
    pages: int
    inserted: int
    updated: int
    cap_reached: bool
    repository_empty: bool
    rejected: Mapping[str, int] = field(default_factory=dict)
    error_code: str | None = None
    error_reason: str | None = None

    @property
    def commits_processed(self) -> int:
        return self.inserted + self.updated


def commit_window(now: datetime, days: int) -> tuple[datetime, datetime]:
    """``[(today UTC - (days - 1)) 00:00Z, now]`` - the API's default reporting period."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if days < 1:
        raise ValueError("days must be at least 1")
    current = now.astimezone(UTC)
    first_day = current.date() - timedelta(days=days - 1)
    return datetime.combine(first_day, time.min, tzinfo=UTC), current


def _utc_now() -> datetime:
    return datetime.now(UTC)


class CommitSyncService:
    def __init__(
        self,
        *,
        database: Database,
        github: GitHubClient,
        max_commits: int,
        sync_days: int,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._database = database
        self._github = github
        self._max_commits = max_commits
        self._sync_days = sync_days
        self._clock = clock

    async def sync(self, repository_id: int, repo: GitHubRepository) -> CommitSyncResult:
        """Read the window's commits from GitHub and upsert them page by page."""
        await run_in_threadpool(self._check_repository, repository_id, repo)
        started = self._clock()
        window_from, window_to = commit_window(started, self._sync_days)
        stream = self._github.stream_commits(
            repo, max_items=self._max_commits, since=window_from, until=window_to
        )
        inserted = updated = stored_pages = 0
        error: GitHubError | None = None
        try:
            async for page in stream:
                written = await run_in_threadpool(self._write_page, repository_id, page, started)
                inserted += written.inserted
                updated += written.updated
                stored_pages += 1
        except GitHubError as exc:
            error = exc

        if error is not None:
            outcome = CommitSyncOutcome.PARTIAL if stored_pages else CommitSyncOutcome.FAILED
        elif stream.truncated:
            outcome = CommitSyncOutcome.PARTIAL
        else:
            outcome = CommitSyncOutcome.COMPLETE
        result = CommitSyncResult(
            repository_id=repository_id,
            outcome=outcome,
            window_from=window_from,
            window_to=window_to,
            pages=stream.pages,
            inserted=inserted,
            updated=updated,
            cap_reached=stream.truncated,
            repository_empty=stream.repository_empty,
            rejected=dict(stream.rejected),
            error_code=error.code if error is not None else None,
            error_reason=error.reason if error is not None else None,
        )
        logger.info(
            "commit_sync_finished",
            extra={
                "repository_id": repository_id,
                "outcome": outcome.value,
                "pages": result.pages,
                "inserted": inserted,
                "updated": updated,
                "rejected": sum(result.rejected.values()),
                "cap_reached": result.cap_reached,
                "error_code": result.error_code,
            },
        )
        return result

    def _check_repository(self, repository_id: int, repo: GitHubRepository) -> None:
        with self._database.session_scope() as session:
            row = session.get(RepositoryRow, repository_id)
            if row is None:
                raise repository_not_found()
            if row.github_id != repo.github_id:
                # Never store one repository's commits under another repository's id.
                raise RepositoryMismatchError("GitHub repository does not match the local row")

    def _write_page(
        self, repository_id: int, page: tuple[GitHubCommit, ...], synced_at: datetime
    ) -> CommitWriteResult:
        with self._database.session_scope() as session:
            return upsert_commits(session, repository_id, page, synced_at=synced_at)
