"""Data access for ``sync_runs`` and the coverage fields of ``repositories`` (WP-10).

Every status change is a conditional ``UPDATE`` on the expected current status, so a
transition that is not allowed by the state machine simply changes nothing:

* ``queued -> running``                        (:func:`mark_running`)
* ``running -> success | partial | failed``    (:func:`finish_run`)
* ``queued | running -> interrupted``          (:func:`interrupt_active`)

At most one ``queued``/``running`` run per repository is guaranteed by the partial
unique index ``ux_sync_runs_one_active_per_repo`` (DATABASE_SCHEMA §3.2). Terminal
timestamps are never earlier than ``created_at``/``started_at`` (CHECK constraints).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import datetime
from typing import Any, cast

from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.orm import Session

from app.db.models import RepositoryRow, SyncRunRow
from app.domain.enums import ACTIVE_SYNC_STATUSES, SyncStage, SyncStatus

_ACTIVE = tuple(status.value for status in ACTIVE_SYNC_STATUSES)
_FINISHED = (SyncStatus.SUCCESS, SyncStatus.PARTIAL, SyncStatus.FAILED)


def _not_before_start(now: datetime) -> Any:
    """``now``, but never earlier than the run's own ``created_at``/``started_at``."""
    return func.greatest(
        now, SyncRunRow.created_at, func.coalesce(SyncRunRow.started_at, SyncRunRow.created_at)
    )


def _changed_one(session: Session, statement: Any) -> bool:
    result = cast("CursorResult[Any]", session.execute(statement))
    return bool(result.rowcount == 1)


def get_run(session: Session, run_id: int) -> SyncRunRow | None:
    return session.get(SyncRunRow, run_id, populate_existing=True)


def find_active(session: Session, repository_id: int) -> SyncRunRow | None:
    query = select(SyncRunRow).where(
        SyncRunRow.repository_id == repository_id, SyncRunRow.status.in_(_ACTIVE)
    )
    return session.execute(query).scalars().first()


def create_queued(
    session: Session, repository_id: int, *, now: datetime, checkpoint: Mapping[str, Any]
) -> SyncRunRow:
    """Insert a ``queued`` run. A second active run raises ``IntegrityError``."""
    run = SyncRunRow(
        repository_id=repository_id,
        status=SyncStatus.QUEUED.value,
        stage=SyncStage.QUEUED.value,
        created_at=now,
        counts_json={},
        is_partial=False,
        checkpoint_json=dict(checkpoint),
    )
    session.add(run)
    session.flush()
    return run


def mark_running(
    session: Session, run_id: int, *, now: datetime, stage: str, checkpoint: Mapping[str, Any]
) -> bool:
    statement = (
        update(SyncRunRow)
        .where(SyncRunRow.id == run_id, SyncRunRow.status == SyncStatus.QUEUED.value)
        .values(
            status=SyncStatus.RUNNING.value,
            stage=stage,
            started_at=func.greatest(now, SyncRunRow.created_at),
            checkpoint_json=dict(checkpoint),
        )
    )
    return _changed_one(session, statement)


def record_progress(
    session: Session,
    run_id: int,
    *,
    stage: str,
    counts: Mapping[str, int],
    checkpoint: Mapping[str, Any],
) -> bool:
    statement = (
        update(SyncRunRow)
        .where(SyncRunRow.id == run_id, SyncRunRow.status == SyncStatus.RUNNING.value)
        .values(stage=stage, counts_json=dict(counts), checkpoint_json=dict(checkpoint))
    )
    return _changed_one(session, statement)


def finish_run(
    session: Session,
    run_id: int,
    *,
    status: SyncStatus,
    now: datetime,
    counts: Mapping[str, int],
    checkpoint: Mapping[str, Any],
    is_partial: bool,
    error_code: str | None,
    data_cutoff_at: datetime | None,
) -> bool:
    if status not in _FINISHED:
        raise ValueError("a running sync can only finish as success, partial or failed")
    statement = (
        update(SyncRunRow)
        .where(SyncRunRow.id == run_id, SyncRunRow.status == SyncStatus.RUNNING.value)
        .values(
            status=status.value,
            stage=SyncStage.COMPLETED.value,
            finished_at=_not_before_start(now),
            counts_json=dict(counts),
            checkpoint_json=dict(checkpoint),
            is_partial=is_partial,
            error_code=error_code,
            data_cutoff_at=data_cutoff_at,
        )
    )
    return _changed_one(session, statement)


def interrupt_active(
    session: Session,
    *,
    now: datetime,
    error_code: str,
    repository_id: int | None = None,
    run_ids: Collection[int] | None = None,
    keep_run_ids: Collection[int] = (),
) -> list[int]:
    """Mark active runs ``interrupted`` and return their ids.

    A run that was ``running`` may have stored some pages, so it is flagged partial; a
    run that never left ``queued`` stored nothing. The stage is kept: it tells where the
    run stopped. Stored data is never touched.
    """
    statement = update(SyncRunRow).where(SyncRunRow.status.in_(_ACTIVE))
    if repository_id is not None:
        statement = statement.where(SyncRunRow.repository_id == repository_id)
    if run_ids is not None:
        statement = statement.where(SyncRunRow.id.in_(list(run_ids)))
    if keep_run_ids:
        statement = statement.where(SyncRunRow.id.not_in(list(keep_run_ids)))
    statement = statement.values(
        status=SyncStatus.INTERRUPTED.value,
        finished_at=_not_before_start(now),
        is_partial=SyncRunRow.status == SyncStatus.RUNNING.value,
        error_code=error_code,
    ).returning(SyncRunRow.id)
    return sorted(session.execute(statement).scalars())


def save_coverage(
    session: Session,
    repository_id: int,
    *,
    completeness: Mapping[str, Any],
    last_successful_sync_at: datetime | None,
) -> None:
    """Store the coverage of a usable run; ``last_successful_sync_at`` only on success."""
    values: dict[str, Any] = {"sync_completeness": dict(completeness)}
    if last_successful_sync_at is not None:
        values["last_successful_sync_at"] = last_successful_sync_at
    session.execute(update(RepositoryRow).where(RepositoryRow.id == repository_id).values(values))
