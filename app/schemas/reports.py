"""Report snapshot DTOs (API_CONTRACT §7, AI_AND_EVIDENCE §9.2).

``ReportMetricsSnapshot`` is what ``reports.metrics_json`` stores: the deterministic
analytics of one period, read in one transaction, with the coverage they are valid for.
Signals are stored as the same ``SignalView`` objects the health API returns, and sources
as ``ReportSource`` (backend-verified GitHub URLs only).
"""

from __future__ import annotations

from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.analytics import ActivityBucket, MetricChangeView, OverviewMetrics, PeriodView
from app.schemas.common import DataCoverage, UtcDateTime

REPORT_METRICS_SCHEMA: Final = "report-metrics-v1"

EvidenceTypeName = Literal["commit", "pull_request", "issue"]


class ReportRepositoryRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int = Field(ge=1)
    full_name: str


class ReportActivity(BaseModel):
    """Commit activity of the period; daily up to 31 days, weekly above."""

    model_config = ConfigDict(extra="forbid")

    interval: Literal["day", "week"]
    buckets: list[ActivityBucket]


class ReportComparison(BaseModel):
    """The previous period of the same length; ``data_partial`` when it is not fully synced."""

    model_config = ConfigDict(extra="forbid")

    previous_period: PeriodView
    data_partial: bool
    metrics: list[MetricChangeView]


class ReportMetricsSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["report-metrics-v1"] = REPORT_METRICS_SCHEMA
    repository: ReportRepositoryRef
    period: PeriodView
    metrics: OverviewMetrics
    activity: ReportActivity
    comparison: ReportComparison
    signals_evaluated_at: UtcDateTime
    coverage: DataCoverage
    ai_failure_code: str | None = None
    report_notes: list[str] = Field(default_factory=list)


class ReportSource(BaseModel):
    """One ``sources_json`` entry: a backend-verified GitHub record."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    type: EvidenceTypeName
    html_url: str
