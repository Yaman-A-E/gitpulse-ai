"""Report snapshot DTOs (API_CONTRACT §7, AI_AND_EVIDENCE §9.2).

``ReportMetricsSnapshot`` is what ``reports.metrics_json`` stores: the deterministic
analytics of one period, read in one transaction, with the coverage they are valid for.
Signals are stored as the same ``SignalView`` objects the health API returns, and sources
as ``ReportSource`` (backend-verified GitHub URLs only).
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.analytics import ActivityBucket, MetricChangeView, OverviewMetrics, PeriodView
from app.schemas.common import DataCoverage, Pagination, UtcDateTime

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


# ---------------------------------------------------------------- API (WP-22)

_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
ReportStatusName = Literal["ready", "partial_without_narrative", "failed"]


class ReportCreateRequest(BaseModel):
    """``POST /api/repositories/{id}/reports``: both dates or none (default 90 days)."""

    model_config = ConfigDict(extra="forbid")

    date_from: str | None = None
    date_to: str | None = None

    @field_validator("date_from", "date_to")
    @classmethod
    def _day(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _DAY.fullmatch(value):
            raise ValueError("dates must be YYYY-MM-DD")
        dt.date.fromisoformat(value)  # impossible days (2026-02-30) raise ValueError
        return value


class ReportView(BaseModel):
    """A stored report exactly as saved (API_CONTRACT §7.1, §7.3).

    ``metrics``, ``signals`` and ``sources`` are the stored ``metrics_json``,
    ``signals_json`` and ``sources_json`` snapshots; ``notes`` are the coverage notes and
    the report notes kept in ``metrics_json``.
    """

    model_config = ConfigDict(extra="forbid")

    id: int
    repository_id: int
    status: ReportStatusName
    period: PeriodView
    generated_at: UtcDateTime
    data_cutoff_at: UtcDateTime
    is_partial: bool
    model_id: str | None
    prompt_version: str | None
    metrics: dict[str, Any]
    signals: list[dict[str, Any]]
    narrative: str | None
    sources: list[dict[str, Any]]
    notes: list[str]
    immutable: Literal[True] = True


class ReportListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    status: ReportStatusName
    period: PeriodView
    generated_at: UtcDateTime
    data_cutoff_at: UtcDateTime
    is_partial: bool
    summary: str | None


class ReportListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository_id: int
    items: list[ReportListItem]
    pagination: Pagination
