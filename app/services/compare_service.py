"""Comparison with the previous period of the same length (WP-15; FR-038, FR-039).

Both periods use the same queries and metric definitions as the overview. Current open
counts are not compared: they describe the last sync, not a past period. If the previous
period starts before the synced window its counts may be incomplete, so the answer is
marked ``data_partial`` instead of presenting the difference as reliable.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.db.repositories import analytics_store
from app.domain.metrics import MetricChange
from app.domain.periods import Period
from app.schemas.analytics import CompareResponse, MetricChangeView, PeriodView
from app.services.analytics_service import AnalyticsService, coverage_for_period
from app.services.repository_service import guarded_session

PREVIOUS_OUTSIDE_WINDOW = "previous_period_outside_sync_window"


def _counts(session: Session, repository_id: int, period: Period) -> dict[str, int]:
    scope = (session, repository_id, period.start_utc, period.end_utc)
    return {
        "commit_count": analytics_store.commit_count(*scope),
        "merged_pr_count": len(analytics_store.merged_pull_requests(*scope)),
        "closed_issue_count": analytics_store.closed_issue_count(*scope),
    }


def _period_view(period: Period) -> PeriodView:
    return PeriodView(date_from=period.date_from, date_to=period.date_to)


class CompareService(AnalyticsService):
    """Shares period validation and coverage with the other analytics endpoints."""

    def compare(
        self, repository_id: int, *, date_from: date | None, date_to: date | None
    ) -> CompareResponse:
        period = self.period(date_from, date_to)
        with guarded_session(self._database) as session:
            return self.compare_in(session, repository_id, period)

    def compare_in(self, session: Session, repository_id: int, period: Period) -> CompareResponse:
        """The comparison inside a caller's transaction (reports read one consistent state)."""
        before = period.previous()
        coverage, _ = self._usable_data(session, repository_id)
        current = _counts(session, repository_id, period)
        previous = _counts(session, repository_id, before)
        window_from = coverage.window_from
        coverage = coverage_for_period(coverage, period)
        if window_from is None or before.start_utc < window_from:
            notes = [*coverage.notes, PREVIOUS_OUTSIDE_WINDOW]
            coverage = coverage.model_copy(update={"data_partial": True, "notes": notes})
        changes = [MetricChange(key, current[key], previous[key]) for key in current]
        return CompareResponse(
            repository_id=repository_id,
            current_period=_period_view(period),
            previous_period=_period_view(before),
            metrics=[
                MetricChangeView.model_validate(
                    {
                        "key": change.key,
                        "current": change.current,
                        "previous": change.previous,
                        "absolute_change": change.absolute_change,
                        "percentage_change": change.percentage_change,
                    }
                )
                for change in changes
            ],
            coverage=coverage,
        )
