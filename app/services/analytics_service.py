"""Deterministic overview metrics (WP-13; FR-028-FR-032, FR-039).

Numbers come only from SQL counts and :mod:`app.domain.metrics`; no language model is
involved. Every answer carries the repository's ``DataCoverage``: if the requested period
starts before the synced window (or the last usable sync was partial) the result is
marked ``data_partial`` with a note, so missing data is never read as "no activity".
Without any usable sync the API answers ``409 NO_SYNC_DATA`` instead of zeros.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.models import SyncRunRow
from app.db.repositories import analytics_store, repository_store
from app.db.session import Database
from app.domain.metrics import Interval, activity_series, mean_merge_time
from app.domain.periods import Period, PeriodError, resolve_period, utc_today
from app.schemas.analytics import (
    ActivityBucket,
    OverviewMetrics,
    OverviewResponse,
    PeriodView,
)
from app.schemas.common import Caps, DataCoverage
from app.services.repository_service import (
    build_coverage,
    guarded_session,
    repository_not_found,
)

PERIOD_OUTSIDE_WINDOW = "requested_period_outside_sync_window"


def no_sync_data() -> AppError:
    return AppError(
        status_code=409,
        code="NO_SYNC_DATA",
        message="Bu repository için henüz kullanılabilir senkronizasyon verisi yok.",
        retryable=False,
    )


def period_error(exc: PeriodError) -> AppError:
    return AppError(status_code=422, code=exc.code, message=exc.message, retryable=False)


def coverage_for_period(coverage: DataCoverage, period: Period) -> DataCoverage:
    """Mark the coverage partial when the period starts before the synced window."""
    window_from = coverage.window_from
    if window_from is not None and period.start_utc >= window_from:
        return coverage
    notes = list(coverage.notes)
    if PERIOD_OUTSIDE_WINDOW not in notes:
        notes.append(PERIOD_OUTSIDE_WINDOW)
    return coverage.model_copy(update={"data_partial": True, "notes": notes})


def _utc_now() -> datetime:
    return datetime.now(UTC)


class AnalyticsService:
    def __init__(
        self,
        *,
        database: Database | None,
        caps: Caps,
        max_range_days: int,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._database = database
        self._caps = caps
        self._max_range_days = max_range_days
        self._clock = clock

    def period(self, date_from: date | None, date_to: date | None) -> Period:
        try:
            return resolve_period(
                date_from, date_to, today=utc_today(self._clock()), max_days=self._max_range_days
            )
        except PeriodError as exc:
            raise period_error(exc) from None

    def _usable_data(self, session: Session, repository_id: int) -> tuple[DataCoverage, SyncRunRow]:
        """Coverage and last usable sync of a repository, or ``404`` / ``409``."""
        row = repository_store.get_repository(session, repository_id)
        if row is None:
            raise repository_not_found()
        usable = repository_store.latest_usable_sync_run(session, repository_id)
        if usable is None:
            raise no_sync_data()
        latest = repository_store.latest_sync_runs(session, [repository_id]).get(repository_id)
        return build_coverage(row, latest, usable, self._caps), usable

    def require_usable(self, repository_id: int) -> DataCoverage:
        """``404`` / ``409 NO_SYNC_DATA`` before anything is written for a repository."""
        with guarded_session(self._database) as session:
            coverage, _ = self._usable_data(session, repository_id)
        return coverage

    def overview(
        self,
        repository_id: int,
        *,
        date_from: date | None,
        date_to: date | None,
        interval: Interval,
    ) -> OverviewResponse:
        period = self.period(date_from, date_to)
        with guarded_session(self._database) as session:
            return self.overview_in(session, repository_id, period, interval)

    def overview_in(
        self, session: Session, repository_id: int, period: Period, interval: Interval
    ) -> OverviewResponse:
        """The overview inside a caller's transaction (reports read one consistent state)."""
        start, end = period.start_utc, period.end_utc
        coverage, _ = self._usable_data(session, repository_id)
        commits = analytics_store.commit_count(session, repository_id, start, end)
        per_day = analytics_store.commits_per_day(session, repository_id, start, end)
        merged = analytics_store.merged_pull_requests(session, repository_id, start, end)
        closed_issues = analytics_store.closed_issue_count(session, repository_id, start, end)
        open_prs, open_issues = analytics_store.open_counts_current(session, repository_id)

        merge_time = mean_merge_time(merged)
        return OverviewResponse(
            repository_id=repository_id,
            period=PeriodView(date_from=period.date_from, date_to=period.date_to),
            metrics=OverviewMetrics(
                commit_count=commits,
                merged_pr_count=len(merged),
                closed_issue_count=closed_issues,
                open_pr_count_current=open_prs,
                open_issue_count_current=open_issues,
                mean_pr_merge_hours=merge_time.mean_hours,
                mean_pr_merge_sample_size=merge_time.sample_size,
            ),
            activity=[
                ActivityBucket(bucket_start=day, commit_count=count)
                for day, count in activity_series(period, per_day, interval)
            ],
            coverage=coverage_for_period(coverage, period),
        )
