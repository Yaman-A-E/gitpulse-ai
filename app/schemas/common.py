"""Shared API DTOs (API_CONTRACT.md §1)."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, PlainSerializer


def _utc_seconds(value: datetime) -> str:
    """``2026-11-20T16:40:00Z``: timezone-aware UTC, whole seconds (API_CONTRACT §1)."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


UtcDateTime = Annotated[datetime, PlainSerializer(_utc_seconds, return_type=str, when_used="json")]


class ErrorResponse(BaseModel):
    """Uniform error body (API_CONTRACT.md §1.3)."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    retryable: bool
    details: dict[str, Any] | None


class Pagination(BaseModel):
    """``pagination`` of every list response (API_CONTRACT.md §1.4)."""

    model_config = ConfigDict(extra="forbid")

    page: int
    per_page: int
    total_items: int
    total_pages: int

    @classmethod
    def of(cls, page: int, per_page: int, total_items: int) -> Pagination:
        return cls(
            page=page,
            per_page=per_page,
            total_items=total_items,
            total_pages=math.ceil(total_items / per_page) if total_items else 0,
        )


SyncStatusValue = Literal[
    "never_synced", "queued", "running", "success", "partial", "failed", "interrupted"
]
MissingSection = Literal["commits", "pull_requests", "issues", "relations", "commit_details"]


class Caps(BaseModel):
    """Application fetch limits (not GitHub limits)."""

    model_config = ConfigDict(extra="forbid")

    commits: int
    pull_requests: int
    issues: int


class DataCoverage(BaseModel):
    """Common coverage object (API_CONTRACT.md §1.2)."""

    model_config = ConfigDict(extra="forbid")

    data_partial: bool
    data_cutoff_at: UtcDateTime | None
    last_successful_sync_at: UtcDateTime | None
    sync_status: SyncStatusValue
    window_from: UtcDateTime | None
    window_to: UtcDateTime | None
    default_branch_only: bool
    missing_sections: list[MissingSection]
    caps: Caps
    notes: list[str]
