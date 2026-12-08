"""DTOs of the sync API (API_CONTRACT.md §4.1-§4.2)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import UtcDateTime

# How often a browser should ask ``GET /api/sync-runs/{id}`` while a run is active. A run
# takes seconds to minutes (GitHub pages, one run at a time), so 2 s is responsive
# without load; the UI may slow down to 5 s after a minute. No WebSocket is needed.
RECOMMENDED_POLL_INTERVAL_SECONDS = 2
MAX_COVERAGE_NOTES = 20

TERMINAL_SYNC_STATUSES = frozenset({"success", "partial", "failed", "interrupted"})


class SyncRequest(BaseModel):
    """``POST /api/repositories/{id}/sync`` takes ``{}`` or no body: the sync policy
    (window, caps) comes from the server configuration only."""

    model_config = ConfigDict(extra="forbid")


class SyncRunAccepted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sync_run_id: int
    repository_id: int
    status: str
    stage: str
    created_at: UtcDateTime
    status_url: str


class SyncCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    commits_processed: int = Field(ge=0)
    prs_processed: int = Field(ge=0)
    issues_processed: int = Field(ge=0)


class SyncRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    repository_id: int
    status: str
    stage: str
    created_at: UtcDateTime
    started_at: UtcDateTime | None
    finished_at: UtcDateTime | None
    data_cutoff_at: UtcDateTime | None
    is_partial: bool
    counts: SyncCounts
    error_code: str | None
    coverage_notes: list[str]
