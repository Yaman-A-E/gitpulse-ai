"""Development Health signals (WP-14; FR-035-FR-037, FR-039, API_CONTRACT §5.3).

Signals are evaluated at ``evaluated_at`` = the data cut-off of the last usable sync, the
moment the stored open/closed states describe. The same data therefore always gives the
same signals, however late the question is asked (reports rely on this); when that
moment is old, the note ``sync_data_stale`` says so.

A rule that cannot be evaluated reliably produces no signal and adds
``insufficient_data_for_signal`` plus ``<rule>_not_evaluated`` to the coverage notes, so
"no signal" is never read as "no problem":

* the commit comparison needs the previous equal period inside the synced window, a
  complete commit section and a previous count above zero;
* the merge rule needs a complete pull request section.
"""

from __future__ import annotations

from datetime import UTC, date, timedelta

from app.db.repositories import analytics_store, repository_store
from app.domain.health import (
    RULE_COMMIT_DROP,
    RULE_NO_MERGE,
    Signal,
    Thresholds,
    commit_activity_drop,
    idle_open_issues,
    old_open_pull_requests,
    open_prs_without_merge,
)
from app.domain.periods import Period
from app.schemas.analytics import HealthSignalsResponse, MeasureView, PeriodView, SignalView
from app.schemas.common import DataCoverage
from app.services.analytics_service import AnalyticsService, coverage_for_period, no_sync_data
from app.services.repository_service import build_coverage, guarded_session, repository_not_found

INSUFFICIENT_DATA = "insufficient_data_for_signal"
STALE_DATA = "sync_data_stale"
SIGNALS_TRUNCATED = "signals_truncated"
STALE_AFTER = timedelta(hours=24)
MAX_SIGNALS = 200


def _view(signal: Signal) -> SignalView:
    return SignalView(
        signal_id=signal.signal_id,
        rule=signal.rule,
        severity=signal.severity,
        entity_evidence_id=signal.entity_evidence_id,
        threshold=MeasureView(unit=signal.threshold.unit, value=signal.threshold.value),
        observed=MeasureView(unit=signal.observed.unit, value=signal.observed.value),
        message=signal.message,
        html_url=signal.html_url,
    )


def _with_notes(coverage: DataCoverage, extra: list[str]) -> DataCoverage:
    notes = list(coverage.notes)
    for note in extra:
        if note not in notes:
            notes.append(note)
    return coverage.model_copy(update={"notes": notes})


class HealthService(AnalyticsService):
    """Shares period validation and coverage with the overview."""

    def signals(
        self,
        repository_id: int,
        *,
        date_from: date | None,
        date_to: date | None,
        thresholds: Thresholds,
    ) -> HealthSignalsResponse:
        period = self.period(date_from, date_to)
        before = period.previous()
        with guarded_session(self._database) as session:
            row = repository_store.get_repository(session, repository_id)
            if row is None:
                raise repository_not_found()
            usable = repository_store.latest_usable_sync_run(session, repository_id)
            if usable is None:
                raise no_sync_data()
            latest = repository_store.latest_sync_runs(session, [repository_id]).get(repository_id)
            coverage = build_coverage(row, latest, usable, self._caps)
            evaluated_at = usable.data_cutoff_at or usable.finished_at or usable.created_at

            open_prs = analytics_store.open_pull_requests(session, repository_id)
            open_issues = analytics_store.open_issues(session, repository_id)
            commits_now = analytics_store.commit_count(
                session, repository_id, period.start_utc, period.end_utc
            )
            commits_before = analytics_store.commit_count(
                session, repository_id, before.start_utc, before.end_utc
            )
            merged = len(
                analytics_store.merged_pull_requests(
                    session, repository_id, period.start_utc, period.end_utc
                )
            )

        coverage = coverage_for_period(coverage, period)
        notes: list[str] = []
        signals = old_open_pull_requests(open_prs, evaluated_at, thresholds.pr_wait_days)
        signals += idle_open_issues(open_issues, evaluated_at, thresholds.issue_idle_days)

        drop = self._commit_drop(coverage, period, commits_now, commits_before, thresholds, notes)
        if drop is not None:
            signals.append(drop)
        if "pull_requests" in coverage.missing_sections:
            notes += [INSUFFICIENT_DATA, f"{RULE_NO_MERGE}_not_evaluated"]
        else:
            no_merge = open_prs_without_merge(period, merged, len(open_prs))
            if no_merge is not None:
                signals.append(no_merge)

        if self._clock() - evaluated_at > STALE_AFTER:
            notes.append(STALE_DATA)
        if len(signals) > MAX_SIGNALS:
            signals = signals[:MAX_SIGNALS]
            notes.append(SIGNALS_TRUNCATED)
        return HealthSignalsResponse(
            repository_id=repository_id,
            period=PeriodView(date_from=period.date_from, date_to=period.date_to),
            evaluated_at=evaluated_at.astimezone(UTC),
            signals=[_view(s) for s in signals],
            coverage=_with_notes(coverage, notes),
        )

    @staticmethod
    def _commit_drop(
        coverage: DataCoverage,
        period: Period,
        current: int,
        previous: int,
        thresholds: Thresholds,
        notes: list[str],
    ) -> Signal | None:
        window_from = coverage.window_from
        comparable = (
            "commits" not in coverage.missing_sections
            and window_from is not None
            and period.previous().start_utc >= window_from
            and previous > 0
        )
        if not comparable:
            notes += [INSUFFICIENT_DATA, f"{RULE_COMMIT_DROP}_not_evaluated"]
            return None
        return commit_activity_drop(period, current, previous, thresholds.drop_ratio)
