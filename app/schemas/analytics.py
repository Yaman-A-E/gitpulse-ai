"""DTOs of the analytics API (API_CONTRACT.md §5.1)."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import DataCoverage, UtcDateTime


class PeriodView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date_from: dt.date
    date_to: dt.date
    timezone: Literal["UTC"] = "UTC"


class OverviewMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    commit_count: int = Field(ge=0)
    merged_pr_count: int = Field(ge=0)
    closed_issue_count: int = Field(ge=0)
    open_pr_count_current: int = Field(ge=0)
    open_issue_count_current: int = Field(ge=0)
    mean_pr_merge_hours: float | None
    mean_pr_merge_sample_size: int = Field(ge=0)


class ActivityBucket(BaseModel):
    """One Chart.js data point: ``x = bucket_start``, ``y = commit_count``."""

    model_config = ConfigDict(extra="forbid")

    bucket_start: dt.date
    commit_count: int = Field(ge=0)


class OverviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository_id: int
    period: PeriodView
    metrics: OverviewMetrics
    activity: list[ActivityBucket]
    coverage: DataCoverage


class MeasureView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unit: Literal["days", "ratio", "count"]
    value: int | float


class SignalView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    signal_id: str
    rule: str
    severity: Literal["info", "warning"]
    entity_evidence_id: str | None
    threshold: MeasureView
    observed: MeasureView
    message: str
    html_url: str | None


class HealthSignalsResponse(BaseModel):
    """API_CONTRACT §5.3. ``evaluated_at`` is the data cut-off the signals refer to."""

    model_config = ConfigDict(extra="forbid")

    repository_id: int
    period: PeriodView
    evaluated_at: UtcDateTime
    signals: list[SignalView]
    coverage: DataCoverage
