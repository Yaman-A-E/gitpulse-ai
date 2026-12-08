"""Sync orchestration and run lifecycle (WP-10; FR-021-FR-027, FR-025).

One sync run reads a repository's commits, pull requests and real issues, then their
relations (WP-11), and records every step in ``sync_runs``::

    queued -> running -> success | partial | failed
    queued | running -> interrupted        (process stopped / restarted)

* :class:`SyncService` owns the rules: creating a run (at most one active run per
  repository, ``409 SYNC_ALREADY_ACTIVE``), running the sections in order, recording the
  stage and counts after every stored page, the final status, and the repository's
  coverage. Stored data is never deleted: a failed or partial run keeps everything that
  earlier runs stored, and ``last_successful_sync_at`` moves only on ``success``.
* :class:`SyncRunner` is the single in-process owner of running syncs (FR-027): runs are
  background tasks of the application process, executed one at a time (no Redis/Celery,
  one worker). On shutdown its tasks are cancelled and their runs become
  ``interrupted``; on startup, runs left ``queued``/``running`` by a previous process are
  marked ``interrupted`` so they never look active forever (FR-026). A new run can then
  be started for the same repository.

The application must run with a single worker process (the default of uvicorn and of the
GitPulse container): the runner can only vouch for the runs of its own process.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from app.core.errors import AppError
from app.db.models import RepositoryRow, SyncRunRow
from app.db.repositories import repository_store, sync_run_store
from app.db.session import Database
from app.domain.enums import SyncStage, SyncStatus
from app.integrations.github_client import GitHubClient, GitHubError
from app.integrations.github_models import GitHubRepository, RepoRef
from app.schemas.sync_runs import (
    MAX_COVERAGE_NOTES,
    SyncCounts,
    SyncRunAccepted,
    SyncRunResponse,
)
from app.services.commit_sync import CommitSyncService
from app.services.issue_sync import IssueSyncService
from app.services.pull_request_sync import PullRequestSyncService
from app.services.relation_sync import RelationSyncService
from app.services.repository_service import guarded_session, repository_not_found
from app.services.sync_common import ProgressCallback, SyncOutcome, sync_window

logger = logging.getLogger("gitpulse.sync")

INTERRUPTED_ERROR = "SYNC_INTERRUPTED"
INTERNAL_ERROR = "INTERNAL_ERROR"
REPOSITORY_MISMATCH = "REPOSITORY_MISMATCH"

# After these errors the remaining sections would fail the same way: they are skipped.
STOP_AFTER = frozenset(
    {"GITHUB_RATE_LIMITED", "GITHUB_REPOSITORY_UNAVAILABLE", "GITHUB_AUTH_FAILED"}
)

RELATIONS = SyncStage.RELATIONS  # runs last; needs the stored PRs and issues

SECTIONS: tuple[tuple[SyncStage, str], ...] = (
    (SyncStage.COMMITS, "commits_processed"),
    (SyncStage.PULL_REQUESTS, "prs_processed"),
    (SyncStage.ISSUES, "issues_processed"),
)
_DATA_STAGES = tuple(stage for stage, _ in SECTIONS)


def sync_already_active(run_id: int | None) -> AppError:
    return AppError(
        status_code=409,
        code="SYNC_ALREADY_ACTIVE",
        message="Bu repository için devam eden bir senkronizasyon zaten var.",
        retryable=True,
        details={"sync_run_id": run_id} if run_id is not None else {},
    )


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class QueuedRun:
    id: int
    repository_id: int
    status: str
    stage: str
    created_at: datetime


class _SectionResult(Protocol):
    @property
    def outcome(self) -> SyncOutcome: ...

    @property
    def inserted(self) -> int: ...

    @property
    def updated(self) -> int: ...

    @property
    def cap_reached(self) -> bool: ...

    @property
    def rejected(self) -> Any: ...

    @property
    def error_code(self) -> str | None: ...


@dataclass
class SectionReport:
    """What one section (commits / pull requests / issues) achieved in a run."""

    outcome: SyncOutcome | None = None  # None: not run (skipped)
    processed: int = 0
    cap_reached: bool = False
    rejected: int = 0
    error_code: str | None = None
    repository_empty: bool = False
    extra_notes: tuple[str, ...] = ()

    def as_json(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome.value if self.outcome is not None else "skipped",
            "processed": self.processed,
            "cap_reached": self.cap_reached,
            "rejected": self.rejected,
            "error_code": self.error_code,
        }


@dataclass
class _RunState:
    run_id: int
    repository_id: int
    started: datetime
    window_from: datetime
    window_to: datetime
    stage: SyncStage = SyncStage.COMMITS
    sections: dict[SyncStage, SectionReport] = field(
        default_factory=lambda: {stage: SectionReport() for stage in (*_DATA_STAGES, RELATIONS)}
    )
    counts: dict[str, int] = field(default_factory=lambda: {k: 0 for _, k in SECTIONS})

    def checkpoint(
        self, *, partial_reason: str | None = None, notes: list[str] | None = None
    ) -> dict[str, Any]:
        return {
            "stage": self.stage.value,
            "window_start": _iso(self.window_from),
            "window_end": _iso(self.window_to),
            "partial_reason": partial_reason,
            "sections": {stage.value: r.as_json() for stage, r in self.sections.items()},
            "notes": notes or [],
        }


class _RunNoLongerActive(Exception):
    """The run was ended elsewhere (e.g. marked interrupted); stop working on it."""


@dataclass(frozen=True)
class SyncLimits:
    max_commits: int
    max_pull_requests: int
    max_issues: int
    sync_days: int


class SyncService:
    def __init__(
        self,
        *,
        database: Database | None,
        github: GitHubClient,
        limits: SyncLimits,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._database = database
        self._github = github
        self._limits = limits
        self._clock = clock

    # ------------------------------------------------------------------ run creation
    def enqueue(self, repository_id: int, *, owned_run_ids: Collection[int]) -> QueuedRun:
        """Create a ``queued`` run, or raise ``409`` while another run is active.

        An active run that this process does not own is a leftover of a stopped process
        (single worker): it is marked ``interrupted`` first, so a crash can never block a
        repository forever. The partial unique index decides any remaining race.
        """
        now = self._clock()
        try:
            with guarded_session(self._database) as session:
                if repository_store.get_repository(session, repository_id) is None:
                    raise repository_not_found()
                active = sync_run_store.find_active(session, repository_id)
                if active is not None:
                    if active.id in owned_run_ids:
                        raise sync_already_active(active.id)
                    sync_run_store.interrupt_active(
                        session, now=now, error_code=INTERRUPTED_ERROR, run_ids=[active.id]
                    )
                    logger.warning(
                        "sync_stale_run_interrupted",
                        extra={"repository_id": repository_id, "sync_run_id": active.id},
                    )
                run = sync_run_store.create_queued(
                    session, repository_id, now=now, checkpoint={"stage": SyncStage.QUEUED.value}
                )
                queued = QueuedRun(
                    id=run.id,
                    repository_id=run.repository_id,
                    status=run.status,
                    stage=run.stage,
                    created_at=run.created_at,
                )
        except IntegrityError:
            with guarded_session(self._database) as session:
                other = sync_run_store.find_active(session, repository_id)
            raise sync_already_active(other.id if other is not None else None) from None
        logger.info("sync_queued", extra={"repository_id": repository_id, "sync_run_id": queued.id})
        return queued

    # ------------------------------------------------------------------ recovery
    def interrupt(self, run_id: int) -> bool:
        """Mark one active run ``interrupted`` (its task was cancelled)."""
        with guarded_session(self._database) as session:
            ids = sync_run_store.interrupt_active(
                session, now=self._clock(), error_code=INTERRUPTED_ERROR, run_ids=[run_id]
            )
        return bool(ids)

    def recover_orphans(self, *, owned_run_ids: Collection[int] = ()) -> list[int]:
        """Startup: every active run not owned by this process becomes ``interrupted``."""
        with guarded_session(self._database) as session:
            ids = sync_run_store.interrupt_active(
                session,
                now=self._clock(),
                error_code=INTERRUPTED_ERROR,
                keep_run_ids=owned_run_ids,
            )
        if ids:
            logger.warning("sync_orphans_interrupted", extra={"sync_run_ids": ids})
        return ids

    # ------------------------------------------------------------------ execution
    async def run(self, run_id: int) -> SyncStatus | None:
        """Execute a queued run to its terminal status. Never raises for sync reasons."""
        started = self._clock()
        window_from, window_to = sync_window(started, self._limits.sync_days)
        loaded = await run_in_threadpool(self._load, run_id)
        if loaded is None:
            return None  # no longer queued (interrupted or already handled)
        repository_id, ref, github_id = loaded
        state = _RunState(run_id, repository_id, started, window_from, window_to)
        if not await run_in_threadpool(self._mark_running, state):
            return None
        try:
            return await self._execute(state, ref, github_id)
        except _RunNoLongerActive:
            logger.warning("sync_run_ended_elsewhere", extra={"sync_run_id": run_id})
            return None
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("sync_run_crashed", extra={"sync_run_id": run_id})
            try:
                return await run_in_threadpool(self._finish, state, None, INTERNAL_ERROR)
            except Exception:
                # The database is not usable either; the run stays active until the next
                # start-up or the next sync request of this repository interrupts it.
                logger.exception("sync_run_not_finalised", extra={"sync_run_id": run_id})
                return None

    async def _execute(self, state: _RunState, ref: RepoRef, github_id: int) -> SyncStatus:
        try:
            repo = await self._github.get_repository(ref)
        except GitHubError as exc:
            return await run_in_threadpool(self._finish, state, None, exc.code)
        if repo.github_id != github_id:
            return await run_in_threadpool(self._finish, state, None, REPOSITORY_MISMATCH)
        await run_in_threadpool(self._refresh_metadata, repo)

        stop = False
        for stage, count_key in SECTIONS:
            if stop:
                continue
            state.stage = stage
            await run_in_threadpool(self._progress, state)
            result = await self._run_section(state, stage, count_key, repo)
            report = state.sections[stage]
            report.outcome = result.outcome
            report.processed = result.inserted + result.updated
            report.cap_reached = result.cap_reached
            report.rejected = sum(result.rejected.values())
            report.error_code = result.error_code
            report.repository_empty = bool(getattr(result, "repository_empty", False))
            state.counts[count_key] = report.processed
            if result.error_code in STOP_AFTER:
                stop = True
        if not stop:
            state.stage = SyncStage.RELATIONS
            await run_in_threadpool(self._progress, state)
            await self._run_relations(state, repo)
        state.stage = SyncStage.FINALIZING
        await run_in_threadpool(self._progress, state)
        return await run_in_threadpool(self._finish, state, repo, None)

    async def _run_section(
        self, state: _RunState, stage: SyncStage, count_key: str, repo: GitHubRepository
    ) -> _SectionResult:
        database = self._require_database()
        limits = self._limits

        def clock() -> datetime:
            return state.started  # one window for every section of the run

        def progress(processed: int) -> None:
            state.counts[count_key] = processed
            self._progress(state)

        on_page: ProgressCallback = progress
        if stage is SyncStage.COMMITS:
            commits = CommitSyncService(
                database=database, github=self._github, max_commits=limits.max_commits,
                sync_days=limits.sync_days, clock=clock,
            )  # fmt: skip
            return await commits.sync(state.repository_id, repo, progress=on_page)
        if stage is SyncStage.PULL_REQUESTS:
            pulls = PullRequestSyncService(
                database=database, github=self._github,
                max_pull_requests=limits.max_pull_requests, sync_days=limits.sync_days,
                clock=clock,
            )  # fmt: skip
            return await pulls.sync(state.repository_id, repo, progress=on_page)
        issues = IssueSyncService(
            database=database, github=self._github, max_issues=limits.max_issues,
            sync_days=limits.sync_days, clock=clock,
        )  # fmt: skip
        return await issues.sync(state.repository_id, repo, progress=on_page)

    async def _run_relations(self, state: _RunState, repo: GitHubRepository) -> None:
        relations = RelationSyncService(
            database=self._require_database(), github=self._github,
            sync_days=self._limits.sync_days, clock=lambda: state.started,
        )  # fmt: skip

        def progress(_checked: int) -> None:
            self._progress(state)

        result = await relations.sync(state.repository_id, repo, progress=progress)
        report = state.sections[RELATIONS]
        report.outcome = result.outcome
        report.processed = result.items_checked
        report.cap_reached = result.cap_reached
        report.rejected = sum(result.rejected.values())
        report.error_code = result.error_code
        extra: list[str] = []
        if result.incomplete_lists:
            extra.append("relations_lists_incomplete")
        if result.unavailable:
            extra.append("relations_items_unavailable")
        report.extra_notes = tuple(extra)

    # ------------------------------------------------------------------ database steps
    def _require_database(self) -> Database:
        if self._database is None:
            raise RuntimeError("sync needs the GitPulse database")
        return self._database

    def _load(self, run_id: int) -> tuple[int, RepoRef, int] | None:
        with guarded_session(self._database) as session:
            run = sync_run_store.get_run(session, run_id)
            if run is None or run.status != SyncStatus.QUEUED:
                return None
            row = session.get(RepositoryRow, run.repository_id)
            if row is None:  # impossible with the RESTRICT foreign key
                return None
            return row.id, RepoRef(row.owner, row.name), row.github_id

    def _mark_running(self, state: _RunState) -> bool:
        with guarded_session(self._database) as session:
            ok = sync_run_store.mark_running(
                session, state.run_id, now=state.started, stage=state.stage.value,
                checkpoint=state.checkpoint(),
            )  # fmt: skip
        if ok:
            logger.info(
                "sync_started",
                extra={"sync_run_id": state.run_id, "repository_id": state.repository_id},
            )
        return ok

    def _refresh_metadata(self, repo: GitHubRepository) -> None:
        with guarded_session(self._database) as session:
            repository_store.upsert_repository(session, repo)

    def _progress(self, state: _RunState) -> None:
        with guarded_session(self._database) as session:
            ok = sync_run_store.record_progress(
                session, state.run_id, stage=state.stage.value, counts=state.counts,
                checkpoint=state.checkpoint(),
            )  # fmt: skip
        if not ok:
            raise _RunNoLongerActive

    def _finish(
        self,
        state: _RunState,
        repo: GitHubRepository | None,
        error_code: str | None,
    ) -> SyncStatus:
        """Final status, run record and (for usable runs) repository coverage in one
        transaction. ``repo`` is ``None`` when no section could start."""
        if repo is None:
            status, run_error = SyncStatus.FAILED, error_code
        else:
            status, run_error = _final_status(state)
        notes = _notes(state) if repo is not None else []
        partial_reason = _partial_reason(state) if status is SyncStatus.PARTIAL else None
        usable = status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL)
        finished = self._clock()
        with guarded_session(self._database) as session:
            ok = sync_run_store.finish_run(
                session,
                state.run_id,
                status=status,
                now=finished,
                counts=state.counts,
                checkpoint=state.checkpoint(partial_reason=partial_reason, notes=notes),
                is_partial=status is SyncStatus.PARTIAL,
                error_code=run_error,
                data_cutoff_at=state.window_to if usable else None,
            )
            if not ok:
                raise _RunNoLongerActive
            if usable:
                sync_run_store.save_coverage(
                    session,
                    state.repository_id,
                    completeness=self._completeness(state, status, notes),
                    last_successful_sync_at=state.window_to
                    if status is SyncStatus.SUCCESS
                    else None,
                )
        logger.info(
            "sync_finished",
            extra={
                "sync_run_id": state.run_id,
                "repository_id": state.repository_id,
                "status": status.value,
                "error_code": run_error,
                **state.counts,
            },
        )
        return status

    def _completeness(
        self, state: _RunState, status: SyncStatus, notes: list[str]
    ) -> dict[str, Any]:
        limits = self._limits
        missing = [
            stage.value
            for stage, report in state.sections.items()
            if report.outcome is not SyncOutcome.COMPLETE
        ]
        return {
            "window_from": _iso(state.window_from),
            "window_to": _iso(state.window_to),
            "default_branch_only": True,
            "partial": status is SyncStatus.PARTIAL,
            "missing_sections": missing,
            "caps": {
                "commits": limits.max_commits,
                "pull_requests": limits.max_pull_requests,
                "issues": limits.max_issues,
            },
            "sync_run_id": state.run_id,
            "notes": notes,
        }


def _final_status(state: _RunState) -> tuple[SyncStatus, str | None]:
    outcomes = [report.outcome for report in state.sections.values()]
    first_error = next(
        (r.error_code for r in state.sections.values() if r.error_code is not None), None
    )
    if all(outcome is SyncOutcome.COMPLETE for outcome in outcomes):
        return SyncStatus.SUCCESS, None
    if any(outcome in (SyncOutcome.COMPLETE, SyncOutcome.PARTIAL) for outcome in outcomes):
        return SyncStatus.PARTIAL, first_error
    return SyncStatus.FAILED, first_error


def _partial_reason(state: _RunState) -> str:
    reports = state.sections.values()
    if any(r.error_code is not None or r.outcome is None for r in reports):
        return "github_error"
    return "cap_reached"


def _notes(state: _RunState) -> list[str]:
    """Short, fixed note codes for the UI (no upstream text, no secrets)."""
    notes: list[str] = []
    for stage, report in state.sections.items():
        name = stage.value
        if report.outcome is None:
            notes.append(f"{name}_skipped")
            continue
        if report.cap_reached:
            notes.append(f"{name}_cap_reached")
        if report.outcome is SyncOutcome.FAILED:
            notes.append(f"{name}_failed")
        elif report.outcome is SyncOutcome.PARTIAL and report.error_code is not None:
            notes.append(f"{name}_incomplete")
        if report.rejected:
            notes.append(f"{name}_items_rejected")
        if report.repository_empty:
            notes.append("repository_empty")
        notes.extend(report.extra_notes)
    return notes


_NOTE_CODE = re.compile(r"[a-z][a-z_]{0,59}")


def sync_run_not_found() -> AppError:
    return AppError(
        status_code=404,
        code="SYNC_RUN_NOT_FOUND",
        message="Bu kimlikle kayıtlı bir senkronizasyon çalıştırması yok.",
        retryable=False,
    )


def _count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def to_sync_run_response(run: SyncRunRow) -> SyncRunResponse:
    """API view of a run (API_CONTRACT §4.2): counts from ``counts_json``, notes only as
    fixed codes from ``checkpoint_json`` (no upstream text can reach the browser)."""
    counts = run.counts_json if isinstance(run.counts_json, dict) else {}
    checkpoint = run.checkpoint_json if isinstance(run.checkpoint_json, dict) else {}
    raw_notes = checkpoint.get("notes")
    notes = (
        [n for n in raw_notes if isinstance(n, str) and _NOTE_CODE.fullmatch(n)]
        if isinstance(raw_notes, list)
        else []
    )
    return SyncRunResponse(
        id=run.id,
        repository_id=run.repository_id,
        status=run.status,
        stage=run.stage,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        data_cutoff_at=run.data_cutoff_at,
        is_partial=run.is_partial,
        counts=SyncCounts(
            commits_processed=_count(counts.get("commits_processed")),
            prs_processed=_count(counts.get("prs_processed")),
            issues_processed=_count(counts.get("issues_processed")),
        ),
        error_code=run.error_code,
        coverage_notes=notes[:MAX_COVERAGE_NOTES],
    )


def accepted_response(run: QueuedRun) -> SyncRunAccepted:
    return SyncRunAccepted(
        sync_run_id=run.id,
        repository_id=run.repository_id,
        status=run.status,
        stage=run.stage,
        created_at=run.created_at,
        status_url=f"/api/sync-runs/{run.id}",
    )


class SyncRunReader:
    """Read side of ``sync_runs`` for ``GET /api/sync-runs/{id}``."""

    def __init__(self, database: Database | None) -> None:
        self._database = database

    def get(self, run_id: int) -> SyncRunResponse:
        with guarded_session(self._database) as session:
            run = sync_run_store.get_run(session, run_id)
            if run is None:
                raise sync_run_not_found()
            return to_sync_run_response(run)


class SyncRunner:
    """The application process's single owner of running syncs (FR-027)."""

    def __init__(self, service: SyncService, *, max_concurrent: int = 1) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be at least 1")
        self._service = service
        self._slots = asyncio.Semaphore(max_concurrent)
        self._start_lock = asyncio.Lock()
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._closed = False

    @property
    def active_run_ids(self) -> frozenset[int]:
        return frozenset(self._tasks)

    async def recover(self) -> list[int]:
        """Mark runs left active by an earlier process ``interrupted`` (startup)."""
        async with self._start_lock:
            return await run_in_threadpool(
                self._service.recover_orphans, owned_run_ids=set(self._tasks)
            )

    async def start(self, repository_id: int) -> QueuedRun:
        """Queue a run and execute it in the background; returns immediately."""
        async with self._start_lock:  # enqueue + registration are one step in this process
            if self._closed:
                raise RuntimeError("the sync runner is closed")
            run = await run_in_threadpool(
                self._service.enqueue, repository_id, owned_run_ids=set(self._tasks)
            )
            task = asyncio.create_task(self._execute(run.id), name=f"gitpulse-sync-{run.id}")
            self._tasks[run.id] = task
            task.add_done_callback(self._forget(run.id))
        return run

    def _forget(self, run_id: int) -> Callable[[asyncio.Task[None]], None]:
        def done(_task: asyncio.Task[None]) -> None:
            self._tasks.pop(run_id, None)

        return done

    async def _execute(self, run_id: int) -> None:
        try:
            async with self._slots:  # one sync at a time: GitHub budget, one worker
                await self._service.run(run_id)
        except asyncio.CancelledError:
            try:
                await run_in_threadpool(self._service.interrupt, run_id)
            except Exception:
                logger.exception("sync_interrupt_not_recorded", extra={"sync_run_id": run_id})
            raise
        except Exception:  # pragma: no cover - SyncService.run already contains failures
            logger.exception("sync_task_failed", extra={"sync_run_id": run_id})

    async def wait_idle(self) -> None:
        """Wait until every started run has ended (tests, orderly shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks.values()), return_exceptions=True)

    async def aclose(self) -> None:
        """Shutdown: cancel running syncs; their runs become ``interrupted``."""
        async with self._start_lock:
            self._closed = True
            tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
