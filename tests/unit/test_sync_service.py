"""Sync orchestration rules and the in-process runner without a database (WP-10).

Requirements also covered here: FR-022.
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from app.domain.enums import SyncStage, SyncStatus
from app.main import create_app
from app.services.sync_common import SyncOutcome
from app.services.sync_service import (
    STOP_AFTER,
    QueuedRun,
    SectionReport,
    SyncRunner,
    SyncService,
    _final_status,
    _notes,
    _partial_reason,
    _RunState,
    sync_already_active,
)
from tests.conftest import SettingsFactory

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)


def _state(**sections: SectionReport) -> _RunState:
    """Sections not given are complete (the relations section included)."""
    state = _RunState(1, 1, NOW, NOW, NOW)
    for stage in state.sections:
        state.sections[stage] = SectionReport(SyncOutcome.COMPLETE)
    for name, report in sections.items():
        state.sections[SyncStage(name)] = report
    return state


COMPLETE = SyncOutcome.COMPLETE


# ------------------------------------------------------------------ final status rules


def test_all_sections_complete_is_success() -> None:
    state = _state(
        commits=SectionReport(COMPLETE),
        pull_requests=SectionReport(COMPLETE),
        issues=SectionReport(COMPLETE),
    )
    assert _final_status(state) == (SyncStatus.SUCCESS, None)
    assert _notes(state) == []


def test_some_data_but_a_failed_section_is_partial_with_the_first_error() -> None:
    state = _state(
        commits=SectionReport(COMPLETE),
        pull_requests=SectionReport(SyncOutcome.FAILED, error_code="UPSTREAM_TIMEOUT"),
        issues=SectionReport(SyncOutcome.PARTIAL, error_code="GITHUB_UPSTREAM_ERROR"),
    )
    assert _final_status(state) == (SyncStatus.PARTIAL, "UPSTREAM_TIMEOUT")
    assert _partial_reason(state) == "github_error"
    assert _notes(state) == ["pull_requests_failed", "issues_incomplete"]


def test_nothing_usable_is_failed() -> None:
    state = _state(
        commits=SectionReport(SyncOutcome.FAILED, error_code="GITHUB_RATE_LIMITED"),
        pull_requests=SectionReport(None),
        issues=SectionReport(None),
        relations=SectionReport(None),
    )
    assert _final_status(state) == (SyncStatus.FAILED, "GITHUB_RATE_LIMITED")
    assert _notes(state) == [
        "commits_failed", "pull_requests_skipped", "issues_skipped", "relations_skipped",
    ]  # fmt: skip


def test_cap_only_partial_has_no_error_and_says_so() -> None:
    state = _state(
        commits=SectionReport(SyncOutcome.PARTIAL, cap_reached=True, rejected=2),
        pull_requests=SectionReport(COMPLETE),
        issues=SectionReport(COMPLETE, repository_empty=False),
    )
    assert _final_status(state) == (SyncStatus.PARTIAL, None)
    assert _partial_reason(state) == "cap_reached"
    assert _notes(state) == ["commits_cap_reached", "commits_items_rejected"]


def test_empty_repository_is_noted_but_complete() -> None:
    state = _state(
        commits=SectionReport(COMPLETE, repository_empty=True),
        pull_requests=SectionReport(COMPLETE),
        issues=SectionReport(COMPLETE),
    )
    assert _final_status(state)[0] is SyncStatus.SUCCESS
    assert _notes(state) == ["repository_empty"]


def test_errors_that_stop_the_remaining_sections() -> None:
    assert {"GITHUB_RATE_LIMITED", "GITHUB_REPOSITORY_UNAVAILABLE", "GITHUB_AUTH_FAILED"} == set(
        STOP_AFTER
    )
    assert "UPSTREAM_TIMEOUT" not in STOP_AFTER


def test_checkpoint_has_no_free_text() -> None:
    state = _RunState(1, 1, NOW, NOW, NOW)
    state.sections[SyncStage.COMMITS] = SectionReport(COMPLETE, processed=3)
    checkpoint = state.checkpoint(partial_reason=None, notes=["x"])
    assert checkpoint["sections"]["commits"] == {
        "outcome": "complete", "processed": 3, "cap_reached": False, "rejected": 0,
        "error_code": None,
    }  # fmt: skip
    assert checkpoint["sections"]["issues"]["outcome"] == "skipped"
    assert list(checkpoint["sections"]) == ["commits", "pull_requests", "issues", "relations"]
    assert checkpoint["window_start"] == "2026-11-20T12:00:00Z"


def test_conflict_error_carries_the_active_run() -> None:
    error = sync_already_active(42)
    assert (error.status_code, error.code, error.details) == (
        409, "SYNC_ALREADY_ACTIVE", {"sync_run_id": 42},
    )  # fmt: skip


# ------------------------------------------------------------------ runner


class FakeService:
    """Stands in for SyncService: records calls, runs can be held open."""

    def __init__(self) -> None:
        self.next_id = 0
        self.order: list[tuple[str, int]] = []
        self.interrupted: list[int] = []
        self.owned_seen: list[set[int]] = []
        self.release = asyncio.Event()
        self.hold = False
        self.recovered_with: set[int] | None = None

    def enqueue(self, repository_id: int, *, owned_run_ids: Collection[int]) -> QueuedRun:
        self.owned_seen.append(set(owned_run_ids))
        self.next_id += 1
        return QueuedRun(self.next_id, repository_id, "queued", "queued", NOW)

    async def run(self, run_id: int) -> SyncStatus:
        self.order.append(("start", run_id))
        if self.hold:
            await self.release.wait()
        await asyncio.sleep(0)
        self.order.append(("end", run_id))
        return SyncStatus.SUCCESS

    def interrupt(self, run_id: int) -> bool:
        self.interrupted.append(run_id)
        return True

    def recover_orphans(self, *, owned_run_ids: Collection[int] = ()) -> list[int]:
        self.recovered_with = set(owned_run_ids)
        return []


def _runner(fake: FakeService, **kwargs: Any) -> SyncRunner:
    return SyncRunner(cast(SyncService, fake), **kwargs)


def test_runner_runs_one_sync_at_a_time_in_start_order() -> None:
    fake = FakeService()
    fake.hold = True

    async def scenario() -> None:
        runner = _runner(fake)
        await runner.start(1)
        await runner.start(2)
        await runner.start(3)
        assert fake.owned_seen == [set(), {1}, {1, 2}]  # active runs are known to enqueue
        fake.release.set()
        await runner.wait_idle()
        assert runner.active_run_ids == frozenset()
        await runner.aclose()

    asyncio.run(scenario())
    assert fake.order == [("start", 1), ("end", 1), ("start", 2), ("end", 2), ("start", 3),
                          ("end", 3)]  # fmt: skip


def test_runner_shutdown_cancels_running_and_queued_syncs_as_interrupted() -> None:
    fake = FakeService()
    fake.hold = True

    async def scenario() -> None:
        runner = _runner(fake)
        await runner.start(1)
        await runner.start(2)
        await asyncio.sleep(0.01)
        assert fake.order == [("start", 1)]  # 2 waits for the single slot
        await runner.aclose()
        with pytest.raises(RuntimeError, match="closed"):
            await runner.start(3)

    asyncio.run(scenario())
    assert sorted(fake.interrupted) == [1, 2]


def test_runner_recovery_keeps_its_own_runs() -> None:
    fake = FakeService()
    fake.hold = True

    async def scenario() -> None:
        runner = _runner(fake)
        await runner.start(9)
        await runner.recover()
        fake.release.set()
        await runner.wait_idle()
        await runner.aclose()

    asyncio.run(scenario())
    assert fake.recovered_with == {1}


def test_runner_needs_at_least_one_slot() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        _runner(FakeService(), max_concurrent=0)


def test_app_without_database_has_no_sync_runner(make_settings: SettingsFactory) -> None:
    app = create_app(settings=make_settings())
    with TestClient(app):
        assert app.state.sync_runner is None


def test_incomplete_relations_make_the_run_partial_with_their_notes() -> None:
    state = _state(
        relations=SectionReport(
            SyncOutcome.PARTIAL, cap_reached=True,
            extra_notes=("relations_lists_incomplete", "relations_items_unavailable"),
        ),
    )  # fmt: skip
    assert _final_status(state) == (SyncStatus.PARTIAL, None)
    assert _partial_reason(state) == "cap_reached"
    assert _notes(state) == [
        "relations_cap_reached", "relations_lists_incomplete", "relations_items_unavailable",
    ]  # fmt: skip
