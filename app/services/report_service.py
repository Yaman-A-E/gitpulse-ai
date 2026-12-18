"""Deterministic report basis (WP-20; FR-050, FR-051, FR-039, NFR-012).

A report starts from numbers that do not depend on a language model:

* the period is validated exactly like the analytics endpoints (both or neither date,
  at most ``max_range_days``, default 90 days);
* overview metrics, health signals and the equal-length comparison are taken from the
  existing analytics services - nothing is recalculated here - **inside one read-only
  REPEATABLE READ transaction**, so a sync finishing in between cannot mix two data
  states: every part refers to the same ``data_cutoff_at``;
* without a usable sync (or without a cut-off moment) no report basis exists:
  ``409 NO_SYNC_DATA``;
* the coverage of the period decides ``is_partial``; notes of the signal rules and of the
  comparison are kept, and the comparison carries its own ``data_partial`` flag;
* the GitHub records the deterministic part refers to (signal entities) are listed as
  sources, each URL checked again against the repository.

The narrative (WP-21) and the immutable INSERT (WP-22) build on :class:`ReportBasis`;
:meth:`ReportService.prepare` also selects the period's evidence for the narrative in
the same transaction, so the narrative cannot describe newer data than the numbers.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.repositories import repository_store
from app.db.session import Database
from app.domain.evidence import EvidenceId, InvalidEvidenceId
from app.domain.health import Thresholds
from app.domain.metrics import Interval
from app.domain.periods import Period
from app.integrations.github_models import GitHubItemRejected, verified_html_url
from app.schemas.analytics import (
    CompareResponse,
    HealthSignalsResponse,
    OverviewResponse,
    SignalView,
)
from app.schemas.common import Caps, DataCoverage
from app.schemas.reports import (
    EvidenceTypeName,
    ReportActivity,
    ReportComparison,
    ReportMetricsSnapshot,
    ReportRepositoryRef,
    ReportSource,
)
from app.services.analytics_service import AnalyticsService, no_sync_data
from app.services.compare_service import CompareService
from app.services.evidence_service import EvidenceLimits, EvidenceService, ReportEvidence
from app.services.health_service import HealthService
from app.services.repository_service import guarded_session, repository_not_found

DAILY_ACTIVITY_MAX_DAYS = 31
_TYPE_NAMES: dict[str, EvidenceTypeName] = {
    "commit": "commit",
    "pr": "pull_request",
    "issue": "issue",
}


class InconsistentReportData(RuntimeError):
    """The parts of a report basis do not share one data cut-off (must never happen)."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def activity_interval(period: Period) -> Interval:
    return "day" if period.days <= DAILY_ACTIVITY_MAX_DAYS else "week"


@dataclass(frozen=True)
class ReportBasis:
    """Everything deterministic a report stores; produced once, never recomputed."""

    repository_id: int
    repository_full_name: str
    period: Period
    data_cutoff_at: datetime
    is_partial: bool
    snapshot: ReportMetricsSnapshot
    signals: tuple[SignalView, ...]
    sources: tuple[ReportSource, ...]

    @property
    def coverage(self) -> DataCoverage:
        return self.snapshot.coverage

    @property
    def notes(self) -> list[str]:
        return list(self.snapshot.coverage.notes)

    def metrics_json(
        self, *, ai_failure_code: str | None = None, report_notes: Iterable[str] = ()
    ) -> dict[str, Any]:
        snapshot = self.snapshot.model_copy(
            update={"ai_failure_code": ai_failure_code, "report_notes": list(report_notes)}
        )
        return snapshot.model_dump(mode="json")

    def signals_json(self) -> list[dict[str, Any]]:
        return [signal.model_dump(mode="json") for signal in self.signals]

    def sources_json(self) -> list[dict[str, Any]]:
        return [source.model_dump(mode="json") for source in self.sources]


def _merged_notes(*groups: Iterable[str]) -> list[str]:
    notes: list[str] = []
    for group in groups:
        for note in group:
            if note not in notes:
                notes.append(note)
    return notes


def signal_sources(full_name: str, signals: Iterable[SignalView]) -> list[ReportSource]:
    """Sources of the signal entities; ids and URLs are checked again, duplicates dropped."""
    sources: list[ReportSource] = []
    seen: set[str] = set()
    for signal in signals:
        raw_id, url = signal.entity_evidence_id, signal.html_url
        if raw_id is None or url is None or raw_id in seen:
            continue
        try:
            evidence = EvidenceId.parse(raw_id)
            kind = _TYPE_NAMES[raw_id.split(":", 1)[0]]
            checked = verified_html_url(url, full_name, kind, evidence.key)
        except (InvalidEvidenceId, GitHubItemRejected):
            continue
        seen.add(raw_id)
        sources.append(ReportSource(evidence_id=raw_id, type=kind, html_url=checked))
    return sources


def build_basis(
    *,
    repository_id: int,
    full_name: str,
    period: Period,
    overview: OverviewResponse,
    health: HealthSignalsResponse,
    compare: CompareResponse,
) -> ReportBasis:
    """Combine the three analytics answers of one transaction into a report basis."""
    cutoff = overview.coverage.data_cutoff_at
    if cutoff is None:
        raise no_sync_data()
    if (
        health.coverage.data_cutoff_at != cutoff
        or compare.coverage.data_cutoff_at != cutoff
        or health.evaluated_at != cutoff
    ):
        raise InconsistentReportData("report parts refer to different data cut-offs")

    notes = _merged_notes(overview.coverage.notes, health.coverage.notes, compare.coverage.notes)
    coverage = overview.coverage.model_copy(update={"notes": notes})
    snapshot = ReportMetricsSnapshot(
        repository=ReportRepositoryRef(id=repository_id, full_name=full_name),
        period=overview.period,
        metrics=overview.metrics,
        activity=ReportActivity(interval=activity_interval(period), buckets=overview.activity),
        comparison=ReportComparison(
            previous_period=compare.previous_period,
            data_partial=compare.coverage.data_partial,
            metrics=compare.metrics,
        ),
        signals_evaluated_at=health.evaluated_at,
        coverage=coverage,
    )
    return ReportBasis(
        repository_id=repository_id,
        repository_full_name=full_name,
        period=period,
        data_cutoff_at=cutoff.astimezone(UTC),
        is_partial=coverage.data_partial,
        snapshot=snapshot,
        signals=tuple(health.signals),
        sources=tuple(signal_sources(full_name, health.signals)),
    )


def _consistent_read(session: Session) -> None:
    """One snapshot for every query of the report: REPEATABLE READ, read only."""
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    session.execute(text("SET TRANSACTION READ ONLY"))


class ReportService:
    """Deterministic part of report generation; the LLM is never involved here."""

    def __init__(
        self,
        *,
        database: Database | None,
        caps: Caps,
        max_range_days: int,
        clock: Callable[[], datetime] = _utc_now,
        thresholds: Thresholds | None = None,
        evidence_limits: EvidenceLimits | None = None,
    ) -> None:
        options: dict[str, Any] = {
            "database": database,
            "caps": caps,
            "max_range_days": max_range_days,
            "clock": clock,
        }
        self._database = database
        self._analytics = AnalyticsService(**options)
        self._health = HealthService(**options)
        self._compare = CompareService(**options)
        self._evidence = EvidenceService(**options, limits=evidence_limits or EvidenceLimits())
        self._thresholds = thresholds or Thresholds()

    def period(self, date_from: date | None, date_to: date | None) -> Period:
        return self._analytics.period(date_from, date_to)

    def basis(
        self, repository_id: int, *, date_from: date | None, date_to: date | None
    ) -> ReportBasis:
        return self._read(repository_id, date_from, date_to, with_evidence=False)[0]

    def prepare(
        self, repository_id: int, *, date_from: date | None, date_to: date | None
    ) -> tuple[ReportBasis, ReportEvidence]:
        """Basis and the period's evidence, read from the same data state."""
        basis, evidence = self._read(repository_id, date_from, date_to, with_evidence=True)
        assert evidence is not None  # noqa: S101 - requested above
        return basis, evidence

    def _read(
        self,
        repository_id: int,
        date_from: date | None,
        date_to: date | None,
        *,
        with_evidence: bool,
    ) -> tuple[ReportBasis, ReportEvidence | None]:
        period = self.period(date_from, date_to)
        evidence: ReportEvidence | None = None
        with guarded_session(self._database) as session:
            _consistent_read(session)
            row = repository_store.get_repository(session, repository_id)
            if row is None:
                raise repository_not_found()
            full_name = row.full_name
            overview = self._analytics.overview_in(
                session, repository_id, period, activity_interval(period)
            )
            health = self._health.signals_in(session, repository_id, period, self._thresholds)
            compare = self._compare.compare_in(session, repository_id, period)
            if with_evidence:
                evidence = self._evidence.report_evidence_in(session, repository_id, period)
        basis = build_basis(
            repository_id=repository_id,
            full_name=full_name,
            period=period,
            overview=overview,
            health=health,
            compare=compare,
        )
        return basis, evidence
