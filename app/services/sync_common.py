"""Pieces shared by the commit, pull request and issue synchronisation services.

* :func:`sync_window` - the API's default reporting period in UTC calendar days.
* :class:`SyncOutcome` - ``complete`` / ``partial`` / ``failed`` of one section.
* :func:`check_repository` - the GitHub repository must belong to the local row.
* :func:`store_pages` - store each GitHub page in its own short transaction as soon as
  it arrives; a GitHub error ends reading but keeps the pages already stored. An optional
  progress callback lets the sync orchestrator record counts while a section runs.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from enum import StrEnum
from typing import Protocol

from starlette.concurrency import run_in_threadpool

from app.db.models import RepositoryRow
from app.db.session import Database
from app.integrations.github_client import GitHubError, GitHubPageStream
from app.integrations.github_models import GitHubRepository
from app.services.repository_service import repository_not_found


class SyncOutcome(StrEnum):
    COMPLETE = "complete"  # everything in scope was read
    PARTIAL = "partial"  # budget reached, or GitHub failed after something was stored
    FAILED = "failed"  # GitHub failed before anything was stored


class RepositoryMismatchError(ValueError):
    """The GitHub repository does not belong to the local repository row."""


def sync_window(now: datetime, days: int) -> tuple[datetime, datetime]:
    """``[(today UTC - (days - 1)) 00:00Z, now]`` - the API's default reporting period."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if days < 1:
        raise ValueError("days must be at least 1")
    current = now.astimezone(UTC)
    first_day = current.date() - timedelta(days=days - 1)
    return datetime.combine(first_day, time.min, tzinfo=UTC), current


def check_repository(database: Database, repository_id: int, repo: GitHubRepository) -> None:
    """Refuse to store one repository's data under another repository's id."""
    with database.session_scope() as session:
        row = session.get(RepositoryRow, repository_id)
        if row is None:
            raise repository_not_found()
        if row.github_id != repo.github_id:
            raise RepositoryMismatchError("GitHub repository does not match the local row")


@dataclass
class StoredPages:
    """What :func:`store_pages` wrote, and the GitHub error that stopped it (if any)."""

    pages: int = 0
    inserted: int = 0
    updated: int = 0
    error: GitHubError | None = None


class WriteCounts(Protocol):
    """Result of writing one page: how many rows were inserted and updated."""

    @property
    def inserted(self) -> int: ...

    @property
    def updated(self) -> int: ...


ProgressCallback = Callable[[int], None]
"""Called (in a worker thread) after each stored page with the section's processed count."""


async def store_pages[T](
    stream: GitHubPageStream[T],
    write: Callable[[tuple[T, ...]], WriteCounts],
    into: StoredPages | None = None,
    progress: ProgressCallback | None = None,
) -> StoredPages:
    """Write every page of ``stream`` with ``write`` (run in a worker thread).

    ``progress`` receives ``inserted + updated`` so far after every stored page; it only
    reports progress and must not raise for GitHub reasons.
    """
    stored = into if into is not None else StoredPages()
    try:
        async for page in stream:
            counts = await run_in_threadpool(write, page)
            stored.inserted += counts.inserted
            stored.updated += counts.updated
            stored.pages += 1
            if progress is not None:
                await run_in_threadpool(progress, stored.inserted + stored.updated)
    except GitHubError as exc:
        stored.error = exc
    return stored


def outcome_of(stored: StoredPages, budget_reached: bool) -> SyncOutcome:
    if stored.error is not None:
        return SyncOutcome.PARTIAL if stored.pages else SyncOutcome.FAILED
    return SyncOutcome.PARTIAL if budget_reached else SyncOutcome.COMPLETE
