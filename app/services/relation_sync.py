"""PR-commit and issue-PR relations (WP-11; FR-018, FR-019, FR-034).

Three kinds of relation, each with its own evidence grade:

* ``pr_commit_links`` / ``verified_api`` - GitHub's commit list of a pull request
  (``GET /pulls/{n}/commits``). It says "this commit is part of the pull request", not
  "this commit is on the default branch".
* ``issue_pr_links`` / ``verified_reference`` / ``verified`` - GitHub's own link between
  an issue and a pull request of the same repository, read from the issue timeline
  (``connected`` minus later ``disconnected`` events; set by a closing keyword or by a
  manual link in GitHub's "Development" section).
* ``issue_pr_links`` / ``explicit_text_reference`` / ``reference_only`` - a pull request
  that mentions an issue (or an issue that mentions a pull request) in its title or body.
  A mention never means "fixed" or "closed"; dates and similar words are never used.

Only items stored for the same repository can be linked. GitHub is read for the pull
requests and issues of the sync scope (open, or updated in the window), most recently
updated first, within :data:`MAX_RELATION_REQUESTS` requests per run; what is left is
reported (``partial``), never guessed. Text references need no GitHub request and are
recomputed for the whole repository every run.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from starlette.concurrency import run_in_threadpool

from app.db.repositories import relation_store
from app.db.repositories.relation_store import LinkChanges, TextSources
from app.db.session import Database
from app.domain.references import referenced_numbers
from app.integrations.github_client import (
    GitHubClient,
    GitHubError,
    GitHubRepositoryUnavailable,
)
from app.integrations.github_models import GitHubRepository, GitHubTimelineEvent
from app.services.sync_common import (
    ProgressCallback,
    SyncOutcome,
    check_repository,
    sync_window,
)

logger = logging.getLogger("gitpulse.sync.relations")

MAX_RELATION_REQUESTS = 200  # GitHub requests per run for PR commits + issue timelines
MAX_CONSECUTIVE_UNAVAILABLE = 3  # then the repository itself is probably gone


@dataclass(frozen=True)
class RelationSyncResult:
    repository_id: int
    outcome: SyncOutcome
    requests: int
    pull_requests_checked: int
    pull_requests_in_scope: int
    issues_checked: int
    issues_in_scope: int
    pr_commit_links: LinkChanges
    verified_links: LinkChanges
    text_links: LinkChanges
    cap_reached: bool
    incomplete_lists: int  # truncated or partly rejected GitHub lists (nothing removed)
    unavailable: int  # items GitHub no longer serves (404/410)
    rejected: Mapping[str, int] = field(default_factory=dict)
    error_code: str | None = None
    error_reason: str | None = None

    @property
    def items_checked(self) -> int:
        return self.pull_requests_checked + self.issues_checked


def _utc_now() -> datetime:
    return datetime.now(UTC)


def linked_pull_requests(events: Sequence[GitHubTimelineEvent], repository_id: int) -> set[int]:
    """Pull requests of the same repository that are still linked after all events."""
    linked: set[int] = set()
    for event in events:
        if not event.links_pull_request or event.pr_repository_id != repository_id:
            continue
        assert event.pr_number is not None  # noqa: S101 - links_pull_request guarantees it
        if event.event == "connected":
            linked.add(event.pr_number)
        elif event.event == "disconnected":
            linked.discard(event.pr_number)
    return linked


def text_reference_pairs(sources: TextSources, full_name: str) -> set[tuple[int, int]]:
    """``(issue, pr)`` pairs explicitly mentioned in pull request or issue text."""
    issues, prs = sources.issue_numbers, sources.pr_numbers
    pairs: set[tuple[int, int]] = set()
    for pr in sources.pull_requests:
        mentioned = referenced_numbers(pr.title, full_name) | referenced_numbers(pr.body, full_name)
        pairs.update((n, pr.number) for n in mentioned & issues)
    for issue in sources.issues:
        mentioned = referenced_numbers(issue.title, full_name) | referenced_numbers(
            issue.body, full_name
        )
        pairs.update((issue.number, n) for n in mentioned & prs)
    return pairs


@dataclass
class _Progress:
    requests: int = 0
    pr_checked: int = 0
    issues_checked: int = 0
    unavailable: int = 0
    consecutive_unavailable: int = 0
    incomplete: int = 0
    cap_reached: bool = False
    error: GitHubError | None = None
    rejected: Counter[str] = field(default_factory=Counter)
    pr_links: LinkChanges = field(default_factory=LinkChanges)
    verified: LinkChanges = field(default_factory=LinkChanges)


class RelationSyncService:
    def __init__(
        self,
        *,
        database: Database,
        github: GitHubClient,
        sync_days: int,
        max_requests: int = MAX_RELATION_REQUESTS,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        if max_requests < 0:
            raise ValueError("max_requests must not be negative")
        self._database = database
        self._github = github
        self._sync_days = sync_days
        self._max_requests = max_requests
        self._clock = clock

    async def sync(
        self,
        repository_id: int,
        repo: GitHubRepository,
        *,
        progress: ProgressCallback | None = None,
    ) -> RelationSyncResult:
        await run_in_threadpool(check_repository, self._database, repository_id, repo)
        window_from, _ = sync_window(self._clock(), self._sync_days)
        prs, issues, known_prs = await run_in_threadpool(self._scope, repository_id, window_from)
        state = _Progress()

        for number in prs:
            if not await self._lookup_pr(state, repository_id, repo, number):
                break
            if progress is not None:
                await run_in_threadpool(progress, state.pr_checked + state.issues_checked)
        if state.error is None and not state.cap_reached:
            for number in issues:
                if not await self._lookup_issue(state, repository_id, repo, number, known_prs):
                    break
                if progress is not None:
                    await run_in_threadpool(progress, state.pr_checked + state.issues_checked)

        # Text references come from stored text only: always recomputed, even after errors.
        text = await run_in_threadpool(self._write_text_links, repository_id, repo.full_name)

        complete = (
            state.error is None
            and not state.cap_reached
            and state.incomplete == 0
            and state.unavailable == 0
        )
        error = state.error
        result = RelationSyncResult(
            repository_id=repository_id,
            outcome=SyncOutcome.COMPLETE if complete else SyncOutcome.PARTIAL,
            requests=state.requests,
            pull_requests_checked=state.pr_checked,
            pull_requests_in_scope=len(prs),
            issues_checked=state.issues_checked,
            issues_in_scope=len(issues),
            pr_commit_links=state.pr_links,
            verified_links=state.verified,
            text_links=text,
            cap_reached=state.cap_reached,
            incomplete_lists=state.incomplete,
            unavailable=state.unavailable,
            rejected=dict(state.rejected),
            error_code=error.code if error is not None else None,
            error_reason=error.reason if error is not None else None,
        )
        logger.info(
            "relation_sync_finished",
            extra={
                "repository_id": repository_id,
                "outcome": result.outcome.value,
                "requests": result.requests,
                "pull_requests_checked": result.pull_requests_checked,
                "issues_checked": result.issues_checked,
                "cap_reached": result.cap_reached,
                "error_code": result.error_code,
            },
        )
        return result

    # ------------------------------------------------------------------ GitHub lookups
    def _budget_left(self, state: _Progress) -> bool:
        if state.requests >= self._max_requests:
            state.cap_reached = True
            return False
        return True

    def _unavailable(self, state: _Progress, exc: GitHubError) -> bool:
        state.requests += 1
        state.unavailable += 1
        state.consecutive_unavailable += 1
        if state.consecutive_unavailable >= MAX_CONSECUTIVE_UNAVAILABLE:
            state.error = exc
            return False
        return True

    async def _lookup_pr(
        self, state: _Progress, repository_id: int, repo: GitHubRepository, number: int
    ) -> bool:
        if not self._budget_left(state):
            return False
        try:
            listing = await self._github.list_pull_request_commits(repo, number)
        except GitHubRepositoryUnavailable as exc:
            return self._unavailable(state, exc)
        except GitHubError as exc:
            state.error = exc
            return False
        state.requests += max(listing.pages, 1)
        state.consecutive_unavailable = 0
        state.rejected.update(listing.rejected)
        complete = not listing.truncated and not listing.rejected
        if not complete:
            state.incomplete += 1
        shas = [commit.sha for commit in listing.items]
        changes = await run_in_threadpool(
            self._write_pr_links, repository_id, number, shas, complete
        )
        state.pr_links = state.pr_links + changes
        state.pr_checked += 1
        return True

    async def _lookup_issue(
        self,
        state: _Progress,
        repository_id: int,
        repo: GitHubRepository,
        number: int,
        known_prs: frozenset[int],
    ) -> bool:
        if not self._budget_left(state):
            return False
        try:
            listing = await self._github.list_issue_timeline(repo, number)
        except GitHubRepositoryUnavailable as exc:
            return self._unavailable(state, exc)
        except GitHubError as exc:
            state.error = exc
            return False
        state.requests += max(listing.pages, 1)
        state.consecutive_unavailable = 0
        state.rejected.update(listing.rejected)
        state.issues_checked += 1
        if listing.truncated or listing.rejected:
            # A missing or unreadable later event could have removed a link: claim nothing.
            state.incomplete += 1
            return True
        linked = linked_pull_requests(listing.items, repo.github_id) & known_prs
        changes = await run_in_threadpool(self._write_verified, repository_id, number, linked)
        state.verified = state.verified + changes
        return True

    # ------------------------------------------------------------------ database steps
    def _scope(
        self, repository_id: int, window_from: datetime
    ) -> tuple[list[int], list[int], frozenset[int]]:
        with self._database.session_scope() as session:
            prs = relation_store.pull_requests_in_scope(session, repository_id, window_from)
            issues = relation_store.issues_in_scope(session, repository_id, window_from)
            known_prs, _ = relation_store.existing_numbers(session, repository_id)
        return prs, issues, known_prs

    def _write_pr_links(
        self, repository_id: int, number: int, shas: list[str], complete: bool
    ) -> LinkChanges:
        with self._database.session_scope() as session:
            return relation_store.replace_pr_commit_links(
                session, repository_id, number, shas, complete=complete
            )

    def _write_verified(self, repository_id: int, issue: int, prs: set[int]) -> LinkChanges:
        with self._database.session_scope() as session:
            return relation_store.replace_verified_links(session, repository_id, issue, prs)

    def _write_text_links(self, repository_id: int, full_name: str) -> LinkChanges:
        with self._database.session_scope() as session:
            sources = relation_store.text_sources(session, repository_id)
            pairs = text_reference_pairs(sources, full_name)
            return relation_store.replace_text_links(session, repository_id, pairs)
